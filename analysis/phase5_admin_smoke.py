"""Phase 5 - Smoke-test des endpoints admin + purge (base ISOLÉE).

Ce script NE TOUCHE PAS la base ni les artefacts de production :
- il copie la base SQLite de production vers une base isolee ;
- il copie le registre de modeles et l'artefact MF vers un dossier temporaire,
  puis redirige `model_registry` vers cette copie : `/admin/models/activate` et
  `/admin/models/rollback` operent donc sur la copie, jamais sur production.

Il verifie ensuite, via TestClient (portail persistant) :
- GET    /admin/monitoring            (ETL, registre, cache, feature store)
- GET    /admin/models               (manifeste)
- POST   /admin/models/activate       (bascule + purge cache)
- POST   /admin/models/rollback       (retour version precedente + purge cache)
- POST   /admin/feature-store/refresh (nouvelle version + purge cache)
- DELETE /students/{id}/history       (purge events/feedback/reco + features + cache)

Sortie : JSON dans analysis/phase5_admin_smoke_results.json + resume console.
"""

import json
import shutil
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
ISOLATED_DB = BASE_DIR / "analysis" / "_phase5_admin_isolated.db"

RESULTS_PATH = BASE_DIR / "analysis" / "phase5_admin_smoke_results.json"


def main():

    # ------------------------------------------------------------------
    # 0. Base isolee : copie de la base de production
    # ------------------------------------------------------------------
    shutil.copy2(PROD_DB, ISOLATED_DB)

    import app.database.db as db_module
    db_module.DATABASE_PATH = ISOLATED_DB

    # ------------------------------------------------------------------
    # 1. Registre de modeles : redirection vers une COPIE temporaire
    # ------------------------------------------------------------------
    tmp_models = Path(tempfile.mkdtemp(prefix="phase5_models_"))

    from app.services import model_registry as mr

    shutil.copytree(mr.VERSIONS_DIR, tmp_models / "versions")
    shutil.copy2(mr.PRODUCTION_PATH, tmp_models / mr.ARTIFACT_NAME)

    mr.MODELS_DIR = tmp_models
    mr.VERSIONS_DIR = tmp_models / "versions"
    mr.REGISTRY_PATH = mr.VERSIONS_DIR / "registry.json"
    mr.PRODUCTION_PATH = tmp_models / mr.ARTIFACT_NAME

    # ------------------------------------------------------------------
    # 2. Import de l'app (apres redirection des chemins)
    # ------------------------------------------------------------------
    from app.main import app
    from app.security import start_session, hash_password
    from starlette.testclient import TestClient

    # ------------------------------------------------------------------
    # 3. Preparer un admin + un etudiant de test + donnees a purger
    # ------------------------------------------------------------------
    admin_id = "ADMIN_SMOKE"
    db_module.create_user(admin_id, hash_password("x"), role="admin")
    admin_token = start_session(admin_id, "admin")

    student_id = "STU_smoketest0001"
    db_module.create_user(student_id, hash_password("x"), role="student")

    conn = db_module.get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "INSERT INTO recommendations (user_id, course_id, score) VALUES (?,?,?)",
            (student_id, "C_1", 0.5),
        )
        cur.execute(
            "INSERT INTO feedback (user_id, course_id, rating, comment) VALUES (?,?,?,?)",
            (student_id, "C_1", 4, "ok"),
        )
        cur.executemany(
            """
            INSERT INTO events
            (user_id, course_id, model_name, group_name, event_type, cold_start, strategy)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (student_id, "C_1", "hybrid", "A", "recommendation_exposure", 1, "tfidf_themes"),
                (student_id, "C_1", "hybrid", "A", "click", 1, "tfidf_themes"),
                (student_id, "C_1", "hybrid", "A", "completion", 1, "tfidf_themes"),
            ],
        )
        cur.executemany(
            """
            INSERT INTO feature_store
            (entity_type, entity_id, feature_name, value, version)
            VALUES ('user', ?, ?, ?, 1)
            """,
            [
                (student_id, "n_clicks", 1.0),
                (student_id, "n_completions", 1.0),
                (student_id, "ctr", 1.0),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    def count(table, user_id):
        c = db_module.get_connection()
        try:
            return c.execute(
                f"SELECT COUNT(*) AS n FROM {table} WHERE user_id = ?", (user_id,)
            ).fetchone()["n"]
        finally:
            c.close()

    def feature_rows(user_id):
        c = db_module.get_connection()
        try:
            return c.execute(
                "SELECT COUNT(*) AS n FROM feature_store WHERE entity_type='user' AND entity_id=?",
                (user_id,),
            ).fetchone()["n"]
        finally:
            c.close()

    seed_counts = {
        "recommendations": count("recommendations", student_id),
        "feedback": count("feedback", student_id),
        "events": count("events", student_id),
        "feature_store_user": feature_rows(student_id),
    }

    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    student_headers = {"Authorization": f"Bearer {start_session(student_id, 'student')}"}

    results = {"seed_counts": seed_counts, "checks": {}}

    with TestClient(app, raise_server_exceptions=False) as client:

        # --- GET /admin/monitoring -----------------------------------
        r = client.get("/admin/monitoring", headers=admin_headers)
        body = r.json() if r.status_code == 200 else {}
        results["checks"]["admin_monitoring"] = {
            "status_code": r.status_code,
            "has_etl_status": "etl_status" in body,
            "etl_status": body.get("etl_status"),
            "has_model_registry": "model_registry" in body,
            "model_registry": body.get("model_registry"),
            "has_cache": "cache" in body,
            "cache": body.get("cache"),
            "has_feature_store": "feature_store" in body,
            "feature_store": body.get("feature_store"),
            "has_requests": "requests" in body,
            "has_api_latency": "api_latency_recommend" in body,
        }

        # --- GET /admin/models ---------------------------------------
        r = client.get("/admin/models", headers=admin_headers)
        body = r.json() if r.status_code == 200 else {}
        results["checks"]["admin_models_list"] = {
            "status_code": r.status_code,
            "active": body.get("active"),
            "n_versions": len(body.get("versions", [])),
        }

        # --- POST /admin/models/activate (v1) ------------------------
        # Purger d'abord le cache pour verifier l'invalidation.
        client.get(f"/recommend/{student_id}?model=popularity", headers=student_headers)
        cache_before = client.get("/admin/monitoring", headers=admin_headers).json()["cache"]
        r = client.post("/admin/models/activate?version=v1", headers=admin_headers)
        cache_after = client.get("/admin/monitoring", headers=admin_headers).json()["cache"]
        results["checks"]["admin_models_activate"] = {
            "status_code": r.status_code,
            "body": r.json() if r.status_code == 200 else r.text,
            "cache_entries_before": cache_before.get("entries"),
            "cache_entries_after": cache_after.get("entries"),
        }

        # --- POST /admin/models/rollback -----------------------------
        # Activer d'abord v2 pour rendre un rollback possible (v2 -> v1).
        client.post("/admin/models/activate?version=v2", headers=admin_headers)
        r = client.post("/admin/models/rollback", headers=admin_headers)
        results["checks"]["admin_models_rollback"] = {
            "status_code": r.status_code,
            "body": r.json() if r.status_code == 200 else r.text,
        }

        # --- POST /admin/feature-store/refresh -----------------------
        r = client.post("/admin/feature-store/refresh", headers=admin_headers)
        results["checks"]["feature_store_refresh"] = {
            "status_code": r.status_code,
            "body": r.json() if r.status_code == 200 else r.text,
        }

        # --- GET /admin/monitoring (cache + feature store mis a jour) -
        r = client.get("/admin/monitoring", headers=admin_headers)
        body = r.json()
        results["checks"]["monitoring_after_refresh"] = {
            "cache": body.get("cache"),
            "feature_store": body.get("feature_store"),
        }

        # --- DELETE /students/{id}/history ---------------------------
        # Re-seed les donnees (le refresh a pu ecrire des features) puis purge.
        r = client.delete(
            f"/students/{student_id}/history", headers=student_headers
        )
        results["checks"]["delete_history"] = {
            "status_code": r.status_code,
            "body": r.json() if r.status_code == 200 else r.text,
        }
        results["checks"]["delete_history_counts_after"] = {
            "recommendations": count("recommendations", student_id),
            "feedback": count("feedback", student_id),
            "events": count("events", student_id),
            "feature_store_user": feature_rows(student_id),
        }

        # --- DELETE interdit sur un autre utilisateur -----------------
        r = client.delete(
            "/students/UNKNOWN_OTHER/history", headers=student_headers
        )
        results["checks"]["delete_history_forbidden"] = {
            "status_code": r.status_code,
            "detail": r.json().get("detail") if r.status_code != 200 else None,
        }

        # --- Acces admin refuse a un etudiant -------------------------
        r = client.get("/admin/models", headers=student_headers)
        results["checks"]["admin_access_forbidden"] = {"status_code": r.status_code}

    # ------------------------------------------------------------------
    # 4. Verification : registre de PRODUCTION non modifie
    # ------------------------------------------------------------------
    prod_registry = json.loads(
        (BASE_DIR / "models" / "versions" / "registry.json").read_text(encoding="utf-8")
    )
    results["production_registry_untouched"] = {
        "active": prod_registry.get("active"),
        "n_versions": len(prod_registry.get("versions", [])),
    }

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(json.dumps(results, indent=2, ensure_ascii=False))

    # Nettoyage du dossier temporaire de modeles.
    shutil.rmtree(tmp_models, ignore_errors=True)


if __name__ == "__main__":
    main()
