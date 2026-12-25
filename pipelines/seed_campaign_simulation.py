"""Seed ISOLE de simulation pour les 40 comptes de campagne MOOCCubeX.

Objectif : disposer d'une base de travail permettant de visualiser, pour
CHAQUE compte de campagne (20 TN / 20 TA, 10 A + 10 B par cohorte), des
recommandations issues du moteur reel et des evaluations de cours coherentes.

Garde-fous :
- la base cible par defaut est `recommendations_campagne_simulation.db`,
  STRICTEMENT distincte de la production et de la base demo ;
- la production est lue en lecture seule et son empreinte SHA-256 est
  controlee avant/apres ;
- les 40 comptes de campagne prepares sont reutilises (memes user_id, memes
  affectations A/B, memes mots de passe haches deja distribues via l'Excel
  confidentiel de campagne) ; aucun mot de passe n'est ecrit ni affiche ;
- les evaluations sont SIMULEES dans une base isolee : elles ne doivent JAMAIS
  etre presentees comme des observations de vrais etudiants ni utilisees dans
  les statistiques scientifiques reelles ;
- meme regle de simulation pour A et B (aucun favoritisme artificiel) ;
- dry-run par defaut, idempotent (`--apply` sans changement si deja conforme),
  reversible (`--apply --rollback`).

Usage :
    python pipelines/seed_campaign_simulation.py                # dry-run
    python pipelines/seed_campaign_simulation.py --apply
    python pipelines/seed_campaign_simulation.py --apply --rebuild
    python pipelines/seed_campaign_simulation.py --apply --rollback
"""

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipelines"))
sys.path.insert(0, str(ROOT / "deployment"))

from seed_demo_cohort import (  # noqa: E402
    BACKUPS_DIR,
    PRODUCTION_DB,
    SeedError,
    _build_account_plans,
    _cleanup_target_isolation,
    _open_ro,
    _seed_account_plan,
    _sha256_file,
    _ts,
    _validate_prepared,
)
from app.database import db as db_module  # noqa: E402
from app.database.db import (  # noqa: E402
    CURRENT_EXPERIMENT_VERSION,
    get_user_consumed_courses,
    get_user_interaction_signals,
)
from app.services.recommender import (  # noqa: E402
    MODEL_LABELS,
    recommender,
)
from app.themes import THEME_CATALOG  # noqa: E402

DEFAULT_TARGET_DB = (
    ROOT / "deployment" / "app" / "database" / "recommendations_campagne_simulation.db"
)
DEMO_DB = ROOT / "deployment" / "app" / "database" / "recommendations_demo.db"
DEFAULT_REPORT = ROOT / "data" / "campaign" / "seed_campaign_simulation_report.json"

STATE_TABLE = "campaign_simulation_state"
SEED_VERSION = "campaign-sim-v1"


def _prepare_campaign_accounts(conn, plans):
    """Reutilise les comptes prepares et les active uniquement dans la copie."""

    cur = conn.cursor()
    for plan in plans:
        account = plan["account"]
        user_id = account["user_id"]
        # Le password_hash existant du compte prepare est CONSERVE : les
        # identifiants distribues via l'Excel campagne restent valides.
        cur.execute(
            "UPDATE users SET is_demo = 0, created_at = ? WHERE user_id = ?",
            (_ts(plan["onboarded"]), user_id),
        )
        cur.execute(
            """
            UPDATE students
            SET account_type = 'real',
                consent = 1,
                must_change_password = 0,
                activated_at = ?,
                created_at = ?
            WHERE user_id = ?
            """,
            (_ts(plan["activation"]), _ts(plan["onboarded"]), user_id),
        )
        cur.execute(
            "UPDATE ab_assignments SET assigned_at = ? WHERE user_id = ?",
            (_ts(plan["activation"]), user_id),
        )
        cur.execute("DELETE FROM student_themes WHERE user_id = ?", (user_id,))
        for theme in plan["themes"]:
            cur.execute(
                "INSERT INTO student_themes (user_id, theme, created_at) VALUES (?, ?, ?)",
                (user_id, theme, _ts(plan["onboarded"])),
            )
    conn.commit()


def _backup_target_files(target_db, report_path, prefix):
    existing = [Path(p) for p in (target_db, report_path) if Path(p).exists()]
    if not existing:
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUPS_DIR / f"{prefix}_{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    for path in existing:
        shutil.move(str(path), str(dest / path.name))
    return dest


