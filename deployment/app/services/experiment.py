import hashlib
import math
import statistics

from scipy import stats

from app.services.analytics import INSUFFICIENT_LABEL
from app.database.db import (
    get_assignment,
    save_assignment,
    get_connection,
    get_demo_user_ids,
    get_non_participant_user_ids,
    get_student_cohort,
    CURRENT_EXPERIMENT_VERSION,
    LEGACY_EXPERIMENT_VERSION
)
from app.services.recommender import (
    GROUP_MODEL_MAP,
    MODEL_LABELS
)


# =====================================================
# AFFECTATION DES ETUDIANTS A / B
# =====================================================

def _least_represented_group(user_id, cohort):
    """Groupe A/B a attribuer en EQUILIBRANT les affectations REELLES.

    Compte, pour la version d'experience courante (constante
    `CURRENT_EXPERIMENT_VERSION`, actuellement `exp_campaign_v1`), les
    participants REELS (comptes de demonstration `is_demo=1` exclus) deja
    affectes a chaque groupe AU SEIN DE LA MEME COHORTE (TN / TA / non
    renseignee), puis retourne le groupe le moins represente.

    Le departage en cas d'egalite est DETERMINISTE (hash SHA-256 de
    l'identifiant) : pour un meme etudiant, l'affectation est donc
    reproductible, tout en evitant un biais systematique vers le groupe A.

    Les affectations des versions anterieures (`legacy_v1`, `exp_tn_ta`)
    ne sont jamais comptees ni modifiees.
    """

    conn = get_connection()

    try:
        demo_ids = get_demo_user_ids()

        where = "experiment_version = ?"
        params = [CURRENT_EXPERIMENT_VERSION]

        if demo_ids:
            placeholders = ",".join("?" for _ in demo_ids)
            where += f" AND user_id NOT IN ({placeholders})"
            params.extend(sorted(demo_ids))

        if cohort is None:
            where += " AND cohort IS NULL"
        else:
            where += " AND cohort = ?"
            params.append(cohort)

        rows = conn.execute(
            f"""
            SELECT group_name, COUNT(*) AS total
            FROM ab_assignments
            WHERE {where}
            GROUP BY group_name
            """,
            params
        ).fetchall()

    finally:
        conn.close()

    counts = {row["group_name"]: row["total"] for row in rows}

    groups = sorted(GROUP_MODEL_MAP.keys())

    for group_name in groups:
        counts.setdefault(group_name, 0)

    min_count = min(counts[group_name] for group_name in groups)

    candidates = [
        group_name for group_name in groups
        if counts[group_name] == min_count
    ]

    if len(candidates) == 1:
        return candidates[0]

    # Departage deterministe et reproductible (hash de l'identifiant).
    digest = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()

    return candidates[int(digest, 16) % len(candidates)]


def assign_group(user_id):
    """
    Attribue un groupe A ou B a un etudiant et persiste le groupe et le
    modele associes dans SQLite. Si l'etudiant a deja une affectation,
    elle est conservee (idempotence).

    L'affectation est EQUILIBREE et STRATIFIEE : l'etudiant rejoint, au
    sein de sa cohorte (TN / TA / non renseignee), le groupe le moins
    represente parmi les participants REELS de la version courante. Le
    departage est deterministe (hash de l'identifiant) pour rester
    reproductible.

    Les NOUVELLES affectations sont marquees avec la version d'experience
    courante (`CURRENT_EXPERIMENT_VERSION`, actuellement `exp_campaign_v1`)
    et la cohorte declaree par l'etudiant. Les affectations anterieures
    (`legacy_v1`, `exp_tn_ta`) ne sont jamais modifiees.
    """

    existing = get_assignment(user_id)

    if existing is not None:
        return existing

    # Cohortes : 'TN', 'TA' ou None (information volontaire de l'etudiant)
    cohort = get_student_cohort(user_id)

    group_name = _least_represented_group(user_id, cohort)

    model_name = GROUP_MODEL_MAP[group_name]

    save_assignment(
        user_id,
        group_name,
        model_name,
        experiment_version=CURRENT_EXPERIMENT_VERSION,
        cohort=cohort
    )

    return get_assignment(user_id)


