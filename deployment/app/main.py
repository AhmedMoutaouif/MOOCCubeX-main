import csv
import json
import os
import re
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.services.recommender import (
    recommender,
    MODEL_LABELS,
    GROUP_MODEL_MAP,
    course_display_name,
    course_original_name
)
from app.services.experiment import (
    assign_group,
    get_user_assignment,
    compute_ab_test
)
from app.services.final_dashboard import (
    compute_final_dashboard,
    RECRUITMENT_TARGET_STUDENTS,
    RECRUITMENT_TARGET_INTERACTIONS,
    INTERACTION_EVENT_TYPES
)
from app.services import feature_store as feature_store_service
from app.services import model_registry
from app.services.analytics import (
    compute_quality_metrics,
    compute_drift_metrics,
    compute_monitoring_metrics,
    INSUFFICIENT_LABEL
)
from app.schemas.feedback import FeedbackCreate
from app.schemas.auth import (
    RegisterRequest,
    LoginRequest,
    ChangePasswordRequest,
    ActivateRequest,
    ThemesUpdateRequest
)
from app.schemas.events import EventCreate, IMPLICIT_EVENT_TYPES
from app.database.db import (
    get_connection,
    init_db,
    create_user,
    get_user,
    set_user_password,
    generate_internal_id,
    is_reserved_dataset_id,
    set_student_consent,
    set_student_themes,
    get_student_themes,
    set_student_cohort,
    set_student_profile,
    get_student_by_email,
    get_student_account,
    set_must_change_password,
    activate_student_account,
    get_user_consumed_courses,
    get_user_interaction_signals,
    get_user_history_summary,
    get_assignment,
    log_event,
    log_exposures,
    get_demo_user_ids,
    get_real_participant_ids,
    get_campaign_start,
    purge_feature_store,
    get_feature_store_versions,
    delete_user_sessions,
    CURRENT_EXPERIMENT_VERSION,
    ACCOUNT_TYPE_PREPARED,
    ACCOUNT_TYPE_REAL
)
from app.themes import (
    MIN_THEMES,
    MAX_THEMES,
    is_valid_theme,
    theme_choices
)
from app.security import (
    hash_password,
    verify_password,
    start_session,
    end_session,
    get_current_user,
    require_admin,
    require_student
)


# Racine du projet (deployment/app/main.py -> MOOCCubeX-main)
BASE_DIR = Path(__file__).resolve().parents[2]

# Metriques qualite hors ligne (evaluation sur jeu de validation)
MODEL_COMPARISON_PATH = (
    BASE_DIR / "data" / "processed" / "comparison_validation_common.csv"
)

# Etude d'ablation hors ligne complete (HR@K, MRR@K, ILD, Coverage, Novelty).
OFFLINE_ABLATION_PATH = (
    BASE_DIR / "reports" / "final" / "phase2_ablation_models.csv"
)

# Rapport du dernier ETL (statut reel) et registre des modeles (reentrainement).
ETL_REPORT_PATH = BASE_DIR / "data" / "processed" / "etl_report.json"

# Cohortes admises pour la campagne terrain TN / TA.
# L'information est volontaire : une valeur vide / absente reste valide.
VALID_COHORTS = {"TN", "TA"}

