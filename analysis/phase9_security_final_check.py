"""P9 - Securite finale (base ISOLEE ; aucune ecriture en production).

Controles :
  1. Identifiants administrateur : aucun mot de passe par defaut faible en
     production, fichier .admin_password coherent (sans jamais l'afficher),
     rotation automatique + idempotence + autorite de la variable
     d'environnement sur bases isolees.
  2. Isolation des roles : etudiant refuse (403) sur toutes les routes
     /admin/*, admin refuse sur les ecritures etudiantes, un etudiant
     n'accede qu'a ses propres donnees, role revalide a chaque requete.
  3. Sessions : expiration 24 h, jeton expire/malforme refuse et purge,
     deconnexion, revocation des autres sessions au changement de mot de
     passe.
  4. Aucun jeton dans les URL : interface sans ecriture/lecture de jeton
     dans st.query_params, API refusant un jeton passe en query string.
  5. CORS / XSRF : origine autorisee uniquement, preflight conforme,
     requete mutante d'une origine inconnue refusee (403), aucun wildcard.
  6. Droit a l'effacement : interactions + features + cache effaces,
     compte/consentement/affectation conserves, acces croise refuse.
  7. Politique de confidentialite, durees de conservation et etapes CNDP
     presentes dans les documents.
  8. Production inchangee par le script (SHA-256 avant/apres).

Sortie : analysis/phase9_security_final_results.json ; code retour 1 si un
controle echoue.
"""

import ast
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

RESULTS_PATH = BASE_DIR / "analysis" / "phase9_security_final_results.json"
PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
FRONTEND_PATH = BASE_DIR / "deployment" / "frontend" / "streamlit_app.py"
MAIN_PATH = BASE_DIR / "deployment" / "app" / "main.py"
POLICY_PATH = BASE_DIR / "docs" / "POLITIQUE_CONFIDENTIALITE.md"
CNDP_PATH = BASE_DIR / "docs" / "CNDP_DECLARATION.md"

EXPECTED_PROD_SHA256 = (
    "23b9836fbb1993cdc84af885382f861f1b74dcd52d661abbd7caa5482780502d"
)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _count(conn, table, where="", params=()):
    sql = f"SELECT COUNT(*) AS n FROM {table}"
    if where:
        sql += f" WHERE {where}"
    return conn.execute(sql, params).fetchone()[0]