def get_user_assignment(user_id):
    """Retourne l'affectation (en la creant si necessaire)."""

    return assign_group(user_id)


# =====================================================
# ANALYSE COMPARATIVE A / B
# =====================================================

def _assignment_scope(demo_ids, include_demo):
    """Fragment SQL + parametres filtrant les affectations selon la demo.

    Le fragment s'applique sur l'alias `a` (table ab_assignments).
    - include_demo=False : exclut les comptes `is_demo=1` (resultats REELS) ;
    - include_demo=True  : ne conserve que les comptes `is_demo=1` (DEMO).
    """

    demo_ids = set(demo_ids or ())

    if include_demo:

        if not demo_ids:
            return "1 = 0", []

        placeholders = ",".join("?" for _ in demo_ids)

        return f"a.user_id IN ({placeholders})", sorted(demo_ids)

    if not demo_ids:
        return "1 = 1", []

    placeholders = ",".join("?" for _ in demo_ids)

    return f"a.user_id NOT IN ({placeholders})", sorted(demo_ids)


def _scope_clause(demo_ids, include_demo, experiment_version=None):
    """Fragment SQL combinant filtre demo et filtre de version d'experience.

    `experiment_version` permet d'isoler les participants d'un protocole
    donne (ex. `legacy_v1` ou `exp_tn_ta`). S'il est omis (None), toutes
    les versions sont incluses.
    """

    scope_sql, scope_params = _assignment_scope(demo_ids, include_demo)

    if experiment_version:

        scope_sql = f"{scope_sql} AND a.experiment_version = ?"
        scope_params = [*scope_params, experiment_version]

    return scope_sql, scope_params


