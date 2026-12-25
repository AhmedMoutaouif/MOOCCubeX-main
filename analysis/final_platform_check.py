"""Verification finale en lecture seule de la plateforme MOOCCubeX.

Controles :
  - bases production et demonstration : integrite, empreintes, volumes,
    separation stricte des comptes demo / reels / prepares ;
  - Excel confidentiels : structure, equilibre 40 comptes (TN/TA, A/B),
    colonnes attendues (aucun mot de passe affiche) ;
  - script de seeding : rapport sans secret, idempotence deja verifiee ;
  - documentation et absence de secrets dans les livrables ;
  - parcours API complet sur une COPIE ISOLEE de la production (TestClient) ;
  - production strictement inchangee avant/apres le script.

Sortie : analysis/final_platform_check_results.json (sans secret).
Code retour 1 si un controle echoue.
"""

import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
DEMO_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations_demo.db"
DEMO_EXCEL = BASE_DIR / "data" / "demo" / "accounts_demo_40.xlsx"
CAMPAIGN_EXCEL = (
    BASE_DIR / "backups" / "pre_delete_prepared_accounts_20261223_174133"
    / "accounts_campaign_v1.xlsx"
)
SEED_REPORT = BASE_DIR / "data" / "demo" / "seed_demo_40_report.json"
RESULTS_PATH = BASE_DIR / "analysis" / "final_platform_check_results.json"
BACKUP_DIR = BASE_DIR / "backups" / "pre_final_simplification_20261223_014313"

EXPECTED_PROD_SHA = (
    "23b9836fbb1993cdc84af885382f861f1b74dcd52d661abbd7caa5482780502d"
)
EXPECTED_DEMO_SHA = (
    "b806ad8a58624ed7b9ac4eed3dbab473906b2803eb4f9ed3d7e014e49650dd92"
)
NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_only(path):
    con = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def col_index(letters):
    value = 0
    for char in letters:
        value = value * 26 + (ord(char) - ord("A") + 1)
    return value - 1


