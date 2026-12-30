import os
import hashlib
import json
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[3]

DATABASE_PATH = Path(
    os.getenv(
        "MOOCCUBEX_DB_PATH",
        str(BASE_DIR / "deployment" / "app" / "database" / "recommendations.db")
    )
)

# Format des identifiants pseudonymes du dataset MOOCCubeX (ex. U_1000129).
# Ces identifiants sont RESERVES : un etudiant reel ne doit jamais se les
# voir attribuer (option B : inscription libre sans identifiant existant).
DATASET_USER_PATTERN = re.compile(r"^U_\d+$")

# Prefixe des identifiants internes generes (independants du dataset).
INTERNAL_ID_PREFIX = "STU_"

# Identifiant interne pseudonymise : prefixe + 12 caracteres hexadecimaux.
INTERNAL_ID_BYTES = 6

# Identifiant de l'administrateur (personnalisable par variable d'environnement).
DEFAULT_ADMIN_USER_ID = os.getenv("MOOCCUBEX_ADMIN_ID", "admin")

# Nom de la variable d'environnement portant le mot de passe administrateur.
# AUCUN mot de passe par defaut n'est code en dur : le mot de passe est fourni
# par l'environnement et n'est jamais journalise.
ADMIN_PASSWORD_ENV_VAR = "MOOCCUBEX_ADMIN_PASSWORD"

# Fichier local (a droits restreints) ou est depose, au premier demarrage
# uniquement, un mot de passe administrateur aleatoire lorsque aucune variable
# d'environnement n'est fournie. Son contenu n'est jamais affiche dans les logs.
ADMIN_PASSWORD_FILE = BASE_DIR / "deployment" / ".admin_password"

# Anciens mots de passe administrateur par defaut (faibles) a NE PLUS accepter.
# Si le mot de passe de l'administrateur correspond a l'un d'eux et qu'aucune
# variable d'environnement n'est fournie, une rotation automatique est
# declenchee au demarrage (loi 09-08 : pas d'identifiant par defaut faible).
LEGACY_WEAK_ADMIN_PASSWORDS = (
    "admin",
    "admin123",
    "admin1234",
    "Admin123",
    "admin@123",
    "password",
    "password123",
    "123456",
    "12345678",
    "mooccubex",
    "mooccubex123",
)

# Versions de l'experience A/B (jamais modifiees retroactivement).
# `legacy_v1`       : affectations historiques (ancien protocole), gelees.
# `exp_tn_ta`       : protocole intermediaire (A=hybride, B=popularite),
#                     conserve pour tracabilite, gele.
# `exp_campaign_v1` : protocole OFFICIEL de la campagne terrain, conforme au
#                     cahier des charges : A = baseline popularite,
#                     B = hybride personnalise (voir GROUP_MODEL_MAP).
LEGACY_EXPERIMENT_VERSION = "legacy_v1"
PRIOR_EXPERIMENT_VERSION = "exp_tn_ta"
CURRENT_EXPERIMENT_VERSION = "exp_campaign_v1"

# Classification explicite des comptes etudiant (colonne `students.account_type`).
#   historical : compte du dataset MOOCCubeX (identifiant U_...)
#   demo       : compte de demonstration (users.is_demo = 1)
#   prepared   : compte prepare pour la campagne, PAS encore active par l'etudiant
#   real       : participant reel ayant consenti et active son compte
ACCOUNT_TYPE_HISTORICAL = "historical"
ACCOUNT_TYPE_DEMO = "demo"
ACCOUNT_TYPE_PREPARED = "prepared"
ACCOUNT_TYPE_REAL = "real"

# Tout type autre que `real` est EXCLU des statistiques scientifiques.
NON_PARTICIPANT_ACCOUNT_TYPES = (
    ACCOUNT_TYPE_HISTORICAL,
    ACCOUNT_TYPE_DEMO,
    ACCOUNT_TYPE_PREPARED,
)


def _generate_internal_id(cursor=None):
    """Genere un identifiant interne pseudonymise unique (format STU_<hex>).

    Le prefixe `STU_` garantit l'absence de collision avec les identifiants
    du dataset MOOCCubeX (format `U_<chiffres>`). Si un curseur est fourni,
    l'unicite est verifiee contre la colonne `users.internal_id`.
    """

    while True:
        internal_id = INTERNAL_ID_PREFIX + secrets.token_hex(INTERNAL_ID_BYTES)

        # Securite : ne jamais produire un identifiant au format dataset.
        if DATASET_USER_PATTERN.match(internal_id):
            continue

        if cursor is None:
            return internal_id

        exists = cursor.execute(
            "SELECT 1 FROM users WHERE internal_id = ?",
            (internal_id,)
        ).fetchone()

        if exists is None:
            return internal_id


def is_reserved_dataset_id(user_identifier):
    """Vrai si l'identifiant appartient au format reserve du dataset."""

    return isinstance(user_identifier, str) and bool(
        DATASET_USER_PATTERN.match(user_identifier)
    )


def generate_internal_id():
    """Retourne un identifiant interne pseudonymise unique (STU_<hex>)."""

    conn = get_connection()

    try:
        return _generate_internal_id(conn.cursor())

    finally:
        conn.close()


