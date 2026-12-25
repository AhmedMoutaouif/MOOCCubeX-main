"""P6 - Monitoring, derives et qualite en ligne du tableau de bord admin.

Tous les calculs sont en LECTURE SEULE (aucune ecriture, aucun
reentrainement). PORTEE = participants REELS de la campagne
(`students.account_type = 'real'`, comptes etudiants non demonstration).
Les comptes historiques MOOCCubeX, de demonstration et prepares non actives
sont EXCLUS de tous les indicateurs.

Regle P6 : si les donnees reelles sont insuffisantes (seuils ci-dessous),
chaque bloc renvoie `status = "insufficient"` et `label = "Données
insuffisantes"` avec la raison ; aucune valeur n'est inventee, completee ou
remplacee par des donnees de demonstration / historiques.

Blocs :
  * `compute_quality_metrics`        : qualite en ligne (Coverage, ILD@10,
    Novelty@10, diversite disciplinaire, piege du clic, equite) ;
  * `compute_drift_metrics`          : Data drift, Feature drift, Concept drift ;
  * `compute_monitoring_metrics`     : latence P50/P95, cache hit-rate, taux
    d'erreurs, distribution des scores, evolution des interactions.
"""

import math
import re
from collections import Counter

# Detection de contenu chinois (coherence avec recommender._looks_chinese).
_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")

INSUFFICIENT_LABEL = "Données insuffisantes"

# Seuils minimaux (donnees REELLES uniquement, aucune donnee artificielle).
MIN_DRIFT_ITEMS = 10            # items exposes pour le Data drift
MIN_FEATURE_ENTITIES = 2        # participants reels par version (Feature drift)
MIN_FEEDBACK_WINDOW = 3         # evaluations par fenetre (Concept drift)
MIN_CTR_EXPOSURES_WINDOW = 20   # expositions par fenetre (signal CTR)
MIN_SCORE_SAMPLES = 10          # scores exposes (distribution des scores)
MIN_LATENCY_REQUESTS = 10       # requetes mesurees (latence, cache hit-rate)
MIN_API_REQUESTS = 10           # requetes API (taux d'erreurs)
MIN_QUALITY_USERS = 1           # utilisateurs avec liste servie (qualite en ligne)

# Seuils de qualification du risque de derive.
FEATURE_DRIFT_REL_THRESHOLD = 0.25
FEATURE_DRIFT_ABS_THRESHOLD = 0.10
FIELD_TV_MODERATE = 0.15
FIELD_TV_HIGH = 0.30

_RISK_ORDER = ("faible", "modere", "eleve")

INTERACTION_EVENT_TYPES = (
    "recommendation_exposure",
    "click",
    "view_time",
    "completion",
    "feedback",
)


# =====================================================
# HELPERS
# =====================================================

def _looks_chinese(text):
    return isinstance(text, str) and bool(_CJK_PATTERN.search(text))


def _in_list_clause(user_ids, column="user_id"):
    """Fragment SQL restreignant a un ensemble d'identifiants.

    Sans identifiant, le fragment est TOUJOURS FAUX (`1 = 0`) : aucune ligne
    ne peut fuiter depuis des comptes non participants.
    """

    ids = sorted(set(user_ids or ()))

    if not ids:
        return "1 = 0", []

    placeholders = ",".join("?" for _ in ids)
    return f"{column} IN ({placeholders})", ids


def _percentile(values, pct):
    """Percentile (interpolation lineaire), 0.0 si liste vide."""

    if not values:
        return 0.0

    ordered = sorted(values)
    k = (len(ordered) - 1) * pct
    lo = int(k)
    hi = min(lo + 1, len(ordered) - 1)

    return ordered[lo] + (ordered[hi] - ordered[lo]) * (k - lo)


def _field_of(recommender, course_id):
    """Field normalise (jamais None / NaN) d'un cours."""

    info = recommender.metadata.get(course_id) or {}
    field = info.get("field")

    if not isinstance(field, str) or not field.strip():
        return "Non renseigné"

    return field


def _normalized_entropy(counts):
    """Entropie de Shannon normalisee dans [0, 1]."""

    total = sum(counts)

    if total <= 0 or len(counts) <= 1:
        return 0.0

    probs = [c / total for c in counts if c > 0]
    raw = -sum(p * math.log(p) for p in probs)

    return round(raw / math.log(len(counts)), 4)


# =====================================================
# QUALITE EN LIGNE & DIVERSITE (participants reels)
# =====================================================

