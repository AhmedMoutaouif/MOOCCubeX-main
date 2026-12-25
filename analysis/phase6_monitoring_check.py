"""P6 - Verification fonctionnelle du monitoring et des derives (base ISOLEE).

Le script ne touche JAMAIS la base de production : il cree une base SQLite
temporaire et redirige `app.database.db.DATABASE_PATH` vers celle-ci avant
tout import de l'application.

Deux scenarios :
  A. Comptes NON participants uniquement (historique, demonstration, prepare
     non active) avec evenements, feedbacks, recommandations et deux versions
     du Feature Store -> TOUS les blocs doivent renvoyer
     « Données insuffisantes » (aucune donnee non reelle utilisee).
  B. Participants REELS actives avec interactions -> tous les indicateurs
     deviennent operationnels (latence P50/P95, cache hit-rate, taux
     d'erreurs, distribution des scores, evolution des interactions, qualite
     en ligne, data / feature / concept drift).

Sortie : analysis/phase6_monitoring_results.json ; code retour 1 si un
controle echoue.
"""

import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

RESULTS_PATH = BASE_DIR / "analysis" / "phase6_monitoring_results.json"

INSUFFICIENT_LABEL = "Données insuffisantes"


def _utc(delta=timedelta()):
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%d %H:%M:%S")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    tmpdir = Path(tempfile.mkdtemp(prefix="phase6_monitoring_"))
    iso_db = tmpdir / "phase6_isolated.db"
    pw_file = tmpdir / "admin_password.tmp"

    import app.database.db as db

    db.DATABASE_PATH = iso_db
    db.ADMIN_PASSWORD_FILE = pw_file
    os.environ.pop(db.ADMIN_PASSWORD_ENV_VAR, None)

    from app.security import hash_password, start_session
    from app.services import feature_store as fs
    from app.services.experiment import assign_group
    from app.services.recommender import recommender
    from app.themes import THEME_CATALOG

    # L'import de app.main execute init_db() + bootstrap du feature store sur
    # la base isolee (chemins rediriges ci-dessus).
    from app.main import app, get_cache_stats

    from starlette.testclient import TestClient

    from app.services import analytics

    checks = []

    def check(name, condition, detail=None):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        suffix = f" -> {detail}" if detail is not None else ""
        print(f"[{'OK' if ok else 'FAIL'}] {name}{suffix}")
        return ok

    def fetch_stats():
        conn = db.get_connection()
        try:
            cur = conn.cursor()
            ids = sorted(db.get_real_participant_ids())
            start = db.get_campaign_start()
            quality = analytics.compute_quality_metrics(cur, recommender, ids)
            drift = analytics.compute_drift_metrics(cur, recommender, ids)
            monitoring = analytics.compute_monitoring_metrics(cur, ids, start)
            return ids, start, quality, drift, monitoring
        finally:
            conn.close()

    def insert_event(
        uid,
        event_type,
        course_id=None,
        model_name=None,
        group_name=None,
        score=None,
        latency_ms=None,
        cache_hit=None,
        created_at=None,
        status_code=None,
        endpoint=None,
        strategy="p6_test",
    ):
        conn = db.get_connection()
        try:
            conn.execute(
                """
                INSERT INTO events
                (user_id, course_id, model_name, group_name, score, latency_ms,
                 status_code, endpoint, event_type, cold_start, strategy,
                 cache_hit, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
                """,
                (
                    uid, course_id, model_name, group_name, score, latency_ms,
                    status_code, endpoint, event_type, strategy,
                    None if cache_hit is None else (1 if cache_hit else 0),
                    created_at or _utc(),
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def insert_exposure_batch(
        uid, group_name, model_name, courses, latency_ms, cache_hit,
        created_at, score=0.5
    ):
        conn = db.get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO events
                (user_id, course_id, model_name, group_name, score, latency_ms,
                 event_type, cold_start, strategy, cache_hit, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'recommendation_exposure', 0,
                        'p6_test', ?, ?)
                """,
                [
                    (
                        uid, cid, model_name, group_name, score, latency_ms,
                        1 if cache_hit else 0, created_at,
                    )
                    for cid in courses
                ],
            )
            conn.commit()
        finally:
            conn.close()

    def insert_recommendations(uid, courses, created_at):
        conn = db.get_connection()
        try:
            conn.executemany(
                """
                INSERT INTO recommendations (user_id, course_id, score, created_at)
                VALUES (?, ?, ?, ?)
                """,
                [(uid, cid, 0.5, created_at) for cid in courses],
            )
            conn.commit()
        finally:
            conn.close()

    def insert_feedback(uid, course_id, rating, created_at):
        conn = db.get_connection()
        try:
            conn.execute(
                """
                INSERT INTO feedback (user_id, course_id, rating, comment, created_at)
                VALUES (?, ?, ?, NULL, ?)
                """,
                (uid, course_id, rating, created_at),
            )
            conn.commit()
        finally:
            conn.close()

    try:
        catalog = list(recommender.course_to_idx.keys())
        check("catalogue_non_vide", len(catalog) > 100, len(catalog))

        default_themes = list(THEME_CATALOG.keys())[:3]

        # ==============================================================
        # SCENARIO A — comptes NON participants uniquement
        # ==============================================================
        non_real = [
            ("U_P6_HIST", "historical", False),
            ("U_P6_DEMO", "demo", True),
            ("STU_P6PREP0001", "prepared", False),
        ]

        for uid, atype, is_demo in non_real:
            db.create_user(uid, hash_password("x"), role="student")
            db.set_student_profile(uid, "P6", "NonParticipant", f"{uid.lower()}@example.test")
            db.set_student_consent(uid, True)
            db.set_account_type(uid, atype)
            if is_demo:
                db.set_user_demo(uid, True)

        for i, (uid, _atype, _is_demo) in enumerate(non_real):
            group_name = "A" if i % 2 == 0 else "B"
            model_name = "popularity" if group_name == "A" else "hybrid"
            base = 300 + i * 60

            # Fenetre anterieure (-10 jours) : 2 requetes de 10 items
            for r in range(2):
                batch = catalog[base + r * 10: base + r * 10 + 10]
                insert_exposure_batch(
                    uid, group_name, model_name, batch,
                    latency_ms=3.0 + r, cache_hit=(r == 1),
                    created_at=_utc(timedelta(days=-10, minutes=r)),
                )
                insert_recommendations(
                    uid, batch, _utc(timedelta(days=-10, minutes=r))
                )
            for cid in catalog[base: base + 3]:
                insert_event(
                    uid, "click", course_id=cid, model_name=model_name,
                    group_name=group_name, created_at=_utc(timedelta(days=-10)),
                )
            for k, cid in enumerate(catalog[base + 30: base + 32]):
                insert_feedback(
                    uid, cid, 2, _utc(timedelta(days=-10, minutes=k))
                )

            # Fenetre recente (-1 jour) : 2 requetes de 10 items
            for r in range(2):
                batch = catalog[base + 20 + r * 10: base + 20 + r * 10 + 10]
                insert_exposure_batch(
                    uid, group_name, model_name, batch,
                    latency_ms=3.5 + r, cache_hit=(r == 1),
                    created_at=_utc(timedelta(days=-1, minutes=r)),
                )
            for cid in catalog[base + 20: base + 24]:
                insert_event(
                    uid, "click", course_id=cid, model_name=model_name,
                    group_name=group_name, created_at=_utc(timedelta(days=-1)),
                )
            insert_event(
                uid, "view_time", course_id=catalog[base + 20],
                model_name=model_name, group_name=group_name,
                score=120.0, created_at=_utc(timedelta(days=-1)),
            )
            for k, cid in enumerate(catalog[base + 32: base + 34]):
                insert_feedback(
                    uid, cid, 5, _utc(timedelta(days=-1, minutes=k))
                )

        # Deux versions du Feature Store avec ces seules donnees non reelles.
        fs.refresh_all(note="P6 scenario A - v1 (non participants)")
        for uid, _atype, _is_demo in non_real:
            insert_event(uid, "click", course_id=catalog[0], model_name="hybrid",
                         group_name="B", created_at=_utc())
        fs.refresh_all(note="P6 scenario A - v2 (non participants)")

        conn = db.get_connection()
        try:
            n_snap_real = conn.execute(
                "SELECT COUNT(*) FROM feature_snapshots WHERE scope = 'real'"
            ).fetchone()[0]
            n_snap_all = conn.execute(
                "SELECT COUNT(*) FROM feature_snapshots WHERE scope = 'all'"
            ).fetchone()[0]
            n_events_non_real = conn.execute(
                "SELECT COUNT(*) FROM events WHERE user_id IN (?, ?, ?)",
                tuple(uid for uid, _, _ in non_real),
            ).fetchone()[0]
        finally:
            conn.close()

        check(
            "A_donnees_non_reelles_presentes",
            n_events_non_real > 100 and n_snap_all > 0,
            {"events": n_events_non_real, "snapshots_all": n_snap_all},
        )
        check(
            "A_aucun_snapshot_scope_real",
            n_snap_real == 0,
            {"snapshots_real": n_snap_real},
        )

        ids_a, start_a, quality_a, drift_a, monitoring_a = fetch_stats()

        check(
            "A_aucun_participant_reel",
            ids_a == [] and start_a is None,
            {"ids": ids_a, "campaign_start": start_a},
        )
        check(
            "A_qualite_insuffisante",
            quality_a["status"] == "insufficient"
            and quality_a["label"] == INSUFFICIENT_LABEL
            and quality_a["coverage"] is None
            and quality_a["ild_at_10"] is None
            and quality_a["novelty_at_10"] is None
            and quality_a["click_trap"]["ctr"] is None
            and quality_a["click_trap"]["exposures"] == 0,
            {
                "status": quality_a["status"],
                "label": quality_a["label"],
                "exposures_comptees": quality_a["click_trap"]["exposures"],
            },
        )
        check(
            "A_drifts_insuffisants",
            drift_a["data_drift"]["status"] == "insufficient"
            and drift_a["data_drift"]["label"] == INSUFFICIENT_LABEL
            and drift_a["feature_drift"]["status"] == "insufficient"
            and drift_a["feature_drift"]["label"] == INSUFFICIENT_LABEL
            and drift_a["concept_drift"]["status"] == "insufficient"
            and drift_a["concept_drift"]["label"] == INSUFFICIENT_LABEL,
            {
                k: drift_a[k]["status"]
                for k in ("data_drift", "feature_drift", "concept_drift")
            },
        )
        check(
            "A_monitoring_insuffisant",
            monitoring_a["latency"]["status"] == "insufficient"
            and monitoring_a["cache_hit_rate"]["status"] == "insufficient"
            and monitoring_a["errors"]["status"] == "insufficient"
            and monitoring_a["score_distribution"]["status"] == "insufficient"
            and monitoring_a["interaction_evolution"]["status"] == "insufficient",
            {
                k: monitoring_a[k]["status"]
                for k in (
                    "latency", "cache_hit_rate", "errors",
                    "score_distribution", "interaction_evolution",
                )
            },
        )

        admin_headers = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }

        with TestClient(app, raise_server_exceptions=False) as client:

            r = client.get("/admin/monitoring", headers=admin_headers)
            body_a = r.json() if r.status_code == 200 else {}
            check(
                "A_endpoint_monitoring_donnees_insuffisantes",
                r.status_code == 200
                and body_a.get("status") == "insufficient"
                and body_a.get("label") == INSUFFICIENT_LABEL
                and body_a.get("scope", {}).get("n_participants") == 0,
                {"status_code": r.status_code, "status": body_a.get("status")},
            )

            r = client.get("/admin/drift", headers=admin_headers)
            body_d = r.json() if r.status_code == 200 else {}
            check(
                "A_endpoint_drift_donnees_insuffisantes",
                r.status_code == 200
                and body_d.get("n_participants") == 0
                and body_d["feature_drift"]["status"] == "insufficient",
                {"status_code": r.status_code},
            )

            r = client.get("/admin/quality-metrics", headers=admin_headers)
            body_q = r.json() if r.status_code == 200 else {}
            check(
                "A_endpoint_qualite_donnees_insuffisantes",
                r.status_code == 200
                and body_q.get("status") == "insufficient"
                and body_q.get("label") == INSUFFICIENT_LABEL,
                {"status_code": r.status_code},
            )

            # ==========================================================
            # SCENARIO B — participants REELS actives
            # ==========================================================
            real_specs = [
                ("STU_P6REAL0001", "TN"),
                ("STU_P6REAL0002", "TN"),
                ("STU_P6REAL0003", "TA"),
                ("STU_P6REAL0004", "TA"),
            ]
            assignments = {}

            for uid, cohort in real_specs:
                db.create_user(uid, hash_password("x"), role="student", internal_id=uid)
                db.set_student_profile(uid, "P6", "Participant", f"{uid.lower()}@example.test")
                db.set_student_consent(uid, True)
                db.set_student_themes(uid, default_themes)
                db.set_student_cohort(uid, cohort)
                db.set_account_type(uid, db.ACCOUNT_TYPE_PREPARED)
                db.activate_student_account(uid)
                assignments[uid] = assign_group(uid)

            cohort_groups = {}
            for uid, cohort in real_specs:
                cohort_groups.setdefault(cohort, set()).add(
                    assignments[uid]["group_name"]
                )
            check(
                "B_affectation_equilibree",
                cohort_groups == {"TN": {"A", "B"}, "TA": {"A", "B"}},
                {k: sorted(v) for k, v in cohort_groups.items()},
            )

            # --- Interactions des participants reels ------------------
            for i, (uid, _cohort) in enumerate(real_specs):
                assignment = assignments[uid]
                group_name = assignment["group_name"]
                model_name = assignment["model_name"]
                score = 0.6 if model_name == "popularity" else 0.4
                base = 600 + i * 40

                # Fenetre anterieure (-10 jours)
                for r in range(2):
                    batch = catalog[base + r * 10: base + r * 10 + 10]
                    insert_exposure_batch(
                        uid, group_name, model_name, batch,
                        latency_ms=4.0 + r, cache_hit=(r == 1),
                        created_at=_utc(timedelta(days=-10, minutes=r * 5)),
                        score=score,
                    )
                    insert_recommendations(
                        uid, batch, _utc(timedelta(days=-10, minutes=r * 5))
                    )
                for cid in catalog[base: base + 3]:
                    insert_event(
                        uid, "click", course_id=cid, model_name=model_name,
                        group_name=group_name,
                        created_at=_utc(timedelta(days=-10)),
                    )
                for k, cid in enumerate(catalog[base + 30: base + 32]):
                    insert_feedback(
                        uid, cid, 3, _utc(timedelta(days=-10, minutes=k))
                    )

                # Fenetre recente (-1 jour)
                for r in range(2):
                    batch = catalog[base + 20 + r * 10: base + 20 + r * 10 + 10]
                    insert_exposure_batch(
                        uid, group_name, model_name, batch,
                        latency_ms=4.5 + r, cache_hit=(r == 1),
                        created_at=_utc(timedelta(days=-1, minutes=r * 5)),
                        score=score,
                    )
                for cid in catalog[base + 20: base + 24]:
                    insert_event(
                        uid, "click", course_id=cid, model_name=model_name,
                        group_name=group_name,
                        created_at=_utc(timedelta(days=-1)),
                    )
                for cid in catalog[base + 24: base + 26]:
                    insert_event(
                        uid, "view_time", course_id=cid, model_name=model_name,
                        group_name=group_name, score=150.0,
                        created_at=_utc(timedelta(days=-1)),
                    )
                insert_event(
                    uid, "completion", course_id=catalog[base + 20],
                    model_name=model_name, group_name=group_name,
                    created_at=_utc(timedelta(days=-1)),
                )
                for k, cid in enumerate(catalog[base + 32: base + 34]):
                    insert_feedback(
                        uid, cid, 5, _utc(timedelta(days=-1, minutes=k))
                    )

            # --- Feature drift : 2 versions avec participants reels -----
            v_first = fs.refresh_all(note="P6 scenario B - v1 (reels)")
            for uid, _cohort in real_specs:
                for cid in catalog[900: 905]:
                    insert_event(
                        uid, "click", course_id=cid, model_name="hybrid",
                        group_name="B", created_at=_utc(),
                    )
            v_second = fs.refresh_all(note="P6 scenario B - v2 (reels)")

            check(
                "B_deux_versions_feature_store",
                v_second["version"] == v_first["version"] + 1,
                {"v1": v_first["version"], "v2": v_second["version"]},
            )
            check(
                "B_snapshots_reels_enregistres",
                v_first["snapshots_recorded"] > 0
                and v_second["snapshots_recorded"] > 0
                and fs.ensure_snapshots_for_latest_version() is None,
                {
                    "snapshots_v1": v_first["snapshots_recorded"],
                    "snapshots_v2": v_second["snapshots_recorded"],
                },
            )

            # --- Appels API reels : /recommend (cache_hit) + /themes ----
            recommend_statuses = []
            for uid, _cohort in real_specs:
                student_headers = {
                    "Authorization": f"Bearer {start_session(uid, 'student')}"
                }
                for _ in range(3):
                    rr = client.get(
                        f"/recommend/{uid}?top_k=10", headers=student_headers
                    )
                    recommend_statuses.append(rr.status_code)

            for _ in range(12):
                client.get("/themes")

            check(
                "B_endpoint_recommend_operationnel",
                len(recommend_statuses) == 12
                and all(code == 200 for code in recommend_statuses),
                {"status_codes": recommend_statuses},
            )

            cache_stats = get_cache_stats()
            conn = db.get_connection()
            try:
                api_cache_rows = conn.execute(
                    """
                    SELECT cache_hit, COUNT(*) AS n
                    FROM events
                    WHERE user_id IN (?, ?, ?, ?)
                      AND event_type = 'recommendation_exposure'
                      AND cache_hit IS NOT NULL
                      AND strategy != 'p6_test'
                    GROUP BY cache_hit
                    """,
                    tuple(uid for uid, _ in real_specs),
                ).fetchall()
            finally:
                conn.close()

            api_cache = {row["cache_hit"]: row["n"] for row in api_cache_rows}
            check(
                "B_cache_hit_journalise_par_api",
                api_cache.get(0, 0) > 0
                and api_cache.get(1, 0) > 0
                and cache_stats.get("hits", 0) >= 8,
                {
                    "events_sans_cache_hit": api_cache.get(0, 0),
                    "events_avec_cache_hit": api_cache.get(1, 0),
                    "cache_runtime_hits": cache_stats.get("hits"),
                    "cache_runtime_misses": cache_stats.get("misses"),
                },
            )

            # --- Verification des blocs P6 en scenario B ----------------
            ids_b, start_b, quality_b, drift_b, monitoring_b = fetch_stats()

            check(
                "B_participants_reels_detectes",
                ids_b == sorted(uid for uid, _ in real_specs)
                and start_b is not None,
                {"n_participants": len(ids_b), "campaign_start": start_b},
            )

            check(
                "B_qualite_operationnelle",
                quality_b["status"] == "ok"
                and quality_b["coverage"] is not None
                and quality_b["coverage"] > 0
                and quality_b["ild_at_10"] is not None
                and quality_b["novelty_at_10"] is not None
                and quality_b["discipline_diversity"]["n_fields"] > 0
                and quality_b["click_trap"]["ctr"] is not None
                and quality_b["equity"]["by_cohort"]["TN"]["n_students"] == 2
                and quality_b["equity"]["by_cohort"]["TA"]["n_students"] == 2,
                {
                    "status": quality_b["status"],
                    "coverage": quality_b["coverage"],
                    "ild_at_10": quality_b["ild_at_10"],
                    "novelty_at_10": quality_b["novelty_at_10"],
                    "n_fields": quality_b["discipline_diversity"]["n_fields"],
                    "ctr": quality_b["click_trap"]["ctr"],
                },
            )

            check(
                "B_data_drift_operationnel",
                drift_b["data_drift"]["status"] == "ok"
                and drift_b["data_drift"]["oov_rate"] == 0.0
                and drift_b["data_drift"]["field_tv_distance"] is not None
                and drift_b["data_drift"]["risk"] in ("faible", "modere", "eleve"),
                {
                    "oov_rate": drift_b["data_drift"]["oov_rate"],
                    "field_tv_distance": drift_b["data_drift"]["field_tv_distance"],
                    "risk": drift_b["data_drift"]["risk"],
                    "served_items": drift_b["data_drift"]["served_items"],
                },
            )

            check(
                "B_feature_drift_operationnel",
                drift_b["feature_drift"]["status"] == "ok"
                and drift_b["feature_drift"]["n_features_compared"] >= 5
                and drift_b["feature_drift"]["n_drifted_features"] >= 1
                and drift_b["feature_drift"]["versions_compared"]
                == [v_second["version"], v_first["version"]],
                {
                    "versions_compared": drift_b["feature_drift"]["versions_compared"],
                    "n_features_compared": drift_b["feature_drift"]["n_features_compared"],
                    "n_drifted_features": drift_b["feature_drift"]["n_drifted_features"],
                    "risk": drift_b["feature_drift"]["risk"],
                },
            )

            check(
                "B_concept_drift_operationnel",
                drift_b["concept_drift"]["status"] == "ok"
                and drift_b["concept_drift"]["rating_shift"] == 2.0
                and drift_b["concept_drift"]["risk"] in ("faible", "modere", "eleve"),
                {
                    "rating_shift": drift_b["concept_drift"]["rating_shift"],
                    "ctr_shift": drift_b["concept_drift"]["ctr_shift"],
                    "risk": drift_b["concept_drift"]["risk"],
                    "recent": drift_b["concept_drift"]["recent"],
                    "prior": drift_b["concept_drift"]["prior"],
                },
            )

            lat_rec = monitoring_b["latency"]["recommendation"]
            lat_api = monitoring_b["latency"]["api_recommend"]
            check(
                "B_latence_p50_p95_operationnelle",
                monitoring_b["latency"]["status"] == "ok"
                and lat_rec["status"] == "ok"
                and lat_api["status"] == "ok"
                and lat_rec["p50_ms"] is not None
                and lat_rec["p95_ms"] is not None
                and lat_api["p50_ms"] is not None
                and lat_api["p95_ms"] is not None,
                {
                    "recommendation": {
                        k: lat_rec[k] for k in ("n_requests", "avg_ms", "p50_ms", "p95_ms", "p99_ms")
                    },
                    "api_recommend": {
                        k: lat_api[k] for k in ("n_requests", "avg_ms", "p50_ms", "p95_ms", "p99_ms")
                    },
                },
            )

            check(
                "B_cache_hit_rate_operationnel",
                monitoring_b["cache_hit_rate"]["status"] == "ok"
                and 0.0 < monitoring_b["cache_hit_rate"]["hit_rate"] < 1.0,
                {
                    "n_requests": monitoring_b["cache_hit_rate"]["n_requests"],
                    "hits": monitoring_b["cache_hit_rate"]["hits"],
                    "misses": monitoring_b["cache_hit_rate"]["misses"],
                    "hit_rate": monitoring_b["cache_hit_rate"]["hit_rate"],
                },
            )

            check(
                "B_taux_erreurs_operationnel",
                monitoring_b["errors"]["status"] == "ok"
                and monitoring_b["errors"]["total_requests"] >= 10
                and monitoring_b["errors"]["error_rate"] is not None,
                {
                    k: monitoring_b["errors"][k]
                    for k in ("total_requests", "errors", "error_rate", "server_error_rate")
                },
            )

            scores_b = monitoring_b["score_distribution"]
            check(
                "B_distribution_scores_operationnelle",
                scores_b["status"] == "ok"
                and scores_b["overall"]["n_scores"] >= 10
                and len(scores_b["overall"]["histogram"]) > 0
                and scores_b["by_model"].get("popularity", {}).get("status") == "ok"
                and scores_b["by_model"].get("hybrid", {}).get("status") == "ok",
                {
                    "n_scores": scores_b["overall"]["n_scores"],
                    "mean": scores_b["overall"]["mean"],
                    "median": scores_b["overall"]["median"],
                    "models": list(scores_b["by_model"].keys()),
                },
            )

            evolution_b = monitoring_b["interaction_evolution"]
            check(
                "B_evolution_interactions_operationnelle",
                evolution_b["status"] == "ok"
                and evolution_b["n_days"] >= 2
                and evolution_b["total_events"] > 0,
                {
                    "n_days": evolution_b["n_days"],
                    "total_events": evolution_b["total_events"],
                    "event_volume": evolution_b["event_volume"],
                },
            )

            # --- Exclusion des non participants en scenario B -----------
            conn = db.get_connection()
            try:
                real_exposures = conn.execute(
                    """
                    SELECT COUNT(*) FROM events
                    WHERE event_type = 'recommendation_exposure'
                      AND user_id IN (?, ?, ?, ?)
                    """,
                    tuple(uid for uid, _ in real_specs),
                ).fetchone()[0]
                all_exposures = conn.execute(
                    """
                    SELECT COUNT(*) FROM events
                    WHERE event_type = 'recommendation_exposure'
                    """
                ).fetchone()[0]
            finally:
                conn.close()

            check(
                "B_exclusion_non_participants",
                quality_b["click_trap"]["exposures"] == real_exposures
                and real_exposures < all_exposures,
                {
                    "expositions_reelles": real_exposures,
                    "expositions_totales": all_exposures,
                    "expositions_comptees": quality_b["click_trap"]["exposures"],
                },
            )

            # --- Endpoints admin en scenario B --------------------------
            r = client.get("/admin/monitoring", headers=admin_headers)
            body_b = r.json() if r.status_code == 200 else {}
            check(
                "B_endpoint_monitoring_operationnel",
                r.status_code == 200
                and body_b.get("status") == "ok"
                and body_b.get("scope", {}).get("n_participants") == 4
                and all(
                    value == "ok"
                    for value in body_b.get("blocks_status", {}).values()
                ),
                {
                    "status_code": r.status_code,
                    "status": body_b.get("status"),
                    "blocks_status": body_b.get("blocks_status"),
                },
            )

            r = client.get("/admin/drift", headers=admin_headers)
            body_d = r.json() if r.status_code == 200 else {}
            check(
                "B_endpoint_drift_operationnel",
                r.status_code == 200
                and body_d.get("n_participants") == 4
                and all(
                    body_d[key]["status"] == "ok"
                    for key in ("data_drift", "feature_drift", "concept_drift")
                ),
                {"status_code": r.status_code},
            )

            r = client.get("/admin/quality-metrics", headers=admin_headers)
            body_q = r.json() if r.status_code == 200 else {}
            check(
                "B_endpoint_qualite_operationnel",
                r.status_code == 200 and body_q.get("status") == "ok",
                {"status_code": r.status_code, "status": body_q.get("status")},
            )

            # --- Securite : acces admin exige un jeton ------------------
            r = client.get("/admin/monitoring")
            check(
                "securite_monitoring_sans_jeton_refuse",
                r.status_code in (401, 403),
                {"status_code": r.status_code},
            )

        results = {
            "generated_at": _utc(),
            "isolated_db": iso_db.name,
            "checks": checks,
            "all_ok": all(item["ok"] for item in checks),
            "scenario_a_summary": {
                "non_real_accounts": [uid for uid, _, _ in non_real],
                "quality_status": quality_a["status"],
                "quality_label": quality_a["label"],
                "drift_statuses": {
                    k: drift_a[k]["status"]
                    for k in ("data_drift", "feature_drift", "concept_drift")
                },
                "monitoring_statuses": {
                    k: monitoring_a[k]["status"]
                    for k in (
                        "latency", "cache_hit_rate", "errors",
                        "score_distribution", "interaction_evolution",
                    )
                },
            },
            "scenario_b_summary": {
                "real_participants": ids_b,
                "campaign_start": start_b,
                "quality": {
                    "status": quality_b["status"],
                    "coverage": quality_b["coverage"],
                    "ild_at_10": quality_b["ild_at_10"],
                    "novelty_at_10": quality_b["novelty_at_10"],
                    "n_fields": quality_b["discipline_diversity"]["n_fields"],
                },
                "data_drift": {
                    k: drift_b["data_drift"][k]
                    for k in ("status", "oov_rate", "field_tv_distance", "risk")
                },
                "feature_drift": {
                    k: drift_b["feature_drift"][k]
                    for k in (
                        "status", "versions_compared", "n_features_compared",
                        "n_drifted_features", "risk",
                    )
                },
                "concept_drift": {
                    k: drift_b["concept_drift"][k]
                    for k in ("status", "rating_shift", "ctr_shift", "risk")
                },
                "latency": {
                    "status": monitoring_b["latency"]["status"],
                    "recommendation": {
                        k: lat_rec[k] for k in ("n_requests", "avg_ms", "p50_ms", "p95_ms")
                    },
                    "api_recommend": {
                        k: lat_api[k] for k in ("n_requests", "avg_ms", "p50_ms", "p95_ms")
                    },
                },
                "cache_hit_rate": {
                    k: monitoring_b["cache_hit_rate"][k]
                    for k in ("status", "n_requests", "hits", "misses", "hit_rate")
                },
                "errors": {
                    k: monitoring_b["errors"][k]
                    for k in (
                        "status", "total_requests", "errors",
                        "error_rate", "server_error_rate",
                    )
                },
                "score_distribution": {
                    "status": scores_b["status"],
                    "n_scores": scores_b["overall"]["n_scores"],
                    "mean": scores_b["overall"]["mean"],
                    "median": scores_b["overall"]["median"],
                    "histogram_bins": len(scores_b["overall"]["histogram"]),
                },
                "interaction_evolution": {
                    "status": evolution_b["status"],
                    "n_days": evolution_b["n_days"],
                    "total_events": evolution_b["total_events"],
                },
                "endpoint_monitoring_status": body_b.get("status"),
                "endpoint_blocks_status": body_b.get("blocks_status"),
            },
        }

        RESULTS_PATH.write_text(
            json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        failed = [item for item in checks if not item["ok"]]
        print(
            f"\n{len(checks) - len(failed)}/{len(checks)} controles OK — "
            f"resultats : {RESULTS_PATH}"
        )
        if failed:
            print("Controles en echec :")
            for item in failed:
                print(" -", item["name"], item["detail"])
            sys.exit(1)

    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
