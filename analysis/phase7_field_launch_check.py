"""Phase 7 - Verification du lancement experimental terrain (base ISOLÉE).

Objectifs verifies (aucune donnee reelle inventee, aucune ecriture dans la
base de production) :
  * Affectation A/B EQUILIBREE et STRATIFIEE par cohorte (TN / TA / None) :
    un equilibre PARFAIT 20/20 est attendu sur chaque cohorte.
  * Idempotence : une affectation deja existante est conservee.
  * Exclusion des comptes de demonstration du calcul d'equilibre
    (les `is_demo=1` ne faussent pas la repartition des participants reels).
  * Non-regression : les affectations `legacy_v1` ne sont jamais modifiees.
  * Departage deterministe (hash) : reproductibilite du resultat a effectif
    egal.
  * Coherence groupe/modele : A -> popularity, B -> hybrid (convention
    officielle du cahier des charges RecSys_miniProjet).
  * Endpoint /admin/experiment-progress (200 + repartitions par groupe et
    par cohorte).

La base de travail est initialisee a neuf (`init_db`) : test AUTO-CONTENU,
independant de l'etat de la base de production. Le fichier de mot de passe
administrateur est redirige vers un chemin temporaire.

Sortie : analysis/phase7_field_launch_results.json
"""

import hashlib
import json
import os
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

ISOLATED_DB = BASE_DIR / "analysis" / "_phase7_isolated.db"
TMP_PW_FILE = BASE_DIR / "analysis" / "_phase7_admin_password.tmp"
RESULTS_PATH = BASE_DIR / "analysis" / "phase7_field_launch_results.json"


def _make_student(db_module, user_id, cohort, is_demo=False):
    """Cree un compte etudiant minimal (users + students)."""

    db_module.create_user(
        user_id, password_hash="x", role="student"
    )
    db_module.set_student_cohort(user_id, cohort)

    if is_demo:
        db_module.set_user_demo(user_id, True)


def _real_group_counts(db_module, cohort):
    """Repartition A/B des participants REELS (is_demo=0) d'une cohorte."""

    conn = db_module.get_connection()

    try:
        rows = conn.execute(
            """
            SELECT a.group_name AS g, COUNT(*) AS total
            FROM ab_assignments a
            JOIN users u ON u.user_id = a.user_id
            WHERE a.experiment_version = ?
              AND u.is_demo = 0
              AND (
                    (a.cohort = ?)
                    OR (a.cohort IS NULL AND ? IS NULL)
                  )
            GROUP BY a.group_name
            """,
            (db_module.CURRENT_EXPERIMENT_VERSION, cohort, cohort)
        ).fetchall()

    finally:
        conn.close()

    counts = {"A": 0, "B": 0}

    for row in rows:
        counts[row["g"]] = row["total"]

    return counts


