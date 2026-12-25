"""Preparation de la campagne terrain MOOCCubeX (phase P2).

Ce pipeline met la base en etat pour le lancement officiel de la campagne :

1. IDENTIFIE les comptes PREPARES pour la campagne (les 40 comptes etudiants
   du Master SIE, nom de famille `SIE-NN`), sans jamais toucher aux comptes
   historiques du dataset ni aux comptes de demonstration.

2. ARCHIVE et ISOLE les donnees ARTIFICIELLES associees a ces comptes
   (affectation A/B intermediaire, recommandations, evaluations, evenements).
   L'archivage est une COPIE fidele dans des tables `*_archive` ; les lignes
   sont ensuite retirees de la production afin que chaque etudiant demarre
   avec un historique EXPERIMENTAL PROPRE. Aucune donnee n'est inventee.

3. CLASSE ces comptes en `account_type='prepared'` et impose le changement du
   mot de passe temporaire a la premiere connexion.

4. (RE)AFFECTE les comptes au protocole OFFICIEL `exp_campaign_v1`
   (convention : A = popularite (temoin), B = hybride personnalise), avec un
   equilibrage STRATIFIE 10/10 par cohorte (TN / TA) et un departage
   DETERMINISTE (SHA-256 de l'identifiant) : affectation reproductible,
   persistante et sans changement de groupe pendant l'experience.

5. GENERE un fichier Excel CONFIDENTIEL listant les 40 comptes (identifiant,
   email, cohorte, groupe, modele, mot de passe temporaire individuel). Les
   mots de passe ne sont JAMAIS journalises ni exportes dans les rapports
   scientifiques.

Conventions de securite :
- Par defaut le script s'execute en mode LECTURE SEULE (dry-run) : aucun
  ecriture en base, aucun fichier genere.
- `--apply` est requis pour appliquer les changements.
- Les mots de passe en clair n'apparaissent QUE dans le fichier Excel
  confidentiel, jamais sur la sortie standard ni dans les logs.

Usage :
    # Verification (lecture seule) sur la base de production
    python pipelines/prepare_campaign.py

    # Application reelle + generation du fichier Excel confidentiel
    python pipelines/prepare_campaign.py --apply \
        --excel data/campaign/accounts_campaign_v1.xlsx
"""

import argparse
import hashlib
import json
import secrets
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deployment"))

from app.database.db import (  # noqa: E402
    get_connection,
    init_db,
    set_account_type,
    set_must_change_password,
    set_student_consent,
    CURRENT_EXPERIMENT_VERSION,
    PRIOR_EXPERIMENT_VERSION,
    ACCOUNT_TYPE_PREPARED,
)
from app.security import hash_password  # noqa: E402
from app.services.recommender import GROUP_MODEL_MAP, MODEL_LABELS  # noqa: E402


# Nombre d'etudiants vises par cohorte et par groupe (campagne officielle).
PER_COHORT_TARGET = 20
PER_GROUP_TARGET = 10

# Cohortes officielles de la campagne.
CAMPAIGN_COHORTS = ("TN", "TA")

# Motif des identifiants de comptes prepares (nom de famille `SIE-01`..).
PREPARED_LASTNAME_PATTERN = "SIE-%"

# Longueur (en octets) du mot de passe temporaire aleatoire.
TEMP_PASSWORD_BYTES = 12

DEFAULT_EXCEL_PATH = ROOT / "data" / "campaign" / "accounts_campaign_v1.xlsx"


# =====================================================
# IDENTIFICATION DES COMPTES PREPARES
# =====================================================

def identify_prepared_accounts(cursor):
    """Retourne les comptes PREPARES de la campagne (jamais demo/historiques).

    Un compte prepare est un compte etudiant NON demo, dote d'un identifiant
    interne pseudonymise (STU_<hex>), dont le nom de famille suit le motif
    `SIE-NN`. Les comptes de demonstration (`is_demo=1`) et les comptes
    historiques du dataset (`mooccubex_id` renseigne) sont EXCLUS de maniere
    stricte.
    """

    rows = cursor.execute(
        """
        SELECT
            u.user_id,
            u.internal_id,
            s.first_name,
            s.last_name,
            s.email,
            s.cohort,
            s.account_type
        FROM users u
        JOIN students s ON s.user_id = u.user_id
        WHERE u.role = 'student'
          AND u.is_demo = 0
          AND u.mooccubex_id IS NULL
          AND u.internal_id IS NOT NULL
          AND s.last_name LIKE ?
        ORDER BY s.last_name
        """,
        (PREPARED_LASTNAME_PATTERN,)
    ).fetchall()

    return [dict(row) for row in rows]