# Validation minimale d'une adresse email (sans dependance externe).
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Origines autorisees pour CORS et pour les requetes mutantes (protection
# CSRF/XSRF par verification de l'en-tete Origin). Liste explicite uniquement,
# surchargeable par MOOCCUBEX_CORS_ORIGINS (valeurs separees par des virgules).
DEFAULT_CORS_ORIGINS = (
    "http://localhost:8501",
    "http://127.0.0.1:8501",
)


def _configured_cors_origins():
    raw = os.getenv("MOOCCUBEX_CORS_ORIGINS", "")
    if not raw.strip():
        return list(DEFAULT_CORS_ORIGINS)
    origins = [
        item.strip().rstrip("/")
        for item in raw.split(",")
        if item.strip()
    ]
    return origins or list(DEFAULT_CORS_ORIGINS)


CORS_ALLOWED_ORIGINS = _configured_cors_origins()


def _demo_filter(demo_ids):
    """Fragment SQL + parametres EXCLUANT les comptes de demonstration.

    Le fragment s'applique sur l'alias `a` (table ab_assignments).
    """

    demo_ids = set(demo_ids or ())

    if not demo_ids:
        return "1 = 1", []

    placeholders = ",".join("?" for _ in demo_ids)

    return f"a.user_id NOT IN ({placeholders})", sorted(demo_ids)


# =====================================================
# CACHE TOP-K AU NIVEAU API (EN MEMOIRE)
# =====================================================
#
# Objectif : eviter de recalculer le classement Top-K pour des requetes
# identiques (meme etudiant, meme modele, meme top_k, meme lambda, meme
# profil). Invalidation explicite apres feedback, changement de profil,
# changement de lambda (present dans la cle) ou changement de modele
# (purge globale). TTL de securite pour ne jamais servir une donnee trop
# ancienne.

_CACHE = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_SECONDS = 300.0
_CACHE_MAX_ENTRIES = 5000
_CACHE_STATS = {"hits": 0, "misses": 0, "invalidations": 0}


def _profile_signature(user_id):
    """Signature du profil pertinente pour la personnalisation (themes)."""

    try:
        return tuple(sorted(get_student_themes(user_id) or ()))

    except Exception:
        return ()


def _cache_key(user_id, model_name, top_k, lambda_param):
    return (
        user_id,
        model_name,
        int(top_k),
        round(float(lambda_param), 4),
        _profile_signature(user_id),
    )


def _cache_get(key):
    now = time.time()

    with _CACHE_LOCK:
        entry = _CACHE.get(key)

        if entry is None:
            _CACHE_STATS["misses"] += 1
            return None

        value, expires = entry

        if expires < now:
            del _CACHE[key]
            _CACHE_STATS["misses"] += 1
            return None

        _CACHE_STATS["hits"] += 1
        return value


def _cache_set(key, value):
    with _CACHE_LOCK:
        if len(_CACHE) >= _CACHE_MAX_ENTRIES:
            # Eviction FIFO d'environ 10 % des entrees les plus anciennes.
            for old_key in list(_CACHE.keys())[: max(1, _CACHE_MAX_ENTRIES // 10)]:
                del _CACHE[old_key]

        _CACHE[key] = (value, time.time() + _CACHE_TTL_SECONDS)


def _cache_invalidate_user(user_id):
    with _CACHE_LOCK:
        keys = [k for k in _CACHE if k[0] == user_id]
        for k in keys:
            del _CACHE[k]
        _CACHE_STATS["invalidations"] += len(keys)
        return len(keys)


def _cache_invalidate_all():
    with _CACHE_LOCK:
        n = len(_CACHE)
        _CACHE.clear()
        _CACHE_STATS["invalidations"] += n
        return n


def get_cache_stats():
    with _CACHE_LOCK:
        return {
            "entries": len(_CACHE),
            "ttl_seconds": _CACHE_TTL_SECONDS,
            "max_entries": _CACHE_MAX_ENTRIES,
            "hits": _CACHE_STATS["hits"],
            "misses": _CACHE_STATS["misses"],
            "invalidations": _CACHE_STATS["invalidations"],
            "hit_rate": (
                round(
                    _CACHE_STATS["hits"]
                    / (_CACHE_STATS["hits"] + _CACHE_STATS["misses"]),
                    4,
                )
                if (_CACHE_STATS["hits"] + _CACHE_STATS["misses"])
                else 0.0
            ),
        }


# =====================================================
# FEATURE STORE : RAFRAICHISSEMENT AUTOMATIQUE (BEST EFFORT)
# =====================================================

def _maybe_auto_refresh_feature_store():
    """Declenche un rafraichissement automatique du feature store si assez de
    nouvelles interactions sont survenues. Best effort : ne doit jamais faire
    echouer la requete d'interaction de l'etudiant.
    """

    try:
        return feature_store_service.maybe_refresh(
            note="Rafraichissement automatique (post-interaction)"
        )
    except Exception as exc:  # pragma: no cover - best effort
        print("Feature store auto-refresh ignore :", exc)
        return {"refreshed": False, "error": str(exc)}


# =====================================================
# INITIALISATION DE LA BASE DE DONNEES
# =====================================================

init_db()
from app.learning import router as learning_router

# Initialisation du Feature Store : garantit qu'au moins une version existe
# dans `feature_versions` (corrige le probleme de registre vide au demarrage).
try:
    feature_store_service.bootstrap_feature_store()
    feature_store_service.ensure_snapshots_for_latest_version()
except Exception as _exc:  # pragma: no cover - best effort au demarrage
    print("Feature store bootstrap ignore :", _exc)


# =====================================================
# CONFIGURATION DE L'API
# =====================================================

app = FastAPI(
    title="MOOCCubeX Recommendation API",
    description=(
        "API de recommandation éducative avec "
        "expérience A/B (personnalisé vs popularité)"
    ),
    version="1.3.0"
)

app.include_router(learning_router)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ALLOWED_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
    max_age=600,
)


@app.middleware("http")
async def enforce_origin_for_mutations(request: Request, call_next):
    """Protection CSRF/XSRF : refuse les mutations issues d'une origine
    non autorisee (le jeton Bearer n'est jamais envoye automatiquement)."""

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin and origin.rstrip("/") not in CORS_ALLOWED_ORIGINS:
            return JSONResponse(
                status_code=403,
                content={
                    "detail": "Origine non autorisée (protection CSRF/XSRF)."
                }
            )

    return await call_next(request)


# =====================================================
# MIDDLEWARE : JOURNALISATION DES REQUETES (LATENCE, ERREURS)
# =====================================================

@app.middleware("http")
async def log_requests(request: Request, call_next):

    start = time.perf_counter()

    response = await call_next(request)

    duration_ms = (time.perf_counter() - start) * 1000

    try:
        log_event(
            user_id=None,
            event_type="api_request",
            latency_ms=round(duration_ms, 3),
            status_code=response.status_code,
            endpoint=request.url.path
        )
    except Exception:
        # Le logging ne doit jamais faire echouer une requete
        pass

    return response


# =====================================================
# ROUTE : ACCUEIL
# =====================================================

@app.get("/")
def home():
    return {
        "message": "MOOCCubeX Recommendation API",
        "status": "running",
        "version": "1.3.0"
    }


# =====================================================
# ROUTE : VERIFICATION DE L'API
# =====================================================

@app.get("/health")
def health_check():
    return {
        "status": "healthy",
        "service": "recommendation-api"
    }


# =====================================================
# AUTHENTIFICATION
# =====================================================

@app.post("/auth/register")
def register(payload: RegisterRequest):

    # Consentement obligatoire (loi 09-08)
    if not payload.consent:

        raise HTTPException(
            status_code=400,
            detail="Le consentement est obligatoire."
        )

    # Onboarding : les themes peuvent etre choisis juste apres l'inscription
    # (parcours guide). S'ils sont fournis ici, ils doivent respecter 3-5.
    themes = list(dict.fromkeys(payload.themes))

    if themes and (
        len(themes) < MIN_THEMES or len(themes) > MAX_THEMES
    ):

        raise HTTPException(
            status_code=400,
            detail=(
                f"Choisissez entre {MIN_THEMES} et {MAX_THEMES} thèmes."
            )
        )

    invalid_themes = [
        t for t in themes
        if not is_valid_theme(t) or t not in recommender.available_themes
    ]

    if invalid_themes:

        raise HTTPException(
            status_code=400,
            detail=f"Thème(s) invalide(s) : {', '.join(invalid_themes)}."
        )

    # Cohorte facultative (information volontaire) : 'TN', 'TA' ou None.
    cohort = payload.cohort

    if cohort is not None:

        cohort = cohort.strip().upper()

        if cohort == "":
            cohort = None

        elif cohort not in VALID_COHORTS:

            raise HTTPException(
                status_code=400,
                detail="Cohorte invalide : valeurs admises TN ou TA."
            )

    # --- Identite de l'etudiant (nom, prenom, email) ---
    # Champs obligatoires. L'email est unique et sert aussi d'identifiant
    # de connexion : il est normalise (minuscules).
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    email = payload.email.strip().lower()

    if not first_name or not last_name:

        raise HTTPException(
            status_code=400,
            detail="Le nom et le prénom sont obligatoires."
        )

    if not EMAIL_PATTERN.match(email):

        raise HTTPException(
            status_code=400,
            detail="Adresse email invalide."
        )

    if get_student_by_email(email) is not None:

        raise HTTPException(
            status_code=409,
            detail="Un compte existe déjà avec cet email."
        )

    # --- Gestion de l'identifiant (option B : inscription libre) ---
    # Un etudiant reel ne se voit jamais attribuer l'identifiant d'un
    # utilisateur du dataset. Si aucun identifiant n'est fourni, on genere
    # un identifiant interne pseudonymise (STU_<hex>).
    requested_id = (payload.user_id or "").strip()

    if requested_id:

        if is_reserved_dataset_id(requested_id):

            raise HTTPException(
                status_code=400,
                detail=(
                    "Cet identifiant est réservé (format MOOCCubeX). "
                    "Choisissez un autre identifiant."
                )
            )

        if get_user(requested_id) is not None:

            raise HTTPException(
                status_code=409,
                detail="Un compte existe déjà avec cet identifiant."
            )

        internal_id = generate_internal_id()
        user_id = requested_id

    else:

        internal_id = generate_internal_id()
        user_id = internal_id

    created = create_user(
        user_id,
        hash_password(payload.password),
        role="student",
        internal_id=internal_id
    )

    if not created:

        raise HTTPException(
            status_code=409,
            detail="Un compte existe déjà avec cet identifiant."
        )

    # Enregistrement du consentement de l'etudiant
    set_student_consent(user_id, True)

    # Enregistrement des themes d'onboarding
    set_student_themes(user_id, themes)

    # Enregistrement de la cohorte (avant l'affectation : elle y est reprise)
    set_student_cohort(user_id, cohort)

    # Enregistrement de l'identite (nom, prenom, email)
    set_student_profile(user_id, first_name, last_name, email)

    # Consentement + themes + identite renseignes : inscription libre = compte
    # participant REEL (horodate pour la periode de campagne / monitoring P6).
    activate_student_account(user_id)

    # Affectation de l'etudiant a un groupe de l'experience A/B
    # (version courante `exp_campaign_v1`, cohorte declaree reprise
    # automatiquement). Convention : A = popularite (temoin), B = hybride.
    assignment = assign_group(user_id)

    token = start_session(user_id, "student")

    return {
        "message": "Compte créé avec succès.",
        "token": token,
        "user_id": user_id,
        "internal_id": internal_id,
        "role": "student",
        "group": assignment["group_name"],
        "model": assignment["model_name"],
        "experiment_version": assignment["experiment_version"],
        "cohort": assignment["cohort"],
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "themes": themes,
        "needs_interest_selection": len(themes) < MIN_THEMES,
    }


@app.get("/themes")
def list_themes():
    """Catalogue des themes disponibles pour l'onboarding."""

    return {
        "themes": theme_choices(recommender.available_themes),
        "min_themes": MIN_THEMES,
        "max_themes": MAX_THEMES
    }


@app.post("/auth/login")
def login(payload: LoginRequest):

    identifier = (payload.user_id or "").strip()

    # Connexion par identifiant OU par adresse email.
    user = get_user(identifier)

    if user is None:

        student = get_student_by_email(identifier.lower())

        if student is not None:
            user = get_user(student["user_id"])

    if user is None or not verify_password(
        payload.password,
        user["password_hash"]
    ):

        raise HTTPException(
            status_code=401,
            detail="Identifiant ou mot de passe incorrect."
        )

    token = start_session(user["user_id"], user["role"])

    response = {
        "message": "Connexion réussie.",
        "token": token,
        "user_id": user["user_id"],
        "internal_id": user.get("internal_id"),
        "role": user["role"]
    }

    # Un etudiant est rattache a un groupe de l'experience A/B
    if user["role"] == "student":

        assignment = get_user_assignment(user["user_id"])

        response["group"] = assignment["group_name"]
        response["model"] = assignment["model_name"]

        # Etat du compte : distingue un compte PREPARE (non encore active)
        # d'un participant REEL. Le frontend force le changement de mot de
        # passe temporaire et l'activation (consentement + themes).
        account = get_student_account(user["user_id"])
        student_themes = get_student_themes(user["user_id"])
        response["themes"] = student_themes

        if account is not None:
            response["account_type"] = account.get("account_type")
            response["must_change_password"] = bool(
                account.get("must_change_password")
            )
            response["activated_at"] = account.get("activated_at")
            response["needs_activation"] = (
                account.get("account_type") == ACCOUNT_TYPE_PREPARED
            )
            response["first_name"] = account.get("first_name")
            response["last_name"] = account.get("last_name")
            response["email"] = account.get("email")
            response["cohort"] = (
                account.get("cohort") or response.get("cohort")
            )
            response["needs_interest_selection"] = (
                account.get("account_type") == ACCOUNT_TYPE_REAL
                and len(student_themes) < MIN_THEMES
            )

    return response


@app.post("/auth/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user: dict = Depends(get_current_user)
):
    """Changement de mot de passe (obligatoire a la 1re connexion d'un
    compte PREPARE, facultatif ensuite).

    Le mot de passe est verifie puis remplace (hash uniquement). Le drapeau
    `must_change_password` est leve. Aucun mot de passe n'est journalise.
    """

    user = get_user(current_user["user_id"])

    if user is None:

        raise HTTPException(status_code=404, detail="Utilisateur introuvable.")

    if not verify_password(payload.current_password, user["password_hash"]):

        raise HTTPException(
            status_code=401,
            detail="Mot de passe actuel incorrect."
        )

    set_user_password(user["user_id"], hash_password(payload.new_password))
    set_must_change_password(user["user_id"], False)
    revoked_other_sessions = delete_user_sessions(
        user["user_id"], except_token=current_user["token"]
    )

    return {
        "message": "Mot de passe modifié avec succès.",
        "must_change_password": False,
        "revoked_other_sessions": revoked_other_sessions
    }


@app.post("/auth/activate")
def activate_account(
    payload: ActivateRequest,
    current_user: dict = Depends(get_current_user)
):
    """Activation d'un compte PREPARE par l'etudiant lui-meme.

    Exige le consentement personnel (loi 09-08) et l'onboarding (centres
    d'interet). Ce n'est qu'a l'issue de cette etape que le compte devient
    un participant REEL (account_type='real') comptabilise dans les
    statistiques scientifiques. Le mot de passe temporaire doit avoir ete
    change au prealable.
    """

    if current_user["role"] != "student":

        raise HTTPException(
            status_code=403,
            detail="Réservé aux comptes étudiants."
        )

    user_id = current_user["user_id"]

    account = get_student_account(user_id)

    if account is None:

        raise HTTPException(status_code=404, detail="Compte introuvable.")

    if account.get("account_type") == ACCOUNT_TYPE_REAL:

        return {
            "message": "Compte déjà activé.",
            "account_type": ACCOUNT_TYPE_REAL,
            "activated_at": account.get("activated_at")
        }

    # Consentement obligatoire (loi 09-08)
    if not payload.consent:

        raise HTTPException(
            status_code=400,
            detail="Le consentement est obligatoire."
        )

    # Le mot de passe temporaire doit avoir ete change avant l'activation.
    if account.get("must_change_password"):

        raise HTTPException(
            status_code=403,
            detail="Changement de mot de passe requis avant l'activation."
        )

    # Onboarding : validation des themes (centres d'interet)
    themes = list(dict.fromkeys(payload.themes))

    if len(themes) < MIN_THEMES or len(themes) > MAX_THEMES:

        raise HTTPException(
            status_code=400,
            detail=(
                f"Choisissez entre {MIN_THEMES} et {MAX_THEMES} thèmes."
            )
        )

    invalid_themes = [
        t for t in themes
        if not is_valid_theme(t) or t not in recommender.available_themes
    ]

    if invalid_themes:

        raise HTTPException(
            status_code=400,
            detail=f"Thème(s) invalide(s) : {', '.join(invalid_themes)}."
        )

    # Cohorte facultative (information volontaire) : 'TN', 'TA' ou None.
    cohort = payload.cohort

    if cohort is not None:

        cohort = cohort.strip().upper()

        if cohort == "":
            cohort = None

        elif cohort not in VALID_COHORTS:

            raise HTTPException(
                status_code=400,
                detail="Cohorte invalide : valeurs admises TN ou TA."
            )

    # Enregistrement du consentement, des themes et de la cohorte.
    set_student_consent(user_id, True)
    set_student_themes(user_id, themes)

    if cohort is not None:
        set_student_cohort(user_id, cohort)

    # Promotion en participant REEL + horodatage de l'activation.
    activate_student_account(user_id)

    # Affectation A/B (creee si absente ; preservee sinon). La cohorte
    # declaree est reprise pour un equilibrage stratifie.
    assignment = get_user_assignment(user_id)

    _cache_invalidate_user(user_id)

    account = get_student_account(user_id)

    return {
        "message": "Compte activé. Bienvenue dans l'expérience.",
        "user_id": user_id,
        "account_type": ACCOUNT_TYPE_REAL,
        "activated_at": account.get("activated_at") if account else None,
        "group": assignment["group_name"],
        "model": assignment["model_name"],
        "experiment_version": assignment["experiment_version"],
        "cohort": assignment["cohort"],
        "themes": themes
    }


@app.post("/auth/logout")
def logout(current_user: dict = Depends(get_current_user)):

    end_session(current_user["token"])

    return {"message": "Déconnexion réussie."}


@app.get("/auth/me")
def me(current_user: dict = Depends(get_current_user)):

    user = get_user(current_user["user_id"])

    response = {
        "user_id": current_user["user_id"],
        "internal_id": user.get("internal_id") if user else None,
        "mooccubex_id": user.get("mooccubex_id") if user else None,
        "role": current_user["role"]
    }

    if current_user["role"] == "student":

        assignment = get_user_assignment(current_user["user_id"])

        response["group"] = assignment["group_name"]
        response["model"] = assignment["model_name"]
        response["experiment_version"] = assignment["experiment_version"]
        response["cohort"] = assignment["cohort"]
        response["themes"] = get_student_themes(current_user["user_id"])

        # Etat du compte (compte PREPARE non activ\u00e9 vs participant REEL) :
        # permet au frontend de re-appliquer le flux obligatoire (changement
        # de mot de passe, activation) apres un rafraichissement de page.
        account = get_student_account(current_user["user_id"])

        if account is not None:
            response["account_type"] = account.get("account_type")
            response["must_change_password"] = bool(
                account.get("must_change_password")
            )
            response["activated_at"] = account.get("activated_at")
            response["needs_activation"] = (
                account.get("account_type") == ACCOUNT_TYPE_PREPARED
            )
            # Profil affiche dans l'espace etudiant (jamais de mot de passe).
            response["first_name"] = account.get("first_name")
            response["last_name"] = account.get("last_name")
            response["email"] = account.get("email")
            response["needs_interest_selection"] = (
                account.get("account_type") == ACCOUNT_TYPE_REAL
                and len(response.get("themes") or []) < MIN_THEMES
            )

    return response


@app.put("/students/{user_id}/themes")
def update_student_themes(
    user_id: str,
    payload: ThemesUpdateRequest,
    current_user: dict = Depends(get_current_user)
):
    """Mise a jour des centres d'interet (3 a 5 themes valides)."""

    if (
        current_user["role"] != "admin"
        and current_user["user_id"] != user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    if get_user(user_id) is None:
        raise HTTPException(status_code=404, detail="Étudiant introuvable.")

    themes = list(dict.fromkeys(payload.themes))

    if len(themes) < MIN_THEMES or len(themes) > MAX_THEMES:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Choisissez entre {MIN_THEMES} et {MAX_THEMES} thèmes."
            )
        )

    invalid_themes = [
        theme for theme in themes
        if not is_valid_theme(theme)
        or theme not in recommender.available_themes
    ]

    if invalid_themes:
        raise HTTPException(
            status_code=400,
            detail=f"Thème(s) invalide(s) : {', '.join(invalid_themes)}."
        )

    set_student_themes(user_id, themes)
    _cache_invalidate_user(user_id)

    return {
        "message": "Centres d'intérêt mis à jour.",
        "user_id": user_id,
        "themes": themes,
    }


# =====================================================
# ROUTE : RECOMMANDATIONS
# =====================================================

@app.get("/recommend/{user_id}")
def get_recommendations(
    user_id: str,
    top_k: int = Query(default=10, ge=1, le=50),
    lambda_param: float = Query(default=1.0, ge=0.0, le=1.0),
    current_user: dict = Depends(get_current_user)
):

    # Un etudiant ne peut consulter que ses propres recommandations
    if (
        current_user["role"] != "admin"
        and current_user["user_id"] != user_id
    ):

        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    # Determination du modele a servir selon le groupe A/B de l'etudiant
    assignment = get_user_assignment(user_id)

    if assignment is None:

        raise HTTPException(
            status_code=404,
            detail="Étudiant non affecté à l'expérience."
        )

    model_name = assignment["model_name"]

    # Themes choisis par l'etudiant lors de l'onboarding
    student_themes = get_student_themes(user_id)

    # Cours deja consultes : exclus des recommandations (cold-start inclus)
    consumed_courses = get_user_consumed_courses(user_id)

    # Profil dynamique issu des interactions REELLES (Phase 4) : ponderation
    # des clics / temps de visionnage / completions / evaluations, positives et
    # negatives. Permet le fold-in MF pour les comptes STU_ sans embedding.
    interaction_profile = get_user_interaction_signals(user_id)

    try:
        start = time.perf_counter()

        # Cache Top-K : cle = (user, modele, top_k, lambda, profil).
        cache_key = _cache_key(user_id, model_name, top_k, lambda_param)
        cached = _cache_get(cache_key)

        if cached is not None:
            # Copie defensive : l'objet en cache ne doit jamais etre mute.
            results = [dict(course) for course in cached[0]]
            strategy_meta = cached[1]
            served_from_cache = True
        else:
            results, strategy_meta = recommender.recommend_with_meta(
                user_id=user_id,
                model_name=model_name,
                top_k=top_k,
                lambda_param=lambda_param,
                themes=student_themes,
                exclude_course_ids=consumed_courses,
                interaction_profile=interaction_profile
            )
            _cache_set(
                cache_key,
                ([dict(course) for course in results], strategy_meta)
            )
            served_from_cache = False

        latency_ms = (time.perf_counter() - start) * 1000

        conn = get_connection()

        try:
            cursor = conn.cursor()

            for course in results:

                field = course.get("field")

                if field is None or (
                    isinstance(field, float) and field != field
                ):
                    course["field"] = "Non renseigné"

                cursor.execute(
                    """
                    INSERT INTO recommendations
                    (user_id, course_id, score)
                    VALUES (?, ?, ?)
                    """,
                    (
                        user_id,
                        course["course_id"],
                        course["score"]
                    )
                )

            conn.commit()

        finally:
            conn.close()

        # Journalisation des recommandations reellement exposees (avec latence,
        # mode cold-start et strategie reellement appliquee)
        log_exposures(
            user_id=user_id,
            group_name=assignment["group_name"],
            model_name=model_name,
            items=results,
            latency_ms=round(latency_ms, 3),
            cold_start=strategy_meta["cold_start"],
            strategy=strategy_meta["strategy"],
            cache_hit=served_from_cache
        )

        return {
            "user_id": user_id,
            "total": len(results),
            "group": assignment["group_name"],
            "model": model_name,
            "model_label": MODEL_LABELS.get(model_name, model_name),
            "strategy": strategy_meta["strategy"],
            "cold_start": strategy_meta["cold_start"],
            "has_mf_embedding": strategy_meta["has_mf_embedding"],
            "n_positive_interactions": strategy_meta.get(
                "n_positive_interactions", 0
            ),
            "n_negative_interactions": strategy_meta.get(
                "n_negative_interactions", 0
            ),
            "profile_mode": strategy_meta.get("profile_mode"),
            "recent_interactions_used": strategy_meta.get(
                "recent_interactions_used", False
            ),
            "theme_boost_applied": strategy_meta.get(
                "theme_boost_applied", False
            ),
            "positive_interaction_weight": strategy_meta.get(
                "positive_interaction_weight", 0.0
            ),
            "lambda_param": lambda_param,
            "cache_hit": served_from_cache,
            # Perimetre pedagogique/linguistique M2 SIE applique (identique A/B).
            "pedagogical_filter": strategy_meta.get("pedagogical_filter"),
            "diversity_ild": recommender.intra_list_diversity(
                [course["course_id"] for course in results]
            ),
            "recommendations": results
        }

    except ValueError as e:
        raise HTTPException(
            status_code=404,
            detail=str(e)
        )


# =====================================================
# ROUTE : ENREGISTRER OU MODIFIER UNE EVALUATION
# =====================================================

@app.post("/feedback")
def submit_feedback(
    feedback: FeedbackCreate,
    current_user: dict = Depends(require_student)
):

    if current_user["user_id"] != feedback.user_id:

        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            INSERT INTO feedback
            (user_id, course_id, rating, comment)
            VALUES (?, ?, ?, ?)

            ON CONFLICT(user_id, course_id)
            DO UPDATE SET
                rating = excluded.rating,
                comment = excluded.comment,
                created_at = CURRENT_TIMESTAMP
            WHERE feedback.rating <> excluded.rating
               OR COALESCE(feedback.comment,'') <> COALESCE(excluded.comment,'')
            """,
            (
                feedback.user_id,
                feedback.course_id,
                feedback.rating,
                feedback.comment
            )
        )

        if not cursor.rowcount:
            conn.rollback()
            return {"message": "Évaluation inchangée", "user_id": feedback.user_id,
                    "course_id": feedback.course_id, "rating": feedback.rating}
        conn.commit()

        # Invalidation du cache Top-K : le profil de l'etudiant a change.
        _cache_invalidate_user(feedback.user_id)

        # Journalisation de l'evaluation explicite (feedback)
        assignment = get_assignment(feedback.user_id)

        log_event(
            user_id=feedback.user_id,
            event_type="feedback",
            course_id=feedback.course_id,
            model_name=(assignment["model_name"] if assignment else None),
            group_name=(assignment["group_name"] if assignment else None),
            score=feedback.rating
        )

        # Mise a jour des features (versionnement) apres l'interaction.
        _maybe_auto_refresh_feature_store()

        return {
            "message": "Evaluation enregistree ou mise a jour",
            "user_id": feedback.user_id,
            "course_id": feedback.course_id,
            "rating": feedback.rating
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : EVENEMENTS IMPLICITES (CLIC, DUREE, COMPLETION)
# =====================================================

@app.post("/events")
def log_user_event(
    event: EventCreate,
    current_user: dict = Depends(require_student)
):

    if current_user["user_id"] != event.user_id:

        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    if event.event_type not in IMPLICIT_EVENT_TYPES:

        raise HTTPException(
            status_code=400,
            detail="Type d'événement implicite non autorisé."
        )

    if not event.course_id:
        raise HTTPException(422, "Cours obligatoire")
    if event.event_type == "view_time" and (not event.value or not 0 < event.value <= 3600):
        raise HTTPException(422, "Durée invalide")
    assignment = get_user_assignment(event.user_id)

    # Un clic ou une durée de consultation n'est JAMAIS une satisfaction :
    # il est journalise comme evenement implicite, distinct du feedback explicite.
    log_event(
        user_id=event.user_id,
        event_type=event.event_type,
        course_id=event.course_id,
        model_name=assignment["model_name"],
        group_name=assignment["group_name"],
        score=event.value
    )

    # Invalidation du cache Top-K : nouvelles interactions de l'etudiant.
    _cache_invalidate_user(event.user_id)

    # Mise a jour des features (versionnement) apres l'interaction.
    _maybe_auto_refresh_feature_store()

    return {
        "message": "Événement enregistré",
        "event_type": event.event_type,
        "course_id": event.course_id
    }


# =====================================================
# ROUTE : DASHBOARD ADMINISTRATEUR
# =====================================================

@app.get("/admin/metrics")
def get_admin_metrics(current_user: dict = Depends(require_admin)):

    conn = get_connection()

    try:
        cursor = conn.cursor()

        # Les comptes de demonstration (is_demo=1) sont EXCLUS de toutes les
        # statistiques reelles (cf. contrainte projet).
        demo_ids = get_demo_user_ids()

        if demo_ids:
            placeholders = ",".join("?" for _ in demo_ids)
            demo_ids = tuple(sorted(demo_ids))
            not_demo = f"user_id NOT IN ({placeholders})"
        else:
            demo_ids = ()
            not_demo = "1 = 1"

        # ---------------------------------------------
        # 1. NOMBRE TOTAL D'UTILISATEURS / ETUDIANTS
        # ---------------------------------------------

        total_users = cursor.execute(
            """
            SELECT COUNT(*)
            FROM users
            WHERE role = 'student' AND is_demo = 0
            """
        ).fetchone()[0]

        total_students = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM students
            WHERE {not_demo}
            """,
            demo_ids
        ).fetchone()[0]

        # ---------------------------------------------
        # 2. NOMBRE TOTAL DE RECOMMANDATIONS
        # ---------------------------------------------

        total_recommendations = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM recommendations
            WHERE {not_demo}
            """,
            demo_ids
        ).fetchone()[0]

        # ---------------------------------------------
        # 3. NOMBRE TOTAL D'EVALUATIONS
        # ---------------------------------------------

        total_feedback = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM feedback
            WHERE {not_demo}
            """,
            demo_ids
        ).fetchone()[0]

        # ---------------------------------------------
        # 4. NOTE MOYENNE
        # ---------------------------------------------

        average_rating = cursor.execute(
            f"""
            SELECT AVG(rating)
            FROM feedback
            WHERE {not_demo}
            """,
            demo_ids
        ).fetchone()[0]

        # ---------------------------------------------
        # 5. ETUDIANTS AYANT DONNE UN AVIS
        # ---------------------------------------------

        students_with_feedback = cursor.execute(
            f"""
            SELECT COUNT(DISTINCT user_id)
            FROM feedback
            WHERE {not_demo}
            """,
            demo_ids
        ).fetchone()[0]

        # ---------------------------------------------
        # 6. REPARTITION DES NOTES DE 1 A 5
        # ---------------------------------------------

        ratings_rows = cursor.execute(
            f"""
            SELECT rating, COUNT(*) AS total
            FROM feedback
            WHERE {not_demo}
            GROUP BY rating
            ORDER BY rating
            """,
            demo_ids
        ).fetchall()

        ratings_distribution = {
            str(note): 0
            for note in range(1, 6)
        }

        for row in ratings_rows:

            ratings_distribution[
                str(row["rating"])
            ] = row["total"]

        # ---------------------------------------------
        # 7. TAUX DE PARTICIPATION
        # ---------------------------------------------

        participation_rate = (
            round(
                students_with_feedback / total_students * 100,
                2
            )
            if total_students > 0 else 0
        )

        # ---------------------------------------------
        # 8. COURS LES PLUS RECOMMANDES
        # ---------------------------------------------

        top_recommended_rows = cursor.execute(
            f"""
            SELECT course_id, COUNT(*) AS total
            FROM recommendations
            WHERE {not_demo}
            GROUP BY course_id
            ORDER BY total DESC
            LIMIT 5
            """,
            demo_ids
        ).fetchall()

        top_recommended_courses = [
            {
                "course_id": row["course_id"],
                "course_name": course_display_name(row["course_id"]),
                "course_name_original": course_original_name(row["course_id"]),
                "count": row["total"]
            }
            for row in top_recommended_rows
        ]

        # ---------------------------------------------
        # 9. COURS LES MIEUX NOTES
        # ---------------------------------------------

        top_rated_rows = cursor.execute(
            f"""
            SELECT
                course_id,
                AVG(rating) AS average_rating,
                COUNT(*) AS total
            FROM feedback
            WHERE {not_demo}
            GROUP BY course_id
            ORDER BY average_rating DESC, total DESC
            LIMIT 5
            """,
            demo_ids
        ).fetchall()

        top_rated_courses = [
            {
                "course_id": row["course_id"],
                "course_name": course_display_name(row["course_id"]),
                "course_name_original": course_original_name(row["course_id"]),
                "average_rating": round(row["average_rating"], 2),
                "count": row["total"]
            }
            for row in top_rated_rows
        ]

        # ---------------------------------------------
        # 10. ACTIVITE DES 7 DERNIERS JOURS
        # ---------------------------------------------

        activity_rows = cursor.execute(
            f"""
            SELECT
                substr(created_at, 1, 10) AS day,
                COUNT(*) AS total
            FROM feedback
            WHERE {not_demo}
            GROUP BY day
            ORDER BY day DESC
            LIMIT 7
            """,
            demo_ids
        ).fetchall()

        recent_activity = [
            {"day": row["day"], "total": row["total"]}
            for row in reversed(activity_rows)
        ]

        # ---------------------------------------------
        # REPONSE FINALE
        # ---------------------------------------------

        return {
            "total_users": total_users,
            "total_students": total_students,
            "total_recommendations": total_recommendations,
            "total_feedback": total_feedback,

            "average_rating": (
                round(average_rating, 2)
                if average_rating is not None else 0
            ),

            "students_with_feedback": students_with_feedback,

            "ratings_distribution": ratings_distribution,

            "participation_rate": participation_rate,

            "top_recommended_courses": top_recommended_courses,

            "top_rated_courses": top_rated_courses,

            "recent_activity": recent_activity
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : QUALITE DES MODELES (METRIQUES HORS LIGNE)
# =====================================================

@app.get("/admin/model-comparison")
def get_model_comparison(current_user: dict = Depends(require_admin)):

    if not MODEL_COMPARISON_PATH.exists():

        raise HTTPException(
            status_code=404,
            detail="Comparaison des modèles indisponible."
        )

    models = []

    with open(MODEL_COMPARISON_PATH, encoding="utf-8-sig") as handle:

        reader = csv.DictReader(handle)

        for row in reader:

            models.append({
                "model": row.get("Modèle"),
                "precision_at_10": round(
                    float(row.get("Precision@10", 0)), 4
                ),
                "recall_at_10": round(
                    float(row.get("Recall@10", 0)), 4
                ),
                "ndcg_at_10": round(
                    float(row.get("NDCG@10", 0)), 4
                )
            })

    return {
        "metric": "validation_holdout",
        "k": 10,
        "models": models
    }


# =====================================================
# ROUTE : ETUDE D'ABLATION HORS LIGNE (HR, MRR, ILD, COVERAGE, NOVELTY)
# =====================================================

@app.get("/admin/offline-study")
def get_offline_study(current_user: dict = Depends(require_admin)):

    if not OFFLINE_ABLATION_PATH.exists():

        raise HTTPException(
            status_code=404,
            detail="Etude d'ablation hors ligne indisponible."
        )

    def _num(row, key):

        try:
            return round(float(row.get(key)), 4)

        except (TypeError, ValueError):
            return None

    models = []

    with open(OFFLINE_ABLATION_PATH, encoding="utf-8-sig") as handle:

        reader = csv.DictReader(handle)

        for row in reader:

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
        "metric": "offline_ablation",
        "source": OFFLINE_ABLATION_PATH.name,
        "k_values": [5, 10, 20],
        "models": models
    }


