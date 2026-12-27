"""Feature store leger adosse a SQLite.

Precalcule et sert des features par entite (etudiant / cours) a partir du
journal d'evenements (`events`). Objectif : eviter de recalculer les
statistiques d'interaction a chaque requete et fournir une base reutilisable
pour l'entrainement et le monitoring.

Portee volontairement minimale :
- une table cle/valeur `feature_store(entity_type, entity_id, feature_name)`;
- un rafraichissement (recalcul complet) a partir de la table `events`;
- une lecture par entite.
"""

from app.database.db import get_connection
import statistics


USER_ENTITY = "user"
COURSE_ENTITY = "course"

# Declenchement du rafraichissement AUTOMATIQUE : au moins ce nombre de
# nouveaux evenements ET ce delai minimal (secondes) ecoules depuis le dernier
# rafraichissement sont requis (evite un recalcul a chaque interaction).
AUTO_REFRESH_MIN_NEW_EVENTS = 25
AUTO_REFRESH_MIN_INTERVAL_SECONDS = 300


# =====================================================
# ECRITURE / LECTURE BAS NIVEAU
# =====================================================

def upsert_features(entity_type, entity_id, features, version=1):
    """Insere ou met a jour les features d'une entite (avec version)."""

    if not features:
        return

    conn = get_connection()

    try:
        conn.executemany(
            """
            INSERT INTO feature_store
            (entity_type, entity_id, feature_name, value, version, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(entity_type, entity_id, feature_name)
            DO UPDATE SET
                value = excluded.value,
                version = excluded.version,
                updated_at = CURRENT_TIMESTAMP
            """,
            [
                (entity_type, entity_id, name, float(value), int(version))
                for name, value in features.items()
            ]
        )

        conn.commit()

    finally:
        conn.close()