def get_connection():
    if "MOOCCUBEX_DATABASE_URL" in os.environ:
        from .postgres import connect
        return connect()
    conn = sqlite3.connect(DATABASE_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    postgres = "MOOCCUBEX_DATABASE_URL" in os.environ
    if not postgres:
        DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    conn = get_connection()
    cursor = conn.cursor()

    if postgres:
        cursor.execute("CREATE SCHEMA IF NOT EXISTS mooccubex")
        cursor.execute("REVOKE ALL ON SCHEMA mooccubex FROM PUBLIC")

    # Comptes utilisateurs (etudiants et administrateurs)
    # `is_demo` distingue les comptes de demonstration des vrais participants.
    # `internal_id` : identifiant interne pseudonymise, independant des IDs
    #                 MOOCCubeX (genere pour les comptes libres, backfille
    #                 pour les comptes existants).
    # `mooccubex_id` : identifiant historique du dataset, conserve
    #                  separement pour les comptes d'origine MOOCCubeX.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'student',
            is_demo INTEGER DEFAULT 0,
            internal_id TEXT,
            mooccubex_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Sessions actives (jetons d'authentification)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS registration_requests (
            request_id TEXT PRIMARY KEY,
            user_id TEXT UNIQUE NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
            fingerprint TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            role TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP NOT NULL
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS students (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT UNIQUE NOT NULL,
            consent BOOLEAN DEFAULT 0,
            cohort TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Centres d'interet choisis par l'etudiant lors de l'onboarding
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS student_themes (
            user_id TEXT NOT NULL,
            theme TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (user_id, theme)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS recommendations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            course_id TEXT NOT NULL,
            score REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            course_id TEXT NOT NULL,
            rating INTEGER CHECK(rating BETWEEN 1 AND 5),
            comment TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Index unique pour autoriser la mise a jour d'une evaluation
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_feedback_user_course
        ON feedback(user_id, course_id)
    """)

    # Affectation des etudiants a l'experience A/B
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ab_assignments (
            user_id TEXT PRIMARY KEY,
            group_name TEXT NOT NULL,
            model_name TEXT NOT NULL,
            experiment_version TEXT DEFAULT 'legacy_v1',
            cohort TEXT,
            assigned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # Journal des evenements (logs horodates pour le monitoring)
    # `cold_start` : 1 si la recommandation a ete servie en mode cold-start
    #                (etudiant sans embedding MF individuel).
    # `strategy`   : strategie reellement appliquee (mf_tfidf, tfidf_themes,
    #                popularity, personalized...).
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT,
            course_id TEXT,
            model_name TEXT,
            group_name TEXT,
            score REAL,
            latency_ms REAL,
            status_code INTEGER,
            endpoint TEXT,
            event_type TEXT NOT NULL,
            cold_start INTEGER DEFAULT 0,
            strategy TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_events_type
        ON events(event_type)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_events_user
        ON events(user_id)
    """)
    cursor.execute("""CREATE INDEX IF NOT EXISTS idx_events_user_type_id
                      ON events(user_id, event_type, id)""")
    cursor.execute("""CREATE INDEX IF NOT EXISTS idx_recommendations_user
                      ON recommendations(user_id, created_at)""")
    cursor.execute("""CREATE INDEX IF NOT EXISTS idx_sessions_user
                      ON sessions(user_id)""")

    # Feature store leger : features precompute par entite (user / course)
    # `version` : version du jeu de features (permet de tracer / invalider un
    #             rafraichissement complet, exigence "Feature Store versionne").
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feature_store (
            entity_type TEXT NOT NULL,
            entity_id TEXT NOT NULL,
            feature_name TEXT NOT NULL,
            value REAL,
            version INTEGER DEFAULT 1,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (entity_type, entity_id, feature_name)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_feature_store_entity
        ON feature_store(entity_type, entity_id)
    """)

    # Registre des versions du feature store (une ligne par rafraichissement).
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feature_versions (
            version INTEGER PRIMARY KEY,
            refreshed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            users_updated INTEGER DEFAULT 0,
            courses_updated INTEGER DEFAULT 0,
            note TEXT
        )
    """)

    # Instantanes statistiques du feature store par version (P6 - feature drift).
    # `scope` : 'real' = participants reels uniquement, 'all' = tous les comptes
    # non-demonstration. Permet de comparer deux versions successives sans
    # conserver chaque valeur individuelle.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS feature_snapshots (
            version INTEGER NOT NULL,
            scope TEXT NOT NULL,
            entity_type TEXT NOT NULL,
            feature_name TEXT NOT NULL,
            n_entities INTEGER NOT NULL DEFAULT 0,
            mean REAL,
            std REAL,
            min REAL,
            max REAL,
            captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (version, scope, entity_type, feature_name)
        )
    """)

    conn.commit()

    from app.learning import migrate
    migrate(cursor)
    conn.commit()

    # Migration : ajout de la colonne `is_demo` sur les bases anterieures.
    user_columns = {
        row["name"]
        for row in cursor.execute("PRAGMA table_info(users)").fetchall()
    }

    if "is_demo" not in user_columns:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN is_demo INTEGER DEFAULT 0"
        )
        conn.commit()

    # Migration (option B) : identifiant interne pseudonymise + identifiant
    # historique MOOCCubeX conserve separement.
    if "internal_id" not in user_columns:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN internal_id TEXT"
        )
        conn.commit()

    if "mooccubex_id" not in user_columns:
        cursor.execute(
            "ALTER TABLE users ADD COLUMN mooccubex_id TEXT"
        )
        conn.commit()

    # Pour les comptes historiques dont l'identifiant suit le format dataset,
    # on conserve cet identifiant dans `mooccubex_id` (sans rien supprimer).
    cursor.execute(
        """
        UPDATE users
        SET mooccubex_id = user_id
        WHERE mooccubex_id IS NULL
          AND user_id GLOB 'U_[0-9]*'
        """
    )

    # Pour tout compte sans identifiant interne (comptes historiques), on en
    # genere un unique afin que chaque utilisateur en possede un.
    existing_internal = {
        row["user_id"]
        for row in cursor.execute(
            "SELECT user_id FROM users WHERE internal_id IS NULL"
        ).fetchall()
    }

    for legacy_user_id in existing_internal:
        cursor.execute(
            "UPDATE users SET internal_id = ? WHERE user_id = ?",
            (_generate_internal_id(cursor), legacy_user_id)
        )

    conn.commit()

    # L'index unique n'est cree qu'apres la migration de la colonne.
    cursor.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_internal_id
        ON users(internal_id)
    """)

    # Migration (option B) : colonnes de cold-start sur le journal d'events.
    event_columns = {
        row["name"]
        for row in cursor.execute("PRAGMA table_info(events)").fetchall()
    }

    if "cold_start" not in event_columns:
        cursor.execute(
            "ALTER TABLE events ADD COLUMN cold_start INTEGER DEFAULT 0"
        )

    if "strategy" not in event_columns:
        cursor.execute(
            "ALTER TABLE events ADD COLUMN strategy TEXT"
        )

    # P6 : indicateur de cache Top-K par requete de recommandation (NULL pour
    # les evenements anterieurs, qui ne sont jamais comptes comme des hits).
    if "cache_hit" not in event_columns:
        cursor.execute(
            "ALTER TABLE events ADD COLUMN cache_hit INTEGER"
        )

    conn.commit()

    # Migration : colonne `version` du feature store (versionnage des features).
    feature_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(feature_store)"
        ).fetchall()
    }

    if "version" not in feature_columns:
        cursor.execute(
            "ALTER TABLE feature_store ADD COLUMN version INTEGER DEFAULT 1"
        )

    conn.commit()

    # Migration : version d'experience + cohorte sur les affectations A/B.
    assignment_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(ab_assignments)"
        ).fetchall()
    }

    if "experiment_version" not in assignment_columns:
        cursor.execute(
            "ALTER TABLE ab_assignments ADD COLUMN experiment_version TEXT"
        )

    if "cohort" not in assignment_columns:
        cursor.execute(
            "ALTER TABLE ab_assignments ADD COLUMN cohort TEXT"
        )

    conn.commit()

    # Backfill : les affectations anterieures restent la cohorte historique.
    cursor.execute(
        """
        UPDATE ab_assignments
        SET experiment_version = ?
        WHERE experiment_version IS NULL OR experiment_version = ''
        """,
        (LEGACY_EXPERIMENT_VERSION,)
    )

    # Migration : cohorte du profil etudiant.
    student_columns = {
        row["name"]
        for row in cursor.execute(
            "PRAGMA table_info(students)"
        ).fetchall()
    }

    if "cohort" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN cohort TEXT"
        )

    # Migration : profil etudiant (identite). Le nom et le prenom sont
    # obligatoires a l'inscription ; l'email sert aussi d'identifiant de
    # connexion et doit etre unique.
    if "first_name" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN first_name TEXT"
        )

    if "last_name" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN last_name TEXT"
        )

    if "email" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN email TEXT"
        )

    conn.commit()

    # Migration : classification explicite du compte etudiant + obligation de
    # changement de mot de passe (comptes prepares) + horodatage d'activation.
    if "account_type" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN account_type TEXT"
        )

    if "must_change_password" not in student_columns:
        cursor.execute(
            "ALTER TABLE students "
            "ADD COLUMN must_change_password INTEGER DEFAULT 0"
        )

    if "activated_at" not in student_columns:
        cursor.execute(
            "ALTER TABLE students ADD COLUMN activated_at TIMESTAMP"
        )

    conn.commit()

    # Backfill (idempotent) : renseigne seulement les comptes non classes.
    #   - comptes de demonstration (users.is_demo=1)  -> 'demo'
    #   - comptes du dataset (mooccubex_id renseigne) -> 'historical'
    #   - compte etudiant disposant d'un compte user  -> 'real'
    #   - lignes orphelines (aucun compte user, artefact/incomplet) -> 'demo'
    #     (exclues des statistiques reelles : aucune connexion possible)
    # Les comptes PREPARES de la campagne sont classes explicitement par le
    # script de preparation (pipelines/prepare_campaign.py), qui seul connait
    # la liste des 40 comptes concernes.
    cursor.execute(
        """
        UPDATE students
        SET account_type = CASE
            WHEN user_id IN (
                SELECT user_id FROM users WHERE is_demo = 1
            ) THEN ?
            WHEN user_id IN (
                SELECT user_id FROM users WHERE mooccubex_id IS NOT NULL
            ) THEN ?
            WHEN user_id IN (
                SELECT user_id FROM users WHERE role = 'student'
            ) THEN ?
            ELSE ?
        END
        WHERE account_type IS NULL OR account_type = ''
        """,
        (
            ACCOUNT_TYPE_DEMO,
            ACCOUNT_TYPE_HISTORICAL,
            ACCOUNT_TYPE_REAL,
            ACCOUNT_TYPE_DEMO,
        )
    )

    conn.commit()

    # Unicite de l'email : un email = un seul compte. Les valeurs NULL
    # (comptes historiques sans email) ne sont pas contraintes.
    cursor.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_students_email
        ON students(email)
        """
    )

    conn.commit()

    # Creation / synchronisation du compte administrateur.
    # Le mot de passe provient EXCLUSIVEMENT de la variable d'environnement
    # MOOCCUBEX_ADMIN_PASSWORD. Aucun mot de passe par defaut faible n'est code
    # en dur et aucune valeur n'est jamais journalisee.
    admin_row = cursor.execute(
        """
        SELECT password_hash FROM users
        WHERE user_id = ? AND role = 'admin'
        """,
        (DEFAULT_ADMIN_USER_ID,)
    ).fetchone()

    env_admin_password = os.getenv(ADMIN_PASSWORD_ENV_VAR)

    # Import local pour eviter une dependance circulaire
    from app.security import hash_password, verify_password

    if env_admin_password:

        if admin_row is None:

            cursor.execute(
                """
                INSERT INTO users (user_id, password_hash, role)
                VALUES (?, ?, 'admin')
                """,
                (DEFAULT_ADMIN_USER_ID, hash_password(env_admin_password))
            )

            conn.commit()

        elif not verify_password(
            env_admin_password, admin_row["password_hash"]
        ):

            # La variable d'environnement fait autorite : on remplace le mot de
            # passe existant (ex. ancien mot de passe par defaut) par celui-ci.
            cursor.execute(
                """
                UPDATE users SET password_hash = ?
                WHERE user_id = ? AND role = 'admin'
                """,
                (hash_password(env_admin_password), DEFAULT_ADMIN_USER_ID)
            )

            conn.commit()

    else:

        # Rotation forcee : un administrateur existant dont le mot de passe
        # est un ancien mot de passe par defaut faible doit etre reinitialise
        # (aucun identifiant par defaut faible ne doit rester actif).
        weak_legacy = admin_row is not None and any(
            verify_password(candidate, admin_row["password_hash"])
            for candidate in LEGACY_WEAK_ADMIN_PASSWORDS
        )

        if admin_row is None or weak_legacy:

            # Mot de passe aleatoire (jamais journalise), depose dans un
            # fichier local a consulter par l'exploitant.
            generated_password = secrets.token_urlsafe(18)

            if admin_row is None:

                cursor.execute(
                    """
                    INSERT INTO users (user_id, password_hash, role)
                    VALUES (?, ?, 'admin')
                    """,
                    (DEFAULT_ADMIN_USER_ID, hash_password(generated_password))
                )

            else:

                cursor.execute(
                    """
                    UPDATE users SET password_hash = ?
                    WHERE user_id = ? AND role = 'admin'
                    """,
                    (hash_password(generated_password), DEFAULT_ADMIN_USER_ID)
                )

            conn.commit()

            try:
                ADMIN_PASSWORD_FILE.write_text(
                    generated_password, encoding="utf-8"
                )
                told = f"Consultez le fichier local : {ADMIN_PASSWORD_FILE}"
            except OSError:
                told = (
                    "Definissez MOOCCUBEX_ADMIN_PASSWORD puis redemarrez "
                    "l'application pour fixer un mot de passe."
                )

            if weak_legacy:

                # Message SANS le mot de passe (uniquement l'emplacement).
                print(
                    "[SECURITE] Mot de passe administrateur par defaut faible "
                    "detecte : rotation automatique effectuee. Nouveau mot de "
                    "passe aleatoire. " + told
                )

            else:

                print(
                    "[SECURITE] Aucun MOOCCUBEX_ADMIN_PASSWORD defini : un mot "
                    "de passe administrateur aleatoire a ete genere. " + told
                )

    conn.close()

    # Nettoyage des sessions expirees au demarrage (bonne hygiene).
    try:
        delete_expired_sessions()
    except Exception:
        pass


# =====================================================
# FONCTIONS UTILISATEURS
# =====================================================

def create_user(
    user_id,
    password_hash,
    role="student",
    internal_id=None,
    mooccubex_id=None
):
    """Cree un utilisateur. Retourne False si l'identifiant existe deja.

    `user_id` reste la cle de relation utilisee par le reste du schema.
    Pour un compte cree librement (option B), `user_id` correspond a
    l'identifiant interne pseudonymise `STU_<hex>` et `mooccubex_id` reste
    NULL. Pour un compte historique, `mooccubex_id` conserve l'identifiant
    dataset d'origine.
    """

    conn = get_connection()

    try:
        cursor = conn.cursor()

        existing = cursor.execute(
            """
            SELECT 1 FROM users WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

        if existing is not None:
            return False

        if internal_id is None:
            internal_id = _generate_internal_id(cursor)

        cursor.execute(
            """
            INSERT INTO users
            (user_id, password_hash, role, internal_id, mooccubex_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, password_hash, role, internal_id, mooccubex_id)
        )

        conn.commit()

        return True

    finally:
        conn.close()


class RegistrationConflict(ValueError):
    """An email or account identifier was claimed by another registration."""


def registration_fingerprint(profile):
    # Passwords are never stored in the retry metadata, even as fast hashes.
    data = profile.model_dump(mode="json", exclude={"password", "request_id"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def get_registration_request(request_id):
    if request_id is None:
        return None
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT u.user_id, u.internal_id, u.password_hash, u.role, r.fingerprint
               FROM registration_requests r JOIN users u ON u.user_id = r.user_id
               WHERE r.request_id = ?""", (str(request_id),)
        ).fetchone()
        return dict(row) if row is not None else None
    finally:
        conn.close()