# =====================================================
# ROUTE : QUALITE EN LIGNE (ILD, COVERAGE, NOVELTY, DISCIPLINES, CLIC, EQUITE)
# =====================================================

@app.get("/admin/quality-metrics")
def get_quality_metrics(current_user: dict = Depends(require_admin)):

    conn = get_connection()

    try:

        cursor = conn.cursor()

        participant_ids = get_real_participant_ids()

        return compute_quality_metrics(cursor, recommender, participant_ids)

    finally:
        conn.close()


# =====================================================
# ROUTE : DERIVES (DATA / FEATURE / CONCEPT)
# =====================================================

@app.get("/admin/drift")
def get_drift_metrics(current_user: dict = Depends(require_admin)):

    conn = get_connection()

    try:

        cursor = conn.cursor()

        participant_ids = get_real_participant_ids()

        return compute_drift_metrics(cursor, recommender, participant_ids)

    finally:
        conn.close()


# =====================================================
# ROUTE : AUDIT DU PERIMETRE PEDAGOGIQUE ET LINGUISTIQUE M2 SIE
# =====================================================

@app.get("/admin/pedagogy-audit")
def get_pedagogy_audit(current_user: dict = Depends(require_admin)):

    return recommender.get_pedagogy_audit()


# =====================================================
# ROUTE : DASHBOARD ADMINISTRATEUR FINAL (P8, LECTURE SEULE)
# =====================================================