def current_assignments(cursor, user_ids):
    """Affectations A/B existantes des comptes (toutes versions)."""

    if not user_ids:
        return {}

    placeholders = ",".join("?" for _ in user_ids)

    rows = cursor.execute(
        f"""
        SELECT user_id, group_name, model_name, experiment_version, cohort
        FROM ab_assignments
        WHERE user_id IN ({placeholders})
        """,
        sorted(user_ids)
    ).fetchall()

    return {row["user_id"]: dict(row) for row in rows}


# =====================================================
# ARCHIVAGE (COPIE) DES DONNEES ARTIFICIELLES
# =====================================================

# Tables d'archive : nom de la table d'archive -> (table source, colonnes a
# copier, filtre additionnel optionnel). Le filtre rend l'archivage IDEMPOTENT
# (une re-execution ne re-archive pas les affectations deja au protocole
# courant).
ARCHIVE_TABLES = {
    "ab_assignments_archive": (
        "ab_assignments",
        "user_id, group_name, model_name, experiment_version, cohort, "
        "assigned_at",
        "experiment_version IS NULL OR experiment_version != ?",
    ),
    "recommendations_archive": (
        "recommendations",
        "id, user_id, course_id, score, created_at",
        None,
    ),
    "feedback_archive": (
        "feedback",
        "id, user_id, course_id, rating, comment, created_at",
        None,
    ),
    "events_archive": (
        "events",
        "id, user_id, course_id, model_name, group_name, score, latency_ms, "
        "status_code, endpoint, event_type, cold_start, strategy, created_at",
        None,
    ),
}