def _group_metrics(
    cursor,
    group_name,
    demo_ids=frozenset(),
    include_demo=False,
    experiment_version=None
):
    """Metriques d'un groupe A/B (reelles ou de demonstration).

    Par defaut (`include_demo=False`) les comptes marques `is_demo=1` sont
    EXCLUS : il s'agit alors des resultats experimentaux REELS. Avec
    `include_demo=True`, seuls les comptes de demonstration sont comptes.

    `experiment_version` restreint (optionnellement) l'analyse a une
    version de protocole donnee.

    Le modele affiche est deduit des affectations REELLEMENT attribuees
    (`ab_assignments.model_name`), et non du libelle theorique du groupe.
    """

    scope_sql, scope_params = _scope_clause(
        demo_ids, include_demo, experiment_version
    )

    base_params = (group_name, *scope_params)

    # Nombre d'etudiants affectes au groupe
    students = cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM ab_assignments a
        WHERE a.group_name = ? AND {scope_sql}
        """,
        base_params
    ).fetchone()[0]

    # Modeles REELLEMENT servis aux etudiants de ce groupe
    served_rows = cursor.execute(
        f"""
        SELECT a.model_name AS model_name, COUNT(*) AS total
        FROM ab_assignments a
        WHERE a.group_name = ? AND {scope_sql}
        GROUP BY a.model_name
        ORDER BY total DESC
        """,
        base_params
    ).fetchall()

    served_models = [
        {
            "model": row["model_name"],
            "label": MODEL_LABELS.get(row["model_name"], row["model_name"]),
            "students": row["total"]
        }
        for row in served_rows
    ]

    if served_models:
        primary_model = served_models[0]["model"]
        primary_label = served_models[0]["label"]
    else:
        primary_model = None
        primary_label = "aucun modèle servi"

    # Statistiques d'evaluation
    feedback_row = cursor.execute(
        f"""
        SELECT
            COUNT(*) AS feedback_count,
            AVG(f.rating) AS average_rating,
            SUM(CASE WHEN f.rating >= 4 THEN 1 ELSE 0 END) AS satisfied
        FROM feedback f
        JOIN ab_assignments a ON a.user_id = f.user_id
        WHERE a.group_name = ? AND {scope_sql}
        """,
        base_params
    ).fetchone()

    feedback_count = feedback_row["feedback_count"] or 0
    satisfied = feedback_row["satisfied"] or 0
    average_rating = feedback_row["average_rating"]

    # Etudiants distincts ayant donne un avis
    students_with_feedback = cursor.execute(
        f"""
        SELECT COUNT(DISTINCT f.user_id)
        FROM feedback f
        JOIN ab_assignments a ON a.user_id = f.user_id
        WHERE a.group_name = ? AND {scope_sql}
        """,
        base_params
    ).fetchone()[0]

    # Engagement : nombre de recommandations generees
    recommendations_total = cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM recommendations r
        JOIN ab_assignments a ON a.user_id = r.user_id
        WHERE a.group_name = ? AND {scope_sql}
        """,
        base_params
    ).fetchone()[0]

    # Metriques d'evenements (expositions, clics, completions, latence)
    exposures = cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM events e
        JOIN ab_assignments a ON a.user_id = e.user_id
        WHERE a.group_name = ? AND {scope_sql}
          AND e.event_type = 'recommendation_exposure'
        """,
        base_params
    ).fetchone()[0]

    clicks = cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM events e
        JOIN ab_assignments a ON a.user_id = e.user_id
        WHERE a.group_name = ? AND {scope_sql} AND e.event_type = 'click'
        """,
        base_params
    ).fetchone()[0]

    completions = cursor.execute(
        f"""
        SELECT COUNT(*)
        FROM events e
        JOIN ab_assignments a ON a.user_id = e.user_id
        WHERE a.group_name = ? AND {scope_sql} AND e.event_type = 'completion'
        """,
        base_params
    ).fetchone()[0]

    avg_latency = cursor.execute(
        f"""
        SELECT AVG(e.latency_ms)
        FROM events e
        JOIN ab_assignments a ON a.user_id = e.user_id
        WHERE a.group_name = ? AND {scope_sql}
          AND e.event_type = 'recommendation_exposure'
          AND e.latency_ms IS NOT NULL
        """,
        base_params
    ).fetchone()[0]

    return {
        "group": group_name,
        "model": primary_model,
        "model_label": primary_label,
        "served_models": served_models,
        "students": students,
        "feedback_count": feedback_count,
        "students_with_feedback": students_with_feedback,
        "average_rating": (
            round(average_rating, 2)
            if average_rating is not None else 0
        ),
        "satisfaction_rate": (
            round(satisfied / feedback_count * 100, 2)
            if feedback_count > 0 else 0
        ),
        "recommendations_total": recommendations_total,
        "avg_recommendations_per_student": (
            round(recommendations_total / students, 2)
            if students > 0 else 0
        ),
        "participation_rate": (
            round(students_with_feedback / students * 100, 2)
            if students > 0 else 0
        ),
        "exposures": exposures,
        "clicks": clicks,
        "completions": completions,
        "click_rate": (
            round(clicks / exposures * 100, 2)
            if exposures > 0 else 0
        ),
        "completion_rate": (
            round(completions / exposures * 100, 2)
            if exposures > 0 else 0
        ),
        "avg_latency_ms": (
            round(avg_latency, 2)
            if avg_latency is not None else 0
        )
    }


# Regles P8 : unite statistique = ETUDIANT (moyenne de ses notes), pas
# l'evaluation individuelle. Aucune superiorite n'est revendiquee sous les
# seuils minimaux ; la puissance reste limitee sous 30 etudiants par groupe.
STATISTICAL_UNIT_LABEL = "étudiant (moyenne des notes par étudiant)"
STATISTICAL_METRIC_LABEL = "note de satisfaction moyenne par étudiant (1-5)"
MIN_STUDENTS_PER_GROUP_FOR_TEST = 2
MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION = 5
RECOMMENDED_STUDENTS_PER_GROUP = 30

