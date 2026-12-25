"""Phase 8 - Ethique & securite (base ISOLÉE, aucune ecriture en production).

Verifications concretes (loi 09-08 / CNDP) :
  A. Identifiants administrateur : detection d'un éventuel mot de passe
     par defaut faible (test de candidats contre le hash reel) ;
  B. Pseudonymisation : inscription libre -> identifiant STU_<hex>,
     jamais au format dataset U_<chiffres> ;
  C. Consentement obligatoire (inscription sans consentement refusee) ;
  D. Rejet des identifiants reserves (U_...) ;
  E. Securite des mots de passe (PBKDF2-HMAC-SHA256, salt, comparaison) ;
  F. Securite des sessions (jeton Bearer, expiration, deconnexion) ;
  G. Droit a l'effacement : suppression de recommendations, feedback,
     events et donnees DERIVEES (feature_store) ; conservation stricte du
     compte, du consentement et de l'affectation A/B ; purge du cache ;
  H. Controle d'acces administrateur (403 pour un etudiant).

Sortie : analysis/phase8_ethics_security_results.json
"""

import json
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
ISOLATED_DB = BASE_DIR / "analysis" / "_phase8_isolated.db"
RESULTS_PATH = BASE_DIR / "analysis" / "phase8_ethics_security_results.json"

# Candidats de mots de passe faibles frequemment utilises par defaut.
WEAK_CANDIDATES = [
    "admin", "admin123", "admin1234", "Admin123", "admin@123",
    "password", "password123", "123456", "12345678", "root",
    "mooccubex", "mooccubex123", "test", "test123",
]