def create_registered_student(user_id, internal_id, password_hash, profile):
    """Save a validated registration in one transaction, including its profile.

    The unique email index arbitrates concurrent requests; a rejected profile
    must roll back the users row as well.
    """
    from app.schemas.auth import RegisterRequest

    profile = RegisterRequest.model_validate(profile)
    conn = get_connection()
    try:
        conn.execute(
            """INSERT INTO users (user_id, password_hash, role, internal_id)
               VALUES (?, ?, 'student', ?)""",
            (user_id, password_hash, internal_id),
        )
        conn.execute(
            """INSERT INTO students
               (user_id, first_name, last_name, email, consent, cohort,
                account_type, must_change_password, activated_at)
               VALUES (?, ?, ?, ?, 1, ?, 'real', 0, CURRENT_TIMESTAMP)""",
            (user_id, profile.first_name, profile.last_name, profile.email, profile.cohort),
        )
        for theme in dict.fromkeys(profile.themes):
            conn.execute(
                "INSERT INTO student_themes (user_id, theme) VALUES (?, ?)",
                (user_id, theme),
            )
        if profile.request_id is not None:
            conn.execute(
                """INSERT INTO registration_requests (request_id, user_id, fingerprint)
                   VALUES (?, ?, ?)""",
                (str(profile.request_id), user_id, registration_fingerprint(profile)),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if (getattr(exc, "sqlstate", None) == "23505"
                or getattr(exc, "sqlite_errorcode", None) in (
                    sqlite3.SQLITE_CONSTRAINT_UNIQUE, sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY)):
            raise RegistrationConflict(
                "Un compte existe déjà avec cet email ou cet identifiant."
            ) from exc
        raise
    finally:
        conn.close()


def get_user(user_id):
    """Retourne l'utilisateur ou None."""

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT user_id, password_hash, role, is_demo,
                   internal_id, mooccubex_id, created_at
            FROM users
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def set_user_password(user_id, password_hash):
    """Met a jour le mot de passe (hash) d'un utilisateur.

    Le mot de passe en clair n'est jamais stocke ni journalise. Retourne
    False si l'utilisateur n'existe pas.
    """

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            "UPDATE users SET password_hash = ? WHERE user_id = ?",
            (password_hash, user_id)
        )

        conn.commit()

        return cursor.rowcount > 0

    finally:
        conn.close()