def _served_lists(cursor, in_sql, params, top_k=10, max_users=500):
    """Reconstruit les listes servies par utilisateur (proxy ILD/Novelty@10).

    On prend les `top_k` cours les plus recemment recommandes par utilisateur
    (cours distincts). C'est une approximation documentee de la derniere liste
    servie, suffisante pour mesurer ILD et Novelty.
    """

    rows = cursor.execute(
        f"""
        SELECT user_id, course_id, MAX(created_at) AS last_seen
        FROM recommendations
        WHERE {in_sql}
        GROUP BY user_id, course_id
        """,
        params,
    ).fetchall()

    by_user = {}

    for row in rows:
        by_user.setdefault(row["user_id"], []).append(
            (row["last_seen"], row["course_id"])
        )

    lists = {}

    for user_id, items in by_user.items():
        items.sort(key=lambda pair: (pair[0] or ""), reverse=True)
        lists[user_id] = [cid for _, cid in items[:top_k]]

    # Limite pour borner le cout (les plus actifs en premier).
    if len(lists) > max_users:
        lists = dict(
            sorted(lists.items(), key=lambda kv: len(kv[1]), reverse=True)[:max_users]
        )

    return lists


def _equity_metrics(cursor, participant_ids):
    """Equite par cohorte (TN/TA) et langue du contenu (participants reels)."""

    ids = sorted(set(participant_ids or ()))
    in_a, params_a = _in_list_clause(ids, column="a.user_id")

    def _cohort_metrics(cohort_value):
        cohort_cond = "a.cohort = ?" if cohort_value else "a.cohort IS NULL"
        extra = (cohort_value,) if cohort_value else ()

        n_students = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM ab_assignments a
            WHERE {cohort_cond} AND {in_a}
            """,
            (*extra, *params_a),
        ).fetchone()[0]

        avg_rating = cursor.execute(
            f"""
            SELECT AVG(f.rating)
            FROM feedback f
            JOIN ab_assignments a ON a.user_id = f.user_id
            WHERE {cohort_cond} AND {in_a}
            """,
            (*extra, *params_a),
        ).fetchone()[0]

        n_interactions = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM events e
            JOIN ab_assignments a ON a.user_id = e.user_id
            WHERE {cohort_cond}
              AND e.event_type IN ('click', 'view_time', 'completion', 'feedback')
              AND {in_a}
            """,
            (*extra, *params_a),
        ).fetchone()[0]

        return {
            "n_students": n_students,
            "interactions": n_interactions,
            "avg_rating": round(avg_rating, 2) if avg_rating is not None else None,
        }

    return {
        "by_cohort": {
            "TN": _cohort_metrics("TN"),
            "TA": _cohort_metrics("TA"),
            "non_renseigne": _cohort_metrics(None),
        }
    }