def _make_student(db_module, security, user_id, password, cohort="TN",
                  group="B"):
    db_module.create_user(
        user_id, security.hash_password(password), role="student"
    )
    db_module.set_student_consent(user_id, True)
    db_module.set_student_cohort(user_id, cohort)
    db_module.activate_student_account(user_id)
    db_module.save_assignment(
        user_id, group, "hybrid" if group == "B" else "popularity",
        experiment_version=db_module.CURRENT_EXPERIMENT_VERSION,
        cohort=cohort
    )


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    prod_hash_before = _sha256(PROD_DB)
    tmpdir = Path(tempfile.mkdtemp(prefix="phase9_security_"))
    checks = []

    def check(name, condition, detail=None):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        suffix = f" -> {detail}" if detail is not None else ""
        print(f"[{'OK' if ok else 'FAIL'}] {name}{suffix}")
        return ok

    results = {
        "phase": "P9",
        "objective": (
            "Securite finale : admin sans mot de passe faible, isolation des "
            "roles, expiration de session, aucun jeton dans l'URL, CORS/XSRF, "
            "droit a l'effacement, politique de confidentialite / retention "
            "et etapes CNDP"
        ),
        "isolated_dir": str(tmpdir),
    }

    # ==============================================================
    # 1. ETAT DE PRODUCTION (LECTURE SEULE) + COPIE ISOLEE
    # ==============================================================

    conn_ro = sqlite3.connect(f"file:{PROD_DB}?mode=ro", uri=True)
    conn_ro.row_factory = sqlite3.Row
    prod_integrity = conn_ro.execute("PRAGMA integrity_check").fetchone()[0]
    prod_admin_row = conn_ro.execute(
        "SELECT password_hash FROM users WHERE user_id='admin' AND role='admin'"
    ).fetchone()
    prod_sessions = _count(conn_ro, "sessions")
    now_utc = datetime.now(timezone.utc)
    prod_expired_sessions = 0
    for row in conn_ro.execute("SELECT expires_at FROM sessions"):
        raw = str(row[0] or "")
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            if parsed <= now_utc:
                prod_expired_sessions += 1
        except ValueError:
            prod_expired_sessions += 1
    prod_events = _count(conn_ro, "events")
    prod_recs = _count(conn_ro, "recommendations")
    conn_ro.close()

    from app.security import verify_password, hash_password
    from app.database.db import LEGACY_WEAK_ADMIN_PASSWORDS

    prod_admin_hash = prod_admin_row["password_hash"] if prod_admin_row else ""
    prod_weak = any(
        verify_password(candidate, prod_admin_hash)
        for candidate in LEGACY_WEAK_ADMIN_PASSWORDS
    )

    admin_pw_file = BASE_DIR / "deployment" / ".admin_password"
    admin_file_exists = admin_pw_file.exists()
    admin_file_content = (
        admin_pw_file.read_text(encoding="utf-8").strip()
        if admin_file_exists else ""
    )
    prod_admin_file_matches = bool(
        admin_file_content
        and verify_password(admin_file_content, prod_admin_hash)
    )

    results["production"] = {
        "sha256": prod_hash_before,
        "integrity_check": prod_integrity,
        "events": prod_events,
        "recommendations": prod_recs,
        "sessions": prod_sessions,
        "expired_sessions": prod_expired_sessions,
        "admin_password_is_legacy_weak": prod_weak,
        "admin_password_file_exists": admin_file_exists,
        "admin_password_file_matches_hash": prod_admin_file_matches,
        "admin_password_file_length": len(admin_file_content),
        "admin_password_value_included": False,
    }

    check(
        "Production : integrite SQLite OK et donnees scientifiques inchangees",
        prod_integrity == "ok" and prod_events == 762 and prod_recs == 320,
        detail={
            "integrity": prod_integrity,
            "events": prod_events,
            "recommendations": prod_recs
        },
    )

    check(
        "Production : mot de passe admin fort (aucun ancien mot de passe faible)",
        prod_admin_row is not None and not prod_weak
        and len(admin_file_content) >= 16 and prod_admin_file_matches,
        detail={
            "legacy_weak_match": prod_weak,
            "file_matches_hash": prod_admin_file_matches,
            "file_length_ok": len(admin_file_content) >= 16
        },
    )

    check(
        "Production : aucune session expiree non purgee",
        prod_expired_sessions == 0,
        detail=f"{prod_expired_sessions} expiree(s) / {prod_sessions} session(s)",
    )

    # Copie isolee pour l'API
    prod_copy = tmpdir / "prod_copy.db"
    shutil.copy2(PROD_DB, prod_copy)

    import app.database.db as db

    db.ADMIN_PASSWORD_FILE = tmpdir / "admin_password.tmp"
    os.environ.pop(db.ADMIN_PASSWORD_ENV_VAR, None)
    db.DATABASE_PATH = prod_copy

    from app.security import start_session
    from app.services.recommender import recommender as R
    from app.main import app, CORS_ALLOWED_ORIGINS
    from starlette.testclient import TestClient

    # Copie isolee de production : /admin/metrics doit filtrer les comptes
    # de demonstration sans erreur (bug latent corrige en P9).
    db.DATABASE_PATH = prod_copy
    with TestClient(app, raise_server_exceptions=False) as prod_client:
        prod_admin_token = start_session("admin", "admin")
        r_prod_metrics = prod_client.get(
            "/admin/metrics",
            headers={"Authorization": f"Bearer {prod_admin_token}"}
        )
        prod_metrics_payload = (
            r_prod_metrics.json() if r_prod_metrics.status_code == 200 else {}
        )

    check(
        "Copie production : /admin/metrics operationnel (filtre demo, aucun 500)",
        r_prod_metrics.status_code == 200
        and "total_students" in prod_metrics_payload
        and "total_recommendations" in prod_metrics_payload,
        detail={
            "status": r_prod_metrics.status_code,
            "total_students": prod_metrics_payload.get("total_students"),
            "total_recommendations": prod_metrics_payload.get("total_recommendations")
        },
    )

    # ==============================================================
    # 2. ROTATION ADMIN SUR BASES ISOLEES
    # ==============================================================

    rotation_db = tmpdir / "rotation.db"
    db.DATABASE_PATH = rotation_db
    db.init_db()

    conn = db.get_connection()
    try:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE user_id='admin' AND role='admin'",
            (hash_password("admin123"),)
        )
        conn.commit()
        weak_hash_installed = conn.execute(
            "SELECT password_hash FROM users WHERE user_id='admin'"
        ).fetchone()["password_hash"]
        weak_pw_file = tmpdir / "admin_password_rotation.tmp"
        if weak_pw_file.exists():
            weak_pw_file.unlink()
    finally:
        conn.close()

    db.ADMIN_PASSWORD_FILE = weak_pw_file
    db.init_db()

    conn = db.get_connection()
    try:
        rotated_hash = conn.execute(
            "SELECT password_hash FROM users WHERE user_id='admin'"
        ).fetchone()["password_hash"]
    finally:
        conn.close()

    rotated_pw = weak_pw_file.read_text(encoding="utf-8").strip() if weak_pw_file.exists() else ""
    rotated_pw_len = len(rotated_pw)
    rotated_matches = bool(rotated_pw) and verify_password(rotated_pw, rotated_hash)
    weak_rejected = not verify_password("admin123", rotated_hash)
    rotated_not_weak = not any(
        verify_password(candidate, rotated_hash)
        for candidate in LEGACY_WEAK_ADMIN_PASSWORDS
    )

    check(
        "Rotation admin sur base isolee : faible revoque, aleatoire fort genere",
        rotated_hash != weak_hash_installed and weak_rejected
        and rotated_matches and rotated_not_weak and rotated_pw_len >= 16,
        detail={
            "password_revoked": weak_rejected,
            "file_matches_new_hash": rotated_matches,
            "new_password_length_ok": rotated_pw_len >= 16,
            "new_password_not_weak": rotated_not_weak
        },
    )

    # Idempotence
    db.init_db()
    conn = db.get_connection()
    try:
        hash_after_second_init = conn.execute(
            "SELECT password_hash FROM users WHERE user_id='admin'"
        ).fetchone()["password_hash"]
    finally:
        conn.close()
    pw_after_second_init = (
        weak_pw_file.read_text(encoding="utf-8").strip()
        if weak_pw_file.exists() else ""
    )

    check(
        "Rotation admin idempotente : 2e initialisation ne change rien",
        hash_after_second_init == rotated_hash
        and pw_after_second_init == rotated_pw,
        detail="hash et fichier inchanges",
    )

    # Autorite de la variable d'environnement
    os.environ[db.ADMIN_PASSWORD_ENV_VAR] = "EnvPassword-P9-Strong-2026!"
    try:
        db.init_db()
        conn = db.get_connection()
        try:
            env_hash = conn.execute(
                "SELECT password_hash FROM users WHERE user_id='admin'"
            ).fetchone()["password_hash"]
        finally:
            conn.close()
        env_ok = verify_password("EnvPassword-P9-Strong-2026!", env_hash)
        old_rejected = not verify_password(rotated_pw, env_hash)
    finally:
        os.environ.pop(db.ADMIN_PASSWORD_ENV_VAR, None)

    check(
        "Variable MOOCCUBEX_ADMIN_PASSWORD fait autorite sur la base admin",
        env_ok and old_rejected,
        detail={"env_password_matches": env_ok, "old_rejected": old_rejected},
    )

    # ==============================================================
    # 3. ISOLATION DES ROLES + SESSIONS + EFFACEMENT (base isolee)
    # ==============================================================

    scenario_db = tmpdir / "scenario.db"
    db.DATABASE_PATH = scenario_db
    db.init_db()
    # Reinitialise le fichier admin temporaire pour le scenario
    db.ADMIN_PASSWORD_FILE = tmpdir / "admin_password_scenario.tmp"

    _make_student(db, sys.modules["app.security"], "P9_STU_A", "Secret123!", cohort="TN", group="A")
    _make_student(db, sys.modules["app.security"], "P9_STU_B", "Secret123!", cohort="TA", group="B")
    _make_student(db, sys.modules["app.security"], "P9_STU_C", "Secret123!", cohort="TN", group="B")

    with TestClient(app, raise_server_exceptions=False) as client:

        admin_headers = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }
        token_a = start_session("P9_STU_A", "student")
        token_b = start_session("P9_STU_B", "student")
        token_c = start_session("P9_STU_C", "student")
        headers_a = {"Authorization": f"Bearer {token_a}"}
        headers_b = {"Authorization": f"Bearer {token_b}"}
        headers_c = {"Authorization": f"Bearer {token_c}"}

        # --- Role isolation : etudiant -> routes admin (403) -------------
        admin_routes = [
            "/admin/metrics",
            "/admin/model-comparison",
            "/admin/offline-study",
            "/admin/quality-metrics",
            "/admin/drift",
            "/admin/pedagogy-audit",
            "/admin/final-dashboard",
            "/admin/ab-test",
            "/admin/experiment-progress",
            "/admin/monitoring",
            "/admin/models",
            "/admin/feedback",
            "/admin/students",
        ]
        student_statuses = {}
        for route in admin_routes:
            r = client.get(route, headers=headers_a)
            student_statuses[route] = r.status_code

        check(
            "Isolation des roles : toutes les routes /admin refusees (403) a un etudiant",
            all(code == 403 for code in student_statuses.values()),
            detail=student_statuses,
        )

        # Verrou statique : chaque route /admin declare require_admin
        main_source = MAIN_PATH.read_text(encoding="utf-8")
        tree = ast.parse(main_source)
        admin_route_functions = []
        missing_require_admin = []

        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            is_admin_route = False
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                    and decorator.args
                    and isinstance(decorator.args[0], ast.Constant)
                    and isinstance(decorator.args[0].value, str)
                    and decorator.args[0].value.startswith("/admin")
                ):
                    is_admin_route = True
            if not is_admin_route:
                continue
            admin_route_functions.append(node.name)
            has_dep = False
            for child in ast.walk(node):
                if isinstance(child, ast.Call):
                    func = child.func
                    if isinstance(func, ast.Name) and func.id == "Depends" and child.args:
                        arg = child.args[0]
                        if isinstance(arg, ast.Name) and arg.id == "require_admin":
                            has_dep = True
            if not has_dep:
                missing_require_admin.append(node.name)

        check(
            "Isolation des roles : chaque route /admin/* est protegee par require_admin",
            bool(admin_route_functions) and not missing_require_admin,
            detail={
                "n_admin_routes": len(admin_route_functions),
                "missing": missing_require_admin
            },
        )

        # --- Role isolation : admin -> ecritures etudiantes (403) --------
        r = client.post(
            "/feedback",
            headers=admin_headers,
            json={"user_id": "P9_STU_A", "course_id": "C_584313", "rating": 5}
        )
        admin_feedback_status = r.status_code
        r = client.post(
            "/events",
            headers=admin_headers,
            json={"user_id": "P9_STU_A", "course_id": "C_584313",
                  "event_type": "click", "value": 1}
        )
        admin_events_status = r.status_code
        check(
            "Isolation des roles : admin refuse (403) sur /feedback et /events (etudiant)",
            admin_feedback_status == 403 and admin_events_status == 403,
            detail={
                "feedback": admin_feedback_status,
                "events": admin_events_status
            },
        )

        # --- Role isolation : etudiant sur donnees d'un autre (403) ------
        r_fb = client.post(
            "/feedback",
            headers=headers_a,
            json={"user_id": "P9_STU_B", "course_id": "C_584313", "rating": 5}
        )
        r_ev = client.post(
            "/events",
            headers=headers_a,
            json={"user_id": "P9_STU_B", "course_id": "C_584313",
                  "event_type": "click", "value": 1}
        )
        r_rec = client.get("/recommend/P9_STU_B?top_k=5", headers=headers_a)
        r_hist = client.delete("/students/P9_STU_B/history", headers=headers_a)
        r_fb_get = client.get("/feedback/P9_STU_B", headers=headers_a)
        check(
            "Isolation des roles : un etudiant n'accede pas aux donnees d'un autre (403)",
            [r_fb.status_code, r_ev.status_code, r_rec.status_code,
             r_hist.status_code, r_fb_get.status_code] == [403] * 5,
            detail=[r_fb.status_code, r_ev.status_code, r_rec.status_code,
                    r_hist.status_code, r_fb_get.status_code],
        )

        # --- Acces legitimes (admin 200, etudiant soi-meme 200) ----------
        r_admin_metrics = client.get("/admin/metrics", headers=admin_headers)
        r_me_a = client.get("/auth/me", headers=headers_a)
        r_me_admin = client.get("/auth/me", headers=admin_headers)
        check(
            "Acces legitimes : admin /admin/metrics 200, etudiant /auth/me 200",
            r_admin_metrics.status_code == 200
            and r_me_a.status_code == 200 and r_me_a.json().get("role") == "student"
            and r_me_admin.status_code == 200 and r_me_admin.json().get("role") == "admin",
            detail={
                "admin_metrics": r_admin_metrics.status_code,
                "me_student": r_me_a.json().get("role") if r_me_a.status_code == 200 else None,
                "me_admin": r_me_admin.json().get("role") if r_me_admin.status_code == 200 else None
            },
        )

        # --- Revalidation du role a chaque requete -----------------------
        db.create_user("P9_ROLE_USER", hash_password("Secret123!"), role="student")
        role_token = start_session("P9_ROLE_USER", "student")
        r_before = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {role_token}"}
        )
        conn = db.get_connection()
        try:
            conn.execute(
                "UPDATE users SET role='admin' WHERE user_id='P9_ROLE_USER'"
            )
            conn.commit()
        finally:
            conn.close()
        r_after = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {role_token}"}
        )
        conn = db.get_connection()
        try:
            role_session_left = conn.execute(
                "SELECT COUNT(*) FROM sessions WHERE token=?", (role_token,)
            ).fetchone()[0]
        finally:
            conn.close()
        check(
            "Isolation des roles : changement de role en base invalide la session (401)",
            r_before.status_code == 200 and r_after.status_code == 401
            and role_session_left == 0,
            detail={
                "before": r_before.status_code,
                "after_change": r_after.status_code,
                "session_removed": role_session_left == 0
            },
        )

        # --- Sessions : expiration, malformee, logout --------------------
        from app.security import SESSION_DURATION_HOURS
        conn = db.get_connection()
        try:
            now = datetime.now(timezone.utc)
            expired_token = "p9_expired_token_test"
            malformed_token = "p9_malformed_token_test"
            conn.execute(
                "INSERT INTO sessions (token, user_id, role, expires_at) VALUES (?,?,?,?)",
                (expired_token, "P9_STU_A", "student",
                 (now - timedelta(seconds=5)).isoformat())
            )
            conn.execute(
                "INSERT INTO sessions (token, user_id, role, expires_at) VALUES (?,?,?,?)",
                (malformed_token, "P9_STU_A", "student", "not-a-date")
            )
            conn.commit()
        finally:
            conn.close()

        r_expired = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {expired_token}"}
        )
        r_malformed = client.get(
            "/auth/me",
            headers={"Authorization": f"Bearer {malformed_token}"}
        )
        conn = db.get_connection()
        try:
            expired_rows_left = _count(
                conn, "sessions",
                "token IN (?, ?)", (expired_token, malformed_token)
            )
        finally:
            conn.close()

        logout_token = start_session("P9_STU_C", "student")
        logout_headers = {"Authorization": f"Bearer {logout_token}"}
        r_logout = client.post("/auth/logout", headers=logout_headers)
        r_after_logout = client.get("/auth/me", headers=logout_headers)
        r_unknown = client.get(
            "/auth/me", headers={"Authorization": "Bearer token_inconnu"}
        )

        check(
            "Sessions : duree 24 h, jeton expire/malforme refuse et purge, logout effectif",
            SESSION_DURATION_HOURS == 24
            and r_expired.status_code == 401
            and r_malformed.status_code == 401
            and expired_rows_left == 0
            and r_logout.status_code == 200
            and r_after_logout.status_code == 401
            and r_unknown.status_code == 401,
            detail={
                "duration_hours": SESSION_DURATION_HOURS,
                "expired": r_expired.status_code,
                "malformed": r_malformed.status_code,
                "rows_purged": expired_rows_left == 0,
                "logout": r_logout.status_code,
                "after_logout": r_after_logout.status_code,
                "unknown_token": r_unknown.status_code
            },
        )

        # --- Changement de mot de passe : autres sessions revoquees ------
        db.create_user("P9_PWD_USER", hash_password("OldPass123!"), role="student")
        pwd_token_1 = start_session("P9_PWD_USER", "student")
        pwd_token_2 = start_session("P9_PWD_USER", "student")
        r_chg = client.post(
            "/auth/change-password",
            headers={"Authorization": f"Bearer {pwd_token_1}"},
            json={
                "current_password": "OldPass123!",
                "new_password": "NewPass456!"
            }
        )
        r_token_1_after = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {pwd_token_1}"}
        )
        r_token_2_after = client.get(
            "/auth/me", headers={"Authorization": f"Bearer {pwd_token_2}"}
        )
        r_login_old = client.post(
            "/auth/login",
            json={"user_id": "P9_PWD_USER", "password": "OldPass123!"}
        )
        r_login_new = client.post(
            "/auth/login",
            json={"user_id": "P9_PWD_USER", "password": "NewPass456!"}
        )
        check(
            "Mot de passe change : autres sessions revoquees, ancien mdp refuse, nouveau accepte",
            r_chg.status_code == 200
            and r_chg.json().get("revoked_other_sessions", 0) >= 1
            and r_token_1_after.status_code == 200
            and r_token_2_after.status_code == 401
            and r_login_old.status_code == 401
            and r_login_new.status_code == 200,
            detail={
                "change": r_chg.status_code,
                "revoked_other_sessions": r_chg.json().get("revoked_other_sessions") if r_chg.status_code == 200 else None,
                "current_session": r_token_1_after.status_code,
                "other_session": r_token_2_after.status_code,
                "old_login": r_login_old.status_code,
                "new_login": r_login_new.status_code
            },
        )

        # ==========================================================
        # 4. AUCUN JETON DANS LES URL
        # ==========================================================

        frontend_source = FRONTEND_PATH.read_text(encoding="utf-8")
        writes_query_token = bool(
            re.search(r"query_params\s*\[\s*[\"']token[\"']\s*\]\s*=", frontend_source)
        )
        reads_query_token = re.findall(
            r"st\.query_params\.get\(\s*[\"']token[\"']\s*\)", frontend_source
        )
        restore_present = "restore_session_from_url" in frontend_source
        strip_present = "strip_legacy_token_from_url" in frontend_source

        check(
            "Frontend : aucun jeton ecrit/lu depuis l'URL (session serveur uniquement)",
            not writes_query_token
            and not restore_present
            and strip_present
            and len(reads_query_token) == 1,
            detail={
                "writes_token_to_url": writes_query_token,
                "restore_from_url_present": restore_present,
                "legacy_token_strip_present": strip_present,
                "defensive_reads_only": len(reads_query_token)
            },
        )

        query_token = start_session("P9_STU_A", "student")
        r_query_me = client.get(f"/auth/me?token={query_token}")
        r_query_admin = client.get(f"/admin/metrics?token={query_token}")
        check(
            "API : jeton en query string ignore (401 sans en-tete Authorization)",
            r_query_me.status_code == 401 and r_query_admin.status_code == 401,
            detail={
                "me_with_query_token": r_query_me.status_code,
                "admin_with_query_token": r_query_admin.status_code
            },
        )

        # ==========================================================
        # 5. CORS / XSRF
        # ==========================================================

        check(
            "CORS : liste explicite sans wildcard, defaut localhost:8501",
            "*" not in CORS_ALLOWED_ORIGINS
            and "http://localhost:8501" in CORS_ALLOWED_ORIGINS
            and "http://127.0.0.1:8501" in CORS_ALLOWED_ORIGINS,
            detail=CORS_ALLOWED_ORIGINS,
        )

        r_evil_post = client.post(
            "/auth/login",
            headers={"Origin": "http://evil.example"},
            json={"user_id": "P9_STU_A", "password": "Secret123!"}
        )
        r_allowed_post = client.post(
            "/auth/login",
            headers={"Origin": "http://localhost:8501"},
            json={"user_id": "P9_STU_A", "password": "Secret123!"}
        )
        r_preflight_allowed = client.options(
            "/auth/login",
            headers={
                "Origin": "http://localhost:8501",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type,authorization"
            }
        )
        r_preflight_evil = client.options(
            "/auth/login",
            headers={
                "Origin": "http://evil.example",
                "Access-Control-Request-Method": "POST"
            }
        )
        r_get_evil = client.get(
            "/health", headers={"Origin": "http://evil.example"}
        )
        r_no_origin_login = client.post(
            "/auth/login",
            json={"user_id": "P9_STU_A", "password": "Secret123!"}
        )

        check(
            "XSRF/CORS : mutation d'origine inconnue refusee (403), origine autorisee admise",
            r_evil_post.status_code == 403
            and r_evil_post.json().get("detail", "").find("CSRF/XSRF") >= 0
            and r_allowed_post.status_code == 200
            and r_allowed_post.headers.get("access-control-allow-origin")
            == "http://localhost:8501"
            and r_preflight_allowed.status_code in (200, 204)
            and r_preflight_allowed.headers.get("access-control-allow-origin")
            == "http://localhost:8501"
            and r_preflight_evil.headers.get("access-control-allow-origin") is None
            and r_get_evil.headers.get("access-control-allow-origin") is None
            and r_no_origin_login.status_code == 200,
            detail={
                "evil_post": r_evil_post.status_code,
                "allowed_post": r_allowed_post.status_code,
                "allowed_acao": r_allowed_post.headers.get("access-control-allow-origin"),
                "preflight_allowed": r_preflight_allowed.status_code,
                "preflight_evil_acao": r_preflight_evil.headers.get("access-control-allow-origin"),
                "get_evil_acao": r_get_evil.headers.get("access-control-allow-origin"),
                "server_to_server_no_origin": r_no_origin_login.status_code
            },
        )

        # ==========================================================
        # 6. DROIT A L'EFFACEMENT
        # ==========================================================

        conn = db.get_connection()
        try:
            conn.execute(
                "INSERT INTO recommendations (user_id, course_id, score) VALUES (?,?,?)",
                ("P9_STU_A", "C_584313", 0.42)
            )
            conn.execute(
                "INSERT INTO recommendations (user_id, course_id, score) VALUES (?,?,?)",
                ("P9_STU_A", "C_584314", 0.31)
            )
            conn.execute(
                "INSERT INTO feedback (user_id, course_id, rating) VALUES (?,?,?)",
                ("P9_STU_A", "C_584313", 5)
            )
            conn.execute(
                "INSERT INTO feedback (user_id, course_id, rating) VALUES (?,?,?)",
                ("P9_STU_A", "C_584314", 4)
            )
            conn.executemany(
                """
                INSERT INTO events
                (user_id, course_id, model_name, group_name, event_type,
                 cold_start, strategy)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    ("P9_STU_A", "C_584313", "popularity", "A",
                     "recommendation_exposure", 1, "popularity"),
                    ("P9_STU_A", "C_584313", "popularity", "A",
                     "click", 1, "popularity"),
                    ("P9_STU_A", "C_584313", "popularity", "A",
                     "completion", 1, "popularity"),
                ],
            )
            conn.executemany(
                """
                INSERT INTO feature_store
                (entity_type, entity_id, feature_name, value, version)
                VALUES ('user', ?, ?, ?, 1)
                """,
                [
                    ("P9_STU_A", "n_clicks", 1.0),
                    ("P9_STU_A", "ctr", 0.5),
                ],
            )
            conn.commit()
        finally:
            conn.close()

        r_rec_cache = client.get("/recommend/P9_STU_A?top_k=5", headers=headers_a)
        cache_before = client.get(
            "/admin/monitoring", headers=admin_headers
        ).json()["cache"].get("entries")

        r_delete = client.delete("/students/P9_STU_A/history", headers=headers_a)

        conn = db.get_connection()
        try:
            after_counts = {
                "recommendations": _count(
                    conn, "recommendations", "user_id=?", ("P9_STU_A",)
                ),
                "feedback": _count(
                    conn, "feedback", "user_id=?", ("P9_STU_A",)
                ),
                "events": _count(
                    conn, "events", "user_id=?", ("P9_STU_A",)
                ),
                "feature_store": _count(
                    conn, "feature_store",
                    "entity_type='user' AND entity_id=?", ("P9_STU_A",)
                ),
                "consent": conn.execute(
                    "SELECT consent FROM students WHERE user_id='P9_STU_A'"
                ).fetchone()["consent"],
                "cohort": conn.execute(
                    "SELECT cohort FROM students WHERE user_id='P9_STU_A'"
                ).fetchone()["cohort"],
                "ab_group": conn.execute(
                    "SELECT group_name FROM ab_assignments WHERE user_id='P9_STU_A'"
                ).fetchone()["group_name"],
            }
        finally:
            conn.close()

        cache_after = client.get(
            "/admin/monitoring", headers=admin_headers
        ).json()["cache"].get("entries")

        check(
            "Droit a l'effacement : interactions + features + cache purges, identite conservee",
            r_delete.status_code == 200
            and r_rec_cache.status_code == 200
            and after_counts["recommendations"] == 0
            and after_counts["feedback"] == 0
            and after_counts["events"] == 0
            and after_counts["feature_store"] == 0
            and after_counts["consent"] == 1
            and after_counts["cohort"] == "TN"
            and after_counts["ab_group"] == "A"
            and cache_before is not None and cache_after is not None
            and cache_after < cache_before,
            detail={
                "delete_status": r_delete.status_code,
                "after": after_counts,
                "cache_entries_before": cache_before,
                "cache_entries_after": cache_after
            },
        )

        # Admin peut effacer l'historique d'un etudiant, etudiant ne peut pas
        # effacer celui d'un autre (deja verifie plus haut : 403).
        conn = db.get_connection()
        try:
            conn.execute(
                "INSERT INTO recommendations (user_id, course_id, score) VALUES (?,?,?)",
                ("P9_STU_B", "C_584313", 0.2)
            )
            conn.commit()
        finally:
            conn.close()
        r_admin_delete = client.delete(
            "/students/P9_STU_B/history", headers=admin_headers
        )
        conn = db.get_connection()
        try:
            b_recs = _count(
                conn, "recommendations", "user_id=?", ("P9_STU_B",)
            )
        finally:
            conn.close()
        check(
            "Droit a l'effacement : l'administrateur peut purger l'historique d'un etudiant",
            r_admin_delete.status_code == 200 and b_recs == 0,
            detail={"status": r_admin_delete.status_code, "remaining": b_recs},
        )

    # ==============================================================
    # 7. POLITIQUE DE CONFIDENTIALITE, RETENTION, ETAPES CNDP
    # ==============================================================

    policy_text = POLICY_PATH.read_text(encoding="utf-8") if POLICY_PATH.exists() else ""
    cndp_text = CNDP_PATH.read_text(encoding="utf-8") if CNDP_PATH.exists() else ""

    policy_requirements = {
        "loi_09_08": "09-08" in policy_text,
        "cndp": "CNDP" in policy_text,
        "retention_12_mois": "12 mois" in policy_text,
        "logs_90_jours": "90 jours" in policy_text,
        "sessions_24h": "24 heures" in policy_text,
        "droit_effacement": "droit d'effacement" in policy_text.lower(),
        "feature_store": "feature_store" in policy_text,
        "aucun_jeton_url": "Aucun jeton dans les URL" in policy_text,
        "cors_csrf": "CORS" in policy_text and "CSRF" in policy_text,
        "pseudonymisation": "STU_" in policy_text,
    }
    cndp_requirements = {
        "responsable_traitement": "responsable du traitement" in cndp_text.lower(),
        "registre": "registre" in cndp_text.lower(),
        "declaration": "déclaration" in cndp_text.lower(),
        "recepisse": "récépissé" in cndp_text.lower(),
        "transfert": "transfert" in cndp_text.lower(),
        "consentement": "consentement" in cndp_text.lower(),
        "checklist": "- [ ]" in cndp_text,
    }
    placeholders_policy = policy_text.lower().count("à compléter")

    check(
        "Politique de confidentialite complete (loi 09-08, retention, droits, securite)",
        all(policy_requirements.values()) and placeholders_policy <= 2,
        detail={
            "requirements": policy_requirements,
            "placeholders_contact_institutionnel": placeholders_policy
        },
    )

    check(
        "Etapes CNDP documentees (responsable, registre, declaration, recepisse, transfert)",
        all(cndp_requirements.values()),
        detail=cndp_requirements,
    )

    check(
        "Aucun mot de passe sensible dans la politique ou le document CNDP",
        "admin123" not in policy_text
        and "admin123" not in cndp_text
        and "demo1234" not in policy_text,
        detail="documents sans secret",
    )

    # ==============================================================
    # 8. PRODUCTION INCHANGEE PAR LE SCRIPT
    # ==============================================================

    prod_hash_after = _sha256(PROD_DB)

    check(
        "Base de production inchangee par le script (SHA-256 identique)",
        prod_hash_before == prod_hash_after == EXPECTED_PROD_SHA256,
        detail={
            "sha256": prod_hash_after[:16] + "...",
            "matches_expected": prod_hash_after == EXPECTED_PROD_SHA256
        },
    )

    passed = sum(1 for item in checks if item["ok"])
    results["checks"] = checks
    results["summary"] = {
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "prod_db_sha256_before": prod_hash_before,
        "prod_db_sha256_after": prod_hash_after,
    }

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    print(f"\nResultat : {passed}/{len(checks)} controles OK")
    print(f"Resultats : {RESULTS_PATH}")

    if passed != len(checks):
        sys.exit(1)


if __name__ == "__main__":
    main()