@app.get("/admin/final-dashboard")
def get_final_dashboard(current_user: dict = Depends(require_admin)):

    return compute_final_dashboard(recommender)


# =====================================================
# ROUTE : APERCU INTERACTIF MMR (CONTROLE DE LAMBDA, ADMIN)
# =====================================================

@app.get("/admin/mmr-preview")
def admin_mmr_preview(
    user_id: str = Query(..., description="Identifiant de l'étudiant (démo ou réel)."),
    lambda_param: float = Query(default=0.8, ge=0.0, le=1.0),
    top_k: int = Query(default=10, ge=1, le=20),
    current_user: dict = Depends(require_admin)
):

    assignment = get_user_assignment(user_id)

    if assignment is None:
        raise HTTPException(
            status_code=404,
            detail="Étudiant non affecté à l'expérience."
        )

    student_themes = get_student_themes(user_id)
    consumed_courses = get_user_consumed_courses(user_id)
    interaction_profile = get_user_interaction_signals(user_id)

    start = time.perf_counter()
    results, meta = recommender.recommend_with_meta(
        user_id=user_id,
        model_name=assignment["model_name"],
        top_k=top_k,
        lambda_param=lambda_param,
        themes=student_themes,
        exclude_course_ids=consumed_courses,
        interaction_profile=interaction_profile
    )
    latency_ms = (time.perf_counter() - start) * 1000

    for course in results:
        field = course.get("field")
        if field is None or (isinstance(field, float) and field != field):
            course["field"] = "Non renseigné"

    return {
        "preview_only": True,
        "user_id": user_id,
        "group": assignment["group_name"],
        "model": assignment["model_name"],
        "model_label": MODEL_LABELS.get(
            assignment["model_name"], assignment["model_name"]
        ),
        "lambda_param": lambda_param,
        "top_k": len(results),
        "strategy": meta["strategy"],
        "cold_start": meta["cold_start"],
        "has_mf_embedding": meta["has_mf_embedding"],
        "latency_ms": round(latency_ms, 3),
        "diversity_ild": recommender.intra_list_diversity(
            [course["course_id"] for course in results]
        ),
        "recommendations": results,
        "note": (
            "Aperçu interactif MMR en lecture seule : aucune exposition ni "
            "recommandation n'est journalisée."
        )
    }