def compute_quality_metrics(cursor, recommender, participant_ids):
    """Qualite en ligne (ILD, Coverage, Novelty, disciplines, clic, equite).

    Portee : participants REELS uniquement. Si aucune liste n'a encore ete
    servie a un participant reel, le bloc est `insufficient` (Données
    insuffisantes) et les indicateurs derives restent a None.
    """

    ids = sorted(set(participant_ids or ()))
    in_sql, params = _in_list_clause(ids)

    catalog_size = len(recommender.course_to_idx)

    # --- Listes servies (proxy) ---------------------------------------
    served = _served_lists(cursor, in_sql, params)

    # --- Couverture ---------------------------------------------------
    distinct_course_rows = cursor.execute(
        f"""
        SELECT DISTINCT course_id
        FROM recommendations
        WHERE {in_sql}
        """,
        params,
    ).fetchall()

    distinct_courses = {row["course_id"] for row in distinct_course_rows}
    mapped_courses = {
        cid for cid in distinct_courses if cid in recommender.course_to_idx
    }

    coverage = (
        round(len(mapped_courses) / catalog_size, 4)
        if catalog_size else None
    )

    # --- Compteurs d'evenements (toujours reels) ----------------------
    def _event_count(event_type):
        return cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM events
            WHERE event_type = ? AND {in_sql}
            """,
            (event_type, *params),
        ).fetchone()[0]

    n_exposures = _event_count("recommendation_exposure")
    n_clicks = _event_count("click")
    n_view = _event_count("view_time")
    n_completions = _event_count("completion")

    equity = _equity_metrics(cursor, ids)

    # --- Langue du contenu recommande ---------------------------------
    lang_counter = Counter()

    for cid in distinct_courses:
        info = recommender.metadata.get(cid) or {}
        lang = "zh" if _looks_chinese(info.get("name")) else "und"
        lang_counter[lang] += 1

    total_lang = sum(lang_counter.values())

    equity["by_language"] = {
        lang: {
            "count": count,
            "share": round(count / total_lang, 4) if total_lang else 0.0,
        }
        for lang, count in lang_counter.most_common()
    }

    base = {
        "scope": "participants_reels",
        "n_participants": len(ids),
        "threshold_min_users": MIN_QUALITY_USERS,
        "catalog_size": catalog_size,
        "recommended_distinct_courses": len(distinct_courses),
        "mapped_recommended_courses": len(mapped_courses),
        "n_users_with_served_lists": len(served),
    }

    # --- Donnees insuffisantes : aucune liste servie a un reel --------
    if len(served) < MIN_QUALITY_USERS:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucune liste de recommandations servie a un participant "
                "réel (comptes historiques, démo et préparés exclus)."
            ),
            "coverage": None,
            "ild_at_10": None,
            "novelty_at_10": None,
            "discipline_diversity": {
                "n_fields": 0,
                "entropy": None,
                "distribution": [],
            },
            "click_trap": {
                "exposures": n_exposures,
                "clicks": n_clicks,
                "views": n_view,
                "completions": n_completions,
                "ctr": None,
                "completion_rate": None,
                "risk": None,
            },
            "equity": equity,
        }

    # --- ILD@10 et Novelty@10 (moyennes par utilisateur) --------------
    max_pop = (
        max(recommender.popularity_scores.values())
        if recommender.popularity_scores else 1.0
    )
    min_pop = min(
        (v for v in recommender.popularity_scores.values() if v > 0),
        default=1e-6,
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

    ild_at_10 = (
        round(sum(ild_values) / len(ild_values), 4) if ild_values else 0.0
    )
    novelty_at_10 = (
        round(sum(novelty_values) / len(novelty_values), 4)
        if novelty_values else 0.0
    )

    # --- Diversite disciplinaire --------------------------------------
    field_counter = Counter()

    for items in served.values():
        for cid in items:
            field_counter[_field_of(recommender, cid)] += 1

    discipline_distribution = [
        {
            "field": field,
            "field_fr": recommender.disciplines_fr.get(field, field),
            "count": count,
            "share": round(count / sum(field_counter.values()), 4),
        }
        for field, count in field_counter.most_common()
    ]

    discipline_diversity = {
        "n_fields": len(field_counter),
        "entropy": _normalized_entropy(list(field_counter.values())),
        "distribution": discipline_distribution[:15],
    }

    # --- Piege du clic ------------------------------------------------
    ctr = round(n_clicks / n_exposures, 4) if n_exposures else 0.0
    completion_rate = round(n_completions / n_clicks, 4) if n_clicks else 0.0

    click_trap = {
        "exposures": n_exposures,
        "clicks": n_clicks,
        "views": n_view,
        "completions": n_completions,
        "ctr": ctr,
        "completion_rate": completion_rate,
        # Signal d'alerte : beaucoup de clics mais peu d'aboutissement.
        "risk": (
            "eleve" if (ctr > 0.3 and completion_rate < 0.2)
            else "modere" if (n_clicks > 0 and completion_rate < 0.4)
            else "faible"
        ),
    }

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "coverage": coverage,
        "ild_at_10": ild_at_10,
        "novelty_at_10": novelty_at_10,
        "discipline_diversity": discipline_diversity,
        "click_trap": click_trap,
        "equity": equity,
    }


# =====================================================
# DERIVES : DATA / FEATURE / CONCEPT (participants reels)
# =====================================================

def _data_drift(cursor, recommender, in_sql, params):
    """Data drift : ecart de distribution des cours servis vs catalogue.

    - taux d'items hors catalogue MF (OOV) ;
    - distance en variation totale (TV) entre la distribution des
      disciplines des cours servis et celle du catalogue de reference.
    """

    rows = cursor.execute(
        f"""
        SELECT course_id
        FROM events
        WHERE event_type = 'recommendation_exposure' AND {in_sql}
        """,
        params,
    ).fetchall()

    course_ids = [row["course_id"] for row in rows if row["course_id"]]
    n = len(course_ids)

    base = {
        "served_items": n,
        "distinct_courses": len(set(course_ids)),
        "reference_catalog_size": len(recommender.course_to_idx),
        "threshold_min_items": MIN_DRIFT_ITEMS,
    }

    if n < MIN_DRIFT_ITEMS:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                f"{n} exposition(s) de participants réels "
                f"(< {MIN_DRIFT_ITEMS} requises)."
            ),
            "out_of_catalog_items": None,
            "oov_rate": None,
            "unknown_metadata_items": None,
            "unknown_metadata_rate": None,
            "field_distribution": [],
            "field_tv_distance": None,
            "risk": None,
        }

    n_oov = sum(
        1 for cid in course_ids if cid not in recommender.course_to_idx
    )
    oov_rate = round(n_oov / n, 4)

    n_unknown_metadata = sum(
        1 for cid in course_ids if cid not in recommender.metadata
    )
    unknown_metadata_rate = round(n_unknown_metadata / n, 4)

    served_fields = Counter(
        _field_of(recommender, cid) for cid in course_ids
    )
    total_served = sum(served_fields.values())
    served_probs = {
        field: count / total_served
        for field, count in served_fields.items()
    }

    catalog_fields = Counter(
        _field_of(recommender, cid) for cid in recommender.course_to_idx
    )
    total_catalog = sum(catalog_fields.values())
    catalog_probs = {
        field: count / total_catalog
        for field, count in catalog_fields.items()
    }

    tv_distance = round(
        0.5 * sum(
            abs(served_probs.get(field, 0.0) - catalog_probs.get(field, 0.0))
            for field in set(served_probs) | set(catalog_probs)
        ),
        4,
    )

    field_distribution = [
        {
            "field": field,
            "field_fr": recommender.disciplines_fr.get(field, field),
            "count": count,
            "share": round(count / total_served, 4),
        }
        for field, count in served_fields.most_common(15)
    ]

    oov_risk = (
        "eleve" if oov_rate > 0.2
        else "modere" if oov_rate > 0.05
        else "faible"
    )
    tv_risk = (
        "eleve" if tv_distance >= FIELD_TV_HIGH
        else "modere" if tv_distance >= FIELD_TV_MODERATE
        else "faible"
    )
    risk = max((oov_risk, tv_risk), key=_RISK_ORDER.index)

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "out_of_catalog_items": n_oov,
        "oov_rate": oov_rate,
        "unknown_metadata_items": n_unknown_metadata,
        "unknown_metadata_rate": unknown_metadata_rate,
        "field_distribution": field_distribution,
        "field_tv_distance": tv_distance,
        "risk": risk,
    }


def _feature_drift(cursor):
    """Feature drift : comparaison des moyennes de features entre 2 versions.

    Source : table `feature_snapshots` (scope 'real' = participants reels),
    ecrite a chaque rafraichissement versionne du Feature Store. Seules les
    versions comportant au moins MIN_FEATURE_ENTITIES participants reels sont
    comparees.
    """

    rows = cursor.execute(
        """
        SELECT version, feature_name, n_entities, mean
        FROM feature_snapshots
        WHERE scope = 'real' AND entity_type = 'user'
          AND n_entities >= ?
        ORDER BY version DESC, feature_name
        """,
        (MIN_FEATURE_ENTITIES,),
    ).fetchall()

    versions = sorted({row["version"] for row in rows}, reverse=True)

    base = {
        "scope": "participants_reels",
        "threshold_min_entities": MIN_FEATURE_ENTITIES,
        "available_versions": versions,
    }

    if len(versions) < 2:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Moins de deux versions du Feature Store comportant au moins "
                f"{MIN_FEATURE_ENTITIES} participants réels."
            ),
            "versions_compared": [],
            "features": [],
            "n_features_compared": 0,
            "n_drifted_features": 0,
            "risk": None,
        }

    recent_v, prior_v = versions[0], versions[1]

    recent = {
        row["feature_name"]: row["mean"]
        for row in rows if row["version"] == recent_v
    }
    prior = {
        row["feature_name"]: row["mean"]
        for row in rows if row["version"] == prior_v
    }

    features = []
    n_drifted = 0

    for name in sorted(set(recent) & set(prior)):

        recent_mean = recent[name]
        prior_mean = prior[name]

        if recent_mean is None or prior_mean is None:
            continue

        delta = round(recent_mean - prior_mean, 4)
        relative = (
            round(delta / abs(prior_mean), 4)
            if prior_mean != 0 else None
        )

        if relative is not None:
            drifted = abs(relative) >= FEATURE_DRIFT_REL_THRESHOLD
        else:
            drifted = abs(delta) >= FEATURE_DRIFT_ABS_THRESHOLD

        if drifted:
            n_drifted += 1

        features.append({
            "feature_name": name,
            "recent_mean": round(recent_mean, 4),
            "prior_mean": round(prior_mean, 4),
            "delta": delta,
            "relative_delta": relative,
            "drifted": drifted,
        })

    n_compared = len(features)

    if n_compared == 0:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": "Aucune feature commune entre les deux versions comparées.",
            "versions_compared": [recent_v, prior_v],
            "features": [],
            "n_features_compared": 0,
            "n_drifted_features": 0,
            "risk": None,
        }

    ratio = n_drifted / n_compared
    risk = (
        "eleve" if ratio >= 0.5
        else "modere" if n_drifted > 0
        else "faible"
    )

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "versions_compared": [recent_v, prior_v],
        "features": features,
        "n_features_compared": n_compared,
        "n_drifted_features": n_drifted,
        "risk": risk,
    }


def _concept_drift(cursor, in_sql, params):
    """Concept drift : evolution de la satisfaction et du CTR (2 fenetres).

    Fenetre recente = 7 derniers jours ; fenetre anterieure = 7 jours
    precedents. Donnees : feedback + evenements des participants reels.
    """

    windows = cursor.execute(
        f"""
        SELECT
            SUM(CASE WHEN created_at >= datetime('now', '-7 day') THEN 1 ELSE 0 END) AS recent_n,
            AVG(CASE WHEN created_at >= datetime('now', '-7 day') THEN rating END) AS recent_avg,
            SUM(CASE WHEN created_at <  datetime('now', '-7 day')
                      AND created_at >= datetime('now', '-14 day') THEN 1 ELSE 0 END) AS prior_n,
            AVG(CASE WHEN created_at <  datetime('now', '-7 day')
                      AND created_at >= datetime('now', '-14 day') THEN rating END) AS prior_avg
        FROM feedback
        WHERE {in_sql}
        """,
        params,
    ).fetchone()

    engagement = cursor.execute(
        f"""
        SELECT
            SUM(CASE WHEN event_type = 'recommendation_exposure'
                      AND created_at >= datetime('now', '-7 day') THEN 1 ELSE 0 END) AS recent_exposures,
            SUM(CASE WHEN event_type = 'click'
                      AND created_at >= datetime('now', '-7 day') THEN 1 ELSE 0 END) AS recent_clicks,
            SUM(CASE WHEN event_type = 'recommendation_exposure'
                      AND created_at <  datetime('now', '-7 day')
                      AND created_at >= datetime('now', '-14 day') THEN 1 ELSE 0 END) AS prior_exposures,
            SUM(CASE WHEN event_type = 'click'
                      AND created_at <  datetime('now', '-7 day')
                      AND created_at >= datetime('now', '-14 day') THEN 1 ELSE 0 END) AS prior_clicks
        FROM events
        WHERE {in_sql}
        """,
        params,
    ).fetchone()

    recent_n = int(windows["recent_n"] or 0)
    prior_n = int(windows["prior_n"] or 0)
    recent_avg = windows["recent_avg"]
    prior_avg = windows["prior_avg"]

    rating_available = (
        recent_n >= MIN_FEEDBACK_WINDOW and prior_n >= MIN_FEEDBACK_WINDOW
    )

    rating_shift = (
        round(recent_avg - prior_avg, 3)
        if rating_available and recent_avg is not None and prior_avg is not None
        else None
    )

    recent_exposures = int(engagement["recent_exposures"] or 0)
    recent_clicks = int(engagement["recent_clicks"] or 0)
    prior_exposures = int(engagement["prior_exposures"] or 0)
    prior_clicks = int(engagement["prior_clicks"] or 0)

    recent_ctr = (
        round(recent_clicks / recent_exposures, 4)
        if recent_exposures else None
    )
    prior_ctr = (
        round(prior_clicks / prior_exposures, 4)
        if prior_exposures else None
    )

    ctr_available = (
        recent_exposures >= MIN_CTR_EXPOSURES_WINDOW
        and prior_exposures >= MIN_CTR_EXPOSURES_WINDOW
    )

    ctr_shift = (
        round(recent_ctr - prior_ctr, 4)
        if ctr_available and recent_ctr is not None and prior_ctr is not None
        else None
    )

    base = {
        "window_days": 7,
        "recent_window_days": 7,
        "recent": {
            "n": recent_n,
            "avg_rating": round(recent_avg, 3) if recent_avg is not None else None,
            "exposures": recent_exposures,
            "clicks": recent_clicks,
            "ctr": recent_ctr,
        },
        "prior": {
            "n": prior_n,
            "avg_rating": round(prior_avg, 3) if prior_avg is not None else None,
            "exposures": prior_exposures,
            "clicks": prior_clicks,
            "ctr": prior_ctr,
        },
        "rating_shift": rating_shift,
        "ctr_shift": ctr_shift,
        "threshold_min_ratings": MIN_FEEDBACK_WINDOW,
        "threshold_min_exposures": MIN_CTR_EXPOSURES_WINDOW,
    }

    if not rating_available and not ctr_available:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Fenêtres récente / antérieure insuffisantes "
                f"(évaluations : {recent_n}/{prior_n}, seuil {MIN_FEEDBACK_WINDOW} ; "
                f"expositions : {recent_exposures}/{prior_exposures}, "
                f"seuil {MIN_CTR_EXPOSURES_WINDOW})."
            ),
            "risk": None,
        }

    risks = []

    if rating_available and rating_shift is not None:
        delta = abs(rating_shift)
        risks.append(
            "eleve" if delta >= 1.0 else "modere" if delta >= 0.5 else "faible"
        )

    if (
        ctr_available
        and recent_ctr is not None
        and prior_ctr not in (None, 0)
    ):
        relative = abs(recent_ctr - prior_ctr) / prior_ctr
        risks.append(
            "eleve" if relative >= 0.5
            else "modere" if relative >= 0.25
            else "faible"
        )

    risk = max(risks, key=_RISK_ORDER.index) if risks else "faible"

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "risk": risk,
    }


def compute_drift_metrics(cursor, recommender, participant_ids):
    """Indicateurs de derive : Data, Feature, Concept (lecture seule).

    Portee : participants reels uniquement. Chaque bloc porte son propre
    `status` (`ok` / `insufficient`) et son libelle le cas echeant.
    """

    ids = sorted(set(participant_ids or ()))
    in_sql, params = _in_list_clause(ids)

    return {
        "scope": "participants_reels",
        "n_participants": len(ids),
        "data_drift": _data_drift(cursor, recommender, in_sql, params),
        "feature_drift": _feature_drift(cursor),
        "concept_drift": _concept_drift(cursor, in_sql, params),
    }


# =====================================================
# MONITORING OPERATIONNEL (participants reels / campagne)
# =====================================================

def _latency_block(values, threshold, extra=None):
    """Statistiques de latence (P50/P95/P99) au-dessus d'un seuil minimal."""

    n = len(values)
    block = {
        **(extra or {}),
        "n_requests": n,
        "threshold_min_requests": threshold,
    }

    if n < threshold:
        return {
            **block,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": f"{n} requête(s) mesurée(s) (< {threshold} requises).",
            "avg_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "p99_ms": None,
        }

    return {
        **block,
        "status": "ok",
        "label": None,
        "reason": None,
        "avg_ms": round(sum(values) / n, 2),
        "p50_ms": round(_percentile(values, 0.50), 2),
        "p95_ms": round(_percentile(values, 0.95), 2),
        "p99_ms": round(_percentile(values, 0.99), 2),
    }