SAMPLE_LIMITS = {
    "min_students_per_group_test": MIN_STUDENTS_PER_GROUP_FOR_TEST,
    "min_students_per_group_conclusion": MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION,
    "recommended_students_per_group": RECOMMENDED_STUDENTS_PER_GROUP,
}


def _build_conclusion(group_a, group_b, statistics_report=None):

    statistics_report = statistics_report or {}

    n_a = group_a.get("students_with_feedback", 0)
    n_b = group_b.get("students_with_feedback", 0)

    base = {
        "statistical_unit": STATISTICAL_UNIT_LABEL,
        "n_students_with_feedback": {"A": n_a, "B": n_b},
        "sample_limits": dict(SAMPLE_LIMITS),
    }

    if group_a["feedback_count"] == 0 and group_b["feedback_count"] == 0:

        return {
            **base,
            "winner": None,
            "label": INSUFFICIENT_LABEL,
            "insufficient_data": True,
            "summary": (
                "Aucune évaluation n'a encore été collectée. "
                "L'expérience A/B ne peut pas encore être conclue."
            )
        }

    if (
        n_a < MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION
        or n_b < MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION
    ):

        return {
            **base,
            "winner": None,
            "label": INSUFFICIENT_LABEL,
            "insufficient_data": True,
            "summary": (
                f"{INSUFFICIENT_LABEL} : il faut au moins "
                f"{MIN_STUDENTS_PER_GROUP_FOR_CONCLUSION} étudiants "
                f"évaluateurs par groupe pour conclure (A : {n_a}, "
                f"B : {n_b}). Aucune supériorité n'est revendiquée ; les "
                f"résultats descriptifs ne constituent pas une preuve "
                f"d'efficacité."
            )
        }

    if not statistics_report.get("applicable"):

        return {
            **base,
            "winner": None,
            "label": INSUFFICIENT_LABEL,
            "insufficient_data": True,
            "summary": (
                f"{INSUFFICIENT_LABEL} : le test statistique ne peut pas "
                f"être calculé ({statistics_report.get('reason', 'raison inconnue')}). "
                f"Aucune supériorité n'est revendiquée."
            )
        }

    ci = statistics_report.get("ci95_difference") or [0.0, 0.0]
    ci_excludes_zero = ci[0] > 0 or ci[1] < 0
    significant = bool(statistics_report.get("significant_95")) and ci_excludes_zero

    stats_text = (
        f"différence de {statistics_report['difference']} point, "
        f"IC 95 % [{ci[0]} ; {ci[1]}], "
        f"t de Welch = {statistics_report['t_stat']}, "
        f"p = {statistics_report['p_value']}, "
        f"d de Cohen = {statistics_report['cohen_d']} "
        f"({statistics_report['effect_size']})"
    )

    if not significant:

        return {
            **base,
            "winner": None,
            "label": None,
            "insufficient_data": False,
            "significant": False,
            "summary": (
                f"Aucune supériorité revendiquée : sur les participants "
                f"réels (unité statistique : étudiant), la différence entre "
                f"le groupe A ({group_a['model_label']}, moyenne étudiante "
                f"{statistics_report['mean_a']}/5) et le groupe B "
                f"({group_b['model_label']}, moyenne étudiante "
                f"{statistics_report['mean_b']}/5) n'est pas "
                f"statistiquement significative au seuil 0,05 "
                f"({stats_text})."
            )
        }

    best = group_a if statistics_report["mean_a"] > statistics_report["mean_b"] else group_b
    worst = group_b if best is group_a else group_a

    small_sample = (
        n_a < RECOMMENDED_STUDENTS_PER_GROUP
        or n_b < RECOMMENDED_STUDENTS_PER_GROUP
    )
    caution = (
        f" Prudence : échantillon réduit ({n_a} et {n_b} étudiants "
        f"évaluateurs, moins de {RECOMMENDED_STUDENTS_PER_GROUP} par "
        f"groupe recommandés pour une puissance suffisante)."
        if small_sample else ""
    )

    return {
        **base,
        "winner": best["group"],
        "label": None,
        "insufficient_data": False,
        "significant": True,
        "summary": (
            f"Sur les participants réels (unité statistique : étudiant), le "
            f"groupe {best['group']} ({best['model_label']}) obtient une "
            f"note moyenne étudiante supérieure à celle du groupe "
            f"{worst['group']} ({worst['model_label']}) : "
            f"{statistics_report['mean_a']}/5 contre "
            f"{statistics_report['mean_b']}/5 (A vs B), "
            f"{stats_text}. Différence statistiquement significative au "
            f"seuil 0,05.{caution}"
        )
    }