def set_student_consent(user_id, consent):
    """Enregistre (ou met a jour) le consentement d'un etudiant."""

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO students (user_id, consent)
            VALUES (?, ?)

            ON CONFLICT(user_id)
            DO UPDATE SET consent = excluded.consent
            """,
            (user_id, 1 if consent else 0)
        )

        conn.commit()

    finally:
        conn.close()


def set_student_profile(user_id, first_name, last_name, email):
    """Enregistre (ou met a jour) l'identite de l'etudiant.

    `email` est normalise en minuscules par l'appelant (unicite logique).
    """

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO students (user_id, first_name, last_name, email)
            VALUES (?, ?, ?, ?)

            ON CONFLICT(user_id)
            DO UPDATE SET
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                email = excluded.email
            """,
            (user_id, first_name, last_name, email)
        )

        conn.commit()

    finally:
        conn.close()


def get_student_by_email(email):
    """Retourne le profil etudiant associe a un email, ou None."""

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT user_id, first_name, last_name, email, cohort
            FROM students
            WHERE email = ?
            """,
            (email,)
        ).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


# =====================================================
# FONCTIONS THEMES (ONBOARDING)
# =====================================================

def set_student_themes(user_id, themes):
    """Remplace les centres d'interet d'un etudiant."""

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            "DELETE FROM student_themes WHERE user_id = ?",
            (user_id,)
        )

        cursor.executemany(
            """
            INSERT OR IGNORE INTO student_themes (user_id, theme)
            VALUES (?, ?)
            """,
            [(user_id, theme) for theme in themes]
        )

        conn.commit()

    finally:
        conn.close()


def get_student_themes(user_id):
    """Retourne la liste des centres d'interet d'un etudiant."""

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT theme FROM student_themes
            WHERE user_id = ?
            ORDER BY created_at
            """,
            (user_id,)
        ).fetchall()

        return [row["theme"] for row in rows]

    finally:
        conn.close()