def main():

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # Base neuve : aucun risque pour la production.
    if ISOLATED_DB.exists():
        ISOLATED_DB.unlink()

    import app.database.db as db_module

    db_module.DATABASE_PATH = ISOLATED_DB
    db_module.ADMIN_PASSWORD_FILE = TMP_PW_FILE
    os.environ.pop(db_module.ADMIN_PASSWORD_ENV_VAR, None)

    db_module.init_db()

    from app.services.experiment import assign_group
    from app.services.recommender import GROUP_MODEL_MAP

    results = {"isolated_db": ISOLATED_DB.name}

    # -----------------------------------------------------
    # A. Affectation equilibree/stratifiee : TN (20+20) et TA (20+20)
    # -----------------------------------------------------

    for cohort, prefix in (("TN", "P7_TN"), ("TA", "P7_TA")):

        for i in range(40):
            uid = f"{prefix}_{i:03d}"
            _make_student(db_module, uid, cohort)
            assign_group(uid)

        counts = _real_group_counts(db_module, cohort)

        results[f"balance_{cohort}"] = {
            "students": 40,
            "groups": counts,
            "balanced": counts["A"] == counts["B"] == 20,
        }

    # -----------------------------------------------------
    # B. Idempotence : deuxieme appel = meme affectation
    # -----------------------------------------------------

    first = assign_group("P7_TN_000")
    second = assign_group("P7_TN_000")

    results["idempotence"] = {
        "group_1": first["group_name"],
        "group_2": second["group_name"],
        "same": (
            first["group_name"] == second["group_name"]
            and first["model_name"] == second["model_name"]
        ),
    }

    # -----------------------------------------------------
    # C. Exclusion des comptes de demonstration
    #
    # 10 comptes DEMO de cohorte TA forces en groupe A (insertion directe)
    # + 10 participants REELS TA repartis 5/5. On affecte 10 NOUVEAUX reels TA.
    #   * sans exclusion : ils partiraient tous en B (A=15, B=5) ;
    #   * avec exclusion : la repartition REELLE reste equilibree 10/10.
    # -----------------------------------------------------

    # 1) Creer tous les comptes (connexions gerees par db.py, sequentiellement).
    for i in range(10):
        _make_student(db_module, f"P7_TADEMO_{i:03d}", "TA", is_demo=True)

    for i in range(10):
        _make_student(db_module, f"P7_TAREAL_{i:03d}", "TA")

    for i in range(10):
        _make_student(db_module, f"P7_TAEXTRA_{i:03d}", "TA")

    # 2) Inserer les affectations initiales via UNE seule connexion.
    conn = db_module.get_connection()

    try:
        for i in range(10):
            uid = f"P7_TADEMO_{i:03d}"
            conn.execute(
                """
                INSERT INTO ab_assignments
                (user_id, group_name, model_name, experiment_version, cohort)
                VALUES (?, 'A', ?, ?, 'TA')
                """,
                (uid, GROUP_MODEL_MAP["A"], db_module.CURRENT_EXPERIMENT_VERSION)
            )

        for i in range(10):
            uid = f"P7_TAREAL_{i:03d}"
            group_name = "A" if i % 2 == 0 else "B"
            conn.execute(
                """
                INSERT INTO ab_assignments
                (user_id, group_name, model_name, experiment_version, cohort)
                VALUES (?, ?, ?, ?, 'TA')
                """,
                (
                    uid, group_name, GROUP_MODEL_MAP[group_name],
                    db_module.CURRENT_EXPERIMENT_VERSION
                )
            )

        conn.commit()

    finally:
        conn.close()

    # 3) Affecter les 10 nouveaux reels via la logique equilibree.
    for i in range(10):
        assign_group(f"P7_TAEXTRA_{i:03d}")

    # Reels TA cumules : 40 (section A) + 10 (TAREAL, 5/5) + 10 (TAEXTRA).
    # 10 comptes DEMO TA ont ete forces en groupe A : s'ils etaient comptes,
    # la repartition REELLE deviendrait desequilibree (25 A / 35 B). Ici elle
    # reste equilibree : preuve que les comptes demo sont bien exclus.
    ta_real = _real_group_counts(db_module, "TA")

    results["demo_exclusion"] = {
        "real_TA_groups": ta_real,
        "real_total": ta_real["A"] + ta_real["B"],
        "real_balanced": ta_real["A"] == ta_real["B"] and ta_real["A"] > 0,
        "demos_forced_to_A": 10,
        "note": (
            "10 comptes demo TA forces en A ne faussent pas la repartition "
            "REELLE (restee equilibree) : sans exclusion, les 10 nouveaux "
            "reels TA seraient tous tombes en B (25 A / 35 B)."
        ),
    }

    # -----------------------------------------------------
    # D. Non-regression : affectations legacy_v1 intactes
    # -----------------------------------------------------

    _make_student(db_module, "P7_LEGACY_000", "TN")

    conn = db_module.get_connection()

    try:
        conn.execute(
            """
            INSERT INTO ab_assignments
            (user_id, group_name, model_name, experiment_version, cohort)
            VALUES (?, 'B', ?, ?, 'TN')
            """,
            (
                "P7_LEGACY_000", GROUP_MODEL_MAP["B"],
                db_module.LEGACY_EXPERIMENT_VERSION
            )
        )
        conn.commit()

        legacy_before = conn.execute(
            """
            SELECT user_id, group_name, experiment_version
            FROM ab_assignments WHERE experiment_version = ?
            """,
            (db_module.LEGACY_EXPERIMENT_VERSION,)
        ).fetchall()

    finally:
        conn.close()

    legacy_result = assign_group("P7_LEGACY_000")

    conn = db_module.get_connection()

    try:
        legacy_after = conn.execute(
            """
            SELECT user_id, group_name, experiment_version
            FROM ab_assignments WHERE experiment_version = ?
            """,
            (db_module.LEGACY_EXPERIMENT_VERSION,)
        ).fetchall()

    finally:
        conn.close()

    results["legacy_preserved"] = {
        "returned_group": legacy_result["group_name"],
        "returned_version": legacy_result["experiment_version"],
        "legacy_rows_before": len(legacy_before),
        "legacy_rows_after": len(legacy_after),
        "unchanged": (
            len(legacy_before) == len(legacy_after)
            and legacy_result["experiment_version"]
            == db_module.LEGACY_EXPERIMENT_VERSION
        ),
    }

    # -----------------------------------------------------
    # E. Departage deterministe (hash) a effectif egal
    # -----------------------------------------------------

    expected = None

    # cohorte 'None' neuve : premier affecte sur compteurs 0/0 (egalite).
    _make_student(db_module, "P7_NONE_000", None)

    first_none = assign_group("P7_NONE_000")

    candidates = sorted(GROUP_MODEL_MAP.keys())
    digest = hashlib.sha256(b"P7_NONE_000").hexdigest()
    expected = candidates[int(digest, 16) % len(candidates)]

    results["deterministic_tiebreak"] = {
        "assigned_group": first_none["group_name"],
        "expected_by_hash": expected,
        "matches": first_none["group_name"] == expected,
    }

    # -----------------------------------------------------
    # F. Coherence groupe / modele
    # -----------------------------------------------------

    consistency_ok = True

    for uid in ("P7_TN_000", "P7_TN_001", "P7_TA_000", "P7_TA_001"):
        assignment = db_module.get_assignment(uid)
        expected_model = GROUP_MODEL_MAP[assignment["group_name"]]

        if assignment["model_name"] != expected_model:
            consistency_ok = False

    results["model_consistency"] = {"all_consistent": consistency_ok}

    # -----------------------------------------------------
    # G. Endpoint /admin/experiment-progress
    # -----------------------------------------------------

    from app.security import start_session
    from app.main import app
    from starlette.testclient import TestClient

    admin_headers = {
        "Authorization": f"Bearer {start_session('admin', 'admin')}"
    }

    with TestClient(app, raise_server_exceptions=False) as client:

        r = client.get("/admin/experiment-progress", headers=admin_headers)

        body = r.json() if r.status_code == 200 else r.text

        results["experiment_progress_endpoint"] = {
            "status_code": r.status_code,
            "by_group": body.get("by_group") if isinstance(body, dict) else None,
            "by_cohort": body.get("by_cohort") if isinstance(body, dict) else None,
            "students_total": (
                body.get("students_total") if isinstance(body, dict) else None
            ),
        }

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # -------- Resume console --------
    print("=== Phase 7 : lancement terrain (base isolee) ===")
    for cohort in ("TN", "TA"):
        b = results[f"balance_{cohort}"]
        print(f"  balance_{cohort}: {b['groups']} balanced={b['balanced']}")
    print("  idempotence:", results["idempotence"]["same"])
    print(
        "  demo_exclusion:",
        results["demo_exclusion"]["real_TA_groups"],
        "balanced=", results["demo_exclusion"]["real_balanced"],
    )
    print("  legacy_preserved:", results["legacy_preserved"]["unchanged"])
    print(
        "  deterministic_tiebreak:",
        results["deterministic_tiebreak"]["matches"],
    )
    print("  model_consistency:", results["model_consistency"]["all_consistent"])
    print(
        "  endpoint status=",
        results["experiment_progress_endpoint"]["status_code"],
    )
    print(f"\nResultats ecrits dans : {RESULTS_PATH}")

    if TMP_PW_FILE.exists():
        TMP_PW_FILE.unlink()


if __name__ == "__main__":
    main()