def _latency_metrics(cursor, in_sql, params, campaign_start):
    """Latence de recommandation (participants reels) + latence API."""

    # Une requete /recommend journalise une exposition par item avec la MEME
    # latence : on dedouble par (user_id, created_at) pour compter 1 mesure
    # par requete.
    rec_rows = cursor.execute(
        f"""
        SELECT user_id, created_at, MAX(latency_ms) AS latency_ms
        FROM events
        WHERE event_type = 'recommendation_exposure'
          AND latency_ms IS NOT NULL
          AND {in_sql}
        GROUP BY user_id, created_at
        """,
        params,
    ).fetchall()

    recommendation = _latency_block(
        [float(row["latency_ms"]) for row in rec_rows],
        MIN_LATENCY_REQUESTS,
        {
            "source": (
                "events recommendation_exposure (participants réels, "
                "1 mesure par requête)"
            ),
        },
    )

    if campaign_start is None:
        api_recommend = {
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucun participant réel activé : période de campagne inexistante."
            ),
            "source": "events api_request (/recommend/*) depuis le début de la campagne",
            "window_start": None,
            "n_requests": 0,
            "threshold_min_requests": MIN_LATENCY_REQUESTS,
            "avg_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "p99_ms": None,
        }
    else:
        api_rows = cursor.execute(
            """
            SELECT latency_ms
            FROM events
            WHERE event_type = 'api_request'
              AND endpoint LIKE '/recommend/%'
              AND latency_ms IS NOT NULL
              AND created_at >= ?
            """,
            (campaign_start,),
        ).fetchall()

        api_recommend = _latency_block(
            [float(row["latency_ms"]) for row in api_rows],
            MIN_LATENCY_REQUESTS,
            {
                "source": (
                    "events api_request (/recommend/*) depuis le début de la campagne"
                ),
                "window_start": campaign_start,
            },
        )

    statuses = {recommendation["status"], api_recommend["status"]}

    if statuses == {"ok"}:
        outer = {"status": "ok", "label": None, "reason": None}
    elif statuses == {"insufficient"}:
        outer = {
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": "Latence de recommandation et latence API insuffisantes.",
        }
    else:
        outer = {"status": "partial", "label": None, "reason": None}

    return {
        **outer,
        "recommendation": recommendation,
        "api_recommend": api_recommend,
    }


