"""P8 - Donnees du dashboard administrateur final (lecture seule).

Consolide en une seule structure les indicateurs exiges pour le dashboard
final, en separant strictement les populations de comptes :

  * `real`       : participants reels actives (account_type='real', non demo) ;
  * `prepared`   : comptes prepares en attente d'activation ;
  * `historical` : comptes historiques MOOCCubeX (hors campagne) ;
  * `demo`       : comptes de demonstration (is_demo=1 / account_type='demo').

Aucune ecriture, aucun reentrainement, aucune donnee artificielle. Les
indicateurs A/B portent UNIQUEMENT sur les participants reels de la version
d'experience courante (`CURRENT_EXPERIMENT_VERSION`). Lorsque les donnees
reelles sont insuffisantes, les blocs renvoient `status = "insufficient"` et
`label = "Données insuffisantes"`.
"""

import csv
import json
import math
import time
from collections import Counter
from pathlib import Path

from app.database.db import (
    get_connection,
    get_demo_user_ids,
    get_real_participant_ids,
    get_campaign_start,
    CURRENT_EXPERIMENT_VERSION
)
from app.services.analytics import (
    INSUFFICIENT_LABEL,
    compute_quality_metrics,
    compute_drift_metrics,
    compute_monitoring_metrics
)
from app.services.experiment import (
    compute_ab_test,
    STATISTICAL_UNIT_LABEL,
    STATISTICAL_METRIC_LABEL,
    SAMPLE_LIMITS
)
from app.services import feature_store as feature_store_service
from app.services import model_registry
from app.services import pedagogy
from app.services.recommender import (
    GROUP_MODEL_MAP,
    MODEL_LABELS
)


BASE_DIR = Path(__file__).resolve().parents[3]

MODEL_COMPARISON_PATH = (
    BASE_DIR / "data" / "processed" / "comparison_validation_common.csv"
)
OFFLINE_ABLATION_PATH = (
    BASE_DIR / "reports" / "final" / "phase2_ablation_models.csv"
)
ETL_REPORT_PATH = BASE_DIR / "data" / "processed" / "etl_report.json"

RECRUITMENT_TARGET_STUDENTS = (20, 30)
RECRUITMENT_TARGET_INTERACTIONS = (150, 250)
INTERACTION_EVENT_TYPES = ("click", "view_time", "completion", "feedback")

ACCOUNT_TYPE_LABELS = {
    "real": "Participants réels (activés + consentement)",
    "prepared": "Comptes préparés (en attente d'activation)",
    "historical": "Comptes historiques MOOCCubeX (hors campagne)",
    "demo": "Comptes de démonstration (exclus des résultats réels)",
}
ACCOUNT_TYPE_ORDER = ("real", "prepared", "historical", "demo")

FOLD_IN_STRATEGIES = {"mf_foldin", "mf_foldin_tfidf"}
CATEGORY_LABELS = {
    "warm_start": "Warm-start (profil MF existant)",
    "fold_in": "Fold-in MF (cold-start avec interactions)",
    "cold_start": "Cold-start (thématique / popularité)",
}
STRATEGY_LABELS = {
    "mf": "MF (profil chaud)",
    "mf_tfidf": "MF + contenu TF-IDF (profil chaud)",
    "mf_foldin": "Fold-in MF",
    "mf_foldin_tfidf": "Fold-in MF + TF-IDF",
    "tfidf_themes": "TF-IDF thématique (cold-start)",
    "popularity": "Popularité (cold-start / témoin)",
}


def _in_clause(user_ids, column="user_id"):

    ids = sorted(set(user_ids or ()))

    if not ids:
        return "1 = 0", []

    placeholders = ",".join("?" for _ in ids)
    return f"{column} IN ({placeholders})", ids


def _classify_account(row):
    account_type = row["account_type"] or "historical"

    if row["is_demo"] or account_type == "demo":
        return "demo"

    if account_type in ("real", "prepared", "historical"):
        return account_type

    return "historical"


def _target_progress(value, bounds):
    low, high = bounds

    if value >= high:
        return "atteint"
    if value >= low:
        return "plage_cible"
    return "insuffisant"


def _strategy_category(strategy, cold_start):
    if strategy in FOLD_IN_STRATEGIES:
        return "fold_in"
    if not cold_start:
        return "warm_start"
    return "cold_start"


def _strategy_block(exposures):
    """Repartition strategies / cold-start / warm-start / fold-in."""

    n = len(exposures)

    if n == 0:
        return {
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucune exposition journalisée pour les participants réels "
                "de la version courante."
            ),
            "n_exposures": 0,
            "n_students": 0,
            "categories": {
                key: {
                    "label": CATEGORY_LABELS[key],
                    "exposures": 0,
                    "share": 0.0,
                    "students": 0
                }
                for key in CATEGORY_LABELS
            },
            "strategies": [],
            "models": []
        }

    cat_exposures = Counter()
    cat_students = {key: set() for key in CATEGORY_LABELS}
    strategy_exposures = Counter()
    strategy_students = {}
    model_exposures = Counter()
    model_students = {}
    all_students = set()

    for row in exposures:

        user_id = row["user_id"]
        strategy = row["strategy"]
        cold_start = bool(row["cold_start"])
        model_name = row["model_name"]

        category = _strategy_category(strategy, cold_start)

        cat_exposures[category] += 1
        cat_students[category].add(user_id)
        all_students.add(user_id)

        strategy_key = strategy or "non_renseignee"
        strategy_exposures[strategy_key] += 1
        strategy_students.setdefault(strategy_key, set()).add(user_id)

        model_key = model_name or "non_renseigne"
        model_exposures[model_key] += 1
        model_students.setdefault(model_key, set()).add(user_id)

    return {
        "status": "ok",
        "label": None,
        "reason": None,
        "n_exposures": n,
        "n_students": len(all_students),
        "categories": {
            key: {
                "label": CATEGORY_LABELS[key],
                "exposures": cat_exposures.get(key, 0),
                "share": round(cat_exposures.get(key, 0) / n, 4),
                "students": len(cat_students[key])
            }
            for key in CATEGORY_LABELS
        },
        "strategies": [
            {
                "strategy": key,
                "label": STRATEGY_LABELS.get(
                    key, "Non renseignée (événement historique)"
                    if key == "non_renseignee" else key
                ),
                "exposures": count,
                "students": len(strategy_students.get(key, ()))
            }
            for key, count in strategy_exposures.most_common()
        ],
        "models": [
            {
                "model": key,
                "label": MODEL_LABELS.get(key, key),
                "exposures": count,
                "students": len(model_students.get(key, ()))
            }
            for key, count in model_exposures.most_common()
        ]
    }