# =====================================================
# ROUTE : RAPPORT DE L'EXPERIENCE A/B
# =====================================================

@app.get("/admin/ab-test")
def get_ab_test_report(
    experiment_version: str | None = Query(
        default=None,
        description=(
            "Filtre optionnel de version d'expérience. Par défaut, le "
            "protocole officiel de la campagne (exp_campaign_v1). "
            "Valeurs possibles : legacy_v1 | exp_tn_ta | exp_campaign_v1."
        )
    ),
    current_user: dict = Depends(require_admin)
):

    return compute_ab_test(experiment_version=experiment_version)


# =====================================================
# ROUTE : AVANCEMENT DU LANCEMENT EXPERIMENTAL (ADMIN)
# =====================================================

@app.get("/admin/experiment-progress")
def get_experiment_progress(
    experiment_version: str | None = Query(
        default=None,
        description=(
            "Version d'expérience à suivre. Par défaut, la version "
            "courante (exp_campaign_v1)."
        )
    ),
    current_user: dict = Depends(require_admin)
):

    target_version = experiment_version or CURRENT_EXPERIMENT_VERSION

    conn = get_connection()

    try:
        cursor = conn.cursor()

        demo_ids = get_demo_user_ids()

        demo_sql, demo_params = _demo_filter(demo_ids)

        # --- Participants reels de la version cible ---
        student_rows = cursor.execute(
            f"""
            SELECT
                a.user_id,
                a.group_name,
                a.model_name,
                a.cohort,
                a.assigned_at,
                COALESCE(s.cohort, a.cohort) AS declared_cohort,
                COALESCE(s.account_type, 'historical') AS account_type,
                (
                    SELECT COUNT(*)
                    FROM recommendations r
                    WHERE r.user_id = a.user_id
                ) AS recommendations_count,
                (
                    SELECT COUNT(*)
                    FROM feedback f
                    WHERE f.user_id = a.user_id
                ) AS feedback_count,
                (
                    SELECT COUNT(*)
                    FROM events e
                    WHERE e.user_id = a.user_id
                      AND e.event_type IN (
                          'click', 'view_time', 'completion', 'feedback'
                      )
                ) AS interaction_count
            FROM ab_assignments a
            LEFT JOIN students s ON s.user_id = a.user_id
            WHERE a.experiment_version = ?
              AND {demo_sql}
            ORDER BY a.assigned_at DESC
            """,
            (target_version, *demo_params)
        ).fetchall()

        group_model_theory = dict(GROUP_MODEL_MAP)

        participants = []

        # Coherence entre le groupe attribue et le modele reellement servi
        consistent = 0

        for row in student_rows:

            expected_model = group_model_theory.get(row["group_name"])

            model_consistent = row["model_name"] == expected_model

            if model_consistent:
                consistent += 1

            participants.append({
                "user_id": row["user_id"],
                "group": row["group_name"],
                "model": row["model_name"],
                "model_label": MODEL_LABELS.get(
                    row["model_name"], row["model_name"]
                ),
                "expected_model": expected_model,
                "model_consistent": model_consistent,
                "cohort": row["declared_cohort"],
                "account_type": row["account_type"],
                "assigned_at": row["assigned_at"],
                "recommendations_count": row["recommendations_count"],
                "feedback_count": row["feedback_count"],
                "interaction_count": row["interaction_count"]
            })

        total_students = len(participants)

        # --- Repartition par type de compte ---
        # Seuls les comptes `real` (activés + consentement personnel) comptent
        # comme participants REELLEMENT inclus dans l'expérience. Les comptes
        # `prepared` ne sont pas encore des participants (en attente
        # d'activation) et sont comptés séparément.
        by_account_type = {"real": 0, "prepared": 0, "historical": 0}

        for participant in participants:

            account_type = participant["account_type"] or "historical"

            if account_type not in by_account_type:
                by_account_type[account_type] = 0

            by_account_type[account_type] += 1

        real_total = by_account_type.get("real", 0)
        prepared_total = by_account_type.get("prepared", 0)

        # --- Repartition par groupe ---
        by_group = {
            "A": 0,
            "B": 0
        }

        # --- Repartition par cohorte (dont 'non renseigné') ---
        by_cohort = {"TN": 0, "TA": 0, "non_renseigne": 0}

        active_students = 0

        for participant in participants:

            if participant["group"] in by_group:
                by_group[participant["group"]] += 1

            cohort_key = participant["cohort"] or "non_renseigne"

            if cohort_key not in by_cohort:
                by_cohort[cohort_key] = 0

            by_cohort[cohort_key] += 1

            if participant["interaction_count"] > 0:
                active_students += 1

        # --- Total des interactions (hors demo, version cible) ---
        interaction_placeholders = ",".join(
            "?" for _ in INTERACTION_EVENT_TYPES
        )

        interactions_total = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM events e
            JOIN ab_assignments a ON a.user_id = e.user_id
            WHERE a.experiment_version = ?
              AND {demo_sql}
              AND e.event_type IN ({interaction_placeholders})
            """,
            (
                target_version,
                *demo_params,
                *INTERACTION_EVENT_TYPES
            )
        ).fetchone()[0]

        # Detail par type d'interaction
        interactions_by_type = {}

        for event_type in INTERACTION_EVENT_TYPES:

            interactions_by_type[event_type] = cursor.execute(
                f"""
                SELECT COUNT(*)
                FROM events e
                JOIN ab_assignments a ON a.user_id = e.user_id
                WHERE a.experiment_version = ?
                  AND {demo_sql}
                  AND e.event_type = ?
                """,
                (target_version, *demo_params, event_type)
            ).fetchone()[0]

        # --- Consentement des participants ---
        consent_count = cursor.execute(
            f"""
            SELECT COUNT(*)
            FROM ab_assignments a
            JOIN students s ON s.user_id = a.user_id
            WHERE a.experiment_version = ?
              AND s.consent = 1
              AND {demo_sql}
            """,
            (target_version, *demo_params)
        ).fetchone()[0]

        def _target_progress(value, bounds):

            low, high = bounds

            if value >= high:
                return "atteint"

            if value >= low:
                return "plage_cible"

            return "insuffisant"

        return {
            "experiment_version": target_version,
            "objectives": {
                "students": {
                    "min": RECRUITMENT_TARGET_STUDENTS[0],
                    "max": RECRUITMENT_TARGET_STUDENTS[1],
                    "current": real_total,
                    "status": _target_progress(
                        real_total, RECRUITMENT_TARGET_STUDENTS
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
            "students_total": total_students,
            "students_real": real_total,
            "students_prepared": prepared_total,
            "by_account_type": by_account_type,
            "students_active": active_students,
            "students_with_consent": consent_count,
            "by_group": by_group,
            "by_cohort": by_cohort,
            "model_consistency": {
                "consistent": consistent,
                "inconsistent": total_students - consistent,
                "rate": (
                    round(consistent / total_students * 100, 2)
                    if total_students > 0 else 0
                )
            },
            "interactions_total": interactions_total,
            "interactions_by_type": interactions_by_type,
            "participants": participants
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : MONITORING (LATENCE, VOLUME, ERREURS)
# =====================================================

@app.get("/admin/monitoring")
def get_monitoring(current_user: dict = Depends(require_admin)):

    participant_ids = get_real_participant_ids()
    campaign_start = get_campaign_start()

    conn = get_connection()

    try:
        cursor = conn.cursor()
        monitoring = compute_monitoring_metrics(
            cursor, participant_ids, campaign_start
        )
        quality = compute_quality_metrics(cursor, recommender, participant_ids)
        drift = compute_drift_metrics(cursor, recommender, participant_ids)
    finally:
        conn.close()

    errors = monitoring["errors"]
    api_latency = monitoring["latency"]["api_recommend"]

    stats = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        **monitoring,
        "quality": quality,
        "drift": drift,
        # Compatibilite avec les anciens consommateurs (memes valeurs P6).
        "api_latency_recommend": {
            "count": api_latency["n_requests"],
            "p50_ms": api_latency["p50_ms"],
            "p95_ms": api_latency["p95_ms"],
            "p99_ms": api_latency["p99_ms"],
            "status": api_latency["status"],
            "label": api_latency["label"],
        },
        "requests": {
            "total": errors.get("total"),
            "errors": errors.get("errors"),
            "error_rate": errors.get("error_rate"),
            "server_errors": errors.get("server_errors"),
            "server_error_rate": errors.get("server_error_rate"),
        },
        "event_volume": monitoring["interaction_evolution"]["event_volume"],
    }

    blocks_status = {
        "latency": monitoring["latency"]["status"],
        "cache_hit_rate": monitoring["cache_hit_rate"]["status"],
        "errors": errors["status"],
        "score_distribution": monitoring["score_distribution"]["status"],
        "interaction_evolution": monitoring["interaction_evolution"]["status"],
        "quality": quality["status"],
        "data_drift": drift["data_drift"]["status"],
        "feature_drift": drift["feature_drift"]["status"],
        "concept_drift": drift["concept_drift"]["status"],
    }
    statuses = set(blocks_status.values())

    if statuses == {"ok"}:
        overall_status, overall_label = "ok", None
    elif statuses == {"insufficient"}:
        overall_status, overall_label = "insufficient", INSUFFICIENT_LABEL
    else:
        overall_status, overall_label = "partial", None

    stats["blocks_status"] = blocks_status
    stats["status"] = overall_status
    stats["label"] = overall_label
    stats["insufficient_label"] = INSUFFICIENT_LABEL

    # Statut REEL du dernier ETL (rapport produit par pipelines/etl_interactions.py)
    from app.learning import last_run
    stats["etl_status"] = last_run("etl")
    stats["training_status"] = last_run("candidate")

    # Statut REEL du registre de modeles (dernier reentrainement / version active)
    try:
        manifest = model_registry.list_versions()
        versions = manifest.get("versions", [])
        last = versions[-1] if versions else {}
        stats["model_registry"] = {
            "active_version": manifest.get("active"),
            "n_versions": len(versions),
            "last_version": last.get("version"),
            "last_created_at": last.get("created_at"),
        }
    except Exception as exc:
        stats["model_registry"] = {"active_version": None, "error": str(exc)}

    # Statistiques du cache Top-K (depuis le demarrage du serveur).
    stats["cache"] = get_cache_stats()

    # Etat du feature store (version active, dernier rafraichissement, nombre
    # de features calculees) - exigence "Feature Store versionne / operationnel".
    try:
        summary = feature_store_service.get_feature_store_summary()
        stats["feature_store"] = {
            "latest_version": summary["active_version"],
            "latest_refreshed_at": summary["last_refreshed_at"],
            "n_versions": summary["n_versions"],
            "n_user_features": summary["n_user_features"],
            "n_course_features": summary["n_course_features"],
            "n_total_features": summary["n_total_features"],
            "n_user_entities": summary["n_user_entities"],
            "n_course_entities": summary["n_course_entities"],
        }
    except Exception as exc:
        stats["feature_store"] = {"error": str(exc)}


    return stats


# =====================================================
# ROUTE : GESTION DU REGISTRE DES MODELES (VERSIONS / ROLLBACK)
# =====================================================

@app.get("/admin/models")
def list_model_versions(current_user: dict = Depends(require_admin)):

    return model_registry.list_versions()


@app.post("/admin/models/activate")
def activate_model_version(
    version: str = Query(..., description="Version a activer (ex. v1)"),
    current_user: dict = Depends(require_admin)
):

    if os.getenv("MOOCCUBEX_CATALOG_ONLY") == "1":
        raise HTTPException(409, "Catalogue compact : sélectionner la version approuvée au déploiement.")

    try:
        entry = model_registry.activate(version)
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    # Le modele servi a change : purge complete du cache.
    _cache_invalidate_all()

    return {"message": "Version activee", "version": entry["version"]}


@app.post("/admin/models/rollback")
def rollback_model_version(current_user: dict = Depends(require_admin)):

    if os.getenv("MOOCCUBEX_CATALOG_ONLY") == "1":
        raise HTTPException(409, "Catalogue compact : sélectionner la version approuvée au déploiement.")

    try:
        entry = model_registry.rollback()
    except (ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    _cache_invalidate_all()

    return {"message": "Rollback effectue", "version": entry["version"]}


# =====================================================
# ROUTE : RAFRAICHISSEMENT DU FEATURE STORE (VERSIONNE)
# =====================================================

@app.post("/admin/feature-store/refresh")
def refresh_feature_store(current_user: dict = Depends(require_admin)):

    result = feature_store_service.refresh_all(
        note="Rafraichissement manuel (admin)"
    )

    # Les features etant derivees des interactions, on invalide le cache Top-K.
    _cache_invalidate_all()

    return {"message": "Feature store rafraîchi", **result}


# =====================================================
# ROUTE : HISTORIQUE ETUDIANT (CONSULTE vs RECOMMANDE)
# =====================================================

@app.get("/students/{user_id}/history")
def get_student_history(
    user_id: str,
    current_user: dict = Depends(get_current_user)
):
    """Historique lisible : cours consultes/notes vs simplement recommandes."""

    if (
        current_user["role"] != "admin"
        and current_user["user_id"] != user_id
    ):
        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    summary = get_user_history_summary(user_id)

    def _enrich(item):
        enriched = dict(item)
        about = recommender.course_descriptions_fr.get(item["course_id"]) or recommender.metadata.get(item["course_id"], {}).get("about")
        enriched["about"] = about[:1600] if isinstance(about, str) else ""
        enriched["course_name"] = course_display_name(item["course_id"])
        enriched["course_name_original"] = course_original_name(
            item["course_id"]
        )
        return enriched

    return {
        "user_id": user_id,
        "n_exposures": summary["n_exposures"],
        "consulted": [_enrich(item) for item in summary["consulted"]],
        "recommended_not_consumed": [
            _enrich(item)
            for item in summary["recommended_not_consumed"]
        ],
    }


# =====================================================
# ROUTE : SUPPRESSION DE L'HISTORIQUE
# =====================================================

@app.delete("/students/{user_id}/history")
def delete_student_history(
    user_id: str,
    current_user: dict = Depends(get_current_user)
):
    """Efface l'historique d'un etudiant (droit a l'effacement, loi 09-08).

    Supprime, pour cet etudiant :
    - ses recommandations (`recommendations`) ;
    - ses evaluations (`feedback`) ;
    - ses evenements d'interaction (`events` : expositions, clics, temps de
      visionnage, completions, feedback).

    Le COMPTE lui-meme (`users`, consentement et cohorte dans `students`,
    themes dans `student_themes`) et son affectation A/B sont conserves : seule
    la donnee d'historique est purgeable a la demande. Un etudiant ne peut
    effacer que son propre historique ; l'administrateur peut effacer celui de
    n'importe quel etudiant.
    """

    if (
        current_user["role"] != "admin"
        and current_user["user_id"] != user_id
    ):

        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.execute(
            """
            DELETE FROM recommendations
            WHERE user_id = ?
            """,
            (user_id,)
        )

        deleted_recommendations = cursor.rowcount

        cursor.execute(
            """
            DELETE FROM feedback
            WHERE user_id = ?
            """,
            (user_id,)
        )

        deleted_feedback = cursor.rowcount

        cursor.execute(
            """
            DELETE FROM events
            WHERE user_id = ?
            """,
            (user_id,)
        )

        deleted_events = cursor.rowcount
        cursor.execute("DELETE FROM interactions_clean WHERE user_id=?", (user_id,))
        cursor.execute("DELETE FROM recent_sequence WHERE user_id=?", (user_id,))
        cursor.execute("DELETE FROM quiz_attempts WHERE user_id=?", (user_id,))
        cursor.execute("DELETE FROM course_completions WHERE user_id=?", (user_id,))

        conn.commit()

        # Effacement des donnees DERIVEES : features precalculees du feature
        # store (evite qu'un profil reste reconstructible apres effacement).
        deleted_features = purge_feature_store("user", user_id)

        # Purge du cache Top-K de l'etudiant.
        _cache_invalidate_user(user_id)

        return {
            "message": "Historique supprimé avec succès",
            "user_id": user_id,
            "deleted_recommendations": deleted_recommendations,
            "deleted_feedback": deleted_feedback,
            "deleted_events": deleted_events,
            "deleted_feature_rows": deleted_features,
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : CONSULTER LES EVALUATIONS D'UN ETUDIANT
# =====================================================

@app.get("/feedback/{user_id}")
def get_student_feedback(
    user_id: str,
    current_user: dict = Depends(get_current_user)
):

    if (
        current_user["role"] != "admin"
        and current_user["user_id"] != user_id
    ):

        raise HTTPException(
            status_code=403,
            detail="Accès non autorisé."
        )

    conn = get_connection()

    try:
        cursor = conn.cursor()

        rows = cursor.execute(
            """
            SELECT course_id, rating, comment
            FROM feedback
            WHERE user_id = ?
            ORDER BY created_at DESC
            """,
            (user_id,)
        ).fetchall()

        return {
            "user_id": user_id,
            "feedback": [
                {
                    "course_id": row["course_id"],
                    "course_name": course_display_name(row["course_id"]),
                    "course_name_original": course_original_name(
                        row["course_id"]
                    ),
                    "rating": row["rating"],
                    "comment": row["comment"]
                }
                for row in rows
            ]
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : DERNIERES EVALUATIONS POUR ADMINISTRATEUR
# =====================================================

@app.get("/admin/feedback")
def get_admin_feedback(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: dict = Depends(require_admin)
):

    conn = get_connection()

    try:
        cursor = conn.cursor()

        rows = cursor.execute(
            """
            SELECT
                user_id,
                course_id,
                rating,
                comment,
                created_at
            FROM feedback
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()

        return {
            "total": len(rows),
            "feedback": [
                {
                    "user_id": row["user_id"],
                    "course_id": row["course_id"],
                    "course_name": course_display_name(row["course_id"]),
                    "course_name_original": course_original_name(
                        row["course_id"]
                    ),
                    "rating": row["rating"],
                    "comment": row["comment"],
                    "created_at": row["created_at"]
                }
                for row in rows
            ]
        }

    finally:
        conn.close()