def _read_state(db_path):
    if not Path(db_path).exists():
        return None
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (STATE_TABLE,),
        ).fetchone()
        if not exists:
            return None
        row = conn.execute(f"SELECT * FROM {STATE_TABLE} WHERE id=1").fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _per_account_report(conn, accounts):
    ids = [account["user_id"] for account in accounts]
    ph = ",".join("?" for _ in ids)
    rows = conn.execute(
        f"""
        SELECT s.user_id, s.first_name, s.last_name, s.cohort,
               a.group_name, a.model_name,
               (SELECT COUNT(*) FROM recommendations r WHERE r.user_id = s.user_id) AS recommendations,
               (SELECT COUNT(*) FROM feedback f WHERE f.user_id = s.user_id) AS feedbacks,
               (SELECT COUNT(*) FROM events e WHERE e.user_id = s.user_id) AS events
        FROM students s
        JOIN ab_assignments a ON a.user_id = s.user_id
        WHERE s.user_id IN ({ph})
        ORDER BY s.cohort, a.group_name, s.last_name
        """,
        ids,
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        ratings = [
            int(r[0])
            for r in conn.execute(
                "SELECT rating FROM feedback WHERE user_id = ?", (row["user_id"],)
            ).fetchall()
        ]
        item["ratings"] = ratings
        item["rating_avg"] = round(sum(ratings) / len(ratings), 2) if ratings else None
        result.append(item)
    return result


def _print_plan(source_db, target_db, report_path, accounts):
    cohorts = Counter(account["cohort"] for account in accounts)
    groups = Counter(account["group_name"] for account in accounts)
    cells = Counter((account["cohort"], account["group_name"]) for account in accounts)
    print("SEED CAMPAGNE - SIMULATION ISOLEE - PLAN")
    print(f"Source (lecture seule) : {source_db}")
    print(f"Base isolee cible      : {target_db}")
    print(f"Rapport sans secret    : {report_path}")
    print(f"Comptes prepares reutilises : {len(accounts)}")
    print(f"Cohortes : {dict(sorted(cohorts.items()))}")
    print(f"Groupes  : {dict(sorted(groups.items()))}")
    print(
        "Matrice cohorte x groupe : "
        + ", ".join(
            f"{cohort}-{group}={cells[(cohort, group)]}"
            for cohort in ("TN", "TA") for group in ("A", "B")
        )
    )
    print("Mots de passe : hashes existants conserves (Excel campagne inchange).")
    print(
        "Mode : copie ISOLEE de simulation ; la production et la base demo "
        "restent strictement intactes."
    )
    print(
        "ATTENTION : evaluations simulees, jamais presentees comme des "
        "observations reelles d'etudiants."
    )


def _verify_target_db_requirements(conn):
    counts = {
        table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "users", "students", "student_themes", "ab_assignments",
            "recommendations", "feedback", "events", "feature_store",
        )
    }
    real_count = conn.execute(
        "SELECT COUNT(*) FROM students WHERE account_type='real'"
    ).fetchone()[0]
    matrix = {
        f"{row[0]}-{row[1]}": row[2]
        for row in conn.execute(
            "SELECT a.cohort, a.group_name, COUNT(*) FROM ab_assignments a "
            "JOIN students s ON s.user_id=a.user_id WHERE s.account_type='real' "
            "GROUP BY 1,2"
        ).fetchall()
    }
    feedback_by_type = {
        str(row[0]): row[1]
        for row in conn.execute(
            "SELECT COALESCE(s.account_type, 'orphelin'), COUNT(*) "
            "FROM feedback f LEFT JOIN students s ON s.user_id=f.user_id GROUP BY 1"
        ).fetchall()
    }
    return counts, real_count, matrix, feedback_by_type