def set_student_cohort(user_id, cohort):
    """Enregistre (ou met a jour) la cohorte declaree d'un etudiant.

    `cohort` vaut 'TN', 'TA' ou None si l'etudiant n'a pas souhaite
    renseigner l'information (celle-ci reste volontaire).
    """

    conn = get_connection()

    try:
        conn.execute(
            """
            INSERT INTO students (user_id, cohort)
            VALUES (?, ?)

            ON CONFLICT(user_id)
            DO UPDATE SET cohort = excluded.cohort
            """,
            (user_id, cohort)
        )

        conn.commit()

    finally:
        conn.close()


def get_student_cohort(user_id):
    """Retourne la cohorte d'un etudiant ('TN', 'TA' ou None)."""

    conn = get_connection()

    try:
        row = conn.execute(
            "SELECT cohort FROM students WHERE user_id = ?",
            (user_id,)
        ).fetchone()

        return row["cohort"] if row is not None else None

    finally:
        conn.close()


# Types d'evenements traduisant une consultation effective d'un cours.
CONSUMED_EVENT_TYPES = ("click", "view_time", "completion", "feedback")


def get_user_consumed_courses(user_id):
    """Cours deja consultes ou evalues par un utilisateur (a exclure).

    Un cours est exclu des recommandations des lors qu'un evenement de
    consultation (clic, temps de vue, completion, evaluation) le concerne ou
    qu'une evaluation explicite existe dans `feedback`.
    """

    if not user_id:
        return set()

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT DISTINCT course_id FROM events
            WHERE user_id = ?
              AND course_id IS NOT NULL
              AND event_type IN ('click', 'view_time',
                                 'completion', 'feedback')
            UNION
            SELECT DISTINCT course_id FROM feedback
            WHERE user_id = ?
              AND course_id IS NOT NULL
            """,
            (user_id, user_id)
        ).fetchall()

        return {row["course_id"] for row in rows}

    finally:
        conn.close()


# Ponderations des signaux d'interaction, utilisees pour construire le profil
# dynamique d'un etudiant (personnalisation progressive, cf. Phase 4).
# Le clic est un signal FAIBLE (il ne vaut pas une completion) ; une evaluation
# basse (1-2 etoiles) est un signal NEGATIF et non un signal positif.
INTERACTION_WEIGHTS = {
    "click": 0.3,
    "completion": 3.0,
}

# Contribution d'une duree de visionnage : plafonnee a 60 s (1.5 au maximum).
VIEW_TIME_FULL_SECONDS = 60.0
VIEW_TIME_MAX_WEIGHT = 1.5

# Remise en cause progressive des anciennes interactions : une interaction
# vieille de 30 jours compte moitie moins, sans jamais disparaitre totalement
# (plancher 5 %). Le profil continue ainsi d'evoluer avec les preferences
# recentes sans reentrainement et sans oublier completement l'historique.
RECENCY_HALF_LIFE_DAYS = 30.0
RECENCY_MIN_FACTOR = 0.05


def _recency_factor(created_at, now=None):
    """Facteur de recence dans [0.05, 1.0] (1.0 si la date est illisible)."""

    if not created_at:
        return 1.0

    if now is None:
        now = datetime.now(timezone.utc)

    try:
        moment = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        age_days = max(0.0, (now - moment).total_seconds() / 86400.0)
    except (TypeError, ValueError):
        return 1.0

    return max(
        RECENCY_MIN_FACTOR,
        0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS),
    )


def get_user_interaction_signals(user_id):
    """Profil d'interaction dynamique d'un etudiant (Phase 4).

    Retourne :
      - ``positive_items`` : {course_id: poids} agrege a partir des signaux
        POSITIFS reellement observes (clic, temps de visionnage, completion,
        evaluation favorable) ;
      - ``negative_items`` : ensemble des cours dont la DERNIERE evaluation
        explicite est basse (1-2 etoiles) — a exclure et a ponderer
        negativement ;
      - ``n_events`` : nombre d'evenements pris en compte.

    Ponderations de base (documentees et reproductibles) :
      - completion            : +3.0
      - evaluation 5 etoiles  : +3.0 ; 4 etoiles : +2.0 ; 3 etoiles : neutre
      - evaluation 1-2 etoiles: signal NEGATIF (jamais positif)
      - temps de visionnage   : +min(score/60, 1) * 1.5
      - clic                  : +0.3 (signal faible)

    Chaque poids est multiplie par un facteur de recence (demi-vie 30 jours,
    plancher 5 %) : les preferences recentes pesent davantage que les
    anciennes. Pour une evaluation explicite, seule la derniere note du cours
    fait foi (une mauvaise note ancienne corrigee par une bonne note, ou
    inversement, est donc prise en compte).

    Aucune donnee n'est inventee : seuls les evenements reels sont agreges.
    """

    result = {
        "positive_items": {},
        "negative_items": set(),
        "n_events": 0,
    }

    if not user_id:
        return result

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT event_type, course_id, score, created_at
            FROM events
            WHERE user_id = ?
              AND course_id IS NOT NULL
              AND event_type IN ('click', 'view_time',
                                 'completion', 'feedback')
            ORDER BY id ASC
            """,
            (user_id,)
        ).fetchall()

    finally:
        conn.close()

    now = datetime.now(timezone.utc)
    latest_feedback = {}

    for row in rows:

        event_type = row["event_type"]
        course_id = row["course_id"]
        score = row["score"]
        recency = _recency_factor(row["created_at"], now)

        result["n_events"] += 1

        if event_type == "feedback":

            rating = int(score) if score is not None else 0
            # Lignes ordonnees par id croissant : la derniere note ecrite pour
            # ce cours remplace les precedentes.
            latest_feedback[course_id] = (rating, recency)
            continue

        if event_type == "view_time":

            seconds = float(score) if score is not None else 0.0
            weight = (
                min(max(seconds, 0.0) / VIEW_TIME_FULL_SECONDS, 1.0)
                * VIEW_TIME_MAX_WEIGHT
            )

        else:  # click / completion
            weight = INTERACTION_WEIGHTS[event_type]

        weight *= recency

        if weight > 0:
            result["positive_items"][course_id] = (
                result["positive_items"].get(course_id, 0.0) + weight
            )

    # La derniere evaluation explicite determine le signal positif/negatif.
    for course_id, (rating, recency) in latest_feedback.items():

        if rating >= 4:
            result["positive_items"][course_id] = (
                result["positive_items"].get(course_id, 0.0)
                + float(rating - 2) * recency
            )
        elif rating <= 2:
            result["negative_items"].add(course_id)

    # Un cours signale negatif ne doit pas figurer dans le profil positif.
    for course_id in result["negative_items"]:
        result["positive_items"].pop(course_id, None)

    return result