# =====================================================
# ANALYSE STATISTIQUE (TEST T, TAILLE D'EFFET, IC)
# =====================================================

def _get_group_student_ratings(
    cursor,
    group_name,
    demo_ids=frozenset(),
    experiment_version=None
):
    """Notes moyennes PAR ETUDIANT d'un groupe (unite statistique = etudiant).

    Les comptes de demonstration (`is_demo=1`) et tout compte non
    participant sont exclus. `experiment_version` restreint a une version.
    Chaque etudiant ayant au moins une evaluation contribue pour UNE valeur
    (la moyenne de ses notes) : les etudiants tres actifs ne pesent donc pas
    artificiellement plus lourd dans le test.
    """

    scope_sql, scope_params = _scope_clause(
        demo_ids, include_demo=False, experiment_version=experiment_version
    )

    rows = cursor.execute(
        f"""
        SELECT f.user_id AS user_id, AVG(f.rating) AS mean_rating
        FROM feedback f
        JOIN ab_assignments a ON a.user_id = f.user_id
        WHERE a.group_name = ? AND f.rating IS NOT NULL AND {scope_sql}
        GROUP BY f.user_id
        """,
        (group_name, *scope_params)
    ).fetchall()

    return [float(row["mean_rating"]) for row in rows]


def _effect_size_label(d):

    ad = abs(d)

    if ad < 0.2:
        return "négligeable"
    if ad < 0.5:
        return "petit"
    if ad < 0.8:
        return "moyen"
    return "grand"