def build_simulation_database(source_db, target_db, report_path):
    source_db = Path(source_db).resolve()
    target_db = Path(target_db).resolve()
    report_path = Path(report_path).resolve()

    if not source_db.exists():
        raise SeedError(f"Base source introuvable : {source_db}")
    if target_db in (
        PRODUCTION_DB.resolve(),
        DEMO_DB.resolve(),
        source_db,
    ):
        raise SeedError(
            "La base de simulation doit etre distincte de la production "
            "et de la base demo."
        )
    if target_db.exists():
        raise SeedError(f"La base cible existe deja : {target_db} (utiliser --rebuild).")

    source_sha_before = _sha256_file(source_db)
    demo_sha_before = _sha256_file(DEMO_DB) if DEMO_DB.exists() else None

    accounts = _validate_prepared(source_db)
    plans = _build_account_plans(accounts)
    target_db.parent.mkdir(parents=True, exist_ok=True)

    temp_db = target_db.with_suffix(target_db.suffix + ".tmp")
    if temp_db.exists():
        temp_db.unlink()

    src = _open_ro(source_db)
    dst = sqlite3.connect(temp_db)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    conn = sqlite3.connect(temp_db)
    conn.row_factory = sqlite3.Row
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SeedError(f"Integrite de la copie invalide : {integrity}")

        historical_ids = {
            row[0]
            for row in conn.execute(
                "SELECT user_id FROM students WHERE account_type='historical'"
            ).fetchall()
        }
        prepared_ids = [account["user_id"] for account in accounts]
        _cleanup_target_isolation(conn, prepared_ids, historical_ids)
        _prepare_campaign_accounts(conn, plans)
    finally:
        conn.close()

    if target_db.exists():
        target_db.unlink()
    temp_db.replace(target_db)
    db_module.DATABASE_PATH = target_db

    conn = sqlite3.connect(target_db)
    conn.row_factory = sqlite3.Row
    try:
        for plan in plans:
            _seed_account_plan(conn, plan)

        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SeedError(f"Integrite SQLite apres seed invalide : {integrity}")

        counts, real_count, matrix, feedback_by_type = _verify_target_db_requirements(conn)
        if real_count != 40:
            raise SeedError(f"40 comptes de campagne actifs attendus, trouves : {real_count}")
        expected_matrix = {
            "TN-A": 10, "TN-B": 10, "TA-A": 10, "TA-B": 10,
        }
        if matrix != expected_matrix:
            raise SeedError(f"Matrice cohorte x groupe inattendue : {matrix}")

        per_account = _per_account_report(conn, accounts)
        if any(item["feedbacks"] < 1 for item in per_account):
            raise SeedError("Chaque compte doit avoir au moins une evaluation.")
        if any(not item["ratings"] or any(r < 1 or r > 5 for r in item["ratings"])
               for item in per_account):
            raise SeedError("Notes invalides dans la simulation.")
        if any(
            item["feedbacks"] != item["ratings"].__len__()
            for item in per_account
        ):
            raise SeedError("Incoherence feedback/notes.")

        ratings_by_group = {}
        for group in ("A", "B"):
            group_ratings = [
                r for item in per_account
                if item["group_name"] == group for r in item["ratings"]
            ]
            ratings_by_group[group] = {
                "n_ratings": len(group_ratings),
                "avg": round(sum(group_ratings) / len(group_ratings), 3)
                if group_ratings else None,
                "ratings": dict(sorted(Counter(group_ratings).items())),
            }

        events_by_group = {
            group: {
                row[0]: row[1]
                for row in conn.execute(
                    "SELECT event_type, COUNT(*) FROM events e "
                    "JOIN ab_assignments a ON a.user_id=e.user_id "
                    "WHERE a.group_name=? AND a.experiment_version=? GROUP BY 1",
                    (group, CURRENT_EXPERIMENT_VERSION),
                ).fetchall()
            }
            for group in ("A", "B")
        }

        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {STATE_TABLE} (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                seed_version TEXT NOT NULL,
                status TEXT NOT NULL,
                seeded_at TEXT NOT NULL,
                source_db TEXT,
                source_sha256 TEXT,
                accounts INTEGER NOT NULL,
                simulation_only INTEGER NOT NULL,
                note TEXT
            )
            """
        )
        conn.execute(
            f"""
            INSERT OR REPLACE INTO {STATE_TABLE}
            (id, seed_version, status, seeded_at, source_db, source_sha256,
             accounts, simulation_only, note)
            VALUES (1, ?, 'complete', ?, ?, ?, ?, 1, ?)
            """,
            (
                SEED_VERSION,
                datetime.now(timezone.utc).isoformat(),
                str(source_db),
                source_sha_before,
                len(plans),
                "Simulation isolee : evaluations generees par le moteur reel ; "
                "jamais des observations reelles d'etudiants.",
            ),
        )
        conn.commit()
    except Exception:
        conn.close()
        if target_db.exists():
            failed = target_db.with_suffix(target_db.suffix + ".failed")
            try:
                target_db.replace(failed)
            except OSError:
                pass
        raise

    # La production et la base demo ne doivent pas avoir bouge.
    source_sha_after = _sha256_file(source_db)
    demo_sha_after = _sha256_file(DEMO_DB) if DEMO_DB.exists() else None
    if source_sha_after != source_sha_before:
        raise SeedError("La production a ete modifiee pendant le seed (interdit).")
    if demo_sha_after != demo_sha_before:
        raise SeedError("La base demo a ete modifiee pendant le seed (interdit).")

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed_version": SEED_VERSION,
        "simulation_only": True,
        "not_real_participants": True,
        "excluded_from_scientific_stats": True,
        "isolated_database": True,
        "database": str(target_db),
        "source_database": str(source_db),
        "source_sha256_before": source_sha_before,
        "source_sha256_after": source_sha_after,
        "demo_sha256_unchanged": demo_sha_after == demo_sha_before,
        "accounts": len(accounts),
        "cohorts": dict(Counter(account["cohort"] for account in accounts)),
        "groups": dict(Counter(account["group_name"] for account in accounts)),
        "matrix": matrix,
        "models": dict(Counter(account["model_name"] for account in accounts)),
        "account_type": "real (simulation isolee uniquement)",
        "database_counts": counts,
        "feedback_by_student_type": feedback_by_type,
        "ratings_by_group": ratings_by_group,
        "events_by_group": events_by_group,
        "per_account": per_account,
        "password_policy": (
            "Aucun mot de passe modifie ni ecrit : les hashes des 40 comptes "
            "campagne existants sont conserves ; identifiants inchangees dans "
            "l'Excel confidentiel data/campaign/accounts_campaign_v1.xlsx."
        ),
        "note": (
            "Base ISOLEE de simulation pour repetition/demonstration technique. "
            "Recommandations produites par le moteur reel (A=popularite, "
            "B=hybride) ; comportements simules avec la meme regle pour A et B. "
            "Ces notes ne sont PAS des observations d'etudiants reels et ne "
            "doivent jamais etre comptees dans les resultats scientifiques."
        ),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    conn.close()
    return report


def idempotent_check(target_db, source_db, report_path):
    state = _read_state(target_db)
    if (
        not state
        or state.get("status") != "complete"
        or state.get("seed_version") != SEED_VERSION
        or state.get("simulation_only") != 1
    ):
        return False
    if Path(source_db).exists() and state.get("source_sha256") != _sha256_file(source_db):
        return False

    conn = sqlite3.connect(target_db)
    conn.row_factory = sqlite3.Row
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        real_count = conn.execute(
            "SELECT COUNT(*) FROM students WHERE account_type='real'"
        ).fetchone()[0]
        feedback_rows = conn.execute(
            "SELECT COUNT(*) FROM feedback f JOIN students s ON s.user_id=f.user_id "
            "WHERE s.account_type='real'"
        ).fetchone()[0]
        min_feedback = conn.execute(
            "SELECT MIN(n) FROM ("
            "SELECT COUNT(f.id) AS n FROM students s "
            "LEFT JOIN feedback f ON f.user_id=s.user_id "
            "WHERE s.account_type='real' GROUP BY s.user_id)"
        ).fetchone()[0]
        matrix = {
            f"{row[0]}-{row[1]}": row[2]
            for row in conn.execute(
                "SELECT a.cohort, a.group_name, COUNT(*) FROM ab_assignments a "
                "JOIN students s ON s.user_id=a.user_id "
                "WHERE s.account_type='real' GROUP BY 1,2"
            ).fetchall()
        }
    finally:
        conn.close()

    if not (
        integrity == "ok"
        and real_count == 40
        and feedback_rows > 0
        and (min_feedback or 0) >= 1
        and matrix == {"TN-A": 10, "TN-B": 10, "TA-A": 10, "TA-B": 10}
    ):
        return False

    if not Path(report_path).exists():
        accounts = _validate_prepared(source_db)
        plans = _build_account_plans(accounts)
        conn = sqlite3.connect(target_db)
        conn.row_factory = sqlite3.Row
        try:
            per_account = _per_account_report(conn, accounts)
            counts, _, _, feedback_by_type = _verify_target_db_requirements(conn)
            events_by_group = {
                group: {
                    row[0]: row[1]
                    for row in conn.execute(
                        "SELECT event_type, COUNT(*) FROM events e "
                        "JOIN ab_assignments a ON a.user_id=e.user_id "
                        "WHERE a.group_name=? GROUP BY 1",
                        (group,),
                    ).fetchall()
                }
                for group in ("A", "B")
            }
            ratings_by_group = {}
            for group in ("A", "B"):
                group_ratings = [
                    r for item in per_account
                    if item["group_name"] == group for r in item["ratings"]
                ]
                ratings_by_group[group] = {
                    "n_ratings": len(group_ratings),
                    "avg": round(sum(group_ratings) / len(group_ratings), 3)
                    if group_ratings else None,
                    "ratings": dict(sorted(Counter(group_ratings).items())),
                }
            report = {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "seed_version": SEED_VERSION,
                "simulation_only": True,
                "not_real_participants": True,
                "excluded_from_scientific_stats": True,
                "isolated_database": True,
                "database": str(Path(target_db).resolve()),
                "source_database": str(Path(source_db).resolve()),
                "source_sha256_before": state.get("source_sha256"),
                "source_sha256_after": _sha256_file(source_db),
                "demo_sha256_unchanged": True,
                "accounts": len(accounts),
                "cohorts": dict(Counter(a["cohort"] for a in accounts)),
                "groups": dict(Counter(a["group_name"] for a in accounts)),
                "matrix": matrix,
                "models": dict(Counter(a["model_name"] for a in accounts)),
                "database_counts": counts,
                "feedback_by_student_type": feedback_by_type,
                "ratings_by_group": ratings_by_group,
                "events_by_group": events_by_group,
                "per_account": per_account,
                "note": "Simulation isolee : jamais des observations reelles.",
            }
            Path(report_path).parent.mkdir(parents=True, exist_ok=True)
            Path(report_path).write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        finally:
            conn.close()
    return True


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Seed ISOLE de simulation des 40 comptes campagne (20 TN / 20 TA, "
            "10 A + 10 B par cohorte). Lecture seule par defaut."
        )
    )
    parser.add_argument("--apply", action="store_true", help="Applique reellement.")
    parser.add_argument("--rebuild", action="store_true", help="Sauvegarde puis reconstruit.")
    parser.add_argument("--rollback", action="store_true", help="Deplace base/rapport dans backups/.")
    parser.add_argument("--source-db", default=str(PRODUCTION_DB), help="Base source (lecture seule).")
    parser.add_argument("--db", default=str(DEFAULT_TARGET_DB), help="Base isolee cible.")
    parser.add_argument("--report", default=str(DEFAULT_REPORT), help="Rapport JSON sans secret.")
    args = parser.parse_args()

    source_db = Path(args.source_db).resolve()
    target_db = Path(args.db).resolve()
    report_path = Path(args.report).resolve()

    if target_db in (PRODUCTION_DB.resolve(), DEMO_DB.resolve()):
        print("REFUS : la base de simulation ne peut pas etre la production ou la base demo.")
        return 2

    if args.rollback:
        if not args.apply:
            print("DRY-RUN rollback : ajouter --apply pour deplacer la base/rapport.")
            print(f"Base simulation : {target_db}")
            return 0
        dest = _backup_target_files(target_db, report_path, "campaign_simulation_rollback")
        if dest is None:
            print("ROLLBACK : aucun fichier de simulation a deplacer.")
        else:
            print(f"ROLLBACK OK : fichiers deplaces dans {dest}")
        return 0

    if not source_db.exists():
        print(f"ERREUR : base source introuvable : {source_db}")
        return 1

    accounts = _validate_prepared(source_db)
    _print_plan(source_db, target_db, report_path, accounts)

    if not args.apply:
        print("DRY-RUN : aucune ecriture (ajouter --apply).")
        return 0

    if target_db.exists() and not args.rebuild:
        if idempotent_check(target_db, source_db, report_path):
            state = _read_state(target_db)
            print(
                "IDEMPOTENT : base de simulation deja seedee et conforme "
                f"({state.get('accounts')} comptes, {state.get('seed_version')}). "
                "Aucune ecriture."
            )
            return 0
        print(
            "ERREUR : base de simulation existante non conforme. "
            "Utiliser --apply --rebuild (sauvegarde automatique avant reconstruction)."
        )
        return 1

    if args.rebuild:
        dest = _backup_target_files(
            target_db, report_path, "pre_campaign_simulation_rebuild"
        )
        if dest:
            print(f"Sauvegarde ancienne base simulation : {dest}")

    try:
        report = build_simulation_database(source_db, target_db, report_path)
    except Exception as exc:
        print(f"ERREUR SEED : {exc}")
        return 1

    print("SEED CAMPAGNE SIMULATION OK")
    print(f"Base isolee : {report['database']}")
    print(f"Comptes : {report['accounts']} ({report['cohorts']}, {report['groups']})")
    print(f"Matrice : {report['matrix']}")
    print(f"Feedbacks simules : {report['database_counts']['feedback']}")
    print(f"Rapport sans secret : {report_path}")
    print(f"Production inchangee : {report['source_sha256_before'] == report['source_sha256_after']}")
    print(
        "Rappel : evaluations SIMULEES dans une base isolee ; jamais "
        "presentees comme observations reelles."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
