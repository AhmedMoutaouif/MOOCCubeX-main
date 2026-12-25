"""P8 - Verification du dashboard administrateur final (base ISOLEE).

Le script ne touche JAMAIS la base de production : toutes les requetes API
sont executees sur des copies temporaires de la base, et l'empreinte SHA-256
de la base de production est verifiee avant/apres.

Controles :
  1. Etat reel de production (copie) : populations separees
     (real/prepared/historical/demo), aucun participant reel => A/B et
     blocs en ligne en "Données insuffisantes", aucune superiorite.
  2. Base isolee de scenario : 12 participants REELS (6 A / 6 B, cohortes
     TN/TA), comptes prepares / historiques / demo ajoutes pour verifier leur
     exclusion totale. Verification de :
       - la matrice cohorte x groupe et la separation des populations ;
       - le modele attribue et la coherence groupe/modele ;
       - les strategies reellement utilisees et cold/warm/fold-in ;
       - les metriques en ligne (satisfaction, engagement) ;
       - l'equite TN/TA par groupe ;
       - la diversite, l'exposition linguistique et les titres FR/original
         a cote des identifiants de cours ;
       - la comparaison hors ligne ;
       - le Feature Store, le monitoring et les derives ;
       - l'avancement de campagne ;
       - le rapport A/B : UNITE = ETUDIANT (moyenne par etudiant, pas
         l'evaluation), test de Welch, d de Cohen, IC 95 %, limites de
         taille d'echantillon, conclusion significative encadree.
  3. Base isolee "echantillon insuffisant" : 4 etudiants par groupe avec
     difference forte => le test de Welch est calculable mais la conclusion
     reste "Données insuffisantes", winner=None, aucune superiorite.
  4. Securite : /admin/final-dashboard 403 etudiant / 200 admin ;
     /admin/students expose account_type et activated_at ; /admin/ab-test
     expose l'unite statistique et les limites.
  5. Base de production inchangee (SHA-256 identique).

Sortie : analysis/phase8_final_dashboard_results.json ; code retour 1 si un
controle echoue.
"""

import hashlib
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

from scipy import stats as scipy_stats

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

RESULTS_PATH = BASE_DIR / "analysis" / "phase8_final_dashboard_results.json"
PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"

EXPECTED_ACCOUNT_ORDER = ["real", "prepared", "historical", "demo"]


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _insert_feedback(conn, user_id, course_id, rating):
    conn.execute(
        """
        INSERT INTO feedback (user_id, course_id, rating)
        VALUES (?, ?, ?)
        """,
        (user_id, course_id, rating)
    )


def _insert_recommendation(conn, user_id, course_id, score=1.0):
    conn.execute(
        """
        INSERT INTO recommendations (user_id, course_id, score)
        VALUES (?, ?, ?)
        """,
        (user_id, course_id, score)
    )


def _make_ready_student(db_module, user_id, cohort, group_name=None,
                        account_type="real", experiment_version=None):
    db_module.create_user(user_id, password_hash="x", role="student")
    db_module.set_student_cohort(user_id, cohort)
    db_module.set_student_consent(user_id, True)

    if account_type == "real":
        db_module.activate_student_account(user_id)
    elif account_type == "prepared":
        db_module.set_account_type(user_id, db_module.ACCOUNT_TYPE_PREPARED)
        db_module.set_must_change_password(user_id, True)
    elif account_type == "demo":
        db_module.set_user_demo(user_id, True)
        db_module.set_account_type(user_id, db_module.ACCOUNT_TYPE_DEMO)
    else:
        db_module.set_account_type(user_id, db_module.ACCOUNT_TYPE_HISTORICAL)

    if group_name:
        model_name = (
            "popularity" if group_name == "A"
            else "hybrid" if group_name == "B"
            else "popularity"
        )
        db_module.save_assignment(
            user_id,
            group_name,
            model_name,
            experiment_version=experiment_version,
            cohort=cohort
        )