def _statistical_analysis(student_means_a, student_means_b):
    """Test t de Welch + d de Cohen + IC 95% (unite = etudiant).

    Chaque valeur est la note moyenne d'UN etudiant dans son groupe.
    """

    n_a = len(student_means_a)
    n_b = len(student_means_b)

    small_sample = (
        n_a < RECOMMENDED_STUDENTS_PER_GROUP
        or n_b < RECOMMENDED_STUDENTS_PER_GROUP
    )

    result = {
        "test": "t-test de Welch (variances inégales)",
        "metric": STATISTICAL_METRIC_LABEL,
        "statistical_unit": STATISTICAL_UNIT_LABEL,
        "n_a": n_a,
        "n_b": n_b,
        "applicable": False,
        "sample_limits": {
            **SAMPLE_LIMITS,
            "small_sample": small_sample,
            "power_note": (
                f"Échantillon réduit (< {RECOMMENDED_STUDENTS_PER_GROUP} "
                f"étudiants par groupe) : puissance statistique limitée."
                if small_sample else
                "Taille d'échantillon conforme au repère de puissance."
            ),
        },
        "note": (
            "Analyse exploratoire : échantillon réduit, "
            "interprétation prudente requise."
            if small_sample else
            "Analyse sur unité statistique = étudiant ; interprétation "
            "conditionnée à la significativité et à l'intervalle de confiance."
        )
    }

    if n_a < MIN_STUDENTS_PER_GROUP_FOR_TEST or n_b < MIN_STUDENTS_PER_GROUP_FOR_TEST:
        result["reason"] = (
            f"Moins de {MIN_STUDENTS_PER_GROUP_FOR_TEST} étudiants avec "
            f"évaluation dans au moins un groupe."
        )
        return result

    mean_a = statistics.mean(student_means_a)
    mean_b = statistics.mean(student_means_b)
    var_a = statistics.variance(student_means_a)
    var_b = statistics.variance(student_means_b)

    diff = mean_a - mean_b
    se = math.sqrt(var_a / n_a + var_b / n_b)

    if se <= 0:
        if diff == 0:
            result.update({
                "applicable": True,
                "mean_a": round(mean_a, 3),
                "mean_b": round(mean_b, 3),
                "difference": 0.0,
                "t_stat": 0.0,
                "p_value": 1.0,
                "cohen_d": 0.0,
                "effect_size": "négligeable",
                "ci95_difference": [0.0, 0.0],
                "significant_95": False,
            })
        else:
            result.update({
                "mean_a": round(mean_a, 3),
                "mean_b": round(mean_b, 3),
                "difference": round(diff, 3),
                "reason": (
                    "Variance nulle dans les deux groupes : test de Welch "
                    "non défini."
                ),
            })
        return result

    t_stat, p_value = stats.ttest_ind(
        student_means_a, student_means_b, equal_var=False
    )

    pooled_sd = math.sqrt(
        ((n_a - 1) * var_a + (n_b - 1) * var_b) / (n_a + n_b - 2)
    )

    if pooled_sd > 0:
        cohen_d = (mean_a - mean_b) / pooled_sd
        effect_label = _effect_size_label(cohen_d)
    else:
        cohen_d = 0.0
        effect_label = "négligeable"

    df = (
        (var_a / n_a + var_b / n_b) ** 2
        / (
            (var_a / n_a) ** 2 / (n_a - 1)
            + (var_b / n_b) ** 2 / (n_b - 1)
        )
    )
    t_crit = stats.t.ppf(0.975, df)
    ci = [diff - t_crit * se, diff + t_crit * se]

    t_value = float(t_stat)
    p_value = float(p_value)

    if not math.isfinite(t_value) or not math.isfinite(p_value):
        result.update({
            "mean_a": round(mean_a, 3),
            "mean_b": round(mean_b, 3),
            "difference": round(diff, 3),
            "reason": (
                "Statistique de test non finie (données dégénérées) : "
                "test de Welch non exploitable."
            ),
        })
        return result

    result.update({
        "applicable": True,
        "mean_a": round(mean_a, 3),
        "mean_b": round(mean_b, 3),
        "difference": round(diff, 3),
        "t_stat": round(t_value, 4),
        "p_value": round(p_value, 4),
        "cohen_d": round(float(cohen_d), 3),
        "effect_size": effect_label,
        "ci95_difference": [round(ci[0], 3), round(ci[1], 3)],
        "significant_95": bool(p_value < 0.05)
    })

    return result


def _count_user_events(cursor, user_ids):
    """Nombre d'evenements rattaches a un ensemble d'utilisateurs."""

    user_ids = set(user_ids or ())

    if not user_ids:
        return 0

    placeholders = ",".join("?" for _ in user_ids)

    return cursor.execute(
        f"""
        SELECT COUNT(*) FROM events
        WHERE user_id IN ({placeholders})
        """,
        sorted(user_ids)
    ).fetchone()[0]


def _count_real_participants_by_version(cursor, demo_ids):
    """Repartition des participants REELS par version d'experience."""

    scope_sql, scope_params = _assignment_scope(demo_ids, include_demo=False)

    rows = cursor.execute(
        f"""
        SELECT COALESCE(a.experiment_version, ?) AS version,
               COUNT(DISTINCT a.user_id) AS students
        FROM ab_assignments a
        WHERE {scope_sql}
        GROUP BY COALESCE(a.experiment_version, ?)
        ORDER BY students DESC
        """,
        (LEGACY_EXPERIMENT_VERSION, *scope_params, LEGACY_EXPERIMENT_VERSION)
    ).fetchall()

    return [
        {"version": row["version"], "students": row["students"]}
        for row in rows
    ]