def get_user_history_summary(user_id, recommendation_limit=20):
    """Historique lisible d'un etudiant : consulte vs simplement recommande."""

    summary = {
        "consulted": [],
        "recommended_not_consumed": [],
        "n_exposures": 0,
    }

    if not user_id:
        return summary

    conn = get_connection()

    try:
        event_rows = conn.execute(
            """
            SELECT
                course_id,
                MAX(CASE WHEN event_type = 'click' THEN 1 ELSE 0 END)
                    AS clicked,
                MAX(CASE WHEN event_type = 'completion' THEN 1 ELSE 0 END)
                    AS completed,
                SUM(CASE WHEN event_type = 'view_time'
                         THEN COALESCE(score, 0) ELSE 0 END)
                    AS view_seconds,
                MAX(created_at) AS last_activity_at
            FROM events
            WHERE user_id = ?
              AND course_id IS NOT NULL
              AND event_type IN ('click', 'view_time', 'completion')
            GROUP BY course_id
            """,
            (user_id,)
        ).fetchall()

        feedback_rows = conn.execute(
            """
            SELECT course_id, rating, comment, created_at
            FROM feedback
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchall()

        exposure_rows = conn.execute(
            """
            SELECT course_id, MAX(created_at) AS last_exposed_at
            FROM events
            WHERE user_id = ?
              AND course_id IS NOT NULL
              AND event_type = 'recommendation_exposure'
            GROUP BY course_id
            ORDER BY last_exposed_at DESC
            """,
            (user_id,)
        ).fetchall()

        n_exposures = conn.execute(
            """
            SELECT COUNT(*) AS n FROM events
            WHERE user_id = ?
              AND event_type = 'recommendation_exposure'
            """,
            (user_id,)
        ).fetchone()["n"]

    finally:
        conn.close()

    summary["n_exposures"] = int(n_exposures or 0)

    feedback_by_course = {
        row["course_id"]: dict(row) for row in feedback_rows
    }

    consumed_ids = set(feedback_by_course)
    consulted_by_course = {}

    for row in event_rows:
        course_id = row["course_id"]
        consumed_ids.add(course_id)
        consulted_by_course[course_id] = {
            "course_id": course_id,
            "clicked": bool(row["clicked"]),
            "completed": bool(row["completed"]),
            "view_seconds": round(float(row["view_seconds"] or 0.0), 1),
            "view_minutes": round(float(row["view_seconds"] or 0.0) / 60.0, 1),
            "last_activity_at": row["last_activity_at"],
        }

    for course_id, feedback in feedback_by_course.items():
        entry = consulted_by_course.setdefault(
            course_id,
            {
                "course_id": course_id,
                "clicked": False,
                "completed": False,
                "view_seconds": 0.0,
                "view_minutes": 0.0,
                "last_activity_at": None,
            },
        )
        entry["rating"] = feedback["rating"]
        entry["comment"] = feedback["comment"]
        if feedback["created_at"] and (
            entry["last_activity_at"] is None
            or str(feedback["created_at"]) > str(entry["last_activity_at"])
        ):
            entry["last_activity_at"] = feedback["created_at"]

    consulted = list(consulted_by_course.values())
    consulted.sort(
        key=lambda item: str(item.get("last_activity_at") or ""),
        reverse=True,
    )
    summary["consulted"] = consulted

    recommended = []
    for row in exposure_rows:
        if row["course_id"] in consumed_ids:
            continue
        recommended.append(
            {
                "course_id": row["course_id"],
                "last_exposed_at": row["last_exposed_at"],
            }
        )
        if len(recommended) >= recommendation_limit:
            break

    summary["recommended_not_consumed"] = recommended

    return summary


# =====================================================
# FONCTIONS SESSIONS
# =====================================================

def create_session(token, user_id, role, expires_at):
    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO sessions (token, user_id, role, expires_at)
            VALUES (?, ?, ?, ?)
            """,
            (token, user_id, role, expires_at)
        )

        conn.commit()

    finally:
        conn.close()


def get_session(token):
    """Retourne la session valide ou None (supprime si expiree)."""

    from datetime import datetime, timezone

    conn = get_connection()

    try:
        cursor = conn.cursor()

        row = cursor.execute(
            """
            SELECT s.user_id, s.role, s.expires_at, u.role AS current_role
            FROM sessions s LEFT JOIN users u ON u.user_id = s.user_id
            WHERE s.token = ?
            """,
            (token,)
        ).fetchone()

        if row is None:
            return None

        try:
            expires_at = datetime.fromisoformat(row["expires_at"])
        except (ValueError, TypeError):
            expires_at = None

        if expires_at is not None and expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)

        if (expires_at is None or expires_at <= datetime.now(timezone.utc)
                or row["role"] not in ("student", "admin")
                or row["current_role"] != row["role"]):
            cursor.execute(
                "DELETE FROM sessions WHERE token = ?",
                (token,)
            )
            conn.commit()
            return None

        return {
            "user_id": row["user_id"],
            "role": row["role"]
        }

    finally:
        conn.close()