def _cache_hit_rate(cursor, in_sql, params):
    """Taux de succes du cache Top-K (1 mesure par requete /recommend)."""

    rows = cursor.execute(
        f"""
        SELECT user_id, created_at, MAX(cache_hit) AS cache_hit
        FROM events
        WHERE event_type = 'recommendation_exposure'
          AND cache_hit IS NOT NULL
          AND {in_sql}
        GROUP BY user_id, created_at
        """,
        params,
    ).fetchall()

    n = len(rows)
    hits = sum(1 for row in rows if row["cache_hit"])

    base = {
        "source": (
            "events recommendation_exposure avec indicateur cache_hit "
            "(participants réels)"
        ),
        "n_requests": n,
        "hits": hits,
        "misses": n - hits,
        "threshold_min_requests": MIN_LATENCY_REQUESTS,
    }

    if n < MIN_LATENCY_REQUESTS:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                f"{n} requête(s) de recommandation mesurée(s) "
                f"(< {MIN_LATENCY_REQUESTS} requises)."
            ),
            "hit_rate": None,
        }

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "hit_rate": round(hits / n, 4),
    }


def _error_metrics(cursor, campaign_start):
    """Taux d'erreurs des requetes API depuis le debut de la campagne."""

    base = {
        "source": "events api_request depuis le début de la campagne",
        "window_start": campaign_start,
        "threshold_min_requests": MIN_API_REQUESTS,
    }

    if campaign_start is None:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucun participant réel activé : période de campagne inexistante."
            ),
            "total_requests": 0,
            "total": 0,
            "errors": None,
            "error_rate": None,
            "server_errors": None,
            "server_error_rate": None,
        }

    row = cursor.execute(
        """
        SELECT
            COUNT(*) AS total,
            SUM(CASE WHEN status_code >= 400 THEN 1 ELSE 0 END) AS errors,
            SUM(CASE WHEN status_code >= 500 THEN 1 ELSE 0 END) AS server_errors
        FROM events
        WHERE event_type = 'api_request'
          AND created_at >= ?
        """,
        (campaign_start,),
    ).fetchone()

    total = int(row["total"] or 0)
    errors = int(row["errors"] or 0)
    server_errors = int(row["server_errors"] or 0)

    if total < MIN_API_REQUESTS:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                f"{total} requête(s) API mesurée(s) "
                f"(< {MIN_API_REQUESTS} requises)."
            ),
            "total_requests": total,
            "total": total,
            "errors": None,
            "error_rate": None,
            "server_errors": None,
            "server_error_rate": None,
        }

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "total_requests": total,
        "total": total,
        "errors": errors,
        "error_rate": round(errors / total * 100, 2),
        "server_errors": server_errors,
        "server_error_rate": round(server_errors / total * 100, 2),
    }