def compute_ab_test(experiment_version=None):
    """Rapport A/B en distinguant resultats REELS et comptes de demonstration.

    Structure :
    - `real` : groupes, statistiques et conclusion sur les participants reels
      (comptes `is_demo=1` EXCLUS, ainsi que tout compte non `real` :
      historique ou prepare non active) ; contient aussi la repartition par
      version d'experience (`versions`) ;
    - `demo` : metriques des comptes de demonstration, a titre indicatif,
      conservees mais jamais integrees aux conclusions scientifiques.

    `experiment_version` restreint l'analyse a un protocole donne. Par
    defaut (None), la version d'experience COURANTE (`exp_campaign_v1`) est
    utilisee : les conclusions scientifiques portent ainsi sur le protocole
    officiel, sans agreger retroactivement les anciennes experiences.
    """

    if experiment_version is None:
        experiment_version = CURRENT_EXPERIMENT_VERSION

    conn = get_connection()

    try:
        cursor = conn.cursor()

        # Comptes de demonstration (rapport `demo` a titre indicatif).
        demo_ids = get_demo_user_ids()

        # Comptes a EXCLURE des statistiques reelles : tout compte non `real`
        # (historique, demonstration, prepare non active). Garantit que seuls
        # les participants ayant consenti et active leur compte comptent.
        exclude_ids = get_non_participant_user_ids()

        # --- Resultats REELS (participants `real` uniquement) ---
        group_a = _group_metrics(
            cursor, "A", exclude_ids, include_demo=False,
            experiment_version=experiment_version
        )
        group_b = _group_metrics(
            cursor, "B", exclude_ids, include_demo=False,
            experiment_version=experiment_version
        )

        student_means_a = _get_group_student_ratings(
            cursor, "A", exclude_ids, experiment_version=experiment_version
        )
        student_means_b = _get_group_student_ratings(
            cursor, "B", exclude_ids, experiment_version=experiment_version
        )

        statistics_report = _statistical_analysis(
            student_means_a, student_means_b
        )
        statistics_report["n_ratings_a"] = group_a["feedback_count"]
        statistics_report["n_ratings_b"] = group_b["feedback_count"]

        conclusion = _build_conclusion(
            group_a, group_b, statistics_report
        )

        # --- Resultats des comptes de DEMONSTRATION (indicatifs) ---
        # Metriques descriptives, toujours exclues de l'analyse scientifique.
        demo_a = _group_metrics(
            cursor, "A", demo_ids, include_demo=True,
            experiment_version=None
        )
        demo_b = _group_metrics(
            cursor, "B", demo_ids, include_demo=True,
            experiment_version=None
        )

        demo_report = {
            "accounts": sorted(demo_ids),
            "accounts_count": len(demo_ids),
            "events_total": _count_user_events(cursor, demo_ids),
            "groups": {
                "A": demo_a,
                "B": demo_b
            },
            "note": (
                "Comptes de démonstration (is_demo=1) : métriques descriptives "
                "indicatives, EXCLUES des statistiques réelles, des tests et "
                "des conclusions scientifiques."
            )
        }

        return {
            "experiment_version": experiment_version,
            "real": {
                "experiment_version": experiment_version,
                "scope": (
                    "participants réels uniquement (account_type='real', "
                    "comptes historique/préparé/démo exclus) de la version "
                    f"{experiment_version}"
                ),
                "statistical_unit": STATISTICAL_UNIT_LABEL,
                "statistical_metric": STATISTICAL_METRIC_LABEL,
                "sample_limits": dict(SAMPLE_LIMITS),
                "groups": {
                    "A": group_a,
                    "B": group_b
                },
                "versions": _count_real_participants_by_version(
                    cursor, exclude_ids
                ),
                "statistics": statistics_report,
                "conclusion": conclusion
            },
            "demo": demo_report
        }

    finally:
        conn.close()