def delete_session(token):
    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            "DELETE FROM sessions WHERE token = ?",
            (token,)
        )

        conn.commit()

    finally:
        conn.close()


def delete_expired_sessions():
    """Supprime toutes les sessions dont la date d'expiration est passee."""

    from datetime import datetime, timezone

    conn = get_connection()
    removed = 0

    try:
        cursor = conn.cursor()
        rows = cursor.execute(
            "SELECT token, expires_at FROM sessions"
        ).fetchall()
        now = datetime.now(timezone.utc)

        for row in rows:
            try:
                expires_at = datetime.fromisoformat(row["expires_at"])
            except (ValueError, TypeError):
                expires_at = None

            if expires_at is not None and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)

            if expires_at is None or expires_at < now:
                cursor.execute(
                    "DELETE FROM sessions WHERE token = ?",
                    (row["token"],)
                )
                removed += 1

        conn.commit()
        return removed

    finally:
        conn.close()


def delete_user_sessions(user_id, except_token=None):
    """Invalide les sessions d'un utilisateur (sauf jeton courant eventuel)."""

    conn = get_connection()

    try:
        cursor = conn.cursor()

        if except_token:
            cursor.execute(
                "DELETE FROM sessions WHERE user_id = ? AND token != ?",
                (user_id, except_token)
            )
        else:
            cursor.execute(
                "DELETE FROM sessions WHERE user_id = ?",
                (user_id,)
            )

        removed = cursor.rowcount
        conn.commit()
        return removed

    finally:
        conn.close()


# =====================================================
# FONCTIONS EXPERIENCE A/B
# =====================================================

def get_assignment(user_id):
    """Retourne l'affectation A/B d'un utilisateur ou None."""

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT user_id, group_name, model_name,
                   experiment_version, cohort, assigned_at
            FROM ab_assignments
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def get_recommendation_revision(user_id):
    """Shared cache revision, including changes made by other API workers."""
    conn = get_connection()
    try:
        row = conn.execute(
            """SELECT MAX(id) AS revision FROM events WHERE user_id = ?
               AND event_type IN ('click', 'view_time', 'completion', 'feedback')""",
            (user_id,),
        ).fetchone()
        return row["revision"] or 0
    finally:
        conn.close()


def save_assignment(
    user_id,
    group_name,
    model_name,
    experiment_version=None,
    cohort=None
):
    """Enregistre l'affectation d'un utilisateur (sans ecraser l'existante)."""

    conn = get_connection()

    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO ab_assignments
            (user_id, group_name, model_name, experiment_version, cohort)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, group_name, model_name, experiment_version, cohort)
        )

        conn.commit()

    finally:
        conn.close()


def get_all_assignments():
    """Retourne toutes les affectations A/B."""

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT user_id, group_name, model_name,
                   experiment_version, cohort, assigned_at
            FROM ab_assignments
            """
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


# =====================================================
# COMPTES DE DEMONSTRATION (is_demo)
# =====================================================

def set_user_demo(user_id, is_demo=True):
    """Marque (ou demarque) un compte comme compte de demonstration."""

    conn = get_connection()

    try:
        conn.execute(
            "UPDATE users SET is_demo = ? WHERE user_id = ?",
            (1 if is_demo else 0, user_id)
        )
        conn.commit()

    finally:
        conn.close()


def is_demo_user(user_id):
    """Vrai si le compte est marque comme compte de demonstration."""

    if not user_id:
        return False

    conn = get_connection()

    try:
        row = conn.execute(
            "SELECT is_demo FROM users WHERE user_id = ?",
            (user_id,)
        ).fetchone()

        return bool(row["is_demo"]) if row is not None else False

    finally:
        conn.close()


def get_demo_user_ids():
    """Ensemble des identifiants explicitement marques is_demo=1."""

    conn = get_connection()

    try:
        rows = conn.execute(
            "SELECT user_id FROM users WHERE is_demo = 1"
        ).fetchall()

        return {row["user_id"] for row in rows}

    finally:
        conn.close()


def get_student_user_ids(exclude_demo=True):
    """Identifiants des etudiants enregistres (dataset + inscription libre).

    Sert de reference pour l'ETL : seuls de vrais comptes etudiants comptent.
    Les comptes de demonstration sont exclus par defaut.
    """

    conn = get_connection()

    try:
        query = "SELECT user_id FROM users WHERE role = 'student'"

        if exclude_demo:
            query += " AND is_demo = 0"

        rows = conn.execute(query).fetchall()

        return {row["user_id"] for row in rows}

    finally:
        conn.close()


# =====================================================
# CLASSIFICATION DES COMPTES (historical / demo / prepared / real)
# =====================================================

def set_account_type(user_id, account_type):
    """Fixe le type de compte d'un etudiant (voir ACCOUNT_TYPE_*)."""

    conn = get_connection()

    try:
        conn.execute(
            "UPDATE students SET account_type = ? WHERE user_id = ?",
            (account_type, user_id)
        )
        conn.commit()

    finally:
        conn.close()


def set_must_change_password(user_id, must_change=True):
    """Active/desactive l'obligation de changer le mot de passe."""

    conn = get_connection()

    try:
        conn.execute(
            "UPDATE students SET must_change_password = ? WHERE user_id = ?",
            (1 if must_change else 0, user_id)
        )
        conn.commit()

    finally:
        conn.close()


def get_student_account(user_id):
    """Retourne la ligne de profil etudiant (classification incluse)."""

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT user_id, consent, cohort, first_name, last_name, email,
                   account_type, must_change_password, activated_at
            FROM students
            WHERE user_id = ?
            """,
            (user_id,)
        ).fetchone()

        return dict(row) if row is not None else None

    finally:
        conn.close()


def get_accounts_by_type(account_type):
    """Identifiants des comptes etudiant d'un type donne."""

    conn = get_connection()

    try:
        rows = conn.execute(
            "SELECT user_id FROM students WHERE account_type = ?",
            (account_type,)
        ).fetchall()

        return {row["user_id"] for row in rows}

    finally:
        conn.close()