def _normalized_entropy(counts):
    total = sum(counts)

    if total <= 0 or len(counts) <= 1:
        return 0.0

    probs = [c / total for c in counts if c > 0]
    raw = -sum(p * math.log(p) for p in probs)

    return round(raw / math.log(len(counts)), 4)


def _field_of(recommender, course_id):
    info = recommender.metadata.get(course_id) or {}
    field = info.get("field")

    if not isinstance(field, str) or not field.strip():
        return "Non renseigné"

    return field


def _language_of(recommender, course_id):
    info = recommender.metadata.get(course_id) or {}
    return pedagogy.content_language(info.get("name"))


def _diversity_block(
    exposures,
    recommendation_rows,
    recommender,
    group_students
):
    """Diversite, couverture et exposition linguistique d'un groupe."""

    base = {
        "n_students": group_students,
        "n_exposures": len(exposures),
        "distinct_exposed_courses": 0,
        "exposed_language": {},
        "exposed_n_fields": 0,
        "exposed_discipline_entropy": None,
        "served_users": 0,
        "ild_at_10": None,
        "novelty_at_10": None,
        "distinct_recommended_courses": 0,
        "coverage_rankable": None,
        "coverage_eligible_rankable": None
    }

    if not exposures and not recommendation_rows:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucune exposition ni recommandation servie aux participants "
                "réels de ce groupe."
            )
        }

    # --- Exposition linguistique des cours exposes --------------------
    exp_lang_counter = Counter()
    exp_field_counter = Counter()
    exposed_courses = set()

    for row in exposures:
        course_id = row["course_id"]

        if not course_id:
            continue

        exposed_courses.add(course_id)
        exp_lang_counter[_language_of(recommender, course_id)] += 1
        exp_field_counter[_field_of(recommender, course_id)] += 1

    total_exp_lang = sum(exp_lang_counter.values())
    exposed_language = {
        lang: {
            "exposures": count,
            "share": round(count / total_exp_lang, 4) if total_exp_lang else 0.0
        }
        for lang, count in exp_lang_counter.most_common()
    }

    # --- Listes recommandees par utilisateur (ILD / Novelty) ----------
    by_user = {}

    for row in recommendation_rows:
        by_user.setdefault(row["user_id"], []).append(
            (row["last_seen"], row["course_id"])
        )

    served = {}

    for user_id, items in by_user.items():
        items.sort(key=lambda pair: (pair[0] or ""), reverse=True)
        served[user_id] = [cid for _, cid in items[:10]]

    recommended_courses = {
        row["course_id"] for row in recommendation_rows if row["course_id"]
    }
    mapped_courses = {
        cid for cid in recommended_courses
        if cid in recommender.course_to_idx
    }

    rankable_size = len(recommender.course_to_idx)
    eligible_rankable_size = len(recommender.eligible_rankable_ids)

    min_pop = min(
        (v for v in recommender.popularity_scores.values() if v > 0),
        default=1e-6
    )

    ild_values = []
    novelty_values = []

    for items in served.values():

        if len(items) < 2:
            continue

        ild_values.append(recommender.intra_list_diversity(items))

        for cid in items:
            p = recommender.popularity_scores.get(cid, min_pop)
            p = min(max(p, 1e-6), 1.0)
            novelty_values.append(-math.log2(p))

    rec_field_counter = Counter(
        _field_of(recommender, cid) for cid in recommended_courses
    )

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "distinct_exposed_courses": len(exposed_courses),
        "exposed_language": exposed_language,
        "exposed_n_fields": len(exp_field_counter),
        "exposed_discipline_entropy": (
            _normalized_entropy(list(exp_field_counter.values()))
            if exp_field_counter else None
        ),
        "served_users": len(served),
        "ild_at_10": (
            round(sum(ild_values) / len(ild_values), 4)
            if ild_values else None
        ),
        "novelty_at_10": (
            round(sum(novelty_values) / len(novelty_values), 4)
            if novelty_values else None
        ),
        "distinct_recommended_courses": len(recommended_courses),
        "coverage_rankable": (
            round(len(mapped_courses) / rankable_size, 4)
            if rankable_size else None
        ),
        "coverage_eligible_rankable": (
            round(
                len(mapped_courses & set(recommender.eligible_rankable_ids))
                / eligible_rankable_size,
                4
            )
            if eligible_rankable_size else None
        ),
        "recommended_discipline_entropy": (
            _normalized_entropy(list(rec_field_counter.values()))
            if rec_field_counter else None
        )
    }


def _top_courses_texts(recommender, counts, limit=5):
    """Top cours avec identifiant accompagne du titre FR et du titre original."""

    rows = []

    for course_id, count in counts.most_common(limit):
        info = recommender.metadata.get(course_id) or {}
        rows.append({
            "course_id": course_id,
            "course_name": recommender.course_display_name(course_id),
            "course_name_original": recommender.course_original_name(course_id),
            "name_original": info.get("name"),
            "content_language": _language_of(recommender, course_id),
            "count": count
        })

    return rows


