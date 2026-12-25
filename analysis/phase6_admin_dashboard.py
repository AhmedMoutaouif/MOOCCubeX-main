"""Phase 6 - Smoke test du tableau de bord administrateur (base ISOLÉE).

Verifie les nouveaux endpoints, sur une copie de la base de production :
  * /admin/offline-study   (HR, MRR, ILD, Coverage, Novelty hors ligne)
  * /admin/quality-metrics (ILD, Coverage, Novelty, disciplines, clic, equite)
  * /admin/drift           (Data / Feature / Concept)
  * /admin/monitoring      (latences P50/P95/P99, cache, feature store)

Le fichier de mot de passe administrateur est redirige vers un chemin
temporaire : AUCUNE ecriture dans `deployment/.admin_password` reel.

Sortie : analysis/phase6_admin_dashboard_results.json
"""

import json
import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
ISOLATED_DB = BASE_DIR / "analysis" / "_phase6_isolated.db"
TMP_PW_FILE = BASE_DIR / "analysis" / "_phase6_admin_password.tmp"
RESULTS_PATH = BASE_DIR / "analysis" / "phase6_admin_dashboard_results.json"


def main():

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    shutil.copy2(PROD_DB, ISOLATED_DB)

    import app.database.db as db_module

    db_module.DATABASE_PATH = ISOLATED_DB
    # Indispensable : eviter d'ecraser le vrai fichier mot de passe.
    db_module.ADMIN_PASSWORD_FILE = TMP_PW_FILE
    os.environ.pop(db_module.ADMIN_PASSWORD_ENV_VAR, None)

    from app.security import start_session
    from app.main import app
    from starlette.testclient import TestClient

    admin_headers = {
        "Authorization": f"Bearer {start_session('admin', 'admin')}"
    }

    results = {"isolated_db": ISOLATED_DB.name}

    with TestClient(app, raise_server_exceptions=False) as client:

        for name, path in [
            ("offline_study", "/admin/offline-study"),
            ("quality_metrics", "/admin/quality-metrics"),
            ("drift", "/admin/drift"),
            ("monitoring", "/admin/monitoring"),
        ]:

            r = client.get(path, headers=admin_headers)

            body = r.json() if r.status_code == 200 else r.text

            results[name] = {
                "status_code": r.status_code,
                "body": body,
            }

        # Refus sans jeton (securite : endpoints admin proteges).
        r = client.get("/admin/quality-metrics")
        results["unauthorized_without_token"] = {"status_code": r.status_code}

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    # Resume console (sans dump integral).
    for key in ("offline_study", "quality_metrics", "drift", "monitoring"):
        print(f"[{key}] status={results[key]['status_code']}")

    qm = results["quality_metrics"]["body"]
    if isinstance(qm, dict):
        print("  coverage =", qm.get("coverage"))
        print("  ild_at_10 =", qm.get("ild_at_10"))
        print("  novelty_at_10 =", qm.get("novelty_at_10"))
        print("  n_disciplines =", qm.get("discipline_diversity", {}).get("n_fields"))
        print("  click_trap risk =", qm.get("click_trap", {}).get("risk"))

    dr = results["drift"]["body"]
    if isinstance(dr, dict):
        print("  data_drift oov_rate =", dr.get("data_drift", {}).get("oov_rate"))
        print("  concept_drift risk =", dr.get("concept_drift", {}).get("risk"))

    print(f"\nResultats ecrits dans : {RESULTS_PATH}")

    if TMP_PW_FILE.exists():
        TMP_PW_FILE.unlink()


if __name__ == "__main__":
    main()