def get_features(entity_type, entity_id):
    """Retourne les features d'une entite sous forme de dictionnaire."""

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT feature_name, value
            FROM feature_store
            WHERE entity_type = ? AND entity_id = ?
            """,
            (entity_type, entity_id)
        ).fetchall()

        return {row["feature_name"]: row["value"] for row in rows}

    finally:
        conn.close()


# =====================================================
# CONSTRUCTION A PARTIR DU JOURNAL D'EVENEMENTS
# =====================================================

def refresh_user_features(version=1):
    """Recalcule les features de tous les etudiants presents dans `events`.

    Les comptes de DEMONSTRATION (`users.is_demo = 1`) sont EXCLUS : leurs
    interactions ne doivent jamais alimenter les features servant a
    l'entrainement / au monitoring des participants reels.
    """

    conn = get_connection()

    try:
        quiz = {r["user_id"]:r for r in conn.execute(
            "SELECT user_id,COUNT(*) AS n,AVG(score) AS average FROM quiz_attempts GROUP BY user_id")}
        rows = conn.execute(
            """
            SELECT
                user_id,
                SUM(CASE WHEN event_type = 'recommendation_exposure'
                         THEN 1 ELSE 0 END) AS n_exposures,
                SUM(CASE WHEN event_type = 'click'
                         THEN 1 ELSE 0 END) AS n_clicks,
                SUM(CASE WHEN event_type = 'view_time'
                         THEN 1 ELSE 0 END) AS n_views,
                SUM(CASE WHEN event_type = 'completion'
                         THEN 1 ELSE 0 END) AS n_completions,
                SUM(CASE WHEN event_type = 'view_time'
                         THEN COALESCE(score, 0) ELSE 0 END) AS total_view_time,
                SUM(CASE WHEN event_type = 'feedback'
                         THEN 1 ELSE 0 END) AS n_feedbacks,
                MAX(strftime('%s', created_at)) AS last_activity
            FROM events
            WHERE user_id IS NOT NULL
              AND user_id NOT IN (
                  SELECT user_id FROM users WHERE is_demo = 1
              )
            GROUP BY user_id
            """
        ).fetchall()

    finally:
        conn.close()

    updated = 0

    for row in rows:

        n_exposures = int(row["n_exposures"] or 0)
        n_clicks = int(row["n_clicks"] or 0)
        n_views = int(row["n_views"] or 0)
        n_completions = int(row["n_completions"] or 0)
        n_feedbacks = int(row["n_feedbacks"] or 0)
        total_view_time = float(row["total_view_time"] or 0.0)

        features = {
            "n_exposures": n_exposures,
            "n_clicks": n_clicks,
            "n_views": n_views,
            "n_completions": n_completions,
            "n_feedbacks": n_feedbacks,
            "total_view_time": total_view_time,
            "avg_view_time": (
                total_view_time / n_views if n_views else 0.0
            ),
            "ctr": n_clicks / n_exposures if n_exposures else 0.0,
            "completion_rate": (
                n_completions / n_exposures if n_exposures else 0.0
            ),
            "last_activity": float(row["last_activity"] or 0.0),
        }

        if row["user_id"] in quiz:
            scores=quiz[row["user_id"]]
            features.update(quiz_count=scores["n"],quiz_mean=scores["average"])
        upsert_features(USER_ENTITY, row["user_id"], features, version=version)
        updated += 1

    return updated


def refresh_course_features(version=1):
    """Recalcule les features de tous les cours presents dans `events`.

    Les evenements issus des comptes de DEMONSTRATION sont EXCLUS
    (coherence avec `refresh_user_features`).
    """

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT
                course_id,
                SUM(CASE WHEN event_type = 'recommendation_exposure'
                         THEN 1 ELSE 0 END) AS n_exposures,
                SUM(CASE WHEN event_type = 'click'
                         THEN 1 ELSE 0 END) AS n_clicks,
                SUM(CASE WHEN event_type = 'completion'
                         THEN 1 ELSE 0 END) AS n_completions
            FROM events
            WHERE course_id IS NOT NULL
              AND (user_id IS NULL OR user_id NOT IN (
                  SELECT user_id FROM users WHERE is_demo = 1
              ))
            GROUP BY course_id
            """
        ).fetchall()

    finally:
        conn.close()

    updated = 0

    for row in rows:

        n_exposures = int(row["n_exposures"] or 0)
        n_clicks = int(row["n_clicks"] or 0)
        n_completions = int(row["n_completions"] or 0)

        features = {
            "n_exposures": n_exposures,
            "n_clicks": n_clicks,
            "n_completions": n_completions,
            "ctr": n_clicks / n_exposures if n_exposures else 0.0,
        }

        upsert_features(COURSE_ENTITY, row["course_id"], features, version=version)
        updated += 1

    return updated


def _next_version(conn):
    row = conn.execute(
        "SELECT COALESCE(MAX(version), 0) + 1 AS v FROM feature_versions"
    ).fetchone()
    return int(row["v"])