def _load_model_comparison():

    if not MODEL_COMPARISON_PATH.exists():
        return {
            "status": "unavailable",
            "label": INSUFFICIENT_LABEL,
            "reason": "Fichier de comparaison hors ligne indisponible.",
            "source": MODEL_COMPARISON_PATH.name,
            "models": []
        }

    models = []

    with open(MODEL_COMPARISON_PATH, encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            try:
                models.append({
                    "model": row.get("Modèle"),
                    "precision_at_10": round(float(row.get("Precision@10", 0)), 4),
                    "recall_at_10": round(float(row.get("Recall@10", 0)), 4),
                    "ndcg_at_10": round(float(row.get("NDCG@10", 0)), 4)
                })
            except (TypeError, ValueError):
                continue

    return {
        "status": "ok" if models else "unavailable",
        "label": None if models else INSUFFICIENT_LABEL,
        "reason": None if models else "Aucune métrique hors ligne lisible.",
        "source": MODEL_COMPARISON_PATH.name,
        "metric": "validation_holdout",
        "k": 10,
        "models": models
    }


def _load_offline_study():

    if not OFFLINE_ABLATION_PATH.exists():
        return {
            "status": "unavailable",
            "label": INSUFFICIENT_LABEL,
            "reason": "Fichier d'étude d'ablation hors ligne indisponible.",
            "source": OFFLINE_ABLATION_PATH.name,
            "models": []
        }

    def _num(row, key):
        try:
            return round(float(row.get(key)), 4)
        except (TypeError, ValueError):
            return None

    models = []

    with open(OFFLINE_ABLATION_PATH, encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            models.append({
                "model": row.get("Modele"),
                "precision": {k: _num(row, f"Precision@{k}") for k in (5, 10, 20)},
                "recall": {k: _num(row, f"Recall@{k}") for k in (5, 10, 20)},
                "ndcg": {k: _num(row, f"NDCG@{k}") for k in (5, 10, 20)},
                "hr": {k: _num(row, f"HR@{k}") for k in (5, 10, 20)},
                "mrr": {k: _num(row, f"MRR@{k}") for k in (5, 10, 20)},
                "ild_at_10": _num(row, "ILD@10"),
                "coverage_at_10": _num(row, "Coverage@10"),
                "novelty_at_10": _num(row, "Novelty@10"),
                "inference_ms_per_user": _num(
                    row, "Temps_inference_ms_par_user"
                )
            })

    return {
        "status": "ok" if models else "unavailable",
        "label": None if models else INSUFFICIENT_LABEL,
        "reason": None if models else "Aucune métrique d'ablation lisible.",
        "source": OFFLINE_ABLATION_PATH.name,
        "k_values": [5, 10, 20],
        "models": models
    }


def compute_final_dashboard(recommender):

    experiment_version = CURRENT_EXPERIMENT_VERSION

    conn = get_connection()

    try:
        cursor = conn.cursor()

        demo_ids = get_demo_user_ids()
        real_ids = get_real_participant_ids()
        campaign_start = get_campaign_start()

        # ==============================================================
        # 1. POPULATIONS (separation stricte des types de comptes)
        # ==============================================================

        student_rows = cursor.execute(
            """
            SELECT
                u.user_id,
                u.is_demo,
                COALESCE(s.account_type, 'historical') AS account_type,
                s.first_name,
                s.last_name,
                s.email,
                s.activated_at,
                COALESCE(s.consent, 0) AS consent,
                COALESCE(s.cohort, a.cohort) AS cohort,
                a.group_name,
                a.model_name,
                a.experiment_version,
                a.assigned_at
            FROM users u
            LEFT JOIN students s ON s.user_id = u.user_id
            LEFT JOIN ab_assignments a ON a.user_id = u.user_id
            WHERE u.role = 'student'
            """
        ).fetchall()

        def _count_by_user(sql, params=()):
            return {
                row["user_id"]: row["n"]
                for row in cursor.execute(sql, params).fetchall()
            }

        recommendations_by_user = _count_by_user(
            "SELECT user_id, COUNT(*) AS n FROM recommendations GROUP BY user_id"
        )
        feedback_by_user = _count_by_user(
            "SELECT user_id, COUNT(*) AS n FROM feedback GROUP BY user_id"
        )
        events_by_user = _count_by_user(
            "SELECT user_id, COUNT(*) AS n FROM events "
            "WHERE user_id IS NOT NULL GROUP BY user_id"
        )

        interaction_placeholders = ",".join(
            "?" for _ in INTERACTION_EVENT_TYPES
        )
        interactions_by_user = _count_by_user(
            f"""
            SELECT user_id, COUNT(*) AS n FROM events
            WHERE user_id IS NOT NULL
              AND event_type IN ({interaction_placeholders})
            GROUP BY user_id
            """,
            tuple(INTERACTION_EVENT_TYPES)
        )

        classified = []

        for row in student_rows:
            user_id = row["user_id"]
            item = {
                "user_id": user_id,
                "population": _classify_account(row),
                "is_demo": bool(row["is_demo"]),
                "account_type": row["account_type"],
                "first_name": row["first_name"],
                "last_name": row["last_name"],
                "email": row["email"],
                "activated_at": row["activated_at"],
                "consent": bool(row["consent"]),
                "cohort": row["cohort"],
                "group": row["group_name"],
                "model_name": row["model_name"],
                "experiment_version": row["experiment_version"],
                "assigned_at": row["assigned_at"],
                "recommendations_count": recommendations_by_user.get(user_id, 0),
                "feedback_count": feedback_by_user.get(user_id, 0),
                "events_count": events_by_user.get(user_id, 0),
                "interaction_count": interactions_by_user.get(user_id, 0)
            }
            classified.append(item)

        population_acc = {
            key: {
                "account_type": key,
                "label": ACCOUNT_TYPE_LABELS[key],
                "n_accounts": 0,
                "n_current_version_assignments": 0,
                "n_active": 0,
                "n_with_consent": 0,
                "n_with_recommendations": 0,
                "n_with_feedback": 0,
                "recommendations_count": 0,
                "feedback_count": 0,
                "events_count": 0,
                "interactions_count": 0,
                "included_in_ab_report": key == "real"
            }
            for key in ACCOUNT_TYPE_ORDER
        }

        for item in classified:

            acc = population_acc[item["population"]]
            acc["n_accounts"] += 1

            if item["experiment_version"] == experiment_version:
                acc["n_current_version_assignments"] += 1

            if item["interaction_count"] > 0:
                acc["n_active"] += 1

            if item["consent"]:
                acc["n_with_consent"] += 1

            if item["recommendations_count"] > 0:
                acc["n_with_recommendations"] += 1

            if item["feedback_count"] > 0:
                acc["n_with_feedback"] += 1

            acc["recommendations_count"] += item["recommendations_count"]
            acc["feedback_count"] += item["feedback_count"]
            acc["events_count"] += item["events_count"]
            acc["interactions_count"] += item["interaction_count"]

        populations = {
            "rows": [population_acc[key] for key in ACCOUNT_TYPE_ORDER],
            "total_student_accounts": len(classified),
            "separation_note": (
                "Les comptes réels, préparés, historiques et de démonstration "
                "sont comptés séparément. Seuls les comptes réels "
                "(account_type='real', non démo) entrent dans le rapport A/B "
                "et les conclusions scientifiques."
            )
        }

        # ==============================================================
        # 2. PARTICIPANTS REELS DE LA VERSION COURANTE + MATRICE
        # ==============================================================

        group_model_theory = dict(GROUP_MODEL_MAP)

        real_current = [
            item for item in classified
            if item["population"] == "real"
            and item["experiment_version"] == experiment_version
        ]

        prepared_current = [
            item for item in classified
            if item["population"] == "prepared"
            and item["experiment_version"] == experiment_version
        ]

        demo_current = [
            item for item in classified
            if item["population"] == "demo"
            and item["experiment_version"] == experiment_version
        ]

        def _cohort_key(value):
            return value if value in ("TN", "TA") else "non_renseigne"

        def _empty_matrix():
            return {
                cohort: {"A": 0, "B": 0}
                for cohort in ("TN", "TA", "non_renseigne")
            }

        matrix_real = _empty_matrix()
        matrix_prepared = _empty_matrix()

        for item in real_current:
            if item["group"] in ("A", "B"):
                matrix_real[_cohort_key(item["cohort"])][item["group"]] += 1

        for item in prepared_current:
            if item["group"] in ("A", "B"):
                matrix_prepared[_cohort_key(item["cohort"])][item["group"]] += 1

        participants = []
        consistent = 0
        model_counts = Counter()

        for item in sorted(
            real_current, key=lambda x: (x["assigned_at"] or ""), reverse=True
        ):
            expected_model = group_model_theory.get(item["group"])
            model_consistent = item["model_name"] == expected_model

            if model_consistent:
                consistent += 1

            model_counts[item["model_name"] or "non_renseigne"] += 1

            participants.append({
                "user_id": item["user_id"],
                "first_name": item["first_name"],
                "last_name": item["last_name"],
                "group": item["group"],
                "model": item["model_name"],
                "model_attributed": item["model_name"],
                "model_label": MODEL_LABELS.get(
                    item["model_name"], item["model_name"]
                ),
                "expected_model": expected_model,
                "model_consistent": model_consistent,
                "cohort": item["cohort"],
                "account_type": item["account_type"],
                "activated_at": item["activated_at"],
                "assigned_at": item["assigned_at"],
                "recommendations_count": item["recommendations_count"],
                "feedback_count": item["feedback_count"],
                "interaction_count": item["interaction_count"]
            })

        total_real_current = len(real_current)
        by_group_real = {
            "A": sum(1 for item in real_current if item["group"] == "A"),
            "B": sum(1 for item in real_current if item["group"] == "B")
        }
        by_cohort_real = {
            "TN": sum(1 for item in real_current if _cohort_key(item["cohort"]) == "TN"),
            "TA": sum(1 for item in real_current if _cohort_key(item["cohort"]) == "TA"),
            "non_renseigne": sum(
                1 for item in real_current
                if _cohort_key(item["cohort"]) == "non_renseigne"
            )
        }

        assignments = {
            "theoretical_group_models": {
                group: {
                    "model": model,
                    "label": MODEL_LABELS.get(model, model)
                }
                for group, model in group_model_theory.items()
            },
            "model_counts": [
                {
                    "model": model,
                    "label": MODEL_LABELS.get(model, model),
                    "students": count
                }
                for model, count in model_counts.most_common()
            ],
            "model_consistency": {
                "consistent": consistent,
                "inconsistent": total_real_current - consistent,
                "rate": (
                    round(consistent / total_real_current * 100, 2)
                    if total_real_current else 0
                )
            },
            "students": participants
        }

        # ==============================================================
        # 3. EVENEMENTS / STRATEGIES / EQUITE (participants reels courants)
        # ==============================================================

        real_current_ids = {item["user_id"] for item in real_current}
        exposure_in_sql, exposure_params = _in_clause(
            real_current_ids, column="e.user_id"
        )
        feedback_in_sql, feedback_params = _in_clause(
            real_current_ids, column="f.user_id"
        )
        recommendation_in_sql, recommendation_params = _in_clause(
            real_current_ids, column="r.user_id"
        )

        exposures = cursor.execute(
            f"""
            SELECT
                e.user_id,
                e.course_id,
                e.model_name,
                e.strategy,
                e.cold_start,
                a.group_name AS assigned_group,
                a.cohort
            FROM events e
            JOIN ab_assignments a ON a.user_id = e.user_id
            WHERE e.event_type = 'recommendation_exposure'
              AND a.experiment_version = ?
              AND {exposure_in_sql}
            """,
            (experiment_version, *exposure_params)
        ).fetchall() if real_current_ids else []

        interactions_by_type = {
            event_type: 0 for event_type in INTERACTION_EVENT_TYPES
        }

        if real_current_ids:
            rows = cursor.execute(
                f"""
                SELECT e.event_type AS event_type, COUNT(*) AS n
                FROM events e
                JOIN ab_assignments a ON a.user_id = e.user_id
                WHERE a.experiment_version = ?
                  AND e.event_type IN ({interaction_placeholders})
                  AND {exposure_in_sql}
                GROUP BY e.event_type
                """,
                (experiment_version, *INTERACTION_EVENT_TYPES, *exposure_params)
            ).fetchall()

            for row in rows:
                interactions_by_type[row["event_type"]] = row["n"]

        interactions_total = sum(interactions_by_type.values())

        feedback_rows = cursor.execute(
            f"""
            SELECT f.user_id, f.rating, a.group_name AS "group", a.cohort
            FROM feedback f
            JOIN ab_assignments a ON a.user_id = f.user_id
            WHERE a.experiment_version = ?
              AND f.rating IS NOT NULL
              AND {feedback_in_sql}
            """,
            (experiment_version, *feedback_params)
        ).fetchall() if real_current_ids else []

        recommendation_rows = cursor.execute(
            f"""
            SELECT r.user_id, r.course_id, a.group_name,
                   MAX(r.created_at) AS last_seen
            FROM recommendations r
            JOIN ab_assignments a ON a.user_id = r.user_id
            WHERE a.experiment_version = ?
              AND {recommendation_in_sql}
            GROUP BY r.user_id, r.course_id, a.group_name
            """,
            (experiment_version, *recommendation_params)
        ).fetchall() if real_current_ids else []

        # --- Strategies / cold-start / warm-start / fold-in -----------
        by_group_exposures = {
            "A": [row for row in exposures if row["assigned_group"] == "A"],
            "B": [row for row in exposures if row["assigned_group"] == "B"]
        }

        strategy_usage = {
            "scope": "participants_reels_version_courante",
            "experiment_version": experiment_version,
            "overall": _strategy_block(exposures),
            "by_group": {
                group: _strategy_block(items)
                for group, items in by_group_exposures.items()
            }
        }

        # --- Equite TN / TA par groupe --------------------------------
        equity_cells = {}

        for cohort in ("TN", "TA", "non_renseigne"):
            equity_cells[cohort] = {}

            for group in ("A", "B"):
                students = [
                    item for item in real_current
                    if _cohort_key(item["cohort"]) == cohort
                    and item["group"] == group
                ]
                student_ids = {item["user_id"] for item in students}
                ratings = [
                    row["rating"] for row in feedback_rows
                    if row["group"] == group
                    and _cohort_key(row["cohort"]) == cohort
                    and row["user_id"] in student_ids
                ]
                n_interactions = sum(
                    item["interaction_count"] for item in students
                )

                equity_cells[cohort][group] = {
                    "n_students": len(students),
                    "n_ratings": len(ratings),
                    "n_students_with_feedback": len({
                        row["user_id"] for row in feedback_rows
                        if row["group"] == group
                        and _cohort_key(row["cohort"]) == cohort
                        and row["user_id"] in student_ids
                    }),
                    "interactions": n_interactions,
                    "avg_rating": (
                        round(sum(ratings) / len(ratings), 2)
                        if ratings else None
                    )
                }

        equity = {
            "scope": "participants_reels_version_courante",
            "experiment_version": experiment_version,
            "status": "ok" if real_current_ids else "insufficient",
            "label": None if real_current_ids else INSUFFICIENT_LABEL,
            "reason": (
                None if real_current_ids else
                "Aucun participant réel dans la version courante : "
                "équité TN/TA non calculable."
            ),
            "cohorts": equity_cells
        }

        # --- Diversite & exposition linguistique par groupe -----------
        diversity_by_group = {}

        for group in ("A", "B"):
            group_students = sum(
                1 for item in real_current if item["group"] == group
            )
            group_recs = [
                row for row in recommendation_rows
                if row["group_name"] == group
            ]
            block = _diversity_block(
                by_group_exposures[group],
                group_recs,
                recommender,
                group_students
            )

            course_counts = Counter(
                row["course_id"] for row in group_recs if row["course_id"]
            )
            block["top_courses"] = _top_courses_texts(
                recommender, course_counts
            )

            diversity_by_group[group] = block

        # Langue d'exposition globale (tous groupes confondus)
        global_course_counts = Counter(
            row["course_id"] for row in recommendation_rows if row["course_id"]
        )
        global_lang_counter = Counter()

        for row in exposures:
            if row["course_id"]:
                global_lang_counter[_language_of(recommender, row["course_id"])] += 1

        total_global_lang = sum(global_lang_counter.values())

        diversity_language = {
            "scope": "participants_reels_version_courante",
            "experiment_version": experiment_version,
            "status": "ok" if real_current_ids else "insufficient",
            "label": None if real_current_ids else INSUFFICIENT_LABEL,
            "reason": (
                None if real_current_ids else
                "Aucun participant réel dans la version courante : "
                "diversité et exposition linguistique non calculables."
            ),
            "by_group": diversity_by_group,
            "overall": {
                "n_real_participants": total_real_current,
                "n_exposures": len(exposures),
                "exposed_language": {
                    lang: {
                        "exposures": count,
                        "share": (
                            round(count / total_global_lang, 4)
                            if total_global_lang else 0.0
                        )
                    }
                    for lang, count in global_lang_counter.most_common()
                },
                "top_courses": _top_courses_texts(
                    recommender, global_course_counts
                ),
                "top_courses_note": (
                    "Chaque identifiant de cours est accompagné du titre "
                    "français et du titre original chinois."
                )
            }
        }

        quality = compute_quality_metrics(cursor, recommender, real_ids)
        drift = compute_drift_metrics(cursor, recommender, real_ids)
        monitoring = compute_monitoring_metrics(
            cursor, real_ids, campaign_start
        )

        # ==============================================================
        # 4. RAPPORT A/B (participants reels de la version courante)
        # ==============================================================

        ab_test = compute_ab_test(experiment_version=experiment_version)
        ab_real = ab_test["real"]
        ab_groups = ab_real["groups"]

        # ==============================================================
        # 4 bis. BLOC DEMONSTRATION (descriptif, JAMAIS scientifique)
        # ==============================================================

        demo_current_ids = {item["user_id"] for item in demo_current}
        demo_matrix = _empty_matrix()
        for item in demo_current:
            if item["group"] in ("A", "B"):
                demo_matrix[_cohort_key(item["cohort"])][item["group"]] += 1

        demo_exposures = []
        demo_events_cells = {}
        demo_feedback_rows = []

        if demo_current_ids:
            demo_exposure_sql, demo_exposure_params = _in_clause(
                demo_current_ids, column="e.user_id"
            )
            demo_exposures = cursor.execute(
                f"""
                SELECT
                    e.user_id,
                    e.course_id,
                    e.model_name,
                    e.strategy,
                    e.cold_start,
                    a.group_name AS assigned_group,
                    a.cohort
                FROM events e
                JOIN ab_assignments a ON a.user_id = e.user_id
                WHERE e.event_type = 'recommendation_exposure'
                  AND a.experiment_version = ?
                  AND {demo_exposure_sql}
                """,
                (experiment_version, *demo_exposure_params)
            ).fetchall()

            demo_cell_sql, demo_cell_params = _in_clause(
                demo_current_ids, column="e.user_id"
            )
            for row in cursor.execute(
                f"""
                SELECT
                    COALESCE(s.cohort, a.cohort) AS cohort,
                    a.group_name AS group_name,
                    e.event_type AS event_type,
                    COUNT(*) AS n
                FROM events e
                JOIN ab_assignments a ON a.user_id = e.user_id
                LEFT JOIN students s ON s.user_id = e.user_id
                WHERE a.experiment_version = ?
                  AND {demo_cell_sql}
                GROUP BY 1, 2, 3
                """,
                (experiment_version, *demo_cell_params)
            ).fetchall():
                cohort_key = row["cohort"] if row["cohort"] in ("TN", "TA") else "non_renseigne"
                demo_events_cells[(cohort_key, row["group_name"], row["event_type"])] = row["n"]

            demo_feedback_sql, demo_feedback_params = _in_clause(
                demo_current_ids, column="f.user_id"
            )
            demo_feedback_rows = cursor.execute(
                f"""
                SELECT f.user_id, f.rating, a.group_name AS "group", a.cohort
                FROM feedback f
                JOIN ab_assignments a ON a.user_id = f.user_id
                WHERE a.experiment_version = ?
                  AND f.rating IS NOT NULL
                  AND {demo_feedback_sql}
                """,
                (experiment_version, *demo_feedback_params)
            ).fetchall()

        demo_by_group_exposures = {
            "A": [row for row in demo_exposures if row["assigned_group"] == "A"],
            "B": [row for row in demo_exposures if row["assigned_group"] == "B"]
        }
        demo_strategy_usage = {
            "scope": "comptes_demo_version_courante",
            "experiment_version": experiment_version,
            "overall": _strategy_block(demo_exposures),
            "by_group": {
                group: _strategy_block(items)
                for group, items in demo_by_group_exposures.items()
            }
        }

        demo_cohort_breakdown = {}
        for cohort in ("TN", "TA", "non_renseigne"):
            demo_cohort_breakdown[cohort] = {}
            for group in ("A", "B"):
                students = [
                    item for item in demo_current
                    if _cohort_key(item["cohort"]) == cohort
                    and item["group"] == group
                ]
                student_ids = {item["user_id"] for item in students}
                ratings = [
                    row["rating"] for row in demo_feedback_rows
                    if row["group"] == group
                    and _cohort_key(row["cohort"]) == cohort
                    and row["user_id"] in student_ids
                ]
                event_counts = {
                    event_type: demo_events_cells.get((cohort, group, event_type), 0)
                    for event_type in (
                        "recommendation_exposure", *INTERACTION_EVENT_TYPES
                    )
                }
                exposures_count = event_counts["recommendation_exposure"]
                demo_cohort_breakdown[cohort][group] = {
                    "n_students": len(students),
                    "n_feedback": len(ratings),
                    "n_students_with_feedback": len({
                        row["user_id"] for row in demo_feedback_rows
                        if row["group"] == group
                        and _cohort_key(row["cohort"]) == cohort
                        and row["user_id"] in student_ids
                    }),
                    "interactions": sum(
                        event_counts[event_type]
                        for event_type in INTERACTION_EVENT_TYPES
                    ),
                    "events_by_type": event_counts,
                    "avg_rating": (
                        round(sum(ratings) / len(ratings), 2)
                        if ratings else None
                    ),
                    "completion_rate": (
                        round(event_counts["completion"] / exposures_count, 4)
                        if exposures_count else None
                    ),
                    "click_through_rate": (
                        round(event_counts["click"] / exposures_count, 4)
                        if exposures_count else None
                    )
                }

        demo_participants = [
            {
                "user_id": item["user_id"],
                "first_name": item["first_name"],
                "last_name": item["last_name"],
                "email": item["email"],
                "cohort": item["cohort"],
                "group": item["group"],
                "model": item["model_name"],
                "model_label": MODEL_LABELS.get(
                    item["model_name"], item["model_name"]
                ),
                "account_type": "demo",
                "activated_at": item["activated_at"],
                "assigned_at": item["assigned_at"],
                "recommendations_count": item["recommendations_count"],
                "feedback_count": item["feedback_count"],
                "interaction_count": item["interaction_count"]
            }
            for item in sorted(
                demo_current,
                key=lambda x: (x["cohort"] or "", x["group"] or "", x["last_name"] or "")
            )
        ]

        if demo_ids:
            demo_quality = compute_quality_metrics(cursor, recommender, demo_ids)
            demo_monitoring = compute_monitoring_metrics(
                cursor, demo_ids, campaign_start
            )
            demo_monitoring["scope"]["label"] = "comptes_demo"
            demo_monitoring["scope"]["note"] = (
                "Comptes de démonstration simulés (is_demo=1) : "
                "indicateurs descriptifs uniquement, exclus des résultats réels."
            )
            demo_recommendation = demo_monitoring["latency"].get(
                "recommendation", {}
            )
            if demo_recommendation:
                demo_recommendation["source"] = (
                    "events recommendation_exposure des comptes démo "
                    "(1 mesure par requête)"
                )
        else:
            demo_quality = {
                "status": "insufficient",
                "label": INSUFFICIENT_LABEL,
                "reason": "Aucun compte de démonstration dans la base."
            }
            demo_monitoring = {
                "status": "insufficient",
                "label": INSUFFICIENT_LABEL,
                "reason": "Aucun compte de démonstration dans la base."
            }

        demo_rating_distribution = {
            str(star): sum(
                1 for row in demo_feedback_rows if int(row["rating"]) == star
            )
            for star in range(1, 6)
        }
        demo_recommendation_counts = Counter()
        if demo_current_ids:
            demo_rec_sql, demo_rec_params = _in_clause(
                demo_current_ids, column="r.user_id"
            )
            for row in cursor.execute(
                f"""
                SELECT r.course_id, COUNT(*) AS n
                FROM recommendations r
                JOIN ab_assignments a ON a.user_id = r.user_id
                WHERE a.experiment_version = ?
                  AND {demo_rec_sql}
                GROUP BY r.course_id
                """,
                (experiment_version, *demo_rec_params)
            ).fetchall():
                if row["course_id"]:
                    demo_recommendation_counts[row["course_id"]] = row["n"]

        demo_block = {
            "status": "demo" if demo_ids else "empty",
            "is_demo": True,
            "included_in_scientific_stats": False,
            "label": "Données de démonstration simulées",
            "warning": (
                "Données SIMULÉES de démonstration (comptes marqués DEMO) : "
                "elles servent uniquement à tester et montrer la plateforme. "
                "Elles ne sont JAMAIS des observations de participants réels "
                "et n'entrent dans aucune conclusion scientifique ou A/B."
            ),
            "accounts_count": len(demo_ids),
            "current_version_accounts": len(demo_current),
            "experiment_version": experiment_version,
            "cohorts": dict(Counter(
                _cohort_key(item["cohort"]) for item in demo_current
            )),
            "groups": dict(Counter(
                item["group"] for item in demo_current if item["group"] in ("A", "B")
            )),
            "models": dict(Counter(
                item["model_name"] for item in demo_current if item["model_name"]
            )),
            "matrix": demo_matrix,
            "cohort_group_breakdown": demo_cohort_breakdown,
            "strategy_usage": demo_strategy_usage,
            "ab_descriptive": {
                "status": "descriptive_demo",
                "scientific_conclusion_allowed": False,
                "accounts_count": ab_test["demo"]["accounts_count"],
                "events_total": ab_test["demo"]["events_total"],
                "groups": ab_test["demo"]["groups"],
                "note": (
                    "Indicateurs descriptifs des comptes DEMO uniquement. "
                    "Aucun test d'hypothèse ni conclusion scientifique ne doit "
                    "être tiré de ces données simulées."
                )
            },
            "quality": demo_quality,
            "monitoring": demo_monitoring,
            "rating_distribution": demo_rating_distribution,
            "top_courses": _top_courses_texts(
                recommender, demo_recommendation_counts, limit=10
            ),
            "participants": demo_participants,
            "note": (
                "Recommandations issues du moteur réel (A = popularité, "
                "B = hybride) ; interactions simulées avec une règle neutre "
                "identique pour A et B."
            )
        }

        online_groups = {}

        for group in ("A", "B"):
            metrics = dict(ab_groups[group])
            metrics["satisfaction_status"] = (
                "ok" if metrics["feedback_count"] > 0 else "insufficient"
            )
            metrics["satisfaction_label"] = (
                None if metrics["feedback_count"] > 0 else INSUFFICIENT_LABEL
            )
            online_groups[group] = metrics

        online_metrics = {
            "scope": (
                "participants réels de la version courante "
                f"({experiment_version})"
            ),
            "status": "ok" if total_real_current > 0 else "insufficient",
            "label": (
                None if total_real_current > 0 else INSUFFICIENT_LABEL
            ),
            "reason": (
                None if total_real_current > 0 else
                "Aucun participant réel dans la version courante : "
                "métriques en ligne non calculables."
            ),
            "groups": online_groups,
            "students_activity": {
                "real_participants": total_real_current,
                "active": sum(
                    1 for item in real_current if item["interaction_count"] > 0
                ),
                "with_consent": sum(
                    1 for item in real_current if item["consent"]
                ),
                "with_recommendations": sum(
                    1 for item in real_current
                    if item["recommendations_count"] > 0
                ),
                "with_feedback": sum(
                    1 for item in real_current if item["feedback_count"] > 0
                )
            }
        }

        # ==============================================================
        # 5. AVANCEMENT DE LA CAMPAGNE
        # ==============================================================

        campaign = {
            "experiment_version": experiment_version,
            "scope": "comptes réels uniquement (préparés, historiques et démo exclus)",
            "objectives": {
                "students": {
                    "min": RECRUITMENT_TARGET_STUDENTS[0],
                    "max": RECRUITMENT_TARGET_STUDENTS[1],
                    "current": len(real_ids),
                    "status": _target_progress(
                        len(real_ids), RECRUITMENT_TARGET_STUDENTS
                    )
                },
                "interactions": {
                    "min": RECRUITMENT_TARGET_INTERACTIONS[0],
                    "max": RECRUITMENT_TARGET_INTERACTIONS[1],
                    "current": interactions_total,
                    "status": _target_progress(
                        interactions_total, RECRUITMENT_TARGET_INTERACTIONS
                    )
                }
            },
            "students_real_current_version": total_real_current,
            "students_real_total": len(real_ids),
            "students_prepared_current_version": len(prepared_current),
            "by_group": by_group_real,
            "by_cohort": by_cohort_real,
            "interactions_total": interactions_total,
            "interactions_by_type": interactions_by_type,
            "matrix": {
                "real_current_version": matrix_real,
                "prepared_current_version": matrix_prepared,
                "cohort_labels": {
                    "TN": "TN",
                    "TA": "TA",
                    "non_renseigne": "Non renseigné"
                }
            }
        }

        # ==============================================================
        # 6. FEATURE STORE / MONITORING / REGISTRE
        # ==============================================================

        blocks_status = {
            "latency": monitoring["latency"]["status"],
            "cache_hit_rate": monitoring["cache_hit_rate"]["status"],
            "errors": monitoring["errors"]["status"],
            "score_distribution": monitoring["score_distribution"]["status"],
            "interaction_evolution": monitoring["interaction_evolution"]["status"],
            "quality": quality["status"],
            "data_drift": drift["data_drift"]["status"],
            "feature_drift": drift["feature_drift"]["status"],
            "concept_drift": drift["concept_drift"]["status"]
        }
        statuses = set(blocks_status.values())

        if statuses == {"ok"}:
            overall_status, overall_label = "ok", None
        elif statuses == {"insufficient"}:
            overall_status, overall_label = "insufficient", INSUFFICIENT_LABEL
        else:
            overall_status, overall_label = "partial", None

        try:
            feature_summary = feature_store_service.get_feature_store_summary()
            feature_store = {
                "status": "ok",
                "latest_version": feature_summary["active_version"],
                "latest_refreshed_at": feature_summary["last_refreshed_at"],
                "n_versions": feature_summary["n_versions"],
                "n_user_features": feature_summary["n_user_features"],
                "n_course_features": feature_summary["n_course_features"],
                "n_total_features": feature_summary["n_total_features"],
                "n_user_entities": feature_summary["n_user_entities"],
                "n_course_entities": feature_summary["n_course_entities"]
            }
        except Exception as exc:
            feature_store = {"status": "error", "error": str(exc)}

        try:
            manifest = model_registry.list_versions()
            versions = manifest.get("versions", [])
            last = versions[-1] if versions else {}
            registry = {
                "active_version": manifest.get("active"),
                "n_versions": len(versions),
                "last_version": last.get("version"),
                "last_created_at": last.get("created_at")
            }
        except Exception as exc:
            registry = {"error": str(exc)}

        if ETL_REPORT_PATH.exists():
            try:
                etl_report = json.loads(ETL_REPORT_PATH.read_text(encoding="utf-8"))
                etl_status = {
                    "status": "ok",
                    "run_at": etl_report.get("run_at"),
                    "extracted": etl_report.get("extracted"),
                    "loaded": etl_report.get("loaded"),
                    "rejected": etl_report.get("rejected"),
                    "by_event_type": etl_report.get("by_event_type")
                }
            except Exception as exc:
                etl_status = {"status": "erreur_lecture", "detail": str(exc)}
        else:
            etl_status = {"status": "jamais_execute"}

        feature_store_monitoring = {
            "status": overall_status,
            "label": overall_label,
            "insufficient_label": INSUFFICIENT_LABEL,
            "blocks_status": blocks_status,
            "feature_store": feature_store,
            "model_registry": registry,
            "etl_status": etl_status,
            "monitoring": monitoring,
            "quality": quality,
            "drift": drift
        }

        # ==============================================================
        # 7. COMPARAISON HORS LIGNE
        # ==============================================================

        offline_comparison = {
            "model_comparison": _load_model_comparison(),
            "offline_study": _load_offline_study()
        }

        return {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "policy": {
                "experiment_version": experiment_version,
                "ab_scope": ab_real["scope"],
                "statistical_unit": STATISTICAL_UNIT_LABEL,
                "statistical_metric": STATISTICAL_METRIC_LABEL,
                "sample_limits": dict(SAMPLE_LIMITS),
                "insufficient_label": INSUFFICIENT_LABEL,
                "no_artificial_data": True,
                "pedagogical_filter": recommender.get_pedagogy_summary()
            },
            "populations": populations,
            "campaign": campaign,
            "assignments": assignments,
            "strategy_usage": strategy_usage,
            "online_metrics": online_metrics,
            "equity": equity,
            "diversity_language": diversity_language,
            "feature_store_monitoring": feature_store_monitoring,
            "offline_comparison": offline_comparison,
            "ab_test": ab_test,
            "demo": demo_block
        }

    finally:
        conn.close()