def _score_stats(values, bins=10):
    """Statistiques descriptives + histogramme a largeur constante."""

    ordered = sorted(values)
    n = len(ordered)

    if n == 0:
        return None

    mean = sum(ordered) / n
    variance = sum((v - mean) ** 2 for v in ordered) / n
    lo, hi = ordered[0], ordered[-1]

    if hi > lo:
        width = (hi - lo) / bins
        counts = [0] * bins
        for v in ordered:
            index = min(int((v - lo) / width), bins - 1)
            counts[index] += 1
        histogram = [
            {
                "lower": round(lo + i * width, 4),
                "upper": round(lo + (i + 1) * width, 4),
                "count": counts[i],
            }
            for i in range(bins)
        ]
    else:
        histogram = [{"lower": round(lo, 4), "upper": round(hi, 4), "count": n}]

    return {
        "n_scores": n,
        "mean": round(mean, 4),
        "std": round(math.sqrt(variance), 4),
        "min": round(lo, 4),
        "p25": round(_percentile(ordered, 0.25), 4),
        "median": round(_percentile(ordered, 0.50), 4),
        "p75": round(_percentile(ordered, 0.75), 4),
        "max": round(hi, 4),
        "histogram": histogram,
    }


def _score_distribution(cursor, in_sql, params):
    """Distribution des scores de recommandation exposes aux participants reels."""

    rows = cursor.execute(
        f"""
        SELECT model_name, score
        FROM events
        WHERE event_type = 'recommendation_exposure'
          AND score IS NOT NULL
          AND {in_sql}
        """,
        params,
    ).fetchall()

    all_scores = [float(row["score"]) for row in rows]
    by_model_raw = {}

    for row in rows:
        key = row["model_name"] or "inconnu"
        by_model_raw.setdefault(key, []).append(float(row["score"]))

    n = len(all_scores)

    base = {
        "threshold_min_scores": MIN_SCORE_SAMPLES,
        "bins": 10,
        "n_scores": n,
    }

    if n < MIN_SCORE_SAMPLES:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                f"{n} score(s) exposé(s) à des participants réels "
                f"(< {MIN_SCORE_SAMPLES} requis)."
            ),
            "overall": None,
            "by_model": {},
        }

    by_model = {}

    for model_name, values in sorted(by_model_raw.items()):
        if len(values) < MIN_SCORE_SAMPLES:
            by_model[model_name] = {
                "status": "insufficient",
                "label": INSUFFICIENT_LABEL,
                "reason": (
                    f"{len(values)} score(s) pour ce modèle "
                    f"(< {MIN_SCORE_SAMPLES} requis)."
                ),
                "n_scores": len(values),
                "mean": None,
                "std": None,
                "min": None,
                "p25": None,
                "median": None,
                "p75": None,
                "max": None,
                "histogram": [],
            }
        else:
            by_model[model_name] = {
                "status": "ok",
                "label": None,
                "reason": None,
                **_score_stats(values),
            }

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
        "overall": _score_stats(all_scores),
        "by_model": by_model,
    }