def ensure_archive_tables(cursor):
    """Cree (si besoin) les tables d'archive, miroirs des tables sources."""

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ab_assignments_archive (
            archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            group_name TEXT,
            model_name TEXT,
            experiment_version TEXT,
            cohort TEXT,
            assigned_at TIMESTAMP,
            archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            archive_reason TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS recommendations_archive (
            archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
            id INTEGER,
            user_id TEXT,
            course_id TEXT,
            score REAL,
            created_at TIMESTAMP,
            archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            archive_reason TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feedback_archive (
            archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
            id INTEGER,
            user_id TEXT,
            course_id TEXT,
            rating INTEGER,
            comment TEXT,
            created_at TIMESTAMP,
            archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            archive_reason TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS events_archive (
            archive_id INTEGER PRIMARY KEY AUTOINCREMENT,
            id INTEGER,
            user_id TEXT,
            course_id TEXT,
            model_name TEXT,
            group_name TEXT,
            score REAL,
            latency_ms REAL,
            status_code INTEGER,
            endpoint TEXT,
            event_type TEXT,
            cold_start INTEGER,
            strategy TEXT,
            created_at TIMESTAMP,
            archived_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            archive_reason TEXT
        )
    """)


def archive_and_purge(cursor, user_ids, reason):
    """Archive (copie) puis supprime les donnees d'historique des comptes.

    Retourne le nombre de lignes archivees/supprimees par table source. Le
    comptage s'appuie sur des `SELECT COUNT(*)` (fiable et verifiable) et non
    sur `cursor.rowcount`.
    """

    if not user_ids:
        return {}

    placeholders = ",".join("?" for _ in user_ids)
    ids = sorted(user_ids)
    counts = {}

    for archive_table, (source_table, columns, extra_filter) in (
        ARCHIVE_TABLES.items()
    ):

        where = f"user_id IN ({placeholders})"
        where_params = list(ids)

        if extra_filter:
            where += f" AND ({extra_filter})"
            where_params.append(CURRENT_EXPERIMENT_VERSION)

        selected = cursor.execute(
            f"SELECT COUNT(*) FROM {source_table} WHERE {where}",
            where_params
        ).fetchone()[0]

        if selected == 0:
            counts[source_table] = {"archived": 0, "purged": 0}
            continue

        cursor.execute(
            f"""
            INSERT INTO {archive_table} ({columns}, archive_reason)
            SELECT {columns}, ?
            FROM {source_table}
            WHERE {where}
            """,
            (reason, *where_params)
        )

        cursor.execute(
            f"DELETE FROM {source_table} WHERE {where}",
            where_params
        )

        counts[source_table] = {
            "archived": selected,
            "purged": selected,
        }

    return counts


# =====================================================
# AFFECTATION A/B OFFICIELLE (EQUILIBREE, DETERMINISTE)
# =====================================================

def _deterministic_order(user_ids):
    """Ordre deterministe et reproductible (SHA-256) d'un ensemble d'ID."""

    return sorted(
        user_ids,
        key=lambda uid: hashlib.sha256(str(uid).encode("utf-8")).hexdigest()
    )


def plan_assignments(accounts):
    """Planifie l'affectation A/B (10/10 par cohorte), groupe par groupe.

    Retourne une liste de dicts : {user_id, cohort, group_name, model_name}.
    Le decoupage est STRATIFIE par cohorte : au sein de chaque cohorte, la
    moitie deterministe des comptes rejoint le groupe A (popularite), l'autre
    moitie le groupe B (hybride). Aucun compte sans cohorte ne peut etre
    affecte a la campagne (exigence : 10 TN-A/10 TN-B + 10 TA-A/10 TA-B).
    """

    plan = []

    for cohort in CAMPAIGN_COHORTS:

        cohort_ids = [
            account["user_id"]
            for account in accounts
            if (account.get("cohort") or "").upper() == cohort
        ]

        ordered = _deterministic_order(cohort_ids)

        half = len(ordered) // 2

        group_a = ordered[:half]
        group_b = ordered[half:]

        for user_id in group_a:
            plan.append({
                "user_id": user_id,
                "cohort": cohort,
                "group_name": "A",
                "model_name": GROUP_MODEL_MAP["A"],
            })

        for user_id in group_b:
            plan.append({
                "user_id": user_id,
                "cohort": cohort,
                "group_name": "B",
                "model_name": GROUP_MODEL_MAP["B"],
            })

    return plan


def apply_assignments(cursor, plan):
    """Ecrit les affectations OFFICIELLES (version `exp_campaign_v1`)."""

    for item in plan:

        # Remplace toute affectation anterieure (les anciennes ont deja ete
        # archivees et purgees) : une seule affectation par etudiant.
        cursor.execute(
            """
            INSERT INTO ab_assignments
            (user_id, group_name, model_name, experiment_version, cohort)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                group_name = excluded.group_name,
                model_name = excluded.model_name,
                experiment_version = excluded.experiment_version,
                cohort = excluded.cohort
            """,
            (
                item["user_id"],
                item["group_name"],
                item["model_name"],
                CURRENT_EXPERIMENT_VERSION,
                item["cohort"],
            )
        )


# =====================================================
# MOTS DE PASSE TEMPORAIRES INDIVIDUELS
# =====================================================

def generate_temp_password():
    """Mot de passe temporaire aleatoire (URL-safe, 16 caracteres)."""

    return secrets.token_urlsafe(TEMP_PASSWORD_BYTES)


# =====================================================
# RAPPORT + FICHIER EXCEL CONFIDENTIEL
# =====================================================

def write_excel(rows, path):
    """Ecrit le fichier Excel confidentiel des comptes de la campagne."""

    import pandas as pd

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    dataframe = pd.DataFrame(rows, columns=[
        "user_id",
        "first_name",
        "last_name",
        "email",
        "cohort",
        "group",
        "model",
        "model_label",
        "experiment_version",
        "login_identifier",
        "temporary_password",
        "must_change_password",
    ])

    dataframe.to_excel(path, index=False, engine="xlsxwriter")

    return path


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Prepare les comptes de la campagne terrain MOOCCubeX (P2). "
            "Par defaut : lecture seule (dry-run)."
        )
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Applique reellement les changements en base.",
    )
    parser.add_argument(
        "--excel",
        default=str(DEFAULT_EXCEL_PATH),
        help="Chemin du fichier Excel confidentiel (comptes + mots de passe).",
    )
    parser.add_argument(
        "--db",
        default=None,
        help=(
            "Chemin d'une base SQLite alternative (tests sur base isolee). "
            "Par defaut : base de production."
        ),
    )
    args = parser.parse_args()

    if args.db:
        # Test sur base isolee : rediriger la couche d'acces donnees.
        from app.database import db as db_module

        db_module.DATABASE_PATH = Path(args.db)

    init_db()

    report = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "apply" if args.apply else "dry-run",
        "experiment_version": CURRENT_EXPERIMENT_VERSION,
        "prior_experiment_version": PRIOR_EXPERIMENT_VERSION,
        "group_model_map": dict(GROUP_MODEL_MAP),
    }

    conn = get_connection()

    try:
        cursor = conn.cursor()

        accounts = identify_prepared_accounts(cursor)

        report["accounts_identified"] = len(accounts)
        report["accounts_by_cohort"] = {}

        for account in accounts:

            cohort = (account.get("cohort") or "non_renseigne").upper()
            report["accounts_by_cohort"][cohort] = (
                report["accounts_by_cohort"].get(cohort, 0) + 1
            )

        # Plan d'affectation equilibre 10/10 par cohorte.
        plan = plan_assignments(accounts)

        report["plan_assignments"] = plan
        report["plan_by_group"] = {}

        for item in plan:

            key = f"{item['cohort']}-{item['group_name']}"
            report["plan_by_group"][key] = (
                report["plan_by_group"].get(key, 0) + 1
            )

        # Verification de l'equilibre attendu.
        report["balanced"] = all(
            report["plan_by_group"].get(f"{cohort}-{group}", 0)
            == PER_GROUP_TARGET
            for cohort in CAMPAIGN_COHORTS
            for group in ("A", "B")
        )

        if not args.apply:

            report["note"] = (
                "Mode lecture seule : aucune ecriture. Utiliser --apply pour "
                "appliquer."
            )
            return report

        # ---------------------------------------------
        # APPLICATION REELLE
        # ---------------------------------------------
        ensure_archive_tables(cursor)

        user_ids = [account["user_id"] for account in accounts]

        # 1. Archiver + isoler les donnees artificielles (historique propre).
        report["archived"] = archive_and_purge(
            cursor,
            user_ids,
            reason=(
                f"interactions/affectations artificielles pre-campagne "
                f"({PRIOR_EXPERIMENT_VERSION}) isolees avant lancement "
                f"{CURRENT_EXPERIMENT_VERSION}"
            ),
        )

        # 2. Classification explicite + obligation de changer le mot de passe.
        for user_id in user_ids:
            cursor.execute(
                """
                UPDATE students
                SET account_type = ?,
                    must_change_password = 1,
                    consent = 0,
                    activated_at = NULL
                WHERE user_id = ?
                """,
                (ACCOUNT_TYPE_PREPARED, user_id)
            )

        # 3. Reinitialisation des centres d'interet (l'etudiant choisit les
        #    siens lors de l'activation).
        cursor.execute(
            f"""
            DELETE FROM student_themes
            WHERE user_id IN ({','.join('?' for _ in user_ids)})
            """,
            user_ids
        )

        # 4. Affectation officielle equilibree (exp_campaign_v1).
        apply_assignments(cursor, plan)

        # 5. Mots de passe temporaires individuels (hash uniquement en base).
        passwords = {}

        for account in accounts:

            temporary_password = generate_temp_password()

            cursor.execute(
                "UPDATE users SET password_hash = ? WHERE user_id = ?",
                (hash_password(temporary_password), account["user_id"])
            )

            passwords[account["user_id"]] = temporary_password

        conn.commit()

    finally:
        conn.close()

    # 6. Fichier Excel confidentiel (mots de passe en clair UNIQUEMENT ici).
    excel_rows = []

    accounts_by_id = {account["user_id"]: account for account in accounts}

    for item in plan:

        account = accounts_by_id[item["user_id"]]

        excel_rows.append({
            "user_id": item["user_id"],
            "first_name": account.get("first_name"),
            "last_name": account.get("last_name"),
            "email": account.get("email"),
            "cohort": item["cohort"],
            "group": item["group_name"],
            "model": item["model_name"],
            "model_label": MODEL_LABELS.get(
                item["model_name"], item["model_name"]
            ),
            "experiment_version": CURRENT_EXPERIMENT_VERSION,
            "login_identifier": account.get("user_id"),
            "temporary_password": passwords[item["user_id"]],
            "must_change_password": 1,
        })

    excel_path = write_excel(excel_rows, args.excel)

    report["excel_path"] = str(excel_path)
    report["excel_accounts"] = len(excel_rows)
    report["note"] = (
        "Fichier Excel confidentiel genere (mots de passe temporaires "
        "individuels). NE PAS diffuser ni journaliser : a remettre a chaque "
        "etudiant individuellement."
    )

    return report


if __name__ == "__main__":

    result = main()

    # La sortie standard ne contient JAMAIS de mot de passe.
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