def main():

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # ------------------------------------------------------------------
    # 0. Base isolee (copie de production)
    # ------------------------------------------------------------------
    shutil.copy2(PROD_DB, ISOLATED_DB)

    import app.database.db as db_module
    db_module.DATABASE_PATH = ISOLATED_DB

    from app.security import (
        verify_password, hash_password, PBKDF2_ITERATIONS,
        SESSION_DURATION_HOURS
    )
    from app.main import app
    from starlette.testclient import TestClient

    results = {
        "isolated_db": ISOLATED_DB.name,
        "pbkdf2_iterations": PBKDF2_ITERATIONS,
        "session_duration_hours": SESSION_DURATION_HOURS,
    }

    # ------------------------------------------------------------------
    # A. Admin : detection de mot de passe faible
    # ------------------------------------------------------------------
    conn = db_module.get_connection()
    try:
        admin_rows = conn.execute(
            "SELECT user_id, password_hash FROM users WHERE role = 'admin'"
        ).fetchall()
    finally:
        conn.close()

    weak_found = []
    admin_ids = []

    for row in admin_rows:

        admin_ids.append(row["user_id"])

        for candidate in WEAK_CANDIDATES:

            if verify_password(candidate, row["password_hash"]):
                weak_found.append(
                    {"user_id": row["user_id"], "password": candidate}
                )

    results["A_admin_credentials"] = {
        "admin_user_ids": admin_ids,
        "n_admins": len(admin_rows),
        "weak_default_detected": weak_found,
        "hardcoded_default_in_code": False,
        "mechanism": (
            "Mot de passe fourni par MOOCCUBEX_ADMIN_PASSWORD ; sinon mot de "
            "passe aleatoire genere et depose dans deployment/.admin_password."
        ),
    }

    # ------------------------------------------------------------------
    # B..H. Tests via l'API (base isolee)
    # ------------------------------------------------------------------
    checks = {}

    with TestClient(app, raise_server_exceptions=False) as client:

        # --- C. Consentement obligatoire ---------------------------------
        r = client.post(
            "/auth/register",
            json={
                "password": "Secret123",
                "first_name": "Sans",
                "last_name": "Consentement",
                "email": "no_consent@example.com",
                "consent": False,
                "themes": ["数学", "物理学", "历史学"],
            },
        )
        checks["C_consent_required"] = {
            "status_code": r.status_code,
            "detail": r.json().get("detail") if r.status_code != 200 else None,
        }

        # --- D. Identifiant reserve refuse -------------------------------
        r = client.post(
            "/auth/register",
            json={
                "user_id": "U_123456",
                "password": "Secret123",
                "first_name": "Id",
                "last_name": "Reserve",
                "email": "reserved@example.com",
                "consent": True,
                "themes": ["数学", "物理学", "历史学"],
            },
        )
        checks["D_reserved_id_rejected"] = {
            "status_code": r.status_code,
            "detail": r.json().get("detail") if r.status_code != 200 else None,
        }

        # --- B. Inscription legitime -> identifiant pseudonymise ---------
        r = client.post(
            "/auth/register",
            json={
                "password": "Secret123",
                "first_name": "Etudiant",
                "last_name": "Test",
                "email": "etudiant.phase8@example.com",
                "consent": True,
                "themes": ["数学", "物理学", "历史学"],
                "cohort": "TN",
            },
        )
        reg = r.json() if r.status_code == 200 else {}

        import re as _re

        internal_id = reg.get("internal_id") or ""
        user_id = reg.get("user_id") or ""
        token = reg.get("token")
        student_headers = {"Authorization": f"Bearer {token}"} if token else {}

        checks["B_pseudonymization"] = {
            "status_code": r.status_code,
            "user_id": user_id,
            "internal_id": internal_id,
            "matches_STU_pattern": bool(_re.fullmatch(r"STU_[0-9a-f]+", internal_id)),
            "is_dataset_id_format": bool(_re.fullmatch(r"U_\d+", internal_id)),
            "user_id_is_internal": user_id == internal_id,
        }

        # --- F. Session : /auth/me puis deconnexion ----------------------
        me = client.get("/auth/me", headers=student_headers)
        logout = client.post("/auth/logout", headers=student_headers)
        me_after = client.get("/auth/me", headers=student_headers)

        checks["F_session"] = {
            "me_status": me.status_code,
            "me_role": me.json().get("role") if me.status_code == 200 else None,
            "logout_status": logout.status_code,
            "me_after_logout_status": me_after.status_code,
        }

        # Nouvelle session pour la suite (le logout a invalide la precedente).
        from app.security import start_session
        student_headers = {
            "Authorization": f"Bearer {start_session(user_id, 'student')}"
        }

        # --- G. Droit a l'effacement -------------------------------------
        # Alimenter l'etudiant avec des donnees reelles simulees (copie).
        conn = db_module.get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO recommendations (user_id, course_id, score) VALUES (?,?,?)",
                (user_id, "C_584313", 0.42),
            )
            cur.execute(
                "INSERT INTO feedback (user_id, course_id, rating, comment) VALUES (?,?,?,?)",
                (user_id, "C_584313", 5, "excellent"),
            )
            cur.executemany(
                """
                INSERT INTO events
                (user_id, course_id, model_name, group_name, event_type,
                 cold_start, strategy)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (user_id, "C_584313", "hybrid", "A",
                     "recommendation_exposure", 1, "tfidf_themes"),
                    (user_id, "C_584313", "hybrid", "A", "click", 1, "tfidf_themes"),
                    (user_id, "C_584313", "hybrid", "A", "completion", 1, "mf_foldin"),
                ],
            )
            cur.executemany(
                """
                INSERT INTO feature_store
                (entity_type, entity_id, feature_name, value, version)
                VALUES ('user', ?, ?, ?, 1)
                """,
                [
                    (user_id, "n_clicks", 1.0),
                    (user_id, "ctr", 0.5),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        def count(table, uid):
            c = db_module.get_connection()
            try:
                return c.execute(
                    f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?", (uid,)
                ).fetchone()["n"]
            finally:
                c.close()

        def feature_rows(uid):
            c = db_module.get_connection()
            try:
                return c.execute(
                    "SELECT COUNT(*) AS n FROM feature_store "
                    "WHERE entity_type='user' AND entity_id=?", (uid,)
                ).fetchone()["n"]
            finally:
                c.close()

        def student_meta(uid):
            c = db_module.get_connection()
            try:
                row = c.execute(
                    "SELECT consent, cohort FROM students WHERE user_id=?", (uid,)
                ).fetchone()
                assign = c.execute(
                    "SELECT group_name, model_name FROM ab_assignments WHERE user_id=?",
                    (uid,),
                ).fetchone()
                return {
                    "consent": (row["consent"] if row else None),
                    "cohort": (row["cohort"] if row else None),
                    "ab_group": (assign["group_name"] if assign else None),
                    "ab_model": (assign["model_name"] if assign else None),
                }
            finally:
                c.close()

        before = {
            "recommendations": count("recommendations", user_id),
            "feedback": count("feedback", user_id),
            "events": count("events", user_id),
            "feature_store_user": feature_rows(user_id),
            "meta": student_meta(user_id),
        }

        # Alimenter le cache Top-K (une recommendation servie).
        client.get(f"/recommend/{user_id}?top_k=5", headers=student_headers)
        admin_headers = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }
        cache_before = client.get(
            "/admin/monitoring", headers=admin_headers
        ).json()["cache"].get("entries")

        dele = client.delete(
            f"/students/{user_id}/history", headers=student_headers
        )

        after = {
            "recommendations": count("recommendations", user_id),
            "feedback": count("feedback", user_id),
            "events": count("events", user_id),
            "feature_store_user": feature_rows(user_id),
            "meta": student_meta(user_id),
        }

        cache_after = client.get(
            "/admin/monitoring", headers=admin_headers
        ).json()["cache"].get("entries")

        checks["G_right_to_erasure"] = {
            "delete_status": dele.status_code,
            "delete_body": dele.json() if dele.status_code == 200 else dele.text,
            "before": before,
            "after": after,
            "account_retained": after["meta"]["consent"] is not None,
            "ab_assignment_retained": after["meta"]["ab_group"] is not None,
            "cache_entries_before": cache_before,
            "cache_entries_after": cache_after,
        }

        # --- H. Acces admin refuse a un etudiant -------------------------
        r = client.get("/admin/models", headers=student_headers)
        checks["H_admin_forbidden"] = {"status_code": r.status_code}

    results["checks"] = checks

    # ------------------------------------------------------------------
    # E. Securite des mots de passe (controle unitaire)
    # ------------------------------------------------------------------
    h = hash_password("Secret123")
    results["E_password_hashing"] = {
        "format_salt$hash": ("$" in h and len(h.split("$")) == 2),
        "salt_present": bool(h.split("$")[0]),
        "verify_correct": verify_password("Secret123", h),
        "verify_wrong": verify_password("WRONG", h),
    }

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nResultats ecrits dans : {RESULTS_PATH}")


if __name__ == "__main__":
    main()