# =====================================================
# ROUTE : LISTE DES ETUDIANTS (ADMINISTRATEUR)
# =====================================================

@app.get("/admin/students")
def get_admin_students(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: dict = Depends(require_admin)
):

    conn = get_connection()

    try:
        cursor = conn.cursor()

        rows = cursor.execute(
            """
            SELECT
                u.user_id,
                u.internal_id,
                u.mooccubex_id,
                u.created_at,
                u.is_demo,
                s.first_name,
                s.last_name,
                COALESCE(s.consent, 0) AS consent,
                COALESCE(s.cohort, a.cohort) AS cohort,
                COALESCE(s.account_type, 'historical') AS account_type,
                s.activated_at,
                COALESCE(s.must_change_password, 0) AS must_change_password,
                a.group_name,
                a.model_name,
                a.experiment_version,
                (
                    SELECT COUNT(*)
                    FROM recommendations r
                    WHERE r.user_id = u.user_id
                ) AS recommendations_count,
                (
                    SELECT COUNT(*)
                    FROM feedback f
                    WHERE f.user_id = u.user_id
                ) AS feedback_count
            FROM users u
            LEFT JOIN students s ON s.user_id = u.user_id
            LEFT JOIN ab_assignments a ON a.user_id = u.user_id
            WHERE u.role = 'student'
            ORDER BY u.created_at DESC
            LIMIT ?
            """,
            (limit,)
        ).fetchall()

        return {
            "total": len(rows),
            "students": [
                {
                    "user_id": row["user_id"],
                    "first_name": row["first_name"],
                    "last_name": row["last_name"],
                    "internal_id": row["internal_id"],
                    "mooccubex_id": row["mooccubex_id"],
                    "created_at": row["created_at"],
                    "is_demo": bool(row["is_demo"]),
                    "consent": bool(row["consent"]),
                    "cohort": row["cohort"],
                    "account_type": (
                        "demo"
                        if row["is_demo"] or row["account_type"] == "demo"
                        else row["account_type"]
                    ),
                    "activated_at": row["activated_at"],
                    "must_change_password": bool(row["must_change_password"]),
                    "group": row["group_name"],
                    "model": row["model_name"],
                    "model_label": (
                        MODEL_LABELS.get(row["model_name"], row["model_name"])
                        if row["model_name"] else None
                    ),
                    "experiment_version": row["experiment_version"],
                    "recommendations_count": row["recommendations_count"],
                    "feedback_count": row["feedback_count"]
                }
                for row in rows
            ]
        }

    finally:
        conn.close()