def _validate_titles_phase(recommender):
    missing = []

    for course_id in recommender.eligible_course_ids:
        info = recommender.metadata.get(course_id) or {}
        if not info.get("name"):
            missing.append(course_id)

    return len(recommender.eligible_course_ids), missing


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    prod_hash_before = _sha256(PROD_DB)

    tmpdir = Path(tempfile.mkdtemp(prefix="phase8_dashboard_"))

    import app.database.db as db

    db.ADMIN_PASSWORD_FILE = tmpdir / "admin_password.tmp"
    os.environ.pop(db.ADMIN_PASSWORD_ENV_VAR, None)

    checks = []

    def check(name, condition, detail=None):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        suffix = f" -> {detail}" if detail is not None else ""
        print(f"[{'OK' if ok else 'FAIL'}] {name}{suffix}")
        return ok

    results = {
        "phase": "P8",
        "objective": (
            "Dashboard administrateur final : populations separees, "
            "affectations/strategies, metriques en ligne, equite, diversite, "
            "hors ligne, monitoring, A/B unite etudiant avec limites"
        ),
    }

    # ==============================================================
    # 1. ETAT REEL DE PRODUCTION (COPIE ISOLEE)
    # ==============================================================

    prod_copy = tmpdir / "prod_copy.db"
    shutil.copy2(PROD_DB, prod_copy)

    db.DATABASE_PATH = prod_copy

    from app.security import start_session
    from app.services.recommender import (
        recommender as R,
        GROUP_MODEL_MAP
    )
    from app.main import app
    from app.services.experiment import (
        _statistical_analysis,
        MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION
    )
    from starlette.testclient import TestClient

    from app.services import final_dashboard as fd_service

    with TestClient(app, raise_server_exceptions=False) as client:

        admin_headers = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }

        response = client.get("/admin/final-dashboard", headers=admin_headers)
        prod_body = response.json() if response.status_code == 200 else {}

        results["production_state"] = {
            "status_code": response.status_code,
            "populations": (
                prod_body.get("populations", {}).get("rows", [])
                if prod_body else []
            ),
            "ab_conclusion": (
                prod_body.get("ab_test", {}).get("real", {}).get("conclusion")
                if prod_body else None
            ),
            "strategy_status": (
                prod_body.get("strategy_usage", {}).get("overall", {}).get("status")
                if prod_body else None
            ),
        }

        check(
            "Production (copie) : /admin/final-dashboard repond 200",
            response.status_code == 200 and bool(prod_body),
            detail=f"HTTP {response.status_code}",
        )

        pop_rows = prod_body.get("populations", {}).get("rows", [])
        pop_order = [row.get("account_type") for row in pop_rows]
        pop_by_type = {row.get("account_type"): row for row in pop_rows}

        check(
            "Populations separees real / prepared / historical / demo",
            pop_order == EXPECTED_ACCOUNT_ORDER
            and all(key in pop_by_type for key in EXPECTED_ACCOUNT_ORDER)
            and sum(row.get("n_accounts", 0) for row in pop_rows)
            == prod_body.get("populations", {}).get("total_student_accounts"),
            detail={
                key: pop_by_type.get(key, {}).get("n_accounts")
                for key in EXPECTED_ACCOUNT_ORDER
            },
        )

        check(
            "Production : aucun participant reel (real=0) et A/B non conclu",
            pop_by_type.get("real", {}).get("n_accounts") == 0
            and prod_body.get("ab_test", {}).get("real", {})
            .get("groups", {}).get("A", {}).get("students") == 0
            and prod_body.get("ab_test", {}).get("real", {})
            .get("groups", {}).get("B", {}).get("students") == 0,
            detail="0 participant reel en production",
        )

        prod_conclusion = (
            prod_body.get("ab_test", {}).get("real", {}).get("conclusion", {})
        )

        check(
            "Production : conclusion A/B = Données insuffisantes, aucune superiorite",
            prod_conclusion.get("label") == "Données insuffisantes"
            and prod_conclusion.get("insufficient_data") is True
            and prod_conclusion.get("winner") is None,
            detail=prod_conclusion.get("summary"),
        )

        check(
            "Production : blocs en ligne / diversite / strategie en insuffisance",
            prod_body.get("online_metrics", {}).get("status") == "insufficient"
            and prod_body.get("diversity_language", {}).get("status")
            == "insufficient"
            and prod_body.get("equity", {}).get("status") == "insufficient"
            and prod_body.get("strategy_usage", {}).get("overall", {}).get("status")
            == "insufficient",
            detail="aucune valeur artificielle",
        )

        check(
            "Production : comparaison hors ligne disponible",
            prod_body.get("offline_comparison", {})
            .get("model_comparison", {}).get("status") == "ok"
            and prod_body.get("offline_comparison", {})
            .get("offline_study", {}).get("status") == "ok",
            detail=(
                f"{len(prod_body.get('offline_comparison', {}).get('model_comparison', {}).get('models', []))} "
                f"modeles holdout, "
                f"{len(prod_body.get('offline_comparison', {}).get('offline_study', {}).get('models', []))} "
                f"modeles ablation"
            ),
        )

        check(
            "Production : blocs Feature Store / monitoring / derives exposes",
            bool(
                prod_body.get("feature_store_monitoring", {})
                .get("feature_store", {}).get("status") == "ok"
                and "blocks_status" in prod_body.get("feature_store_monitoring", {})
                and "monitoring" in prod_body.get("feature_store_monitoring", {})
                and "drift" in prod_body.get("feature_store_monitoring", {})
            ),
            detail=str(
                prod_body.get("feature_store_monitoring", {})
                .get("blocks_status", {})
            ),
        )

        # ==========================================================
        # 2. SCENARIO ISOLE : PARTICIPANTS REELS + EXCLUSIONS
        # ==========================================================

        scenario_db = tmpdir / "scenario_isolated.db"
        db.DATABASE_PATH = scenario_db
        db.init_db()

        eligible_courses = sorted(R.eligible_course_ids)
        course_pool = eligible_courses[:40]

        cohorts_a = ["TN", "TA", "TN", "TA", "TN", "TA"]
        cohorts_b = ["TN", "TA", "TN", "TA", "TN", "TA"]

        ratings_a_plan = [
            [5],
            [5],
            [4],
            [5],
            [4, 4, 4],
            [5]
        ]
        ratings_b_plan = [
            [2],
            [3],
            [2],
            [2],
            [3],
            [2]
        ]

        real_a = [f"P8_A_{i}" for i in range(6)]
        real_b = [f"P8_B_{i}" for i in range(6)]

        for idx, user_id in enumerate(real_a):
            _make_ready_student(
                db, user_id, cohorts_a[idx], "A",
                account_type="real",
                experiment_version=db.CURRENT_EXPERIMENT_VERSION
            )

        for idx, user_id in enumerate(real_b):
            _make_ready_student(
                db, user_id, cohorts_b[idx], "B",
                account_type="real",
                experiment_version=db.CURRENT_EXPERIMENT_VERSION
            )

        # Comptes NON participants (ne doivent jamais entrer dans A/B reel)
        _make_ready_student(
            db, "P8_PREP_1", "TN", "A",
            account_type="prepared",
            experiment_version=db.CURRENT_EXPERIMENT_VERSION
        )
        _make_ready_student(
            db, "P8_PREP_2", "TA", "B",
            account_type="prepared",
            experiment_version=db.CURRENT_EXPERIMENT_VERSION
        )
        _make_ready_student(
            db, "P8_HIST_1", None, "B",
            account_type="historical",
            experiment_version="legacy_v1"
        )
        _make_ready_student(
            db, "P8_DEMO_1", "TN", "A",
            account_type="demo",
            experiment_version="legacy_v1"
        )

        conn = db.get_connection()

        try:
            # Evaluations des participants REELS
            for idx, user_id in enumerate(real_a):
                for r_idx, rating in enumerate(ratings_a_plan[idx]):
                    _insert_feedback(
                        conn, user_id,
                        course_pool[(idx * 3 + r_idx) % len(course_pool)],
                        rating
                    )

            for idx, user_id in enumerate(real_b):
                for r_idx, rating in enumerate(ratings_b_plan[idx]):
                    _insert_feedback(
                        conn, user_id,
                        course_pool[(20 + idx * 3 + r_idx) % len(course_pool)],
                        rating
                    )

            # Contamination volontaire : avis des non-participants
            _insert_feedback(conn, "P8_PREP_1", course_pool[0], 1)
            _insert_feedback(conn, "P8_DEMO_1", course_pool[1], 5)
            _insert_feedback(conn, "P8_HIST_1", course_pool[2], 5)

            # Recommandations servies aux participants reels
            for idx, user_id in enumerate(real_a + real_b):
                for j in range(5):
                    cid = course_pool[(idx + j) % len(course_pool)]
                    _insert_recommendation(conn, user_id, cid, 1.0)

            conn.commit()
        finally:
            conn.close()

        # Expositions journalisees (strategies reelles)
        for idx, user_id in enumerate(real_a):
            items = [
                {"course_id": course_pool[(idx + j) % len(course_pool)]}
                for j in range(5)
            ]
            db.log_exposures(
                user_id=user_id,
                group_name="A",
                model_name="popularity",
                items=items,
                latency_ms=10.0 + idx,
                cold_start=1,
                strategy="popularity",
                cache_hit=False
            )

        b_strategies = [
            ("mf_foldin", 1, "hybrid"),
            ("mf_foldin", 1, "hybrid"),
            ("mf_tfidf", 0, "hybrid"),
            ("mf_tfidf", 0, "hybrid"),
            ("tfidf_themes", 1, "hybrid"),
            ("tfidf_themes", 1, "hybrid")
        ]

        for idx, user_id in enumerate(real_b):
            strategy, cold_start, model_name = b_strategies[idx]
            items = [
                {"course_id": course_pool[(20 + idx + j) % len(course_pool)]}
                for j in range(5)
            ]
            db.log_exposures(
                user_id=user_id,
                group_name="B",
                model_name=model_name,
                items=items,
                latency_ms=12.0 + idx,
                cold_start=cold_start,
                strategy=strategy,
                cache_hit=idx % 2 == 0
            )

        # Interactions reelles (clic / view_time / completion / feedback)
        conn = db.get_connection()
        try:
            for idx, user_id in enumerate(real_b):
                group = "B"
                model_name = "hybrid"
                db.log_event(
                    user_id=user_id,
                    event_type="click",
                    course_id=course_pool[(20 + idx) % len(course_pool)],
                    model_name=model_name,
                    group_name=group,
                    endpoint="/events"
                )
                if idx < 3:
                    db.log_event(
                        user_id=user_id,
                        event_type="view_time",
                        course_id=course_pool[(20 + idx) % len(course_pool)],
                        model_name=model_name,
                        group_name=group,
                        endpoint="/events"
                    )
                if idx < 2:
                    db.log_event(
                        user_id=user_id,
                        event_type="completion",
                        course_id=course_pool[(20 + idx) % len(course_pool)],
                        model_name=model_name,
                        group_name=group,
                        endpoint="/events"
                    )
                db.log_event(
                    user_id=user_id,
                    event_type="feedback",
                    course_id=course_pool[(20 + idx) % len(course_pool)],
                    model_name=model_name,
                    group_name=group,
                    endpoint="/feedback"
                )
        finally:
            conn.close()

        admin_headers_scenario = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }
        student_token = start_session(real_a[0], "student")

        resp_forbidden = client.get(
            "/admin/final-dashboard",
            headers={"Authorization": f"Bearer {student_token}"}
        )
        resp_final = client.get(
            "/admin/final-dashboard", headers=admin_headers_scenario
        )
        body = resp_final.json() if resp_final.status_code == 200 else {}

        results["scenario"] = {
            "final_dashboard_status": resp_final.status_code,
            "students_forbidden_status": resp_forbidden.status_code,
            "populations": (
                body.get("populations", {}).get("rows", []) if body else []
            ),
            "ab_real": (
                body.get("ab_test", {}).get("real", {}) if body else {}
            ),
            "strategy_usage": body.get("strategy_usage", {}) if body else {},
            "online_metrics": body.get("online_metrics", {}) if body else {},
            "equity": body.get("equity", {}) if body else {},
            "diversity_language": (
                body.get("diversity_language", {}) if body else {}
            ),
            "campaign": body.get("campaign", {}) if body else {}
        }

        check(
            "Securite : /admin/final-dashboard 403 etudiant, 200 admin",
            resp_forbidden.status_code == 403
            and resp_final.status_code == 200
            and bool(body),
            detail=(
                f"etudiant={resp_forbidden.status_code}, "
                f"admin={resp_final.status_code}"
            ),
        )

        pop_sc = {row["account_type"]: row for row in body.get("populations", {}).get("rows", [])}

        check(
            "Populations du scenario : 12 reels, 2 prepares, 1 historique, 1 demo",
            pop_sc["real"]["n_accounts"] == 12
            and pop_sc["prepared"]["n_accounts"] == 2
            and pop_sc["historical"]["n_accounts"] == 1
            and pop_sc["demo"]["n_accounts"] == 1
            and body["populations"]["total_student_accounts"] == 16,
            detail={
                key: pop_sc[key]["n_accounts"] for key in EXPECTED_ACCOUNT_ORDER
            },
        )

        check(
            "Comptes prepares/historiques/demo exclus des compteurs A/B reels",
            pop_sc["real"]["n_with_feedback"] == 12
            and pop_sc["real"]["n_current_version_assignments"] == 12
            and pop_sc["prepared"]["n_current_version_assignments"] == 2
            and pop_sc["demo"]["recommendations_count"] == 0,
            detail="compteurs par population",
        )

        campaign = body.get("campaign", {})
        matrix_real = campaign.get("matrix", {}).get("real_current_version", {})
        matrix_prep = campaign.get("matrix", {}).get("prepared_current_version", {})

        check(
            "Matrice cohorte x groupe (reels) : TN 3/3 et TA 3/3",
            matrix_real.get("TN") == {"A": 3, "B": 3}
            and matrix_real.get("TA") == {"A": 3, "B": 3}
            and matrix_real.get("non_renseigne") == {"A": 0, "B": 0},
            detail=matrix_real,
        )

        check(
            "Matrice cohorte x groupe (prepares, separes) : TN A=1, TA B=1",
            matrix_prep.get("TN") == {"A": 1, "B": 0}
            and matrix_prep.get("TA") == {"A": 0, "B": 1},
            detail=matrix_prep,
        )

        assignments = body.get("assignments", {})
        model_counts = {
            item["model"]: item["students"]
            for item in assignments.get("model_counts", [])
        }

        check(
            "Modele attribue : A=popularity (6), B=hybrid (6), coherence 100%",
            model_counts.get("popularity") == 6
            and model_counts.get("hybrid") == 6
            and assignments.get("model_consistency", {}).get("consistent") == 12
            and assignments.get("model_consistency", {}).get("rate") == 100.0,
            detail={
                "model_counts": model_counts,
                "consistency": assignments.get("model_consistency")
            },
        )

        strategy_usage = body.get("strategy_usage", {})
        overall = strategy_usage.get("overall", {})
        by_group = strategy_usage.get("by_group", {})
        cat_overall = overall.get("categories", {})
        cat_a = by_group.get("A", {}).get("categories", {})
        cat_b = by_group.get("B", {}).get("categories", {})

        check(
            "Strategies : cold-start / warm-start / fold-in calcules par groupe",
            strategy_usage.get("overall", {}).get("status") == "ok"
            and overall.get("n_exposures") == 60
            and cat_overall["warm_start"]["exposures"] == 10
            and cat_overall["fold_in"]["exposures"] == 10
            and cat_overall["cold_start"]["exposures"] == 40
            and cat_a["cold_start"]["exposures"] == 30
            and cat_b["warm_start"]["exposures"] == 10
            and cat_b["fold_in"]["exposures"] == 10
            and cat_b["cold_start"]["exposures"] == 10,
            detail={
                "overall": {
                    key: cat_overall[key]["exposures"]
                    for key in ("warm_start", "fold_in", "cold_start")
                },
                "A": cat_a.get("cold_start", {}).get("exposures"),
                "B": {
                    key: cat_b[key]["exposures"]
                    for key in ("warm_start", "fold_in", "cold_start")
                }
            },
        )

        strategy_labels = [
            item.get("strategy")
            for item in overall.get("strategies", [])
        ]

        check(
            "Strategies reellement utilisees detaillees (popularity/mf_foldin/mf_tfidf/tfidf_themes)",
            set(["popularity", "mf_foldin", "mf_tfidf", "tfidf_themes"])
            <= set(strategy_labels),
            detail=strategy_labels,
        )

        online = body.get("online_metrics", {})
        groups_online = online.get("groups", {})

        check(
            "Metriques en ligne reelles par groupe : satisfaction et engagement",
            online.get("status") == "ok"
            and groups_online["A"]["students"] == 6
            and groups_online["B"]["students"] == 6
            and groups_online["A"]["feedback_count"] == 8
            and groups_online["B"]["feedback_count"] == 6
            and groups_online["A"]["average_rating"] == 4.5
            and groups_online["B"]["average_rating"] == 2.33
            and groups_online["A"]["recommendations_total"] == 30
            and groups_online["B"]["recommendations_total"] == 30
            and groups_online["A"]["exposures"] == 30
            and groups_online["B"]["exposures"] == 30
            and groups_online["B"]["clicks"] == 6
            and groups_online["B"]["completions"] == 2,
            detail={
                "A": {
                    "students": groups_online["A"]["students"],
                    "feedback": groups_online["A"]["feedback_count"],
                    "rating": groups_online["A"]["average_rating"],
                    "recs": groups_online["A"]["recommendations_total"]
                },
                "B": {
                    "students": groups_online["B"]["students"],
                    "feedback": groups_online["B"]["feedback_count"],
                    "rating": groups_online["B"]["average_rating"],
                    "recs": groups_online["B"]["recommendations_total"]
                }
            },
        )

        equity = body.get("equity", {})
        cohorts = equity.get("cohorts", {})
        tn_a = cohorts.get("TN", {}).get("A", {})
        tn_b = cohorts.get("TN", {}).get("B", {})
        ta_a = cohorts.get("TA", {}).get("A", {})

        check(
            "Equite TN/TA par groupe : compteurs et notes moyennes reels",
            equity.get("status") == "ok"
            and tn_a.get("n_students") == 3
            and tn_a.get("n_ratings") == 5
            and tn_a.get("avg_rating") == 4.2
            and tn_a.get("n_students_with_feedback") == 3
            and tn_b.get("n_students") == 3
            and tn_b.get("n_ratings") == 3
            and tn_b.get("avg_rating") == 2.33
            and ta_a.get("n_students") == 3
            and ta_a.get("avg_rating") == 5.0,
            detail={"TN_A": tn_a, "TN_B": tn_b, "TA_A": ta_a},
        )

        diversity = body.get("diversity_language", {})
        div_a = diversity.get("by_group", {}).get("A", {})
        div_b = diversity.get("by_group", {}).get("B", {})
        top_courses = div_a.get("top_courses", [])

        check(
            "Diversite et exposition linguistique par groupe (zh, ILD, couverture)",
            diversity.get("status") == "ok"
            and div_a.get("status") == "ok"
            and div_b.get("status") == "ok"
            and div_a.get("n_exposures") == 30
            and div_b.get("n_exposures") == 30
            and div_a.get("exposed_language", {}).get("zh", {}).get("share") == 1.0
            and div_b.get("exposed_language", {}).get("zh", {}).get("share") == 1.0
            and div_a.get("ild_at_10") is not None
            and div_a.get("coverage_eligible_rankable") is not None
            and div_a.get("distinct_recommended_courses", 0) > 0,
            detail={
                "A": {
                    "exposures": div_a.get("n_exposures"),
                    "lang": div_a.get("exposed_language"),
                    "ild": div_a.get("ild_at_10"),
                    "coverage": div_a.get("coverage_eligible_rankable")
                },
                "B": {
                    "exposures": div_b.get("n_exposures"),
                    "lang": div_b.get("exposed_language"),
                    "ild": div_b.get("ild_at_10")
                }
            },
        )

        check(
            "Titres FR + titres originaux affiches a cote des identifiants de cours",
            bool(top_courses)
            and all(
                item.get("course_id")
                and item.get("course_name")
                and item.get("course_name_original")
                and item.get("content_language") == "zh"
                for item in top_courses
            )
            and all(
                item.get("course_id") in R.metadata
                and item.get("course_name_original")
                == R.metadata[item["course_id"]]["name"]
                for item in top_courses
            ),
            detail=f"{len(top_courses)} cours du top A verifies",
        )

        offline = body.get("offline_comparison", {})

        check(
            "Comparaison hors ligne exposee (holdout + ablation)",
            offline.get("model_comparison", {}).get("status") == "ok"
            and len(offline.get("model_comparison", {}).get("models", [])) >= 3
            and offline.get("offline_study", {}).get("status") == "ok"
            and len(offline.get("offline_study", {}).get("models", [])) >= 3,
            detail=(
                f"{len(offline.get('model_comparison', {}).get('models', []))} "
                f"holdout, "
                f"{len(offline.get('offline_study', {}).get('models', []))} ablation"
            ),
        )

        fsm = body.get("feature_store_monitoring", {})

        check(
            "Feature Store / monitoring / derives exposes dans le dashboard final",
            fsm.get("feature_store", {}).get("status") == "ok"
            and isinstance(fsm.get("blocks_status"), dict)
            and set(fsm.get("blocks_status", {}).keys())
            >= {"latency", "cache_hit_rate", "errors", "quality", "data_drift"}
            and "monitoring" in fsm
            and "drift" in fsm,
            detail=fsm.get("blocks_status"),
        )

        check(
            "Avancement de campagne : objectifs et interactions reelles",
            campaign.get("experiment_version") == db.CURRENT_EXPERIMENT_VERSION
            and campaign.get("students_real_current_version") == 12
            and campaign.get("interactions_total", 0) >= 12
            and campaign.get("objectives", {}).get("students", {}).get("current") == 12
            and campaign.get("objectives", {}).get("students", {}).get("status")
            == "insuffisant"
            and campaign.get("interactions_by_type", {}).get("click") == 6,
            detail={
                "students_obj": campaign.get("objectives", {}).get("students"),
                "interactions_total": campaign.get("interactions_total"),
                "interactions_by_type": campaign.get("interactions_by_type")
            },
        )

        # ==========================================================
        # 3. RAPPORT A/B : UNITE ETUDIANT + STATISTIQUES + LIMITES
        # ==========================================================

        ab_real = body.get("ab_test", {}).get("real", {})
        statistics_report = ab_real.get("statistics", {})
        conclusion = ab_real.get("conclusion", {})

        means_a = [sum(plan) / len(plan) for plan in ratings_a_plan]
        means_b = [sum(plan) / len(plan) for plan in ratings_b_plan]

        expected_t, expected_p = scipy_stats.ttest_ind(
            means_a, means_b, equal_var=False
        )

        check(
            "A/B : unite statistique = etudiant (6 vs 6, pas 8 vs 6 evaluations)",
            ab_real.get("statistical_unit") == "étudiant (moyenne des notes par étudiant)"
            and statistics_report.get("statistical_unit")
            == "étudiant (moyenne des notes par étudiant)"
            and statistics_report.get("n_a") == 6
            and statistics_report.get("n_b") == 6
            and statistics_report.get("n_ratings_a") == 8
            and statistics_report.get("n_ratings_b") == 6
            and statistics_report.get("mean_a") == round(sum(means_a) / 6, 3)
            and statistics_report.get("mean_b") == round(sum(means_b) / 6, 3)
            and statistics_report.get("mean_a") == 4.667
            and statistics_report.get("mean_b") == 2.333,
            detail={
                "n_a": statistics_report.get("n_a"),
                "n_b": statistics_report.get("n_b"),
                "n_ratings_a": statistics_report.get("n_ratings_a"),
                "n_ratings_b": statistics_report.get("n_ratings_b"),
                "mean_a": statistics_report.get("mean_a"),
                "mean_b": statistics_report.get("mean_b")
            },
        )

        check(
            "A/B : moyenne brute (evaluations) differente de la moyenne etudiant",
            round((5 + 5 + 4 + 5 + 4 + 4 + 4 + 5) / 8, 3) == 4.5
            and statistics_report.get("mean_a") != 4.5,
            detail=(
                f"moyenne evaluations A=4.5 vs moyenne etudiant A="
                f"{statistics_report.get('mean_a')}"
            ),
        )

        ci = statistics_report.get("ci95_difference") or [0, 0]

        check(
            "A/B : test de Welch, d de Cohen, IC 95 % conformes au calcul independant",
            statistics_report.get("applicable") is True
            and statistics_report.get("test") == "t-test de Welch (variances inégales)"
            and abs(statistics_report.get("t_stat", 0) - round(float(expected_t), 4)) < 1e-6
            and abs(statistics_report.get("p_value", 1) - round(float(expected_p), 4)) < 1e-6
            and statistics_report.get("p_value", 1) < 0.05
            and statistics_report.get("significant_95") is True
            and statistics_report.get("cohen_d", 0) > 0.8
            and statistics_report.get("effect_size") == "grand"
            and ci[0] > 0 and ci[1] > 0,
            detail={
                "t": statistics_report.get("t_stat"),
                "expected_t": round(float(expected_t), 4),
                "p": statistics_report.get("p_value"),
                "expected_p": round(float(expected_p), 4),
                "d": statistics_report.get("cohen_d"),
                "effect_size": statistics_report.get("effect_size"),
                "ci95": ci
            },
        )

        limits = ab_real.get("sample_limits", {})

        check(
            "A/B : limites de taille d'echantillon explicites (test/conclusion/30)",
            limits == {
                "min_students_per_group_test": 2,
                "min_students_per_group_conclusion": 5,
                "recommended_students_per_group": 30
            }
            and statistics_report.get("sample_limits", {}).get("small_sample") is True
            and "puissance statistique limitée"
            in statistics_report.get("sample_limits", {}).get("power_note", ""),
            detail={
                "limits": limits,
                "small_sample": statistics_report.get("sample_limits", {}).get("small_sample")
            },
        )

        check(
            "A/B : conclusion encadree (A superieur, significatif, prudence echantillon)",
            conclusion.get("insufficient_data") is False
            and conclusion.get("winner") == "A"
            and conclusion.get("significant") is True
            and conclusion.get("statistical_unit")
            == "étudiant (moyenne des notes par étudiant)"
            and "Prudence" in conclusion.get("summary", "")
            and "30" in conclusion.get("summary", ""),
            detail=conclusion.get("summary"),
        )

        # ==========================================================
        # 4. BASE ISOLEE "ECHANTILLON INSUFFISANT" (4 vs 4)
        # ==========================================================

        insufficient_db = tmpdir / "insufficient_isolated.db"
        db.DATABASE_PATH = insufficient_db
        db.init_db()

        for idx in range(4):
            user_id = f"P8_SMALL_A_{idx}"
            _make_ready_student(
                db, user_id, "TN" if idx % 2 == 0 else "TA", "A",
                account_type="real",
                experiment_version=db.CURRENT_EXPERIMENT_VERSION
            )
        for idx in range(4):
            user_id = f"P8_SMALL_B_{idx}"
            _make_ready_student(
                db, user_id, "TN" if idx % 2 == 0 else "TA", "B",
                account_type="real",
                experiment_version=db.CURRENT_EXPERIMENT_VERSION
            )

        conn = db.get_connection()
        try:
            small_ratings_a = [4, 5, 5, 5]
            small_ratings_b = [1, 1, 2, 1]
            for idx in range(4):
                _insert_feedback(
                    conn, f"P8_SMALL_A_{idx}", course_pool[idx],
                    small_ratings_a[idx]
                )
                _insert_feedback(
                    conn, f"P8_SMALL_B_{idx}", course_pool[10 + idx],
                    small_ratings_b[idx]
                )
            conn.commit()
        finally:
            conn.close()

        admin_headers_small = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }
        resp_small = client.get(
            "/admin/final-dashboard", headers=admin_headers_small
        )
        small_body = resp_small.json() if resp_small.status_code == 200 else {}
        small_ab = small_body.get("ab_test", {}).get("real", {})
        small_stats = small_ab.get("statistics", {})
        small_conclusion = small_ab.get("conclusion", {})

        results["insufficient_scenario"] = {
            "students_A": small_ab.get("groups", {}).get("A", {}).get("students"),
            "students_B": small_ab.get("groups", {}).get("B", {}).get("students"),
            "students_with_feedback_A": (
                small_ab.get("groups", {}).get("A", {}).get("students_with_feedback")
            ),
            "students_with_feedback_B": (
                small_ab.get("groups", {}).get("B", {}).get("students_with_feedback")
            ),
            "statistics": small_stats,
            "conclusion": small_conclusion
        }

        check(
            "Echantillon insuffisant (4 vs 4) : test calcule mais conclusion refusee",
            resp_small.status_code == 200
            and small_stats.get("applicable") is True
            and small_stats.get("n_a") == 4
            and small_stats.get("n_b") == 4
            and small_stats.get("significant_95") is True
            and small_conclusion.get("label") == "Données insuffisantes"
            and small_conclusion.get("insufficient_data") is True
            and small_conclusion.get("winner") is None
            and "Aucune supériorité n'est revendiquée"
            in small_conclusion.get("summary", "")
            and str(MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION)
            in small_conclusion.get("summary", ""),
            detail=small_conclusion.get("summary"),
        )

        # ==========================================================
        # 5. AUTRES ENDPOINTS ADMIN (COMPATIBILITE P8)
        # ==========================================================

        # Retour au scenario complet pour /admin/students et /admin/ab-test
        db.DATABASE_PATH = scenario_db
        admin_headers_scenario = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }

        students_resp = client.get(
            "/admin/students",
            params={"limit": 100},
            headers=admin_headers_scenario
        )
        students_body = students_resp.json() if students_resp.status_code == 200 else {}
        student_rows = {
            row["user_id"]: row
            for row in students_body.get("students", [])
        }

        check(
            "/admin/students expose account_type, activated_at, must_change_password",
            students_resp.status_code == 200
            and student_rows.get("P8_A_0", {}).get("account_type") == "real"
            and student_rows.get("P8_A_0", {}).get("activated_at") is not None
            and student_rows.get("P8_PREP_1", {}).get("account_type") == "prepared"
            and student_rows.get("P8_PREP_1", {}).get("must_change_password") is True
            and student_rows.get("P8_DEMO_1", {}).get("account_type") == "demo"
            and student_rows.get("P8_HIST_1", {}).get("account_type") == "historical",
            detail={
                uid: {
                    "account_type": row.get("account_type"),
                    "activated_at": row.get("activated_at"),
                    "must_change_password": row.get("must_change_password")
                }
                for uid, row in student_rows.items()
                if uid in ("P8_A_0", "P8_PREP_1", "P8_DEMO_1", "P8_HIST_1")
            },
        )

        ab_resp = client.get(
            "/admin/ab-test", headers=admin_headers_scenario
        )
        ab_body = ab_resp.json() if ab_resp.status_code == 200 else {}
        ab_real_endpoint = ab_body.get("real", {})

        check(
            "/admin/ab-test expose unite etudiant, limites et conclusion coherente",
            ab_resp.status_code == 200
            and ab_body.get("experiment_version") == "exp_campaign_v1"
            and ab_real_endpoint.get("statistical_unit")
            == "étudiant (moyenne des notes par étudiant)"
            and ab_real_endpoint.get("statistics", {}).get("n_a") == 6
            and ab_real_endpoint.get("statistics", {}).get("n_b") == 6
            and ab_real_endpoint.get("groups", {}).get("A", {}).get("students") == 6
            and ab_real_endpoint.get("groups", {}).get("B", {}).get("students") == 6
            and ab_real_endpoint.get("conclusion", {}).get("winner") == "A",
            detail={
                "unit": ab_real_endpoint.get("statistical_unit"),
                "n_a": ab_real_endpoint.get("statistics", {}).get("n_a"),
                "n_b": ab_real_endpoint.get("statistics", {}).get("n_b"),
                "winner": ab_real_endpoint.get("conclusion", {}).get("winner")
            },
        )

    # ==============================================================
    # 6. BASE DE PRODUCTION INCHANGEE
    # ==============================================================

    prod_hash_after = _sha256(PROD_DB)

    check(
        "Base de production inchangee (SHA-256 identique avant/apres)",
        prod_hash_before == prod_hash_after,
        detail=f"SHA-256 {prod_hash_after[:16]}...",
    )

    passed = sum(1 for item in checks if item["ok"])
    results["checks"] = checks
    results["summary"] = {
        "total": len(checks),
        "passed": passed,
        "failed": len(checks) - passed,
        "prod_db_sha256_before": prod_hash_before,
        "prod_db_sha256_after": prod_hash_after,
        "isolated_dir": str(tmpdir),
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