def _record_feature_snapshots(conn, version):
    """Instantanes statistiques par feature pour une version (P6 drift).

    Deux portees :
    - `all`  : toutes les entites presentes dans le feature store (comptes
      de demonstration deja exclus par la construction des features) ;
    - `real` : entites utilisateurs des participants REELS uniquement
      (`students.account_type = 'real'`), utilisees par le feature drift.
    """

    real_ids = {
        row["user_id"]
        for row in conn.execute(
            """
            SELECT s.user_id
            FROM students s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.account_type = 'real'
              AND u.role = 'student'
              AND u.is_demo = 0
            """
        ).fetchall()
    }

    rows = conn.execute(
        """
        SELECT entity_type, entity_id, feature_name, value
        FROM feature_store
        WHERE version = ?
        """,
        (version,),
    ).fetchall()

    buckets = {}

    for row in rows:

        if row["value"] is None:
            continue

        value = float(row["value"])

        buckets.setdefault(
            ("all", row["entity_type"], row["feature_name"]), []
        ).append(value)

        if row["entity_type"] == "user" and row["entity_id"] in real_ids:
            buckets.setdefault(
                ("real", "user", row["feature_name"]), []
            ).append(value)

    if not buckets:
        return 0

    conn.executemany(
        """
        INSERT INTO feature_snapshots
        (version, scope, entity_type, feature_name,
         n_entities, mean, std, min, max)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(version, scope, entity_type, feature_name) DO UPDATE SET
            n_entities = excluded.n_entities,
            mean = excluded.mean,
            std = excluded.std,
            min = excluded.min,
            max = excluded.max,
            captured_at = CURRENT_TIMESTAMP
        """,
        [
            (
                version,
                scope,
                entity_type,
                feature_name,
                len(values),
                statistics.fmean(values),
                statistics.pstdev(values) if len(values) > 1 else 0.0,
                min(values),
                max(values),
            )
            for (scope, entity_type, feature_name), values in sorted(
                buckets.items()
            )
        ],
    )

    return len(buckets)


def refresh_all(note=""):
    """Recalcule les features etudiants et cours sous une NOUVELLE version.

    Chaque rafraichissement incremente la version du feature store et est
    journalise dans `feature_versions` (tracabilite / versionnage). Un
    instantane statistique par feature est conserve dans `feature_snapshots`
    pour le feature drift.
    """

    conn = get_connection()

    try:
        version = _next_version(conn)

    finally:
        conn.close()

    users_updated = refresh_user_features(version=version)
    courses_updated = refresh_course_features(version=version)

    conn = get_connection()

    try:
        conn.execute(
            """
            INSERT INTO feature_versions
            (version, users_updated, courses_updated, note)
            VALUES (?, ?, ?, ?)
            """,
            (version, users_updated, courses_updated, note)
        )
        conn.execute("DELETE FROM recent_sequence")
        conn.execute("""INSERT INTO recent_sequence(user_id,pos,course_id,event_type,version)
            SELECT user_id,pos,course_id,event_type,? FROM (
                SELECT e.user_id,e.course_id,e.event_type,
                       ROW_NUMBER() OVER (PARTITION BY e.user_id ORDER BY e.created_at DESC,e.id DESC) AS pos
                FROM events e JOIN users u ON u.user_id=e.user_id
                JOIN students s ON s.user_id=e.user_id
                WHERE u.is_demo=0 AND s.consent=1 AND e.course_id IS NOT NULL
                AND e.event_type IN ('click','feedback','completion','view_time')
            ) AS ordered WHERE pos<=20""",(version,))
        snapshots_recorded = _record_feature_snapshots(conn, version)
        conn.commit()

    finally:
        conn.close()

    return {
        "version": version,
        "users_updated": users_updated,
        "courses_updated": courses_updated,
        "snapshots_recorded": snapshots_recorded,
    }


# =====================================================
# RAFRAICHISSEMENT AUTOMATIQUE / PLANIFIE + RESUME
# =====================================================

def _latest_version_row(conn):
    return conn.execute(
        """
        SELECT version, refreshed_at, users_updated, courses_updated, note
        FROM feature_versions
        ORDER BY version DESC
        LIMIT 1
        """
    ).fetchone()


def bootstrap_feature_store():
    """Cree une premiere version si le registre est vide (au demarrage).

    Corrige le probleme initial de la table `feature_versions` vide : une
    version est TOUJOURS enregistree, meme sans aucune interaction.
    Retourne le resultat du rafraichissement, ou None si deja initialise.
    """

    conn = get_connection()

    try:
        count = conn.execute(
            "SELECT COUNT(*) AS c FROM feature_versions"
        ).fetchone()["c"]

    finally:
        conn.close()

    if int(count) > 0:
        return None

    return refresh_all(note="Bootstrap automatique au demarrage")