def read_xlsx(path):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            for item in root.findall("m:si", NS):
                texts = [
                    node.text or ""
                    for node in item.iter(
                        "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                    )
                ]
                shared.append("".join(texts))
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        rels = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        sheets = []
        for sheet in workbook.find("m:sheets", NS).findall("m:sheet", NS):
            sheet_name = sheet.attrib["name"]
            rid = sheet.attrib[f"{{{NS['r']}}}id"]
            target = rel_map[rid]
            if not target.startswith("xl/"):
                target = "xl/" + target.lstrip("/")
            root = ET.fromstring(archive.read(target))
            rows = []
            for row in root.findall(".//m:sheetData/m:row", NS):
                cells = {}
                for cell in row.findall("m:c", NS):
                    ref = cell.attrib.get("r", "")
                    match = re.match(r"[A-Z]+", ref)
                    if not match:
                        continue
                    idx = col_index(match.group(0))
                    cell_type = cell.attrib.get("t")
                    value_node = cell.find("m:v", NS)
                    if cell_type == "s" and value_node is not None:
                        value = shared[int(value_node.text)]
                    elif cell_type == "inlineStr":
                        value = "".join(
                            node.text or ""
                            for node in cell.iter(
                                "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}t"
                            )
                        )
                    else:
                        value = value_node.text if value_node is not None else ""
                    cells[idx] = value
                if cells:
                    width = max(cells) + 1
                    rows.append([cells.get(i, "") for i in range(width)])
            sheets.append((sheet_name, rows))
        return sheets


def table_to_dicts(rows):
    if not rows:
        return []
    header = [str(cell).strip() for cell in rows[0]]
    result = []
    for row in rows[1:]:
        row = list(row) + [""] * (len(header) - len(row))
        if not any(str(cell).strip() for cell in row):
            continue
        result.append({header[i]: row[i] for i in range(len(header))})
    return result


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    checks = []

    def check(name, condition, detail=None):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        suffix = f" -> {detail}" if detail is not None else ""
        print(f"[{'OK' if ok else 'FAIL'}] {name}{suffix}")
        return ok

    prod_sha_before = sha256(PROD_DB)
    demo_sha_before = sha256(DEMO_DB)
    results = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "production_sha256": prod_sha_before,
        "demo_sha256": demo_sha_before,
    }

    # ------------------------------------------------------------------
    # 1. Production (lecture seule)
    # ------------------------------------------------------------------
    con = read_only(PROD_DB)
    prod_integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    prod_counts = {
        table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "users", "students", "student_themes", "ab_assignments",
            "recommendations", "feedback", "events", "sessions",
            "feature_store", "feature_versions",
        )
    }
    prod_types = {
        row["account_type"]: row["n"]
        for row in con.execute(
            "SELECT account_type, COUNT(*) AS n FROM students GROUP BY 1"
        )
    }
    prod_demo_users = con.execute(
        "SELECT COUNT(*) FROM users WHERE is_demo=1"
    ).fetchone()[0]
    prod_real_feedback = con.execute(
        "SELECT COUNT(*) FROM feedback f JOIN students s ON s.user_id=f.user_id "
        "WHERE s.account_type='real'"
    ).fetchone()[0]
    prod_real_explicit = con.execute(
        "SELECT COUNT(*) FROM events e JOIN students s ON s.user_id=e.user_id "
        "WHERE s.account_type='real' AND e.event_type IN ('click','view_time','completion')"
    ).fetchone()[0]
    prod_real_rows = [
        tuple(row) for row in con.execute(
            "SELECT s.user_id, s.cohort, a.group_name, a.model_name, a.experiment_version "
            "FROM students s JOIN ab_assignments a ON a.user_id=s.user_id "
            "WHERE s.account_type='real' ORDER BY s.user_id"
        )
    ]
    prod_campaign = {
        (row["group_name"], row["cohort"]): row["n"]
        for row in con.execute(
            "SELECT group_name, cohort, COUNT(*) AS n FROM ab_assignments "
            "WHERE experiment_version='exp_campaign_v1' GROUP BY 1,2"
        )
    }
    prod_prepared_campaign = {
        (row["group_name"], row["cohort"]): row["n"]
        for row in con.execute(
            "SELECT a.group_name, a.cohort, COUNT(*) AS n FROM ab_assignments a "
            "JOIN students s ON s.user_id=a.user_id "
            "WHERE a.experiment_version='exp_campaign_v1' AND s.account_type='prepared' "
            "GROUP BY 1,2"
        )
    }
    prod_legacy = con.execute(
        "SELECT COUNT(*) FROM ab_assignments WHERE experiment_version='legacy_v1'"
    ).fetchone()[0]
    con.close()

    results["production"] = {
        "integrity": prod_integrity,
        "counts": prod_counts,
        "account_types": prod_types,
        "campaign_matrix": {f"{k[0]}-{k[1]}": v for k, v in prod_campaign.items()},
        "prepared_campaign_matrix": {f"{k[0]}-{k[1]}": v for k, v in prod_prepared_campaign.items()},
        "legacy_assignments": prod_legacy,
        "real_accounts": prod_real_rows,
        "real_feedback": prod_real_feedback,
        "real_explicit_events": prod_real_explicit,
        "demo_users": prod_demo_users,
    }

    check("Production : SHA-256 attendu", prod_sha_before == EXPECTED_PROD_SHA, prod_sha_before[:16] + "...")
    check("Production : integrite SQLite", prod_integrity == "ok", prod_integrity)
    check(
        "Production : 0 prepare / 4 historiques / 2 reels / 0 demo",
        prod_types == {"historical": 4, "real": 2}
        and prod_demo_users == 0,
        prod_types,
    )
    check(
        "Production : aucun compte prepare restant, campagne limitee aux 2 comptes reels (TN-A/TN-B)",
        prod_prepared_campaign == {}
        and prod_campaign == {("A", "TN"): 1, ("B", "TN"): 1},
        {f"{k[0]}-{k[1]}": v for k, v in prod_campaign.items()},
    )
    check(
        "Production : 2 comptes reels (1 TN-A popularite, 1 TN-B hybride) sans interaction metier",
        len(prod_real_rows) == 2
        and {(row[1], row[2], row[3]) for row in prod_real_rows}
        == {("TN", "A", "popularity"), ("TN", "B", "hybrid")}
        and prod_real_feedback == 0
        and prod_real_explicit == 0,
        {
            "real_accounts": [list(row) for row in prod_real_rows],
            "real_feedback": prod_real_feedback,
            "real_explicit_events": prod_real_explicit,
        },
    )
    check(
        "Production : volumes attendus (events=762, recs=320, feedback=2, users=7)",
        prod_counts["events"] == 762
        and prod_counts["recommendations"] == 320
        and prod_counts["feedback"] == 2
        and prod_counts["users"] == 7,
        {k: prod_counts[k] for k in ("events", "recommendations", "feedback", "users", "sessions")},
    )
    check(
        "Production : legacy_v1 = 4 (gele/exclu) et Feature Store 108 / 1 version",
        prod_legacy == 4
        and prod_counts["feature_store"] == 108
        and prod_counts["feature_versions"] == 1,
        {"legacy": prod_legacy, "feature_store": prod_counts["feature_store"],
         "feature_versions": prod_counts["feature_versions"]},
    )

    # ------------------------------------------------------------------
    # 2. Base de demonstration isolee
    # ------------------------------------------------------------------
    con = read_only(DEMO_DB)
    demo_integrity = con.execute("PRAGMA integrity_check").fetchone()[0]
    demo_types = {
        row["account_type"]: row["n"]
        for row in con.execute(
            "SELECT account_type, COUNT(*) AS n FROM students GROUP BY 1"
        )
    }
    demo_users_is_demo = con.execute(
        "SELECT COUNT(*) FROM users WHERE is_demo=1"
    ).fetchone()[0]
    demo_matrix = {
        (row["group_name"], row["cohort"]): row["n"]
        for row in con.execute(
            "SELECT a.group_name, a.cohort, COUNT(*) AS n FROM ab_assignments a "
            "JOIN users u ON u.user_id=a.user_id "
            "WHERE a.experiment_version='exp_campaign_v1' AND u.is_demo=1 "
            "GROUP BY 1,2"
        )
    }
    demo_models = {
        row["model_name"]: row["n"]
        for row in con.execute(
            "SELECT a.model_name, COUNT(*) AS n FROM ab_assignments a "
            "JOIN users u ON u.user_id=a.user_id "
            "WHERE a.experiment_version='exp_campaign_v1' AND u.is_demo=1 "
            "GROUP BY 1"
        )
    }
    demo_counts = {
        table: con.execute(
            f"SELECT COUNT(*) FROM {table} x JOIN users u ON u.user_id=x.user_id "
            "WHERE u.is_demo=1"
        ).fetchone()[0]
        for table in ("recommendations", "feedback")
    }
    demo_events = con.execute(
        "SELECT COUNT(*) FROM events e JOIN users u ON u.user_id=e.user_id "
        "WHERE u.is_demo=1"
    ).fetchone()[0]
    demo_totals = {
        table: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("events", "feedback", "recommendations", "sessions")
    }
    con.close()

    results["demo"] = {
        "integrity": demo_integrity,
        "account_types": demo_types,
        "users_is_demo": demo_users_is_demo,
        "matrix": {f"{k[0]}-{k[1]}": v for k, v in demo_matrix.items()},
        "models": demo_models,
        "demo_counts": {**demo_counts, "events": demo_events},
        "totals_including_history": demo_totals,
    }

    check("Demo : SHA-256 attendu", demo_sha_before == EXPECTED_DEMO_SHA, demo_sha_before[:16] + "...")
    check("Demo : integrite SQLite", demo_integrity == "ok", demo_integrity)
    check(
        "Demo : 40 comptes demo + 4 historiques, aucun reel/prepare",
        demo_types == {"demo": 40, "historical": 4}
        and demo_users_is_demo == 40,
        demo_types,
    )
    check(
        "Demo : 20 TN / 20 TA et 10/10/10/10 (A/B par cohorte), A=20 popularite B=20 hybride",
        demo_matrix
        == {("A", "TN"): 10, ("B", "TN"): 10, ("A", "TA"): 10, ("B", "TA"): 10}
        and demo_models == {"popularity": 20, "hybrid": 20},
        {"matrix": {f"{k[0]}-{k[1]}": v for k, v in demo_matrix.items()},
         "models": demo_models},
    )
    check(
        "Demo : donnees simulees presentes (800 recos, 96 feedbacks, 1364 events demo)",
        demo_counts["recommendations"] == 800
        and demo_counts["feedback"] == 96
        and demo_events == 1364
        and demo_totals["sessions"] == 0,
        {**demo_counts, "events": demo_events, "sessions": demo_totals["sessions"]},
    )

    # ------------------------------------------------------------------
    # 3. Excel confidentiels (sans afficher les mots de passe)
    # ------------------------------------------------------------------
    demo_sheets = dict(read_xlsx(DEMO_EXCEL))
    demo_rows = table_to_dicts(demo_sheets.get("Comptes demo 40", []))
    demo_columns = list(demo_rows[0].keys()) if demo_rows else []
    demo_passwords = [str(row.get("demo_password", "")) for row in demo_rows]
    demo_cohorts = {c: sum(1 for row in demo_rows if row.get("cohort") == c) for c in ("TN", "TA")}
    demo_groups = {g: sum(1 for row in demo_rows if row.get("group") == g) for g in ("A", "B")}
    demo_cells = {
        f"{g}-{c}": sum(1 for row in demo_rows if row.get("cohort") == c and row.get("group") == g)
        for c in ("TN", "TA") for g in ("A", "B")
    }
    demo_models_excel = {
        m: sum(1 for row in demo_rows if row.get("model") == m)
        for m in ("popularity", "hybrid")
    }
    demo_login_ids = [str(row.get("login_identifier", "")) for row in demo_rows]

    campaign_sheets = read_xlsx(CAMPAIGN_EXCEL)
    campaign_rows = table_to_dicts(campaign_sheets[0][1]) if campaign_sheets else []
    campaign_columns = list(campaign_rows[0].keys()) if campaign_rows else []
    campaign_cohorts = {c: sum(1 for row in campaign_rows if row.get("cohort") == c) for c in ("TN", "TA")}
    campaign_groups = {g: sum(1 for row in campaign_rows if row.get("group") == g) for g in ("A", "B")}
    campaign_cells = {
        f"{g}-{c}": sum(1 for row in campaign_rows if row.get("cohort") == c and row.get("group") == g)
        for c in ("TN", "TA") for g in ("A", "B")
    }
    campaign_passwords = [str(row.get("temporary_password", "")) for row in campaign_rows]

    results["excel"] = {
        "demo_sheets": list(demo_sheets.keys()),
        "demo_rows": len(demo_rows),
        "demo_columns": demo_columns,
        "demo_cohorts": demo_cohorts,
        "demo_groups": demo_groups,
        "demo_matrix": demo_cells,
        "demo_models": demo_models_excel,
        "demo_unique_login_ids": len(set(demo_login_ids)),
        "demo_passwords_non_empty": sum(1 for value in demo_passwords if value),
        "demo_same_shared_password": len({value for value in demo_passwords if value}) == 1,
        "campaign_rows": len(campaign_rows),
        "campaign_columns": campaign_columns,
        "campaign_cohorts": campaign_cohorts,
        "campaign_groups": campaign_groups,
        "campaign_matrix": campaign_cells,
        "campaign_passwords_non_empty": sum(1 for value in campaign_passwords if value),
    }

    check(
        "Excel demo : 40 lignes, feuilles attendues, colonnes, identifiants uniques, mdp partage non vide",
        {"Comptes demo 40", "Avertissement"} <= set(demo_sheets)
        and len(demo_rows) == 40
        and {"user_id", "cohort", "group", "model", "login_identifier", "demo_password"} <= set(demo_columns)
        and len(set(demo_login_ids)) == 40
        and results["excel"]["demo_passwords_non_empty"] == 40
        and results["excel"]["demo_same_shared_password"],
        {k: results["excel"][k] for k in ("demo_sheets", "demo_rows", "demo_cohorts",
                                          "demo_groups", "demo_matrix", "demo_models",
                                          "demo_unique_login_ids", "demo_passwords_non_empty",
                                          "demo_same_shared_password")},
    )
    check(
        "Excel campagne archive (comptes supprimes) : 40 lignes, 10/10/10/10, A=popularite/B=hybride, mots de passe non vides",
        len(campaign_rows) == 40
        and campaign_cohorts == {"TN": 20, "TA": 20}
        and campaign_groups == {"A": 20, "B": 20}
        and campaign_cells == {"A-TN": 10, "B-TN": 10, "A-TA": 10, "B-TA": 10}
        and results["excel"]["campaign_passwords_non_empty"] == 40,
        {k: results["excel"][k] for k in ("campaign_rows", "campaign_cohorts",
                                          "campaign_groups", "campaign_matrix",
                                          "campaign_passwords_non_empty")},
    )

    seed_report_text = SEED_REPORT.read_text(encoding="utf-8")
    seed_report = json.loads(seed_report_text)
    check(
        "Rapport de seeding demo : marqueurs demo uniquement, aucun mot de passe",
        seed_report.get("demo_only") is True
        and seed_report.get("not_real_participants") is True
        and seed_report.get("excluded_from_scientific_stats") is True
        and seed_report.get("isolated_database") is True
        and "DemoM2SIE-2026!" not in seed_report_text,
        {"seed_version": seed_report.get("seed_version"), "accounts": seed_report.get("accounts")},
    )

    # ------------------------------------------------------------------
    # 4. Documentation, nettoyage et secrets
    # ------------------------------------------------------------------
    docs_checks = {
        "README.md": ["exp_campaign_v1", "seed_demo_cohort.py", "40 comptes", "MOOCCUBEX_DB_PATH"],
        "ROADMAP.md": ["LIVRABLES_FINAUX_FINALISATION", "recommendations_demo.db", "40 comptes"],
        "reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md": [
            "Tableau 4", "Données insuffisantes", "2 comptes réels", "Mini-quiz",
            "Loi 09-08", "0,0832", "α = 0,5", "λ = 0,8",
        ],
        "reports/final/LIVRABLES_FINAUX_FINALISATION.md": [
            "Matrice de conformité", "Éléments supprimés / archivés",
            "Exigences du professeur encore non satisfaites", "seed_demo_cohort.py",
        ],
        "docs/GUIDE_ADMINISTRATEUR.md": [
            "Démonstration (40 comptes)", "Aperçu MMR (λ)", "recommendations_demo.db",
        ],
        "docs/GUIDE_ETUDIANT.md": ["Mes recommandations", "Actualiser mes recommandations", "09-08"],
        "docs/POLITIQUE_CONFIDENTIALITE.md": ["09-08", "STU_", "12 mois", "90 jours"],
        "docs/CNDP_DECLARATION.md": ["CNDP", "récépissé", "checklist"],
    }
    missing_docs = []
    for rel, terms in docs_checks.items():
        path = BASE_DIR / rel
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        for term in terms:
            if term not in text:
                missing_docs.append(f"{rel}:{term}")
    check(
        "Documentation : fichiers et mentions clés présents",
        not missing_docs,
        missing_docs or "toutes présentes",
    )

    admin_guide = (BASE_DIR / "docs" / "GUIDE_ADMINISTRATEUR.md").read_text(encoding="utf-8")
    check(
        "Guide admin : anciens comptes demo faibles supprimés",
        "U_100066" not in admin_guide and "U_1000902" not in admin_guide
        and "demo1234" not in admin_guide,
        "aucun ancien compte demo faible",
    )

    scan_files = [
        BASE_DIR / "README.md",
        BASE_DIR / "ROADMAP.md",
        BASE_DIR / "docs" / "GUIDE_ADMINISTRATEUR.md",
        BASE_DIR / "docs" / "GUIDE_ETUDIANT.md",
        BASE_DIR / "docs" / "POLITIQUE_CONFIDENTIALITE.md",
        BASE_DIR / "docs" / "CNDP_DECLARATION.md",
        BASE_DIR / "reports" / "final" / "RAPPORT_MINIPROJET_MOOCCUBEX.md",
        BASE_DIR / "reports" / "final" / "LIVRABLES_FINAUX_FINALISATION.md",
    ]
    secret_hits = []
    for path in scan_files:
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for needle in ("DemoM2SIE-2026!", "admin123", "demo1234"):
            if needle in text:
                secret_hits.append(f"{path.relative_to(BASE_DIR).as_posix()}:{needle}")
    check(
        "Livrables : aucun mot de passe faible/démo en clair dans docs et rapports",
        not secret_hits,
        secret_hits or "aucun secret détecté",
    )

    removed_paths = [
        ".tools", "deployment/.tools", "user_course.db", ".ipynb_checkpoints",
        "notebooks/.ipynb_checkpoints", "analysis/_phase5_admin_isolated.db",
        "analysis/_phase6_isolated.db", "analysis/_phase7_isolated.db",
        "analysis/_phase8_admin_rotation.db", "analysis/_phase8_isolated.db",
        "data/demo/accounts_demo_5tn_5ta.xlsx", "data/demo/seed_demo_report.json",
        "data/campaign/prepare_campaign_report.log",
        "analysis/phase10_final_deliverables_check.py",
        "reports/final/p10_livrables_finaux.md",
        "notebooks/01_EDA.ipynb.ipynb", "notebooks/15_hybrid_content_features.ipynb.ipynb",
    ]
    still_present = [rel for rel in removed_paths if (BASE_DIR / rel).exists()]
    manifest = json.loads((BACKUP_DIR / "MANIFEST_SHA256.json").read_text(encoding="utf-8"))
    check(
        "Nettoyage : éléments obsolètes archivés dans la sauvegarde (manifeste SHA-256) et absents",
        not still_present and len(manifest.get("items", {})) >= 690,
        {"still_present": still_present, "manifest_files": len(manifest.get("items", {}))},
    )
    check(
        "Notebooks renommés : 01_EDA.ipynb et 15_hybrid_content_features.ipynb présents",
        (BASE_DIR / "notebooks" / "01_EDA.ipynb").exists()
        and (BASE_DIR / "notebooks" / "15_hybrid_content_features.ipynb").exists(),
        "ok",
    )

    # ------------------------------------------------------------------
    # 5. Parcours API complet sur copie isolee
    # ------------------------------------------------------------------
    tmpdir = Path(tempfile.mkdtemp(prefix="final_platform_check_"))
    prod_copy = tmpdir / "prod_copy.db"
    shutil.copy2(PROD_DB, prod_copy)
    os.environ["MOOCCUBEX_DB_PATH"] = str(prod_copy)
    test_admin_password = "FinalCheck-Admin-2026!Strong"
    os.environ["MOOCCUBEX_ADMIN_PASSWORD"] = test_admin_password
    sys.path.insert(0, str(BASE_DIR / "deployment"))
    flow_detail = {}
    client = None
    try:
        from fastapi.testclient import TestClient
        from app.main import app

        client = TestClient(app)
        r = client.post("/auth/login", json={"user_id": "admin", "password": test_admin_password})
        admin_token = r.json().get("token") if r.status_code == 200 else None
        admin_headers = {"Authorization": f"Bearer {admin_token}"}
        check(
            "Parcours : connexion administrateur sur copie isolee",
            r.status_code == 200 and r.json().get("role") == "admin",
            r.status_code,
        )

        t0 = time.perf_counter()
        r = client.get("/admin/final-dashboard", headers=admin_headers)
        dash_ms = round((time.perf_counter() - t0) * 1000, 1)
        dashboard = r.json() if r.status_code == 200 else {}
        populations = {
            row.get("account_type"): row.get("n_accounts")
            for row in dashboard.get("populations", {}).get("rows", [])
        }
        ab_label = (
            dashboard.get("ab_test", {}).get("real", {}).get("conclusion", {}).get("label")
        )
        etl_status = (
            dashboard.get("feature_store_monitoring", {}).get("etl_status", {}).get("status")
        )
        demo_block = dashboard.get("demo", {})
        flow_detail.update({
            "dashboard_status": r.status_code,
            "dashboard_ms": dash_ms,
            "populations": populations,
            "ab_label": ab_label,
            "etl_status": etl_status,
            "demo_accounts_count": demo_block.get("accounts_count", 0),
        })
        check(
            "Parcours : dashboard admin (2 reels / 0 prepares / 4 historiques / 0 demo, A/B insuffisant, ETL ok)",
            r.status_code == 200
            and populations.get("real") == 2
            and populations.get("prepared", 0) == 0
            and populations.get("historical") == 4
            and populations.get("demo", 0) == 0
            and "insuffisant" in str(ab_label).lower()
            and etl_status == "ok",
            flow_detail,
        )

        themes = client.get("/themes").json().get("themes", [])
        theme_values = [item["value"] for item in themes if "value" in item]
        check("Parcours : catalogue de thèmes disponible (16 thèmes)", len(theme_values) == 16, len(theme_values))

        users = []
        for i in range(6):
            start = (i * 3) % len(theme_values)
            subset = [
                theme_values[(start + j) % len(theme_values)] for j in range(3)
            ]
            payload = {
                "user_id": None,
                "password": "Student-Pass-2026!",
                "first_name": "Final",
                "last_name": f"Check{i}",
                "email": f"final.check{i}@example.org",
                "consent": True,
                "themes": subset,
                "cohort": "TN" if i % 2 == 0 else "TA",
            }
            reg = client.post("/auth/register", json=payload)
            if reg.status_code == 200:
                body = reg.json()
                users.append((body["token"], body["user_id"], body["group"], body["model"], subset))
            if any(item[3] == "hybrid" for item in users) and any(item[3] == "popularity" for item in users):
                break
        hybrid_user = next((item for item in users if item[3] == "hybrid"), None)
        other_user = next((item for item in users if item[1] != (hybrid_user or [None, None])[1]), None)
        check(
            "Parcours : inscription de nouveaux comptes avec affectation A/B persistante (hybride présent)",
            hybrid_user is not None and other_user is not None,
            {"registered": [(u[1], u[2], u[3]) for u in users]},
        )

        if hybrid_user and other_user:
            token, uid, group, model, _ = hybrid_user
            headers = {"Authorization": f"Bearer {token}"}
            r = client.get(f"/recommend/{uid}", params={"top_k": 10, "lambda_param": 1.0}, headers=headers)
            recs = r.json() if r.status_code == 200 else {}
            rec_list = recs.get("recommendations", [])
            initial_ids = [item["course_id"] for item in rec_list]
            flow_detail["initial_recs"] = {
                "status": r.status_code,
                "total": recs.get("total"),
                "strategy": recs.get("strategy"),
                "cold_start": recs.get("cold_start"),
                "ild": recs.get("diversity_ild"),
                "all_named": all(item.get("name") for item in rec_list),
            }
            check(
                "Parcours : recommandations personnalisées retournées (titres FR présents)",
                r.status_code == 200 and recs.get("total", 0) > 0 and len(rec_list) > 0
                and all(item.get("name") for item in rec_list),
                flow_detail["initial_recs"],
            )
            if len(rec_list) >= 2:
                cid_feedback = rec_list[0]["course_id"]
                cid_events = rec_list[1]["course_id"]
                r = client.post(
                    "/feedback",
                    json={
                        "user_id": uid, "course_id": cid_feedback, "rating": 5,
                        "comment": "Commentaire final de validation.",
                    },
                    headers=headers,
                )
                check("Parcours : feedback explicite + commentaire enregistré", r.status_code == 200, r.status_code)
                event_ok = True
                for ev, val in (("click", None), ("view_time", 600.0), ("completion", 1.0)):
                    er = client.post(
                        "/events",
                        json={"user_id": uid, "course_id": cid_events, "event_type": ev, "value": val},
                        headers=headers,
                    )
                    event_ok = event_ok and er.status_code == 200
                bad = client.post(
                    "/events",
                    json={"user_id": uid, "course_id": cid_events, "event_type": "hack"},
                    headers=headers,
                )
                check(
                    "Parcours : interactions implicites (clic, temps, complétion) acceptées, type invalide refusé",
                    event_ok and bad.status_code in (400, 422),
                    {"events_ok": event_ok, "invalid_status": bad.status_code},
                )
                fb_list = client.get(f"/feedback/{uid}", headers=headers)
                fb_items = fb_list.json().get("feedback", []) if fb_list.status_code == 200 else []
                fb_ok = any(
                    item.get("course_id") == cid_feedback
                    and item.get("comment") == "Commentaire final de validation."
                    and item.get("course_name")
                    for item in fb_items
                )
                check(
                    "Parcours : liste des évaluations avec nom de cours + commentaire",
                    fb_list.status_code == 200 and fb_ok,
                    {"status": fb_list.status_code, "count": len(fb_items)},
                )
                r2 = client.get(f"/recommend/{uid}", params={"top_k": 10, "lambda_param": 0.8}, headers=headers)
                rec2 = r2.json() if r2.status_code == 200 else {}
                refreshed_ids = [item["course_id"] for item in rec2.get("recommendations", [])]
                check(
                    "Parcours : rafraîchissement après interaction exclut les cours évalués/consultés",
                    r2.status_code == 200
                    and cid_feedback not in refreshed_ids
                    and cid_events not in refreshed_ids,
                    {
                        "status": r2.status_code,
                        "strategy": rec2.get("strategy"),
                        "cold_start": rec2.get("cold_start"),
                        "collision": sorted(set(refreshed_ids) & {cid_feedback, cid_events}),
                    },
                )

                ilds = []
                for lam in (0.0, 0.5, 1.0):
                    pr = client.get(
                        "/admin/mmr-preview",
                        params={"user_id": uid, "lambda_param": lam},
                        headers=admin_headers,
                    )
                    if pr.status_code == 200:
                        ilds.append(pr.json().get("diversity_ild"))
                flow_detail["mmr_ilds"] = ilds
                check(
                    "Parcours : aperçu MMR admin λ ∈ [0, 1] fait varier l'ILD",
                    len(ilds) == 3 and all(v is not None for v in ilds)
                    and len(set(round(float(v), 4) for v in ilds)) >= 2,
                    ilds,
                )

                other_headers = {"Authorization": f"Bearer {other_user[0]}"}
                r_cross_rec = client.get(f"/recommend/{uid}", headers=other_headers)
                r_cross_fb = client.get(f"/feedback/{uid}", headers=other_headers)
                r_student_admin = client.get("/admin/final-dashboard", headers=headers)
                check(
                    "Parcours : cloisonnement (accès croisé et routes admin refusés 403)",
                    r_cross_rec.status_code == 403
                    and r_cross_fb.status_code == 403
                    and r_student_admin.status_code == 403,
                    {
                        "cross_rec": r_cross_rec.status_code,
                        "cross_feedback": r_cross_fb.status_code,
                        "student_admin": r_student_admin.status_code,
                    },
                )

                r_del = client.delete(f"/students/{uid}/history", headers=headers)
                con_copy = sqlite3.connect(prod_copy)
                try:
                    left = {
                        table: con_copy.execute(
                            f"SELECT COUNT(*) FROM {table} WHERE user_id=?", (uid,)
                        ).fetchone()[0]
                        for table in ("events", "feedback", "recommendations")
                    }
                    ab_row = con_copy.execute(
                        "SELECT group_name, model_name FROM ab_assignments WHERE user_id=?",
                        (uid,),
                    ).fetchone()
                    stu_row = con_copy.execute(
                        "SELECT account_type, consent FROM students WHERE user_id=?",
                        (uid,),
                    ).fetchone()
                finally:
                    con_copy.close()
                check(
                    "Parcours : suppression historique (events/feedback/recommandations effacés, affectation A/B et compte conservés)",
                    r_del.status_code == 200
                    and all(value == 0 for value in left.values())
                    and ab_row is not None
                    and stu_row is not None
                    and stu_row[0] == "real"
                    and stu_row[1] == 1,
                    {"status": r_del.status_code, "left": left, "ab": list(ab_row) if ab_row else None,
                     "student": list(stu_row) if stu_row else None},
                )

        from app.services.recommender import recommender

        x, _ = recommender.recommend_with_meta(
            user_id="__final_a__", model_name="hybrid", top_k=10, lambda_param=0.8,
            themes=[theme_values[0], theme_values[1], theme_values[2]], candidate_pool=50,
        )
        y, _ = recommender.recommend_with_meta(
            user_id="__final_b__", model_name="hybrid", top_k=10, lambda_param=0.8,
            themes=[theme_values[9], theme_values[10], theme_values[11]], candidate_pool=50,
        )
        ids_a = [item["course_id"] for item in x]
        ids_b = [item["course_id"] for item in y]
        overlap = len(set(ids_a) & set(ids_b))
        flow_detail["personalization_overlap"] = overlap
        check(
            "Parcours : personnalisation réelle (thèmes différents → recommandations différentes)",
            len(ids_a) == 10 and len(ids_b) == 10 and set(ids_a) != set(ids_b) and overlap <= 3,
            {"overlap": overlap, "sample_a": x[0].get("name") if x else None,
             "sample_b": y[0].get("name") if y else None},
        )

        # Compilation statique des modules Python touches.
        import py_compile
        compiled = []
        for rel in (
            "deployment/app/main.py",
            "deployment/app/services/final_dashboard.py",
            "deployment/app/services/recommender.py",
            "deployment/frontend/streamlit_app.py",
            "pipelines/seed_demo_cohort.py",
            "pipelines/etl_interactions.py",
        ):
            py_compile.compile(str(BASE_DIR / rel), doraise=True)
            compiled.append(rel)
        check("Code : compilation Python des modules clés", True, compiled)
    except Exception as exc:
        flow_detail["exception"] = repr(exc)
        check("Parcours API sur copie isolée : aucune exception", False, repr(exc))
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
        shutil.rmtree(tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # 6. Production / démo strictement inchangées
    # ------------------------------------------------------------------
    prod_sha_after = sha256(PROD_DB)
    demo_sha_after = sha256(DEMO_DB)
    check(
        "Production et démo strictement inchangées après vérification (SHA-256 identiques)",
        prod_sha_after == prod_sha_before == EXPECTED_PROD_SHA
        and demo_sha_after == demo_sha_before == EXPECTED_DEMO_SHA,
        {
            "prod_before": prod_sha_before[:16],
            "prod_after": prod_sha_after[:16],
            "demo_before": demo_sha_before[:16],
            "demo_after": demo_sha_after[:16],
        },
    )

    passed = sum(1 for item in checks if item["ok"])
    results["checks"] = checks
    results["summary"] = {"passed": passed, "total": len(checks)}
    results["flow"] = flow_detail
    RESULTS_PATH.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nRESULTAT FINAL : {passed}/{len(checks)} controles OK")
    return 0 if passed == len(checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