def activate_student_account(user_id):
    """Promeut un compte prepare en participant REEL (activation + consentement).

    Fixe `account_type='real'`, leve l'obligation de changement de mot de
    passe et horodate l'activation. Ne s'applique jamais retroactivement aux
    comptes historiques ou de demonstration (garde-fou : le compte doit
    exister).
    """

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            UPDATE students
            SET account_type = ?,
                must_change_password = 0,
                activated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (ACCOUNT_TYPE_REAL, user_id)
        )

        conn.commit()

        return cursor.rowcount > 0

    finally:
        conn.close()


def get_non_participant_user_ids():
    """Identifiants a EXCLURE des statistiques scientifiques.

    Tout compte etudiant dont `account_type` est different de `real`
    (historique, demonstration, prepare) est exclu. Les comptes
    `users.is_demo = 1` le sont egalement, par precaution.
    """

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT user_id FROM students
            WHERE account_type IS NULL OR account_type != ?
            UNION
            SELECT user_id FROM users WHERE is_demo = 1
            """,
            (ACCOUNT_TYPE_REAL,)
        ).fetchall()

        return {row["user_id"] for row in rows}

    finally:
        conn.close()


def get_real_participant_ids():
    """Identifiants des participants REELS (activés, consentis) de la campagne.

    Seuls les comptes `students.account_type = 'real'` disposant d'un compte
    utilisateur etudiant non marque demonstration sont retenus. Comptes
    historiques, prepares non actives et comptes demo sont exclus.
    """

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT s.user_id AS user_id
            FROM students s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.account_type = ? AND s.consent = 1
              AND u.role = 'student'
              AND u.is_demo = 0
            """,
            (ACCOUNT_TYPE_REAL,)
        ).fetchall()

        return {row["user_id"] for row in rows}

    finally:
        conn.close()


def get_campaign_start():
    """Horodatage de la premiere activation d'un participant reel.

    Retourne None si aucun participant reel n'a encore active son compte : la
    periode de campagne n'existe pas encore et les mesures operationnelles
    rattachees a cette periode doivent etre declarees insuffisantes.
    """

    conn = get_connection()

    try:
        row = conn.execute(
            """
            SELECT MIN(s.activated_at) AS start_at
            FROM students s
            JOIN users u ON u.user_id = s.user_id
            WHERE s.account_type = ?
              AND s.activated_at IS NOT NULL
              AND u.role = 'student'
              AND u.is_demo = 0
            """,
            (ACCOUNT_TYPE_REAL,)
        ).fetchone()

        return row["start_at"] if row is not None else None

    finally:
        conn.close()


# =====================================================
# JOURNALISATION DES EVENEMENTS (LOGS)
# =====================================================

def log_event(
    user_id,
    event_type,
    course_id=None,
    model_name=None,
    group_name=None,
    score=None,
    latency_ms=None,
    status_code=None,
    endpoint=None,
    cold_start=0,
    strategy=None
):
    """Enregistre un evenement horodate dans le journal.

    `cold_start` vaut 1 lorsque la recommandation a ete servie en cold-start
    (profil sans embedding MF individuel). `strategy` documente la strategie
    reellement appliquee (mf_tfidf, tfidf_themes, popularity, ...).
    """

    conn = get_connection()

    try:
        if event_type == "completion":
            claimed = conn.execute("""INSERT INTO course_completions(user_id,course_id)
                VALUES (?,?) ON CONFLICT DO NOTHING""", (user_id,course_id))
            if not claimed.rowcount:
                conn.rollback()
                return
        conn.execute(
            """
            INSERT INTO events
            (user_id, course_id, model_name, group_name, score,
             latency_ms, status_code, endpoint, event_type,
             cold_start, strategy)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id, course_id, model_name, group_name, score,
                latency_ms, status_code, endpoint, event_type,
                1 if cold_start else 0, strategy
            )
        )

        conn.commit()

    finally:
        conn.close()


def log_exposures(
    user_id,
    group_name,
    model_name,
    items,
    latency_ms=None,
    cold_start=0,
    strategy=None,
    cache_hit=None,
    save_recommendations=False
):
    """Journalise en lot les recommandations reellement exposees.

    `items` est la liste des recommandations renvoyees a l'etudiant.
    `cache_hit` : True/False si la liste a ete servie depuis le cache Top-K,
    None si l'information n'est pas disponible (evenements historiques).
    """

    if not items:
        return

    cache_hit_value = None if cache_hit is None else (1 if cache_hit else 0)

    conn = get_connection()

    try:
        if save_recommendations:
            conn.executemany(
                """INSERT INTO recommendations (user_id, course_id, score)
                   VALUES (?, ?, ?)""",
                [(user_id, item["course_id"], item["score"]) for item in items],
            )
        conn.executemany(
            """
            INSERT INTO events
            (user_id, course_id, model_name, group_name, score,
             latency_ms, event_type, cold_start, strategy, cache_hit)
            VALUES (?, ?, ?, ?, ?, ?, 'recommendation_exposure', ?, ?, ?)
            """,
            [
                (
                    user_id,
                    item.get("course_id"),
                    model_name,
                    group_name,
                    item.get("score"),
                    latency_ms,
                    1 if cold_start else 0,
                    strategy,
                    cache_hit_value
                )
                for item in items
            ]
        )

        conn.commit()

    finally:
        conn.close()


def purge_feature_store(entity_type=None, entity_id=None):
    """Supprime des features derivees (droit a l'effacement).

    Sans argument : vide tout le feature store. Avec `entity_type` et/ou
    `entity_id` : cible une entite precise (ex. un utilisateur).
    """

    conn = get_connection()

    try:
        clauses, params = [], []

        if entity_type is not None:
            clauses.append("entity_type = ?")
            params.append(entity_type)

        if entity_id is not None:
            clauses.append("entity_id = ?")
            params.append(entity_id)

        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""

        cursor = conn.execute(f"DELETE FROM feature_store{where}", params)
        deleted = cursor.rowcount
        conn.commit()

        return deleted

    finally:
        conn.close()


def get_feature_store_versions():
    """Liste les versions du feature store (plus recente en premier)."""

    conn = get_connection()

    try:
        rows = conn.execute(
            """
            SELECT version, refreshed_at, users_updated, courses_updated, note
            FROM feature_versions
            ORDER BY version DESC
            """
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()