def ensure_snapshots_for_latest_version():
    """Cree les instantanes de la version active s'ils n'existent pas encore.

    Fournit un point de reference au feature drift pour la version courante
    (ex. apres activation de P6) sans creer de nouvelle version.
    """

    conn = get_connection()

    try:
        last = _latest_version_row(conn)

        if last is None:
            return None

        version = last["version"]

        existing = conn.execute(
            "SELECT COUNT(*) AS c FROM feature_snapshots WHERE version = ?",
            (version,),
        ).fetchone()["c"]

        if int(existing) > 0:
            return None

        recorded = _record_feature_snapshots(conn, version)
        conn.commit()

    finally:
        conn.close()

    return {"version": version, "snapshots_recorded": recorded}


def maybe_refresh(
    note="Rafraichissement automatique",
    min_new_events=AUTO_REFRESH_MIN_NEW_EVENTS,
    min_interval_seconds=AUTO_REFRESH_MIN_INTERVAL_SECONDS,
):
    """Rafraichit le feature store si assez de NOUVEAUX evenements existent.

    Rafraichissement AUTOMATIQUE declenche apres des interactions : il n'a lieu
    que si (a) au moins `min_new_events` evenements sont survenus depuis la
    derniere version ET (b) `min_interval_seconds` se sont ecoules. Sinon,
    aucune action ({"refreshed": False}).
    """

    conn = get_connection()

    try:
        last = _latest_version_row(conn)

        if last is None:
            should_refresh = True
            new_events = None

        else:
            last_ts = last["refreshed_at"]

            row = conn.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM events WHERE created_at > ?) AS n_new
                """,
                (last_ts,),
            ).fetchone()
            new_events = int(row["n_new"] or 0)

            elapsed_row = conn.execute(
                """
                SELECT strftime('%s', 'now') - strftime('%s', ?) AS elapsed
                """,
                (last_ts,),
            ).fetchone()
            elapsed = int(elapsed_row["elapsed"] or 0)

            should_refresh = (
                new_events >= int(min_new_events)
                and elapsed >= int(min_interval_seconds)
            )

    finally:
        conn.close()

    if not should_refresh:
        return {"refreshed": False, "new_events_since_last": new_events}

    result = refresh_all(note=note)
    result["refreshed"] = True
    result["new_events_since_last"] = new_events
    return result


def get_feature_store_summary():
    """Resume du feature store pour le dashboard administrateur.

    Retourne la version active, la date du dernier rafraichissement, le nombre
    de features calculees (utilisateurs + cours) et le nombre d'entites.
    """

    conn = get_connection()

    try:
        last = _latest_version_row(conn)

        def _count(sql):
            return int(conn.execute(sql).fetchone()["c"])

        n_user_features = _count(
            "SELECT COUNT(*) AS c FROM feature_store WHERE entity_type = 'user'"
        )
        n_course_features = _count(
            "SELECT COUNT(*) AS c FROM feature_store WHERE entity_type = 'course'"
        )
        n_user_entities = _count(
            "SELECT COUNT(DISTINCT entity_id) AS c FROM feature_store "
            "WHERE entity_type = 'user'"
        )
        n_course_entities = _count(
            "SELECT COUNT(DISTINCT entity_id) AS c FROM feature_store "
            "WHERE entity_type = 'course'"
        )
        n_versions = _count("SELECT COUNT(*) AS c FROM feature_versions")

    finally:
        conn.close()

    return {
        "active_version": last["version"] if last else None,
        "last_refreshed_at": last["refreshed_at"] if last else None,
        "n_versions": n_versions,
        "users_updated_last": last["users_updated"] if last else 0,
        "courses_updated_last": last["courses_updated"] if last else 0,
        "n_user_features": n_user_features,
        "n_course_features": n_course_features,
        "n_total_features": n_user_features + n_course_features,
        "n_user_entities": n_user_entities,
        "n_course_entities": n_course_entities,
    }