def _interaction_evolution(cursor, in_sql, params):
    """Evolution quotidienne des interactions des participants reels."""

    placeholders = ",".join("?" for _ in INTERACTION_EVENT_TYPES)

    rows = cursor.execute(
        f"""
        SELECT
            date(created_at) AS day,
            COUNT(DISTINCT user_id) AS active_users,
            SUM(CASE WHEN event_type = 'recommendation_exposure' THEN 1 ELSE 0 END) AS exposures,
            SUM(CASE WHEN event_type = 'click' THEN 1 ELSE 0 END) AS clicks,
            SUM(CASE WHEN event_type = 'view_time' THEN 1 ELSE 0 END) AS views,
            SUM(CASE WHEN event_type = 'completion' THEN 1 ELSE 0 END) AS completions,
            SUM(CASE WHEN event_type = 'feedback' THEN 1 ELSE 0 END) AS feedbacks,
            COUNT(*) AS total_interactions
        FROM events
        WHERE event_type IN ({placeholders}) AND {in_sql}
        GROUP BY date(created_at)
        ORDER BY day
        """,
        (*INTERACTION_EVENT_TYPES, *params),
    ).fetchall()

    series = []
    event_volume = {event_type: 0 for event_type in INTERACTION_EVENT_TYPES}

    for row in rows:
        entry = {
            "day": row["day"],
            "active_users": int(row["active_users"] or 0),
            "exposures": int(row["exposures"] or 0),
            "clicks": int(row["clicks"] or 0),
            "views": int(row["views"] or 0),
            "completions": int(row["completions"] or 0),
            "feedbacks": int(row["feedbacks"] or 0),
            "total_interactions": int(row["total_interactions"] or 0),
        }
        series.append(entry)
        event_volume["recommendation_exposure"] += entry["exposures"]
        event_volume["click"] += entry["clicks"]
        event_volume["view_time"] += entry["views"]
        event_volume["completion"] += entry["completions"]
        event_volume["feedback"] += entry["feedbacks"]

    total_events = sum(entry["total_interactions"] for entry in series)

    base = {
        "threshold_min_interactions": 1,
        "n_days": len(series),
        "total_events": total_events,
        "event_volume": event_volume,
        "series": series,
    }

    if total_events == 0:
        return {
            **base,
            "status": "insufficient",
            "label": INSUFFICIENT_LABEL,
            "reason": (
                "Aucune interaction enregistrée pour les participants réels."
            ),
        }

    return {
        **base,
        "status": "ok",
        "label": None,
        "reason": None,
    }


def compute_monitoring_metrics(cursor, participant_ids, campaign_start):
    """Blocs de monitoring operationnel (lecture seule).

    - latence P50/P95 (recommandation + API) ;
    - cache hit-rate (events recents des participants reels) ;
    - taux d'erreurs API depuis le debut de la campagne ;
    - distribution des scores de recommandation ;
    - evolution quotidienne des interactions.
    """

    ids = sorted(set(participant_ids or ()))
    in_sql, params = _in_list_clause(ids)

    return {
        "scope": {
            "label": "participants_reels",
            "n_participants": len(ids),
            "campaign_start": campaign_start,
            "note": (
                "Comptes historiques, de démonstration et préparés non "
                "activés exclus."
            ),
        },
        "latency": _latency_metrics(cursor, in_sql, params, campaign_start),
        "cache_hit_rate": _cache_hit_rate(cursor, in_sql, params),
        "errors": _error_metrics(cursor, campaign_start),
        "score_distribution": _score_distribution(cursor, in_sql, params),
        "interaction_evolution": _interaction_evolution(cursor, in_sql, params),
    }
