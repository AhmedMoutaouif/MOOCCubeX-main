import uuid
import html as html_lib
import os
import re
import sys
from pathlib import Path

# Support both root and deployment-directory Streamlit launches.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.schemas.auth import RegisterRequest
from frontend.browser_session import browser_session
from pydantic import ValidationError

import streamlit as st
import requests
import pandas as pd
import matplotlib.pyplot as plt


# =====================================================
# CONFIGURATION
# =====================================================

st.set_page_config(
    page_title="MOOCCubeX",
    page_icon=None,
    layout="wide"
)

# Adresse de l'API FastAPI.
# Par defaut, l'API tourne sur la meme machine que Streamlit (127.0.0.1).
# Personnalisable via la variable d'environnement MOOCCUBEX_API_URL pour
# un deploiement sur un autre appareil / une autre topologie reseau.
API_URL = os.getenv("MOOCCUBEX_API_URL", "http://127.0.0.1:8000")

if os.getenv("MOOCCUBEX_CATALOG_ONLY") == "1" and not os.getenv("MOOCCUBEX_DATABASE_URL"):
    st.info("Démo publique · Les comptes et les préférences peuvent être effacés au redémarrage. Utilisez un pseudonyme et un mot de passe unique pour cette démo.")

MODEL_LABELS = {
    "hybrid": "Hybride (MF + Contenu TF-IDF)",
    "personalized": "Personnalisé (Matrix Factorization)",
    "popularity": "Popularité (témoin)"
}


# =====================================================
# STYLES
# =====================================================

st.markdown(
    """
<style>
:root {
    color-scheme: light;
    --mc-bg: #f6f8fc;
    --mc-card: #ffffff;
    --mc-ink: #0f172a;
    --mc-muted: #64748b;
    --mc-border: #e2e8f0;
    --mc-primary: #2563eb;
    --mc-primary-dark: #1d4ed8;
}

html, body, .stApp {
    background: linear-gradient(180deg, #f8fafc 0%, #eef3f9 100%) !important;
    color: var(--mc-ink);
}

[data-testid="stAppViewContainer"] {
    background: transparent;
}

[data-testid="stHeader"] {
    background: rgba(248, 250, 252, 0.85);
    backdrop-filter: blur(9px);
}

.block-container {
    padding-top: 4.4rem;
    padding-bottom: 4rem;
}

#MainMenu, footer, [data-testid="stAppDeployButton"] {
    display: none !important;
}

/* ---------- Theme clair unifie (widgets Streamlit) ---------- */
.stApp [data-testid="stWidgetLabel"] p,
.stApp [data-testid="stWidgetLabel"] span {
    color: #334155 !important;
}

.stApp [data-testid="stCheckbox"] p,
.stApp [data-testid="stToggle"] p {
    color: #334155 !important;
}

.stApp [data-testid="stCaptionContainer"] p,
.stApp [data-testid="stCaptionContainer"] span {
    color: #64748b !important;
}

.stApp [data-testid="stMarkdownContainer"] p,
.stApp [data-testid="stMarkdownContainer"] li {
    color: #334155;
}

.stApp [data-testid="stTextInputRootElement"],
.stApp [data-testid="stNumberInputContainer"],
.stApp [data-testid="stTextAreaRootElement"] {
    background: #ffffff !important;
    border: 1px solid #cbd5e1 !important;
    border-radius: 10px !important;
    box-shadow: none !important;
}

.stApp [data-testid="stTextInputRootElement"]:focus-within,
.stApp [data-testid="stNumberInputContainer"]:focus-within,
.stApp [data-testid="stTextAreaRootElement"]:focus-within {
    border-color: #2563eb !important;
    box-shadow: 0 0 0 3px rgba(37, 99, 235, 0.12) !important;
}

.stApp [data-testid="stTextInputRootElement"] input,
.stApp [data-testid="stNumberInputContainer"] input,
.stApp [data-testid="stTextAreaRootElement"] textarea,
.stApp textarea {
    color: #0f172a !important;
    -webkit-text-fill-color: #0f172a !important;
    caret-color: #2563eb !important;
    background: transparent !important;
}

.stApp [data-testid="stTextInputRootElement"] input::placeholder,
.stApp [data-testid="stTextAreaRootElement"] textarea::placeholder,
.stApp textarea::placeholder {
    color: #94a3b8 !important;
    -webkit-text-fill-color: #94a3b8 !important;
    opacity: 1 !important;
}

.stApp [data-testid="stTextInputRootElement"] button,
.stApp [data-testid="stTextInputRootElement"] svg {
    color: #64748b !important;
}

.stApp [data-testid="stSelectbox"] [role="group"],
.stApp [data-testid="stMultiSelect"] [role="group"] {
    background: #ffffff !important;
    border: 1px solid #cbd5e1 !important;
    border-radius: 10px !important;
    color: #0f172a !important;
    box-shadow: none !important;
}

.stApp [data-testid="stSelectbox"] input[role="combobox"],
.stApp [data-testid="stMultiSelect"] input {
    color: #0f172a !important;
    -webkit-text-fill-color: #0f172a !important;
    background: transparent !important;
}

.stApp [data-testid="stSelectbox"] [role="group"] svg,
.stApp [data-testid="stMultiSelect"] [role="group"] svg {
    color: #64748b !important;
    fill: #64748b !important;
}

.stApp a {
    color: #2563eb;
}

/* ---------- Barre laterale ---------- */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0f172a 0%, #111d37 100%) !important;
    border-right: 1px solid #1e293b;
}

[data-testid="stSidebar"][data-collapsed="false"] {
    width: 292px !important;
    min-width: 292px !important;
    max-width: 292px !important;
}

[data-testid="stSidebar"] > div:first-child {
    padding-top: 1.25rem;
}

[data-testid="stSidebar"] p,
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] span,
[data-testid="stSidebar"] div {
    color: #e2e8f0;
}

.mc-sidebar-brand {
    font-size: 1.45rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    color: #ffffff !important;
    line-height: 1.15;
}

.mc-sidebar-tag {
    display: inline-block;
    margin-top: 0.35rem;
    padding: 0.16rem 0.62rem;
    border-radius: 999px;
    background: rgba(59, 130, 246, 0.24);
    border: 1px solid rgba(96, 165, 250, 0.4);
    color: #bfdbfe !important;
    font-size: 0.74rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    text-transform: uppercase;
}

.role-badge {
    display: inline-block;
    padding: 0.16rem 0.65rem;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 700;
    background: rgba(59, 130, 246, 0.24);
    color: #bfdbfe;
    border: 1px solid rgba(96, 165, 250, 0.4);
}

[data-testid="stSidebar"] div[role="radiogroup"] {
    gap: 0.35rem;
}

[data-testid="stSidebar"] div[role="radiogroup"] label {
    background: rgba(255, 255, 255, 0.05);
    border: 1px solid rgba(255, 255, 255, 0.07);
    border-radius: 11px;
    padding: 0.56rem 0.7rem;
    width: 100%;
    transition: background 0.15s ease, border-color 0.15s ease;
}

[data-testid="stSidebar"] div[role="radiogroup"] label:hover {
    background: rgba(255, 255, 255, 0.10);
}

[data-testid="stSidebar"] div[role="radiogroup"] label:has(input:checked) {
    background: rgba(37, 99, 235, 0.32);
    border-color: rgba(96, 165, 250, 0.68);
}

[data-testid="stSidebar"] div[role="radiogroup"] label p {
    font-size: 0.9rem;
    line-height: 1.3;
    font-weight: 500;
    color: #f1f5f9 !important;
}

[data-testid="stSidebar"] .stButton > button {
    background: rgba(255, 255, 255, 0.07);
    color: #f8fafc;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 10px;
}

[data-testid="stSidebar"] .stButton > button:hover {
    background: rgba(255, 255, 255, 0.14);
    border-color: rgba(255, 255, 255, 0.28);
    color: #ffffff;
}

[data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
    color: #94a3b8;
}

[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p,
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] span {
    color: #cbd5e1 !important;
}

/* ---------- Conteneurs cartes ---------- */
[class*="st-key-mc_panel_"],
[class*="st-key-mc_course_"],
.st-key-mc_auth_card,
.st-key-mc_onboarding_card {
    background: #ffffff !important;
    border: 1px solid #e2e8f0 !important;
    border-radius: 16px !important;
    box-shadow: 0 4px 18px rgba(15, 23, 42, 0.05) !important;
    padding: 1.15rem 1.25rem !important;
}

.st-key-mc_auth_card,
.st-key-mc_onboarding_card {
    border-radius: 20px !important;
    padding: 1.5rem 1.7rem !important;
    box-shadow: 0 14px 40px rgba(15, 23, 42, 0.09) !important;
}

[class*="st-key-mc_course_"] {
    margin-bottom: 0.15rem;
}

.st-key-mc_auth_wrap {
    max-width: 760px;
    margin: 0 auto;
    padding-top: 1.2rem;
}

/* ---------- Heros et titres ---------- */
.mc-hero {
    background: radial-gradient(circle at 86% 12%, rgba(255, 255, 255, 0.22), transparent 34%),
                linear-gradient(135deg, #1e3a8a 0%, #2563eb 55%, #3b82f6 100%);
    color: #ffffff;
    border-radius: 22px;
    padding: 1.8rem 2rem 1.65rem;
    margin-bottom: 1.15rem;
    box-shadow: 0 14px 34px rgba(37, 99, 235, 0.24);
}

.mc-hero .mc-kicker {
    text-transform: uppercase;
    letter-spacing: 0.1em;
    font-size: 0.74rem;
    font-weight: 700;
    color: rgba(255, 255, 255, 0.78) !important;
    margin-bottom: 0.35rem;
}

.mc-hero h1 {
    color: #ffffff !important;
    font-size: 2rem !important;
    line-height: 1.15;
    margin: 0 0 0.45rem 0 !important;
    padding: 0 !important;
    font-weight: 750;
    letter-spacing: -0.015em;
}

.mc-hero p {
    color: rgba(255, 255, 255, 0.88) !important;
    font-size: 0.98rem;
    margin: 0;
    max-width: 680px;
    line-height: 1.5;
}

.mc-auth-hero {
    text-align: center;
    padding: 0.25rem 0 1.15rem;
}

.mc-auth-brand {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 54px;
    height: 54px;
    border-radius: 16px;
    background: linear-gradient(135deg, #1d4ed8, #3b82f6);
    color: #ffffff;
    font-weight: 800;
    font-size: 1.15rem;
    box-shadow: 0 8px 20px rgba(37, 99, 235, 0.28);
    margin-bottom: 0.75rem;
}

.mc-auth-hero h1 {
    color: #0f172a !important;
    font-size: 2.1rem !important;
    font-weight: 800;
    letter-spacing: -0.02em;
    margin: 0 0 0.35rem !important;
    padding: 0 !important;
}

.mc-auth-hero p {
    color: #64748b !important;
    margin: 0;
    font-size: 0.98rem;
}

.mc-auth-foot {
    text-align: center;
    color: #94a3b8;
    font-size: 0.8rem;
    margin-top: 0.9rem;
}

.mc-page-head {
    margin-bottom: 1rem;
}

.mc-page-head h1 {
    color: #0f172a !important;
    font-size: 1.65rem !important;
    font-weight: 750;
    letter-spacing: -0.015em;
    margin: 0 0 0.3rem !important;
    padding: 0 !important;
}

.mc-page-head p {
    color: #64748b !important;
    margin: 0;
    font-size: 0.95rem;
    line-height: 1.5;
    max-width: 760px;
}

.mc-panel-title {
    font-weight: 700;
    color: #0f172a;
    font-size: 1rem;
    margin-bottom: 0.35rem;
}

.mc-section-title {
    font-weight: 700;
    font-size: 1.05rem;
    color: #0f172a;
    margin: 0.2rem 0 0.65rem;
}

/* ---------- Badges ---------- */
.mc-badge {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    padding: 0.18rem 0.62rem;
    border-radius: 999px;
    font-size: 0.74rem;
    font-weight: 650;
    letter-spacing: 0.01em;
    white-space: nowrap;
}

.mc-badge-domain {
    background: #eff6ff;
    color: #1d4ed8;
    border: 1px solid #dbeafe;
}

.mc-badge-lang {
    background: #f1f5f9;
    color: #475569;
    border: 1px solid #e2e8f0;
}

.mc-badge-success {
    background: #ecfdf5;
    color: #047857;
    border: 1px solid #d1fae5;
}

.mc-badge-rated {
    background: #fffbeb;
    color: #b45309;
    border: 1px solid #fde68a;
}

.mc-badge-muted {
    background: #f8fafc;
    color: #64748b;
    border: 1px solid #e2e8f0;
}

/* ---------- Cartes de cours ---------- */
.mc-course-head {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    align-items: center;
}

.mc-course-title {
    font-size: 1.14rem;
    font-weight: 720;
    color: #0f172a;
    line-height: 1.35;
    margin: 0.45rem 0 0.35rem;
}

.mc-course-desc {
    color: #475569;
    font-size: 0.92rem;
    line-height: 1.55;
    margin-bottom: 0.55rem;
    display: -webkit-box;
    -webkit-line-clamp: 3;
    -webkit-box-orient: vertical;
    overflow: hidden;
}

.mc-explanation-box {
    background: #f0f7ff;
    border-left: 3px solid #3b82f6;
    border-radius: 10px;
    padding: 0.55rem 0.75rem;
    margin: 0.55rem 0 0.65rem;
}

.mc-reason {
    color: #334155;
    font-size: 0.87rem;
    line-height: 1.45;
}

.mc-reason + .mc-reason {
    margin-top: 0.18rem;
}

.mc-rate-label {
    color: #64748b;
    font-size: 0.8rem;
    font-weight: 600;
    margin: 0.55rem 0 -0.35rem;
}

/* ---------- Listes historique ---------- */
.mc-list-card {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 14px;
    padding: 0.9rem 1.05rem;
    margin-bottom: 0.65rem;
    box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
}

.mc-list-title {
    font-weight: 680;
    color: #0f172a;
    font-size: 1rem;
    margin-bottom: 0.35rem;
    line-height: 1.4;
}

.mc-list-meta {
    color: #64748b;
    font-size: 0.84rem;
    margin-top: 0.35rem;
    line-height: 1.45;
}

.mc-list-comment {
    color: #334155;
    font-size: 0.9rem;
    margin-top: 0.45rem;
    background: #f8fafc;
    border-radius: 8px;
    padding: 0.5rem 0.65rem;
}

/* ---------- Profil ---------- */
.mc-profile-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
    gap: 0.75rem;
}

.mc-profile-item {
    background: #f8fafc;
    border: 1px solid #e8eef6;
    border-radius: 12px;
    padding: 0.75rem 0.9rem;
}

.mc-profile-label {
    color: #64748b;
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 0.2rem;
}

.mc-profile-value {
    color: #0f172a;
    font-size: 0.95rem;
    font-weight: 600;
    line-height: 1.4;
}

/* ---------- Composants Streamlit ---------- */
.stButton > button,
.stFormSubmitButton > button {
    border-radius: 10px;
    font-weight: 600;
    border: 1px solid #cbd5e1;
    background: #ffffff;
    color: #334155;
    min-height: 2.5rem;
    transition: all 0.15s ease;
}

.stButton > button p,
.stButton > button span,
.stFormSubmitButton > button p,
.stFormSubmitButton > button span {
    color: inherit !important;
}

.stButton > button:hover,
.stFormSubmitButton > button:hover {
    border-color: #93c5fd;
    color: #1d4ed8;
    background: #f8fbff;
}

.stButton > button[kind="primary"],
.stButton > button[data-testid="stBaseButton-primary"],
.stFormSubmitButton > button[data-testid="stBaseButton-primaryFormSubmit"],
.stFormSubmitButton > button[kind="primaryFormSubmit"] {
    background: linear-gradient(180deg, #3b82f6, #2563eb);
    border: 1px solid #2563eb;
    color: #ffffff;
    box-shadow: 0 4px 12px rgba(37, 99, 235, 0.22);
}

.stButton > button[kind="primary"]:hover,
.stButton > button[data-testid="stBaseButton-primary"]:hover,
.stFormSubmitButton > button[data-testid="stBaseButton-primaryFormSubmit"]:hover,
.stFormSubmitButton > button[kind="primaryFormSubmit"]:hover {
    background: linear-gradient(180deg, #2563eb, #1d4ed8);
    color: #ffffff;
    border-color: #1d4ed8;
    transform: translateY(-1px);
}

[data-testid="stMetric"] {
    background: #ffffff;
    border: 1px solid #e2e8f0;
    border-radius: 14px;
    padding: 0.8rem 1rem;
    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.035);
}

[data-testid="stMetricLabel"] {
    color: #64748b !important;
    font-weight: 600;
}

[data-testid="stMetricValue"] {
    color: #0f172a !important;
    font-weight: 750;
    font-size: 1.5rem;
    line-height: 1.25;
}

.stTabs [data-baseweb="tab-list"] {
    gap: 0.35rem;
    border-bottom: 1px solid #e2e8f0;
}

.stTabs [data-baseweb="tab"],
.stTabs [role="tab"] {
    border-radius: 9px 9px 0 0;
    padding: 0.55rem 0.85rem;
    font-weight: 600;
    color: #64748b;
}

.stTabs [data-baseweb="tab"] p,
.stTabs [role="tab"] p {
    color: #64748b !important;
}

.stTabs [aria-selected="true"] {
    color: #2563eb !important;
    background: rgba(37, 99, 235, 0.06);
}

.stTabs [aria-selected="true"] p {
    color: #2563eb !important;
}

.stTabs [data-baseweb="tab-highlight"],
.stTabs .react-aria-SelectionIndicator {
    background-color: #2563eb !important;
}

.stTabs [data-baseweb="tab-border"] {
    background-color: #e2e8f0 !important;
}

[data-testid="stExpander"] {
    border: 1px solid #e2e8f0;
    border-radius: 12px;
    background: #fbfdff;
}

[data-testid="stExpander"] summary {
    font-weight: 600;
    color: #475569;
    font-size: 0.88rem;
}

[data-testid="stExpander"] summary p {
    color: #475569 !important;
}

[data-testid="stCaptionContainer"] {
    color: #64748b;
}

/* ---------- Responsive ---------- */
@media (max-width: 900px) {
    .block-container {
        padding-left: 1rem;
        padding-right: 1rem;
    }

    .mc-hero {
        padding: 1.35rem 1.2rem;
        border-radius: 18px;
    }

    .mc-hero h1 {
        font-size: 1.55rem !important;
    }

    .mc-auth-hero h1 {
        font-size: 1.75rem !important;
    }

    .mc-course-title {
        font-size: 1.05rem;
    }
}
</style>
    """,
    unsafe_allow_html=True
)


# =====================================================
# INITIALISATION DE LA SESSION
# =====================================================

DEFAULT_STATE = {
    "token": None,
    "registration_pending": None,
    "registration_error": None,
    "user_id": None,
    "internal_id": None,
    "role": None,
    "group": None,
    "model": None,
    "themes": [],
    "account_type": None,
    "must_change_password": False,
    "needs_activation": False,
    "activated_at": None,
    "recommendations": [],
    "diversity_ild": None,
    "cold_start": None,
    "strategy": None,
    "pedagogical_filter": None,
    "student_lambda": 1.0,
    "student_recs_user": None,
    "student_recs_lambda": None,
    "student_feedback_user": None,
    "student_dirty": True,
    "student_recs_stale": False,
    "student_feedback": {},
    "feedback_flash": None,
    "delete_confirmation": False,
    "mmr_preview_cache": {},
    "final_dashboard": None,
    "first_name": None,
    "last_name": None,
    "email": None,
    "student_cohort": None,
    "needs_interest_selection": False,
    "onboarding_notice": None,
    "student_nav": "Accueil et recommandations",
    "pending_student_nav": None,
    "student_diversity_level": "preferences",
    "student_discipline_filter": "Toutes les disciplines",
    "student_profile": None,
    "student_profile_user": None,
    "student_history": None,
    "student_history_user": None
}

for key, default_value in DEFAULT_STATE.items():
    if key not in st.session_state:
        st.session_state[key] = default_value


def strip_legacy_token_from_url():
    """Retire un eventuel jeton herite de l'URL.

    Aucun jeton n'est ecrit dans l'URL : la session vit uniquement dans
    le stockage de session de l'onglet pour permettre son actualisation.
    L'API valide toujours la session avant de restaurer le profil.
    """

    if st.query_params.get("token") is not None:
        st.query_params.clear()


strip_legacy_token_from_url()


def api_request(method, url, **kwargs):
    client = st.session_state.get("_http_client")
    if client is None:
        client = requests.Session()
        st.session_state._http_client = client
    response = client.request(method, url, **kwargs)
    if response.status_code == 401 and st.session_state.get("token"):
        try:
            reason = response.json().get("detail")
        except ValueError:
            reason = None
        if reason in ("Session invalide ou expir\u00e9e.", "Authentification requise."):
            for key in list(st.session_state.keys()):
                del st.session_state[key]
            client.close()
            st.session_state.browser_command = {"action": "clear", "nonce": str(uuid.uuid4())}
            st.rerun()
    return response


def auth_headers():
    return {"Authorization": f"Bearer {st.session_state.token}"}


def is_authenticated():
    return st.session_state.token is not None


def logout():
    try:
        api_request("POST",
            f"{API_URL}/auth/logout",
            headers=auth_headers(),
            timeout=15
        )
    except requests.RequestException:
        pass

    client = st.session_state.get("_http_client")
    if client is not None:
        client.close()
    for key in list(st.session_state.keys()):
        del st.session_state[key]

    st.session_state.browser_command = {"action": "clear", "nonce": str(uuid.uuid4())}
    st.rerun()


# =====================================================
# FONCTION : CHARGER LE CATALOGUE DES THEMES
# =====================================================

@st.cache_data(ttl=3600)
def _cached_theme_catalog():
    response = requests.get(f"{API_URL}/themes", timeout=(3, 15))
    response.raise_for_status()
    data = response.json()
    return ({t["value"]: t["label"] for t in data["themes"]},
            data["min_themes"], data["max_themes"])


def load_theme_catalog():
    # Cache successful responses only: an outage must not hide themes for an hour.
    try:
        return _cached_theme_catalog()
    except (requests.RequestException, KeyError, ValueError):
        return {}, 3, 5


# =====================================================
# FONCTION : ENREGISTRER UNE EVALUATION
# =====================================================

def submit_feedback(user_id, course_id, rating, comment=None):

    comment_value = (comment or "").strip() or None

    current_course = next(
        (
            course for course in st.session_state.recommendations
            if course.get("course_id") == course_id
        ),
        {}
    )

    try:
        response = api_request("POST",
            f"{API_URL}/feedback",
            json={
                "user_id": user_id,
                "course_id": course_id,
                "rating": rating,
                "comment": comment_value
            },
            headers=auth_headers(),
            timeout=30
        )

        if response.status_code == 200:

            existing = st.session_state.student_feedback.get(course_id, {})

            st.session_state.student_feedback[course_id] = {
                "course_id": course_id,
                "course_name": (
                    current_course.get("name")
                    or existing.get("course_name")
                    or course_id
                ),
                "course_name_original": (
                    current_course.get("name_original")
                    or existing.get("course_name_original")
                ),
                "rating": rating,
                "comment": comment_value
            }

            return True

        st.error("L'enregistrement a échoué. Veuillez réessayer.")
        return False

    except requests.RequestException:
        st.error("Connexion au serveur impossible. Vérifiez votre connexion puis réessayez.")
        return False


# =====================================================
# FONCTION : ENREGISTRER UN EVENEMENT IMPLICITE
# =====================================================

def send_implicit_event(user_id, course_id, event_type, value=None):

    try:
        response = api_request("POST",
            f"{API_URL}/events",
            json={
                "user_id": user_id,
                "course_id": course_id,
                "event_type": event_type,
                "value": value
            },
            headers=auth_headers(),
            timeout=30
        )

        if response.status_code == 200:
            return True

        st.error(f"Erreur : {response.text}")
        return False

    except requests.RequestException:
        st.error("Connexion au serveur impossible. Vérifiez votre connexion puis réessayez.")
        return False


# =====================================================
# PAGE : AUTHENTIFICATION
# =====================================================

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

STUDENT_SECTIONS = [
    "Accueil et recommandations",
    "Mes centres d'intérêt",
    "Mon historique et mes évaluations",
    "Mon profil",
]

DIVERSITY_LEVELS = {
    "preferences": {
        "label": "Mes préférences",
        "lambda": 1.0,
        "description": "Des cours proches de vos centres d'intérêt.",
    },
    "balanced": {
        "label": "Équilibré",
        "lambda": 0.5,
        "description": "Vos préférences et un peu de nouveauté.",
    },
    "discovery": {
        "label": "Découverte",
        "lambda": 0.2,
        "description": "Des cours variés et de nouvelles disciplines.",
    },
}


def _api_error(response, fallback="Une erreur est survenue. Veuillez réessayer."):
    """Extrait un message d'erreur lisible sans exposer de détail technique."""

    try:
        payload = response.json()
    except ValueError:
        text = (response.text or "").strip()
        if not text or len(text) > 250 or "<html" in text.lower():
            return fallback
        return text

    detail = payload.get("detail", payload) if isinstance(payload, dict) else payload

    if isinstance(detail, list):
        messages = []
        for item in detail:
            if isinstance(item, dict):
                message = str(item.get("msg") or item.get("message") or "").strip()
                message = message.replace("Value error, ", "")
                if message:
                    messages.append(message)
            elif item:
                messages.append(str(item))
        return " ".join(messages) if messages else fallback

    if isinstance(detail, dict):
        message = str(detail.get("message") or detail.get("detail") or "").strip()
        return message or fallback

    if detail:
        return str(detail)

    return fallback


def _badge_html(label, css_class="mc-badge-muted"):
    return (
        f'<span class="mc-badge {css_class}">'
        f'{html_lib.escape(str(label))}</span>'
    )


def _apply_auth_payload(data, from_register=False, persist=True):
    """Memorise la session apres une connexion ou une inscription reussie."""

    if persist:
        st.session_state.browser_command = {
            "action": "write", "token": data.get("token"), "nonce": str(uuid.uuid4())
        }
    st.session_state.token = data.get("token")
    st.session_state.user_id = data.get("user_id")
    st.session_state.internal_id = data.get("internal_id")
    st.session_state.role = data.get("role") or "student"
    st.session_state.group = data.get("group")
    st.session_state.model = data.get("model")
    st.session_state.themes = data.get("themes") or []

    account_type = data.get("account_type")
    if from_register:
        account_type = "real"
    st.session_state.account_type = account_type
    st.session_state.must_change_password = bool(
        data.get("must_change_password", False)
    )
    st.session_state.needs_activation = bool(
        data.get("needs_activation", False)
    )
    st.session_state.activated_at = data.get("activated_at")
    st.session_state.needs_interest_selection = bool(
        data.get("needs_interest_selection", False)
    ) or from_register

    st.session_state.first_name = data.get("first_name")
    st.session_state.last_name = data.get("last_name")
    st.session_state.email = data.get("email")
    st.session_state.student_cohort = data.get("cohort")

    st.session_state.recommendations = []
    st.session_state.student_recs_user = None
    st.session_state.student_recs_lambda = None
    st.session_state.student_lambda = 1.0
    st.session_state.student_dirty = True
    st.session_state.student_recs_stale = False
    st.session_state.student_feedback = {}
    st.session_state.student_feedback_user = None
    st.session_state.student_history = None
    st.session_state.student_history_user = None
    st.session_state.student_profile = None
    st.session_state.student_profile_user = None
    st.session_state.delete_confirmation = False
    st.session_state.feedback_flash = None
    st.session_state.onboarding_notice = None
    st.session_state.student_diversity_level = "preferences"
    st.session_state.student_discipline_filter = "Toutes les disciplines"
    st.session_state.student_nav = "Accueil et recommandations"
    st.session_state.pending_student_nav = None

    if st.session_state.needs_interest_selection and not from_register:
        first_name = (st.session_state.first_name or "").strip()
        hello = f"Bienvenue {first_name} ! " if first_name else "Bienvenue ! "
        st.session_state.onboarding_notice = (
            hello
            + "Choisissez vos centres d'intérêt pour recevoir vos "
            "premières recommandations."
        )


def sync_browser_session():
    command = st.session_state.setdefault(
        "browser_command", {"action": "read", "nonce": str(uuid.uuid4())}
    )
    result = browser_session(command)
    if not result or result.get("nonce") != command["nonce"]:
        st.caption("Pr\u00e9paration de votre session\u2026")
        st.stop()
    if st.session_state.get("browser_seen_nonce") == command["nonce"]:
        return
    st.session_state.registration_request_id = result.get("registration_id") or str(uuid.uuid4())
    if command["action"] == "read" and result.get("token"):
        token = result["token"]
        try:
            response = api_request("GET",
                f"{API_URL}/auth/me", headers={"Authorization": f"Bearer {token}"},
                timeout=(3, 20),
            )
        except requests.RequestException:
            st.warning("Le serveur est temporairement indisponible. Votre session est conserv\u00e9e.")
            if st.button("R\u00e9essayer", key="restore_retry"):
                st.rerun()
            st.stop()
        if response.status_code == 200:
            _apply_auth_payload({**response.json(), "token": token}, persist=False)
        elif response.status_code == 401:
            st.session_state.browser_command = {"action": "clear", "nonce": str(uuid.uuid4())}
            st.rerun()
        else:
            st.warning("Impossible de restaurer la session pour le moment.")
            if st.button("R\u00e9essayer", key="restore_retry"):
                st.rerun()
            st.stop()
    st.session_state.browser_seen_nonce = command["nonce"]


def render_auth_page():
    """Page d'authentification simplifiee : connexion ou creation de compte."""

    with st.container(key="mc_auth_wrap"):

        st.markdown(
            """
            <div class="mc-auth-hero">
                <div class="mc-auth-brand">MC</div>
                <h1>MOOCCubeX</h1>
                <p>Votre espace d'apprentissage personnalisé</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        with st.container(border=True, key="mc_auth_card"):

            login_tab, register_tab = st.tabs(
                ["Se connecter", "Créer un compte"]
            )

            with login_tab:

                st.markdown(
                    '<div class="mc-panel-title">Accéder à votre espace</div>',
                    unsafe_allow_html=True,
                )

                show_login_password = st.toggle(
                    "Afficher le mot de passe",
                    key="login_show_password",
                )
                login_type = "default" if show_login_password else "password"

                with st.form("login_form", border=False):

                    identifier = st.text_input(
                        "Identifiant ou email",
                        key="login_identifier",
                        placeholder="Votre identifiant ou adresse email",
                        autocomplete="username",
                    )
                    password = st.text_input(
                        "Mot de passe",
                        key="login_password",
                        type=login_type,
                        autocomplete="current-password",
                    )
                    login_submitted = st.form_submit_button(
                        "Se connecter",
                        type="primary",
                        width="stretch",
                    )

                if login_submitted:

                    identifier_value = (identifier or "").strip()
                    password_value = (
                        password if isinstance(password, str)
                        else str(password or "")
                    )

                    if not identifier_value or not password_value:
                        st.error(
                            "Veuillez saisir votre identifiant (ou email) "
                            "et votre mot de passe."
                        )
                    else:
                        try:
                            response = api_request("POST",
                                f"{API_URL}/auth/login",
                                json={
                                    "user_id": identifier_value,
                                    "password": password_value,
                                },
                                timeout=30,
                            )

                            if response.status_code == 200:
                                _apply_auth_payload(response.json())
                                st.rerun()

                            st.error(_api_error(response, "Connexion impossible."))

                        except requests.RequestException:
                            st.error(
                                "Connexion au serveur impossible. "
                                "Vérifiez votre connexion puis réessayez."
                            )

                st.caption(
                    "Accès administrateur : utilisez l'identifiant et le mot "
                    "de passe communiqués par l'exploitant."
                )

            with register_tab:

                st.markdown(
                    '<div class="mc-panel-title">Créer votre compte étudiant</div>',
                    unsafe_allow_html=True,
                )

                show_register_password = st.toggle(
                    "Afficher les mots de passe",
                    key="reg_show_password",
                )
                register_type = (
                    "default" if show_register_password else "password"
                )

                with st.form("register_form", border=False):

                    st.caption("* Champs obligatoires. Le consentement est également obligatoire.")
                    name_col1, name_col2 = st.columns(2)
                    with name_col1:
                        first_name_input = st.text_input(
                            "Prénom *",
                            key="reg_first_name",
                            placeholder="Votre prénom",
                            max_chars=100,
                            autocomplete="given-name",
                        )
                    with name_col2:
                        last_name_input = st.text_input(
                            "Nom *",
                            key="reg_last_name",
                            placeholder="Votre nom",
                            max_chars=100,
                            autocomplete="family-name",
                        )

                    email_input = st.text_input(
                        "Adresse email *",
                        key="reg_email",
                        placeholder="prenom.nom@exemple.com",
                        max_chars=254,
                        autocomplete="email",
                    )

                    with st.expander(
                        "Identifiant de connexion personnalisé (facultatif)"
                    ):
                        custom_id_input = st.text_input(
                            "Identifiant personnalisé",
                            key="reg_custom_id",
                            placeholder="Laissez vide pour un identifiant généré automatiquement",
                            max_chars=64,
                            help=(
                                "Vous pouvez vous connecter avec votre email. "
                                "Si vous souhaitez aussi un identifiant court, "
                                "choisissez-le ici."
                            ),
                        )

                    st.caption(
                        "Mot de passe : 8 à 128 caractères. Les chiffres, "
                        "les lettres et les caractères spéciaux sont acceptés."
                    )

                    password_col1, password_col2 = st.columns(2)
                    with password_col1:
                        register_password = st.text_input(
                            "Mot de passe *",
                            key="reg_password",
                            type=register_type,
                            autocomplete="new-password",
                        )
                    with password_col2:
                        register_confirm = st.text_input(
                            "Confirmer le mot de passe *",
                            key="reg_password_confirm",
                            type=register_type,
                            autocomplete="new-password",
                        )

                    cohort_label = st.selectbox(
                        "Cohorte (facultatif)",
                        ["Non renseignée", "TN", "TA"],
                        key="reg_cohort",
                    )

                    st.caption("Les données de profil, notes, durées sur la fiche et essais de quiz servent à la personnalisation et à la comparaison pédagogique A/B. En ligne, Render et Supabase traitent ces données. La cohorte est facultative. Vous pouvez effacer votre historique dans Mon profil.")
                    consent = st.checkbox(
                        "J'accepte que mes données d'usage soient traitées "
                        "pour améliorer mes recommandations, dans le respect "
                        "de la loi 09-08. Je peux supprimer mon historique à "
                        "tout moment.",
                        key="reg_consent",
                    )

                    register_submitted = st.form_submit_button(
                        "Créer mon compte",
                        type="primary",
                        width="stretch",
                        disabled=st.session_state.registration_pending is not None,
                    )

                if register_submitted:

                    first_value = (first_name_input or "").strip()
                    last_value = (last_name_input or "").strip()
                    email_value = (email_input or "").strip().lower()
                    password_value = (
                        register_password
                        if isinstance(register_password, str)
                        else str(register_password or "")
                    )
                    confirm_value = (
                        register_confirm
                        if isinstance(register_confirm, str)
                        else str(register_confirm or "")
                    )

                    errors = []
                    if password_value != confirm_value:
                        errors.append("Les deux mots de passe ne correspondent pas.")
                    try:
                        registration = RegisterRequest(
                            request_id=st.session_state.registration_request_id,
                            first_name=first_value,
                            last_name=last_value,
                            email=email_value,
                            password=password_value,
                            consent=consent,
                            user_id=custom_id_input,
                            cohort=None if cohort_label == "Non renseignée" else cohort_label,
                            themes=[],
                        )
                    except ValidationError as exc:
                        labels = {"first_name": "Prénom", "last_name": "Nom",
                                  "email": "Email", "password": "Mot de passe",
                                  "user_id": "Identifiant", "consent": "Consentement"}
                        for error in exc.errors():
                            field = error["loc"][0]
                            message = error["msg"].removeprefix("Value error, ")
                            errors.append(f"{labels.get(field, field)} : {message}")
                    if errors:
                        for message in errors:
                            st.error(message)
                    else:
                        st.session_state.registration_pending = registration.model_dump(mode="json")
                        st.session_state.registration_error = None
                        st.rerun()

                if st.session_state.registration_error:
                    st.error(st.session_state.registration_error)
                if st.session_state.registration_pending is not None:
                    payload = st.session_state.registration_pending
                    try:
                        with st.spinner("Cr\u00e9ation du compte en cours\u2026 Un seul clic suffit."):
                            response = api_request("POST",
                                f"{API_URL}/auth/register", json=payload, timeout=(3, 45),
                            )
                        if response.status_code == 200:
                            _apply_auth_payload(response.json(), from_register=True)
                            st.session_state.registration_pending = None
                            st.session_state.needs_interest_selection = True
                            st.session_state.onboarding_notice = "Bienvenue ! Choisissez vos centres d'int\u00e9r\u00eat."
                            st.rerun()
                        st.session_state.registration_error = _api_error(response)
                    except requests.RequestException:
                        st.session_state.registration_error = (
                            "Le serveur n'a pas r\u00e9pondu. R\u00e9essayez avec les m\u00eames informations : "
                            "votre demande sera reprise sans cr\u00e9er un second compte."
                        )
                    st.session_state.registration_pending = None
                    st.rerun()

        st.markdown(
            '<div class="mc-auth-foot">Vos données sont traitées '
            'conformément à la loi 09-08.</div>',
            unsafe_allow_html=True,
        )


def render_interest_onboarding():
    """Parcours guide apres inscription : choix des centres d'interet."""

    user_id = st.session_state.user_id

    with st.container(key="mc_auth_wrap"):

        first_name = (st.session_state.first_name or "").strip()
        hello = (
            f"Bienvenue, {html_lib.escape(first_name)} !"
            if first_name else "Bienvenue !"
        )
        st.markdown(
            f"""
            <div class="mc-hero">
                <div class="mc-kicker">Première étape</div>
                <h1>{hello}</h1>
                <p>Choisissez vos centres d'intérêt pour que nous puissions
                vous proposer des cours adaptés dès maintenant.</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.session_state.get("onboarding_notice"):
            st.info(st.session_state.onboarding_notice)

        theme_options, min_themes, max_themes = load_theme_catalog()

        if not theme_options:
            st.error(
                "Le catalogue des centres d'intérêt est momentanément "
                "indisponible. Réessayez dans quelques instants."
            )
            if st.button("Se déconnecter", key="onboarding_logout"):
                logout()
            return

        with st.container(border=True, key="mc_onboarding_card"):

            st.markdown(
                '<div class="mc-panel-title">Vos centres d\'intérêt</div>',
                unsafe_allow_html=True,
            )
            st.caption(
                f"Sélectionnez entre {min_themes} et {max_themes} domaines. "
                "Vous pourrez les modifier à tout moment depuis votre espace."
            )

            themes_key = f"onboarding_themes_{user_id}"
            current_themes = [
                theme for theme in (st.session_state.themes or [])
                if theme in theme_options
            ]
            if themes_key not in st.session_state:
                st.session_state[themes_key] = current_themes

            selected_themes = st.multiselect(
                f"Centres d'intérêt ({min_themes} à {max_themes})",
                options=list(theme_options.keys()),
                format_func=lambda value: theme_options.get(value, value),
                max_selections=max_themes,
                key=themes_key,
                label_visibility="collapsed",
                placeholder=(
                    f"Choisissez {min_themes} à {max_themes} "
                    "centres d'intérêt..."
                ),
            )

            selected_count = len(selected_themes or [])
            st.caption(
                f"{selected_count} centre"
                f"{'s' if selected_count > 1 else ''} d'intérêt sélectionné"
                f"{'s' if selected_count > 1 else ''} "
                f"— {min_themes} minimum."
            )

            if st.button(
                "Valider et découvrir mes recommandations",
                type="primary",
                width="stretch",
                key="onboarding_submit",
            ):

                chosen = list(dict.fromkeys(selected_themes or []))

                if len(chosen) < min_themes:
                    st.error(
                        f"Choisissez au moins {min_themes} centres "
                        "d'intérêt pour recevoir des recommandations adaptées."
                    )
                elif len(chosen) > max_themes:
                    st.error(
                        f"Choisissez au maximum {max_themes} centres "
                        "d'intérêt."
                    )
                else:
                    try:
                        response = api_request("PUT",
                            f"{API_URL}/students/{user_id}/themes",
                            json={"themes": chosen},
                            headers=auth_headers(),
                            timeout=30,
                        )

                        if response.status_code == 200:
                            data = response.json()
                            st.session_state.themes = data.get(
                                "themes", chosen
                            )
                            st.session_state.needs_interest_selection = False
                            st.session_state.onboarding_notice = None
                            st.session_state.student_dirty = True
                            st.session_state.student_recs_user = None
                            st.session_state.student_recs_lambda = None
                            st.session_state.student_diversity_level = (
                                "preferences"
                            )
                            st.session_state.student_discipline_filter = (
                                "Toutes les disciplines"
                            )
                            st.session_state.pending_student_nav = (
                                "Accueil et recommandations"
                            )
                            st.session_state.feedback_flash = (
                                "Vos centres d'intérêt sont enregistrés. "
                                "Voici vos premières recommandations."
                            )
                            st.rerun()

                        st.error(
                            _api_error(
                                response,
                                "Impossible d'enregistrer vos centres "
                                "d'intérêt. Veuillez réessayer.",
                            )
                        )

                    except requests.RequestException:
                        st.error(
                            "Connexion au serveur impossible. Vérifiez "
                            "votre connexion puis réessayez."
                        )

        if st.button("Se déconnecter", key="onboarding_logout_bottom"):
            logout()


# =====================================================
# ESPACE ETUDIANT
# =====================================================

def _fetch_student_feedback(user_id):
    """Charge les evaluations de l'etudiant (une fois par session ou apres action)."""

    try:
        response = api_request("GET",
            f"{API_URL}/feedback/{user_id}",
            headers=auth_headers(),
            timeout=30
        )

        if response.status_code == 200:
            feedback_data = response.json().get("feedback", [])
            st.session_state.student_feedback = {
                item["course_id"]: item for item in feedback_data
            }
            st.session_state.student_feedback_user = user_id
            return True

        st.warning(
            "Impossible de récupérer vos évaluations pour le moment."
        )

    except requests.RequestException:
        st.warning(
            "Impossible de récupérer vos évaluations pour le moment."
        )

    return False


def _fetch_student_recommendations(user_id, lambda_param):
    """Recupere les recommandations du modele attribue et memorise l'etat."""

    try:
        response = api_request("GET",
            f"{API_URL}/recommend/{user_id}",
            params={"top_k": 10, "lambda_param": lambda_param},
            headers=auth_headers(),
            timeout=60
        )

        if response.status_code == 200:
            data = response.json()
            st.session_state.recommendations = data.get("recommendations", [])
            st.session_state.diversity_ild = data.get("diversity_ild")
            st.session_state.cold_start = data.get("cold_start")
            st.session_state.strategy = data.get("strategy")
            st.session_state.pedagogical_filter = data.get("pedagogical_filter")
            st.session_state.student_recs_user = user_id
            st.session_state.student_recs_lambda = lambda_param
            st.session_state.student_dirty = False
            st.session_state.student_recs_stale = False
            return True

        st.error(
            "Impossible de charger vos recommandations pour le moment. "
            "Veuillez réessayer."
        )

    except requests.RequestException:
        st.error(
            "Connexion au serveur impossible. Vérifiez votre connexion "
            "puis réessayez."
        )

    st.session_state.student_dirty = True
    st.session_state.student_recs_stale = True
    if st.button("R\u00e9essayer les recommandations", key="recommendations_retry"):
        st.rerun()
    return False


def _fetch_student_history(user_id):
    """Charge l'historique lisible de l'etudiant (une fois par etat)."""

    if (
        st.session_state.student_history is not None
        and st.session_state.student_history_user == user_id
    ):
        return True

    try:
        response = api_request("GET",
            f"{API_URL}/students/{user_id}/history",
            headers=auth_headers(),
            timeout=30,
        )

        if response.status_code == 200:
            st.session_state.student_history = response.json()
            st.session_state.student_history_user = user_id
            return True

        st.error(
            "Impossible de charger votre historique pour le moment. "
            "Veuillez réessayer."
        )

    except requests.RequestException:
        st.error(
            "Connexion au serveur impossible. Vérifiez votre connexion "
            "puis réessayez."
        )

    return False


def _fetch_student_profile(user_id):
    """Charge le profil de l'etudiant et synchronise les informations simples."""

    try:
        response = api_request("GET",
            f"{API_URL}/auth/me",
            headers=auth_headers(),
            timeout=30,
        )

        if response.status_code == 200:
            data = response.json()
            st.session_state.student_profile = data
            st.session_state.student_profile_user = user_id

            for field in ("first_name", "last_name", "email"):
                if data.get(field):
                    st.session_state[field] = data.get(field)

            if data.get("cohort"):
                st.session_state.student_cohort = data.get("cohort")

            if data.get("themes") is not None:
                st.session_state.themes = data.get("themes") or []

            return True

        st.warning(
            "Impossible de charger toutes les informations de votre profil "
            "pour le moment."
        )

    except requests.RequestException:
        st.warning(
            "Impossible de charger toutes les informations de votre profil "
            "pour le moment."
        )

    return False


def _course_title(course):
    return (
        course.get("name")
        or course.get("title_translated")
        or course.get("name_original")
        or "Cours sans titre"
    )


@st.fragment
def _render_course_card(course, user_id):
    """Carte de cours simple : informations utiles, action et evaluation."""

    course_id = str(course.get("course_id") or "")
    title = str(_course_title(course))
    original_title = str(course.get("name_original") or "").strip()
    field = str(course.get("field") or "Discipline non renseignée")
    language = (
        "Chinois" if course.get("content_language") == "zh"
        else "Langue non déterminée"
    )
    description = str(course.get("description") or "").strip()

    reasons = []
    for reason in course.get("explanations") or []:
        detail = str(reason.get("detail") or "").strip()
        if detail and detail not in reasons:
            reasons.append(detail)

    with st.container(border=True, key=f"mc_course_{course_id}"):

        st.markdown(
            '<div class="mc-course-head">'
            f'{_badge_html(field, "mc-badge-domain")}'
            f'{_badge_html(language, "mc-badge-lang")}'
            '</div>',
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="mc-course-title">{html_lib.escape(title)}</div>',
            unsafe_allow_html=True,
        )

        if description:
            st.markdown(
                f'<div class="mc-course-desc">'
                f'{html_lib.escape(description)}</div>',
                unsafe_allow_html=True,
            )

        if course.get("description_translated"):
            st.caption("Description traduite automatiquement en français. Le contenu du cours conserve sa langue d’origine.")

        if reasons:
            reasons_html = "".join(
                f'<div class="mc-reason">{html_lib.escape(reason)}</div>'
                for reason in reasons[:2]
            )
            st.markdown(
                f'<div class="mc-explanation-box">{reasons_html}</div>',
                unsafe_allow_html=True,
            )

        if st.button(
            "Ouvrir le cours",
            key=f"consult_{user_id}_{course_id}",
            type="primary",
            width="stretch",
        ):
            open_course(user_id, course)
        st.caption("Consulter · Terminer · Évaluer, sans quitter cette page")

        with st.expander("Détails du cours"):
            st.markdown(
                '<div class="mc-list-meta">Identifiant du cours : '
                f'<strong>{html_lib.escape(course_id)}</strong></div>',
                unsafe_allow_html=True,
            )
            if original_title and original_title != title:
                st.markdown(
                    '<div class="mc-list-meta">Titre original : '
                    f'{html_lib.escape(original_title)}</div>',
                    unsafe_allow_html=True,
                )
            st.markdown(
                '<div class="mc-list-meta">Langue du contenu : '
                f'{html_lib.escape(language)}</div>',
                unsafe_allow_html=True,
            )


def _course_saved(item, message, **changes):
    """Update the open course only; fetch history lazily on its next visit."""
    item.update(changes, notice=message)
    st.session_state.student_history = None
    st.session_state.student_history_user = None
    st.session_state.student_recs_stale = True
    st.rerun(scope="fragment")


def open_course(uid, course):
    cid = str(course.get("course_id") or "")
    if not _fetch_student_history(uid):
        return
    history = st.session_state.student_history or {}
    saved = next((item for item in (history.get("consulted", [])
                                  + history.get("recommended_not_consumed", []))
                  if str(item["course_id"]) == cid), {})
    st.session_state.active_course = {
        **course, **saved, "course_id": cid, "notice": None,
    }
    course_dialog(uid)


@st.dialog("Votre cours", width="medium")
def course_dialog(uid):
    item = st.session_state.active_course
    cid = item["course_id"]
    st.subheader(item.get("course_name") or _course_title(item))
    st.caption("Toutes vos actions sont enregistrées ici. Fermez cette fenêtre quand vous avez terminé.")
    status = []
    if item.get("clicked"):
        status.append("Consulté")
    if item.get("completed"):
        status.append("Terminé")
    if item.get("rating"):
        status.append(f"Votre note : {item['rating']}/5")
    if status:
        st.markdown(" · ".join(status))
    if item.get("notice"):
        st.success(item["notice"])
    description = item.get("about") or item.get("description")
    if description:
        with st.expander("À propos du cours"):
            st.write(description)
    st.caption("Fiche du catalogue · Aucun lien externe vérifié.")
    consult, complete = st.columns(2)
    with consult:
        if st.button("Consultation enregistrée" if item.get("clicked") else "Consulter ce cours",
                     key=f"read_{uid}_{cid}", type="primary", width="stretch",
                     disabled=bool(item.get("clicked"))):
            with st.spinner("Enregistrement…"):
                if send_implicit_event(uid, cid, "click"):
                    _course_saved(item, "Consultation enregistrée. Vous pouvez continuer ici.", clicked=True)
    with complete:
        if st.button("Cours terminé" if item.get("completed") else "Je l'ai terminé",
                     key=f"finish_{uid}_{cid}", width="stretch",
                     disabled=bool(item.get("completed"))):
            with st.spinner("Enregistrement…"):
                if send_implicit_event(uid, cid, "completion", 1):
                    _course_saved(item, "Cours terminé ! Vous pouvez aussi donner votre avis.", completed=True)
    rating_form(uid, cid, item, "dialog")
    with st.expander("Mesurer mon temps de consultation"):
        st.caption("Le chronomètre mesure cette fiche uniquement. Pause après 60 s sans activité. Arrêtez-le avant de fermer la fenêtre.")
        clock = clock_widget(key=f"clock_{uid}_{cid}", on_duration_change=lambda: None)
        if clock.duration:
            with st.spinner("Enregistrement…"):
                if send_implicit_event(uid, cid, "view_time", clock.duration):
                    _course_saved(item, "Durée de consultation enregistrée.",
                                  view_seconds=item.get("view_seconds", 0) + clock.duration)
        st.caption(f"{item.get('view_seconds', 0):g} s enregistrées")
    if st.button("Fermer", key="close_course", width="stretch"):
        st.rerun()


def rating_form(uid, cid, item, area):
    previous = item.get("rating")
    key = f"{area}_{uid}_{cid}_{previous}"
    with st.form("rate_" + key):
        st.markdown("**Votre évaluation**")
        stars = st.feedback("stars", default=int(previous)-1 if previous else None,
                            key="stars_" + key)
        comment = st.text_input("Commentaire (facultatif)", item.get("comment") or "",
                                max_chars=300, key="comment_" + key)
        if st.form_submit_button("Modifier mon évaluation" if previous else "Enregistrer mon évaluation",
                                 type="primary", width="stretch"):
            if stars is None:
                st.warning("Sélectionnez une note de 1 à 5 étoiles.")
            else:
                with st.spinner("Enregistrement de votre avis…"):
                    if submit_feedback(uid, cid, stars+1, comment):
                        _course_saved(item, "Évaluation enregistrée. Merci pour votre avis !",
                                      rating=stars+1, comment=comment.strip())


clock_widget = st.components.v2.component("sie_active_clock", html="""
<button type="button">Démarrer le chronomètre</button> <span></span>""", js="""
export default function({parentElement, setTriggerValue}) {
    const button = parentElement.querySelector('button');
    const label = parentElement.querySelector('span');
    let running=false, seconds=0, last=Date.now();
    const activity=()=>{last=Date.now()};
    const events=['pointermove','keydown','scroll','touchstart'];
    events.forEach(e=>window.addEventListener(e,activity,true));
    button.onclick=()=>{
        running=!running; activity();
        button.textContent=running?'Arrêter et enregistrer':'Démarrer le chronomètre';
        if(!running && seconds){setTriggerValue('duration',seconds); seconds=0;}
    };
    const timer=setInterval(()=>{
        if(!running)return;
        const active=!document.hidden && document.hasFocus() && Date.now()-last<60000;
        if(active) seconds++;
        label.textContent=seconds+' s'+(active?'':' · en pause');
        if(seconds>=3600)button.click();
    },1000);
    return ()=>{clearInterval(timer); events.forEach(e=>window.removeEventListener(e,activity,true));};
}
""")


def learning_card(uid, items):
    labels = ["Tous", "Consultés", "En cours", "Terminés", "À évaluer", "Évalués"]
    focus = st.session_state.pop("focus_course", None)
    if focus:
        st.session_state["history_filter"] = "Tous"
        st.session_state["history_choice"] = focus
    option = st.selectbox("Filtrer le parcours", labels, key="history_filter")
    choices = {}
    for item in items:
        flags = [True, item.get("clicked"), not item.get("completed"), item.get("completed"),
                 item.get("rating") is None, item.get("rating") is not None]
        if flags[labels.index(option)]:
            choices[item["course_id"]] = item
    if not choices:
        st.caption("Aucun cours pour ce filtre.")
        return
    if st.session_state.get("history_choice") not in choices:
        st.session_state["history_choice"] = next(iter(choices))
    cid = st.selectbox("Continuer mon apprentissage · Cours à évaluer", list(choices),
                       format_func=lambda c: str(choices[c].get("course_name") or c),
                       key="history_choice")
    item = choices[cid]
    with st.container(border=True):
        st.subheader(item.get("course_name") or cid)
        st.caption(("Terminé" if item.get("completed") else "En cours") +
                   f" · {item.get('last_activity_at')} · {item.get('view_seconds',0)} s enregistrées")
        if st.button("Ouvrir le cours", key=f"learning_{uid}_{cid}", type="primary"):
            open_course(uid, item)


def practice(uid):
    with st.container():
        if not st.toggle("Mini-quiz thématique · Mes progrès", key="practice_"+uid):
            return
        url = API_URL + "/learning/quiz"
        try:
            res = api_request("GET", url, headers=auth_headers(),timeout=12)
            res.raise_for_status()
            data=res.json()
            st.subheader(data["topic"])
            st.caption("Exercice autonome. Ce score ne certifie pas la réussite d’un cours.")
            history=data["history"]
            if history:
                scores=[x["score"] for x in history]
                st.write(f"{len(scores)} tentative(s) · Meilleur score {max(scores)}/100")
                if len(scores)>1:
                    st.write(f"Progression depuis le premier essai : {scores[-1]-scores[0]:+} points")
                st.dataframe(history, hide_index=True)
            result=st.session_state.get("correction_"+uid)
            if result and history:
                st.write(f"Résultat : {result['score']}/100")
                for c in result["corrections"]:
                    st.write(("Correct · " if c["correct"] else "À revoir · ")+c["explanation"])
            token=st.session_state.setdefault("attempt_"+uid,str(uuid.uuid4()))
            with st.form("quiz_"+token):
                answers=[st.radio(q["label"],range(len(q["choices"])),index=None,
                                  format_func=q["choices"].__getitem__,key=token+str(i))
                         for i,q in enumerate(data["questions"])]
                if st.form_submit_button("Corriger ma tentative"):
                    if None in answers:
                        st.warning("Répondez à toutes les questions.")
                    else:
                        res=api_request("POST", url,json=dict(request_id=token,answers=answers),
                                          headers=auth_headers(),timeout=12)
                        res.raise_for_status()
                        st.session_state["correction_"+uid]=res.json()
                        del st.session_state["attempt_"+uid]
                        st.rerun()
        except requests.RequestException:
            st.warning("Le service de quiz est indisponible.")


def _render_student_home(user_id):
    """Section 1 : accueil, niveau de diversite et recommandations."""

    first_name = (st.session_state.first_name or "").strip()
    hello = (
        f"Bonjour, {html_lib.escape(first_name)}"
        if first_name else "Bonjour"
    )
    st.markdown(
        f"""
        <div class="mc-hero">
            <div class="mc-kicker">Votre espace d'apprentissage</div>
            <h1>{hello}</h1>
            <p>Des cours sélectionnés pour vous, selon vos centres d'intérêt
            et votre activité sur la plateforme.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    with st.container(border=True, key="mc_panel_controls"):

        st.markdown(
            '<div class="mc-panel-title">Comment souhaitez-vous découvrir '
            'vos cours ?</div>',
            unsafe_allow_html=True,
        )

        if st.session_state.get("student_diversity_level") not in DIVERSITY_LEVELS:
            st.session_state.student_diversity_level = "preferences"

        selected_level = st.segmented_control(
            "Niveau de diversité",
            options=list(DIVERSITY_LEVELS.keys()),
            format_func=lambda key: DIVERSITY_LEVELS[key]["label"],
            required=True,
            key="student_diversity_level",
            label_visibility="collapsed",
            width="stretch",
        )
        selected_level = selected_level or "preferences"
        lambda_param = float(DIVERSITY_LEVELS[selected_level]["lambda"])

        st.caption(
            "Choisissez si vous préférez recevoir des cours proches de vos "
            "intérêts ou découvrir de nouveaux domaines."
        )

        need_fetch = (
            st.session_state.student_dirty
            or st.session_state.student_recs_user != user_id
            or st.session_state.student_recs_lambda != lambda_param
        )

        if need_fetch:
            with st.spinner("Préparation de vos recommandations..."):
                _fetch_student_recommendations(user_id, lambda_param)
        else:
            st.session_state.student_lambda = lambda_param

        recommendations = st.session_state.recommendations or []

        if not recommendations:
            st.info(
                "Aucune recommandation disponible pour le moment. "
                "Vous pouvez actualiser ou vérifier vos centres d'intérêt."
            )
            return

        fields = sorted({
            str(course.get("field"))
            for course in recommendations
            if course.get("field")
        })
        available_filters = ["Toutes les disciplines"] + fields

        if (
            st.session_state.get("student_discipline_filter")
            not in available_filters
        ):
            st.session_state.student_discipline_filter = (
                "Toutes les disciplines"
            )

        filter_col, refresh_col = st.columns([3.2, 1.2])

        with filter_col:
            selected_field = st.selectbox(
                "Discipline (facultatif)",
                available_filters,
                key="student_discipline_filter",
            )

        with refresh_col:
            st.markdown(
                '<div style="height: 1.72rem;"></div>',
                unsafe_allow_html=True,
            )
            if st.button(
                "Actualiser",
                key="student_refresh_recs",
                width="stretch",
            ):
                st.session_state.student_dirty = True
                st.session_state.student_recs_user = None
                st.session_state.student_history_user = None
                st.rerun()

        st.caption(
            "Ce filtre masque uniquement certains cours de la liste ; "
            "il ne modifie pas le niveau de diversité."
        )
        if st.session_state.student_recs_stale:
            st.caption("Votre activité est enregistrée. Cliquez sur Actualiser pour renouveler la sélection de cours.")

    visible_courses = [
        course for course in recommendations
        if (
            selected_field == "Toutes les disciplines"
            or str(course.get("field")) == selected_field
        )
    ]

    if not visible_courses:
        st.info(
            "Aucun cours ne correspond à cette discipline dans votre "
            "sélection actuelle. Choisissez « Toutes les disciplines » "
            "ou actualisez vos recommandations."
        )
        return

    st.markdown(
        '<div class="mc-section-title">Cours sélectionnés pour vous</div>',
        unsafe_allow_html=True,
    )

    for course in visible_courses:
        _render_course_card(course, user_id)


def _render_student_interests(user_id):
    """Section 2 : centres d'interet de l'etudiant."""

    st.markdown(
        """
        <div class="mc-page-head">
            <h1>Mes centres d'intérêt</h1>
            <p>Vos centres d'intérêt guident la sélection de vos cours.
            Vous pouvez les modifier à tout moment.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    theme_options, min_themes, max_themes = load_theme_catalog()

    if not theme_options:
        st.error(
            "Le catalogue des centres d'intérêt est momentanément "
            "indisponible. Réessayez dans quelques instants."
        )
        return

    with st.container(border=True, key="mc_panel_interests"):

        st.markdown(
            '<div class="mc-panel-title">Choisissez les domaines qui vous '
            'intéressent</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            f"Sélectionnez entre {min_themes} et {max_themes} centres "
            "d'intérêt. Ils seront utilisés pour personnaliser vos "
            "recommandations."
        )

        themes_key = f"interests_themes_{user_id}"
        current_themes = [
            theme for theme in (st.session_state.themes or [])
            if theme in theme_options
        ]
        if themes_key not in st.session_state:
            st.session_state[themes_key] = current_themes

        selected_themes = st.multiselect(
            f"Centres d'intérêt ({min_themes} à {max_themes})",
            options=list(theme_options.keys()),
            format_func=lambda value: theme_options.get(value, value),
            max_selections=max_themes,
            key=themes_key,
            label_visibility="collapsed",
            placeholder=(
                f"Choisissez {min_themes} à {max_themes} "
                "centres d'intérêt..."
            ),
        )

        count = len(selected_themes or [])
        st.caption(
            f"{count} centre{'s' if count > 1 else ''} d'intérêt sélectionné"
            f"{'s' if count > 1 else ''} — {min_themes} minimum."
        )

        if st.button(
            "Enregistrer mes centres d'intérêt",
            type="primary",
            key="interests_save",
        ):
            chosen = list(dict.fromkeys(selected_themes or []))

            if len(chosen) < min_themes:
                st.error(
                    f"Choisissez au moins {min_themes} centres d'intérêt."
                )
            elif len(chosen) > max_themes:
                st.error(
                    f"Choisissez au maximum {max_themes} centres d'intérêt."
                )
            else:
                try:
                    response = api_request("PUT",
                        f"{API_URL}/students/{user_id}/themes",
                        json={"themes": chosen},
                        headers=auth_headers(),
                        timeout=30,
                    )

                    if response.status_code == 200:
                        data = response.json()
                        st.session_state.themes = data.get("themes", chosen)
                        st.session_state.needs_interest_selection = False
                        st.session_state.student_profile = None
                        st.session_state.student_profile_user = None
                        st.session_state.student_dirty = True
                        st.session_state.student_recs_user = None
                        st.session_state.student_recs_lambda = None
                        st.session_state.student_diversity_level = (
                            "preferences"
                        )
                        st.session_state.student_discipline_filter = (
                            "Toutes les disciplines"
                        )
                        st.session_state.pending_student_nav = (
                            "Accueil et recommandations"
                        )
                        st.session_state.feedback_flash = (
                            "Vos centres d'intérêt ont été mis à jour. "
                            "Vos recommandations ont été recalculées."
                        )
                        st.rerun()

                    st.error(
                        _api_error(
                            response,
                            "Impossible d'enregistrer vos centres d'intérêt. "
                            "Veuillez réessayer.",
                        )
                    )

                except requests.RequestException:
                    st.error(
                        "Connexion au serveur impossible. Vérifiez votre "
                        "connexion puis réessayez."
                    )


def _render_student_history(user_id):
    """Section 3 : historique et evaluations, distincts des recommandations."""

    st.markdown(
        """
        <div class="mc-page-head">
            <h1>Mon historique et mes évaluations</h1>
            <p>Retrouvez les cours que vous avez consultés, terminés ou
            évalués, ainsi que les cours recommandés qui n'ont pas encore
            été consultés.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not _fetch_student_history(user_id):
        return

    data = st.session_state.student_history or {}
    consulted = data.get("consulted") or []
    recommended = data.get("recommended_not_consumed") or []
    evaluated = [
        item for item in consulted
        if item.get("rating") is not None
    ]

    st.caption(
        "Un cours simplement recommandé n'est pas compté comme consulté. "
        "Il rejoint votre historique dès que vous le consultez, le terminez "
        "ou l'évaluez."
    )

    metric_col1, metric_col2, metric_col3, action_col = st.columns(
        [1, 1, 1, 1.15]
    )
    with metric_col1:
        st.metric("Cours consultés", len(consulted))
    with metric_col2:
        st.metric("Cours évalués", len(evaluated))
    with metric_col3:
        st.metric("Recommandés non consultés", len(recommended))
    with action_col:
        st.markdown(
            '<div style="height: 1.72rem;"></div>',
            unsafe_allow_html=True,
        )
        if st.button(
            "Actualiser mon historique",
            key="history_refresh",
            width="stretch",
        ):
            st.session_state.student_history = None
            st.session_state.student_history_user = None
            st.rerun()

    if consulted:
        learning_card(user_id, consulted)

    consulted_tab, evaluated_tab, recommended_tab = st.tabs([
        f"Cours consultés ({len(consulted)})",
        f"Mes évaluations ({len(evaluated)})",
        f"Recommandés non consultés ({len(recommended)})",
    ])

    with consulted_tab:
        if not consulted:
            st.info(
                "Vous n'avez pas encore consulté de cours. Consultez un "
                "cours recommandé pour le retrouver ici."
            )
        else:
            for item in consulted:
                title = str(
                    item.get("course_name")
                    or item.get("course_name_original")
                    or item.get("course_id")
                    or "Cours sans titre"
                )
                course_id = str(item.get("course_id") or "")
                original_title = str(
                    item.get("course_name_original") or ""
                ).strip()

                badges = []
                if item.get("clicked"):
                    badges.append(_badge_html("Consulté", "mc-badge-success"))
                if item.get("completed"):
                    badges.append(_badge_html("Terminé", "mc-badge-success"))
                if item.get("rating") is not None:
                    try:
                        note = int(item.get("rating"))
                    except (TypeError, ValueError):
                        note = item.get("rating")
                    badges.append(
                        _badge_html(f"Évalué {note}/5", "mc-badge-rated")
                    )
                try:
                    minutes = float(item.get("view_minutes") or 0)
                except (TypeError, ValueError):
                    minutes = 0.0
                if minutes > 0:
                    badges.append(
                        _badge_html(
                            f"{minutes:g} min sur la fiche",
                            "mc-badge-muted",
                        )
                    )
                if not badges:
                    badges.append(_badge_html("Consulté", "mc-badge-success"))

                meta_parts = [f"Identifiant : {course_id}"]
                if original_title and original_title != title:
                    meta_parts.append(f"Titre original : {original_title}")
                last_activity = item.get("last_activity_at")
                if last_activity:
                    meta_parts.append(
                        f"Dernière activité : {str(last_activity)[:10]}"
                    )

                st.markdown(
                    '<div class="mc-list-card">'
                    f'<div class="mc-list-title">{html_lib.escape(title)}</div>'
                    f'<div class="mc-course-head">{"".join(badges)}</div>'
                    '<div class="mc-list-meta">'
                    + " · ".join(html_lib.escape(part) for part in meta_parts)
                    + '</div></div>',
                    unsafe_allow_html=True,
                )

                if st.button("Ouvrir la fiche et noter",key=f"reopen_{user_id}_{course_id}"):
                    open_course(user_id, item)

    with evaluated_tab:
        if not evaluated:
            st.info(
                "Vous pouvez sélectionner un cours dans le filtre À évaluer. Utilisez les étoiles "
                "sur une recommandation pour donner votre avis."
            )
        else:
            for item in evaluated:
                title = str(
                    item.get("course_name")
                    or item.get("course_name_original")
                    or item.get("course_id")
                    or "Cours sans titre"
                )
                course_id = str(item.get("course_id") or "")
                try:
                    note = int(item.get("rating"))
                except (TypeError, ValueError):
                    note = item.get("rating")
                comment = str(item.get("comment") or "").strip()

                comment_html = (
                    f'<div class="mc-list-comment">'
                    f'{html_lib.escape(comment)}</div>'
                    if comment else ""
                )

                st.markdown(
                    '<div class="mc-list-card">'
                    f'<div class="mc-list-title">{html_lib.escape(title)}</div>'
                    '<div class="mc-course-head">'
                    f'{_badge_html(f"Votre note : {note}/5", "mc-badge-rated")}'
                    '<span class="mc-badge mc-badge-muted">Cours évalué</span>'
                    '</div>'
                    f'{comment_html}'
                    '<div class="mc-list-meta">Identifiant : '
                    f'{html_lib.escape(course_id)}</div>'
                    '</div>',
                    unsafe_allow_html=True,
                )

                if st.button("Modifier cette note",key=f"edit_history_{user_id}_{course_id}"):
                    open_course(user_id, item)

    with recommended_tab:
        if not recommended:
            st.info(
                "Aucun cours recommandé en attente de consultation pour "
                "le moment."
            )
        else:
            st.caption(
                "Ces cours vous ont été recommandés mais ne sont pas encore "
                "considérés comme consultés."
            )
            for item in recommended:
                title = str(
                    item.get("course_name")
                    or item.get("course_name_original")
                    or item.get("course_id")
                    or "Cours sans titre"
                )
                course_id = str(item.get("course_id") or "")
                st.markdown(
                    '<div class="mc-list-card">'
                    f'<div class="mc-list-title">{html_lib.escape(title)}</div>'
                    '<div class="mc-course-head">'
                    f'{_badge_html("Recommandé — pas encore consulté", "mc-badge-muted")}'
                    '</div>'
                    '<div class="mc-list-meta">Identifiant : '
                    f'{html_lib.escape(course_id)}</div>'
                    '</div>',
                    unsafe_allow_html=True,
                )
                if st.button("Ouvrir le cours", key=f"unread_{user_id}_{course_id}"):
                    open_course(user_id, item)


def _render_student_profile(user_id):
    """Section 4 : profil simple, mot de passe et suppression de l'historique."""

    st.markdown(
        """
        <div class="mc-page-head">
            <h1>Mon profil</h1>
            <p>Vos informations personnelles, votre mot de passe et la
            gestion de vos données d'utilisation.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if (
        st.session_state.student_profile is None
        or st.session_state.student_profile_user != user_id
    ):
        _fetch_student_profile(user_id)

    profile = st.session_state.student_profile or {}

    first_name = str(
        profile.get("first_name") or st.session_state.first_name or ""
    ).strip()
    last_name = str(
        profile.get("last_name") or st.session_state.last_name or ""
    ).strip()
    full_name = " ".join(
        part for part in [first_name, last_name] if part
    ).strip() or "Non renseigné"
    email = str(
        profile.get("email") or st.session_state.email or ""
    ).strip() or "Non renseignée"
    cohort_raw = str(
        profile.get("cohort") or st.session_state.student_cohort or ""
    ).strip().upper()
    cohort_label = cohort_raw if cohort_raw in ("TN", "TA") else "Non renseignée"

    themes = profile.get("themes")
    if themes is None:
        themes = st.session_state.themes or []
    theme_options, _, _ = load_theme_catalog()
    theme_labels = [theme_options.get(theme, theme) for theme in themes]
    themes_label = ", ".join(theme_labels) if theme_labels else "Non renseignés"

    with st.container(border=True, key="mc_panel_profile"):

        st.markdown(
            '<div class="mc-panel-title">Mes informations</div>',
            unsafe_allow_html=True,
        )

        profile_items = [
            ("Nom complet", full_name),
            ("Adresse email", email),
            ("Identifiant de connexion", str(user_id)),
            ("Cohorte déclarée", cohort_label),
            ("Centres d'intérêt", themes_label),
        ]

        items_html = "".join(
            '<div class="mc-profile-item">'
            f'<div class="mc-profile-label">{html_lib.escape(label)}</div>'
            f'<div class="mc-profile-value">{html_lib.escape(str(value))}</div>'
            '</div>'
            for label, value in profile_items
        )
        st.markdown(
            f'<div class="mc-profile-grid">{items_html}</div>',
            unsafe_allow_html=True,
        )

    with st.expander("Changer mon mot de passe"):

        st.caption(
            "Le nouveau mot de passe doit contenir au moins 8 caractères. "
            "Les chiffres, les lettres et les caractères spéciaux sont "
            "acceptés."
        )

        show_profile_passwords = st.toggle(
            "Afficher les mots de passe",
            key="profile_show_password",
        )
        profile_password_type = (
            "default" if show_profile_passwords else "password"
        )

        current_password = st.text_input(
            "Mot de passe actuel",
            key="profile_current_password",
            type=profile_password_type,
            autocomplete="current-password",
        )
        new_password = st.text_input(
            "Nouveau mot de passe",
            key="profile_new_password",
            type=profile_password_type,
            autocomplete="new-password",
        )
        confirm_password = st.text_input(
            "Confirmer le nouveau mot de passe",
            key="profile_confirm_password",
            type=profile_password_type,
            autocomplete="new-password",
        )

        if st.button(
            "Mettre à jour mon mot de passe",
            type="primary",
            key="profile_change_password",
        ):
            current_value = (
                current_password if isinstance(current_password, str)
                else str(current_password or "")
            )
            new_value = (
                new_password if isinstance(new_password, str)
                else str(new_password or "")
            )
            confirm_value = (
                confirm_password if isinstance(confirm_password, str)
                else str(confirm_password or "")
            )

            if not current_value:
                st.error("Veuillez saisir votre mot de passe actuel.")
            elif len(new_value) < 8:
                st.error(
                    "Le nouveau mot de passe doit contenir au moins "
                    "8 caractères."
                )
            elif new_value != confirm_value:
                st.error(
                    "Les deux nouveaux mots de passe ne correspondent pas."
                )
            else:
                try:
                    response = api_request("POST",
                        f"{API_URL}/auth/change-password",
                        json={
                            "current_password": current_value,
                            "new_password": new_value,
                        },
                        headers=auth_headers(),
                        timeout=30,
                    )

                    if response.status_code == 200:
                        st.success("Votre mot de passe a été mis à jour.")
                    else:
                        st.error(
                            _api_error(
                                response,
                                "Impossible de modifier votre mot de passe. "
                                "Veuillez réessayer.",
                            )
                        )

                except requests.RequestException:
                    st.error(
                        "Connexion au serveur impossible. Vérifiez votre "
                        "connexion puis réessayez."
                    )

    with st.container(border=True, key="mc_panel_data"):

        st.markdown(
            '<div class="mc-panel-title">Mes données et ma confidentialité</div>',
            unsafe_allow_html=True,
        )
        st.caption(
            "Vos données d'usage servent uniquement à personnaliser vos "
            "recommandations et à l'analyse de la campagne. Vous pouvez "
            "effacer votre historique à tout moment : votre compte et vos "
            "centres d'intérêt sont conservés."
        )

        if not st.session_state.delete_confirmation:
            if st.button(
                "Effacer mon historique",
                key="profile_delete_history",
            ):
                st.session_state.delete_confirmation = True
                st.rerun()
        else:
            st.warning(
                "Cette action est définitive : votre historique de "
                "consultation, vos évaluations et vos recommandations "
                "enregistrées seront supprimés. Voulez-vous continuer ?"
            )
            confirm_col, cancel_col = st.columns(2)

            with confirm_col:
                if st.button(
                    "Oui, effacer définitivement",
                    type="primary",
                    key="profile_confirm_delete",
                    width="stretch",
                ):
                    try:
                        response = api_request("DELETE",
                            f"{API_URL}/students/{user_id}/history",
                            headers=auth_headers(),
                            timeout=30,
                        )

                        if response.status_code == 200:
                            st.session_state.delete_confirmation = False
                            st.session_state.recommendations = []
                            st.session_state.student_recs_user = None
                            st.session_state.student_recs_lambda = None
                            st.session_state.student_dirty = True
                            st.session_state.student_feedback = {}
                            st.session_state.student_feedback_user = None
                            st.session_state.student_history = None
                            st.session_state.student_history_user = None
                            st.session_state.pending_student_nav = (
                                "Accueil et recommandations"
                            )
                            st.session_state.feedback_flash = (
                                "Votre historique a été effacé. De nouvelles "
                                "recommandations sont en préparation."
                            )
                            st.rerun()

                        st.error(
                            _api_error(
                                response,
                                "La suppression de votre historique a échoué. "
                                "Veuillez réessayer.",
                            )
                        )

                    except requests.RequestException:
                        st.error(
                            "Connexion au serveur impossible. Vérifiez votre "
                            "connexion puis réessayez."
                        )

            with cancel_col:
                if st.button(
                    "Annuler",
                    key="profile_cancel_delete",
                    width="stretch",
                ):
                    st.session_state.delete_confirmation = False
                    st.rerun()

        st.caption(
            "Conformément à la loi 09-08, vos données sont conservées pour "
            "la durée de la campagne puis 12 mois au maximum."
        )


def render_student_space():
    """Espace etudiant : 4 sections simples, sans information technique."""

    user_id = st.session_state.user_id

    if st.session_state.get("feedback_flash"):
        st.success(st.session_state.feedback_flash)
        st.session_state.feedback_flash = None

    if st.session_state.account_type == "demo":
        st.warning(
            "Compte de démonstration : les actions effectuées ici ne sont "
            "pas prises en compte dans les statistiques réelles de la campagne."
        )

    practice(user_id)
    section = (
        st.session_state.get("student_nav")
        or STUDENT_SECTIONS[0]
    )

    if section == "Mes centres d'intérêt":
        _render_student_interests(user_id)
    elif section == "Mon historique et mes évaluations":
        _render_student_history(user_id)
    elif section == "Mon profil":
        _render_student_profile(user_id)
    else:
        _render_student_home(user_id)


# =====================================================
# HELPERS MONITORING P6 (« Données insuffisantes »)
# =====================================================

RISK_LABELS = {
    "faible": "Faible",
    "modere": "Modéré",
    "eleve": "Élevé",
}


def _is_insufficient(block):
    return isinstance(block, dict) and block.get("status") == "insufficient"


def _insufficient_text(block):
    label = block.get("label") or "Données insuffisantes"
    reason = block.get("reason")
    return f"{label} — {reason}" if reason else label


def _insufficient_notice(block):
    st.warning(_insufficient_text(block))


def _fmt_value(value, suffix="", digits=2):
    if value is None:
        return "Données insuffisantes"
    if isinstance(value, (int, float)):
        return f"{value:.{digits}f}{suffix}"
    return str(value)


def _fmt_ms(block, key):
    value = block.get(key)
    if value is None:
        return "Données insuffisantes"
    return f"{value:.2f} ms"


def _risk_label(risk):
    if risk is None:
        return "Données insuffisantes"
    return RISK_LABELS.get(risk, risk)


# =====================================================
# DASHBOARD ADMINISTRATEUR FINAL (P8)
# =====================================================

def _final_dashboard_matrix_df(matrix):
    rows = []
    for cohort, label in (
        ("TN", "TN"),
        ("TA", "TA"),
        ("non_renseigne", "Non renseigné")
    ):
        cell = (matrix or {}).get(cohort, {})
        rows.append({
            "Cohorte": label,
            "Groupe A (popularité)": cell.get("A", 0),
            "Groupe B (hybride)": cell.get("B", 0)
        })
    return pd.DataFrame(rows)


def _render_final_dashboard_populations(data):
    st.markdown("#### 1. Populations de comptes (séparation stricte)")
    rows = [
        {
            "Type de compte": row.get("label", row.get("account_type")),
            "Comptes": row.get("n_accounts", 0),
            "Affectés version courante": row.get(
                "n_current_version_assignments", 0
            ),
            "Actifs": row.get("n_active", 0),
            "Avec recommandations": row.get("n_with_recommendations", 0),
            "Avec évaluations": row.get("n_with_feedback", 0),
            "Recommandations": row.get("recommendations_count", 0),
            "Évaluations": row.get("feedback_count", 0),
            "Événements": row.get("events_count", 0),
            "Inclus A/B": "Oui" if row.get("included_in_ab_report") else "Non"
        }
        for row in data.get("populations", {}).get("rows", [])
    ]
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    note = data.get("populations", {}).get("separation_note")
    if note:
        st.caption(note)


def _render_final_dashboard_campaign(data):
    st.markdown("#### 2. Campagne, cohortes TN/TA et groupes A/B")
    campaign = data.get("campaign", {})
    objectives = campaign.get("objectives", {})
    students_obj = objectives.get("students", {})
    interactions_obj = objectives.get("interactions", {})

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric(
            "Participants réels (version courante)",
            campaign.get("students_real_current_version", 0)
        )
    with col2:
        st.metric(
            "Objectif étudiants",
            f"{students_obj.get('current', 0)} / {students_obj.get('max', 0)}"
        )
    with col3:
        st.metric(
            "Interactions réelles",
            f"{interactions_obj.get('current', 0)} / {interactions_obj.get('max', 0)}"
        )
    with col4:
        st.metric(
            "Comptes préparés (version courante)",
            campaign.get("students_prepared_current_version", 0)
        )

    matrix = campaign.get("matrix", {})
    col_real, col_prep = st.columns(2)
    with col_real:
        st.caption("Participants RÉELS — matrice cohorte × groupe")
        st.dataframe(
            _final_dashboard_matrix_df(matrix.get("real_current_version")),
            width="stretch",
            hide_index=True
        )
    with col_prep:
        st.caption("Comptes PRÉPARÉS (non participants) — matrice cohorte × groupe")
        st.dataframe(
            _final_dashboard_matrix_df(matrix.get("prepared_current_version")),
            width="stretch",
            hide_index=True
        )

    interactions = campaign.get("interactions_by_type", {})
    type_labels = {
        "click": "Clics",
        "view_time": "Temps de consultation",
        "completion": "Complétions",
        "feedback": "Évaluations"
    }
    df_interactions = pd.DataFrame([
        {"Type": type_labels.get(key, key), "Volume": value}
        for key, value in interactions.items()
    ])
    st.caption("Interactions des participants réels par type")
    st.dataframe(df_interactions, width="stretch", hide_index=True)

    st.markdown("#### 3. Modèle attribué et stratégies réellement utilisées")
    assignments = data.get("assignments", {})
    theory = assignments.get("theoretical_group_models", {})
    st.caption(
        "Modèle théorique par groupe : "
        + " ; ".join(
            f"{group} → {info.get('model')} ({info.get('label')})"
            for group, info in theory.items()
        )
    )

    consistency = assignments.get("model_consistency", {})
    col_m1, col_m2, col_m3 = st.columns(3)
    with col_m1:
        st.metric("Cohérence groupe / modèle", f"{consistency.get('rate', 0)}%")
    with col_m2:
        st.metric("Cohérents", consistency.get("consistent", 0))
    with col_m3:
        st.metric("Incohérents", consistency.get("inconsistent", 0))

    model_counts = assignments.get("model_counts", [])
    if model_counts:
        st.dataframe(
            pd.DataFrame([
                {
                    "Modèle attribué": item.get("model"),
                    "Libellé": item.get("label"),
                    "Étudiants (réels)": item.get("students", 0)
                }
                for item in model_counts
            ]),
            width="stretch",
            hide_index=True
        )

    strategy_usage = data.get("strategy_usage", {})
    overall = strategy_usage.get("overall", {})
    if _is_insufficient(overall):
        st.warning(f"Stratégies réellement utilisées : {_insufficient_text(overall)}")
    else:
        cat_rows = []
        for key, cat in overall.get("categories", {}).items():
            cat_rows.append({
                "Catégorie": cat.get("label", key),
                "Expositions": cat.get("exposures", 0),
                "Part": f"{cat.get('share', 0) * 100:.1f}%",
                "Étudiants": cat.get("students", 0)
            })
        st.caption(
            f"Stratégies réellement utilisées (participants réels, "
            f"{overall.get('n_exposures', 0)} expositions, "
            f"{overall.get('n_students', 0)} étudiants)"
        )
        st.dataframe(
            pd.DataFrame(cat_rows),
            width="stretch",
            hide_index=True
        )
        if overall.get("strategies"):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Stratégie": item.get("strategy"),
                        "Libellé": item.get("label"),
                        "Expositions": item.get("exposures", 0),
                        "Étudiants": item.get("students", 0)
                    }
                    for item in overall.get("strategies", [])
                ]),
                width="stretch",
                hide_index=True
            )

    by_group = strategy_usage.get("by_group", {})
    group_rows = []
    for group in ("A", "B"):
        block = by_group.get(group, {})
        if _is_insufficient(block):
            group_rows.append({
                "Groupe": group,
                "Statut": _insufficient_text(block)
            })
            continue
        for key, cat in block.get("categories", {}).items():
            group_rows.append({
                "Groupe": group,
                "Catégorie": cat.get("label", key),
                "Expositions": cat.get("exposures", 0),
                "Part": f"{cat.get('share', 0) * 100:.1f}%",
                "Étudiants": cat.get("students", 0)
            })
    if group_rows:
        st.caption("Répartition cold-start / warm-start / fold-in par groupe")
        st.dataframe(
            pd.DataFrame(group_rows),
            width="stretch",
            hide_index=True
        )

    participants = assignments.get("students", [])
    if participants:
        st.caption("Participants réels de la version courante (modèle attribué)")
        st.dataframe(
            pd.DataFrame([
                {
                    "Étudiant": item.get("user_id"),
                    "Prénom": item.get("first_name"),
                    "Nom": item.get("last_name"),
                    "Groupe": item.get("group"),
                    "Cohorte": item.get("cohort") or "Non renseigné",
                    "Modèle attribué": item.get("model_attributed"),
                    "Libellé modèle": item.get("model_label"),
                    "Modèle attendu": item.get("expected_model"),
                    "Cohérent": item.get("model_consistent"),
                    "Recommandations": item.get("recommendations_count", 0),
                    "Évaluations": item.get("feedback_count", 0),
                    "Interactions": item.get("interaction_count", 0),
                    "Activé le": item.get("activated_at"),
                    "Affecté le": item.get("assigned_at")
                }
                for item in participants
            ]),
            width="stretch",
            hide_index=True
        )
    else:
        st.info(
            "Aucun participant réel dans la version courante : "
            "aucune donnée n'est générée artificiellement."
        )


def _render_final_dashboard_online(data):
    st.markdown("#### 4. Métriques en ligne réelles : satisfaction et engagement")
    online = data.get("online_metrics", {})
    if _is_insufficient(online):
        st.warning(_insufficient_text(online))
        return

    groups = online.get("groups", {})
    comparison_rows = []
    for group in ("A", "B"):
        metrics = groups.get(group, {})
        served = ", ".join(
            f"{item.get('label')} ({item.get('students')})"
            for item in metrics.get("served_models", [])
        ) or "aucun modèle servi"
        comparison_rows.append({
            "Groupe": group,
            "Modèle(s) servi(s)": served,
            "Étudiants affectés": metrics.get("students", 0),
            "Évaluations": metrics.get("feedback_count", 0),
            "Note moyenne /5": metrics.get("average_rating", 0),
            "Satisfaction (%)": metrics.get("satisfaction_rate", 0),
            "Participation (%)": metrics.get("participation_rate", 0),
            "Recommandations servies": metrics.get("recommendations_total", 0),
            "Recommandations / étudiant": metrics.get(
                "avg_recommendations_per_student", 0
            ),
            "Expositions": metrics.get("exposures", 0),
            "Clics": metrics.get("clicks", 0),
            "Complétions": metrics.get("completions", 0),
            "Taux de clic (%)": metrics.get("click_rate", 0),
            "Latence moy. (ms)": metrics.get("avg_latency_ms", 0)
        })
    st.dataframe(pd.DataFrame(comparison_rows), width="stretch", hide_index=True)

    for group in ("A", "B"):
        metrics = groups.get(group, {})
        if metrics.get("satisfaction_status") == "insufficient":
            st.caption(
                f"Groupe {group} — satisfaction : "
                f"{metrics.get('satisfaction_label') or 'Données insuffisantes'}"
            )

    activity = online.get("students_activity", {})
    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("Participants réels", activity.get("real_participants", 0))
    with col2:
        st.metric("Actifs", activity.get("active", 0))
    with col3:
        st.metric("Avec consentement", activity.get("with_consent", 0))
    with col4:
        st.metric(
            "Avec recommandations",
            activity.get("with_recommendations", 0)
        )
    with col5:
        st.metric("Avec évaluations", activity.get("with_feedback", 0))


def _render_final_dashboard_equity(data):
    st.markdown("#### 5. Équité TN / TA par groupe")
    equity = data.get("equity", {})
    if _is_insufficient(equity):
        st.warning(_insufficient_text(equity))
        return

    cohort_labels = {
        "TN": "TN",
        "TA": "TA",
        "non_renseigne": "Non renseigné"
    }
    rows = []
    for cohort in ("TN", "TA", "non_renseigne"):
        for group in ("A", "B"):
            cell = equity.get("cohorts", {}).get(cohort, {}).get(group, {})
            rows.append({
                "Cohorte": cohort_labels.get(cohort, cohort),
                "Groupe": group,
                "Étudiants": cell.get("n_students", 0),
                "Interactions": cell.get("interactions", 0),
                "Évaluations": cell.get("n_ratings", 0),
                "Étudiants évaluateurs": cell.get("n_students_with_feedback", 0),
                "Note moyenne /5": (
                    cell.get("avg_rating")
                    if cell.get("avg_rating") is not None
                    else "Données insuffisantes"
                )
            })
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)


def _render_final_dashboard_diversity(data):
    st.markdown("#### 6. Diversité et exposition linguistique")
    diversity = data.get("diversity_language", {})
    if _is_insufficient(diversity):
        st.warning(_insufficient_text(diversity))
        return

    rows = []
    top_rows = []
    for group in ("A", "B"):
        block = diversity.get("by_group", {}).get(group, {})
        top_courses = block.get("top_courses", [])
        for item in top_courses:
            top_rows.append({
                "Groupe": group,
                "ID cours": item.get("course_id"),
                "Titre (FR)": item.get("course_name"),
                "Titre original": item.get("course_name_original"),
                "Langue": item.get("content_language"),
                "Occurrences": item.get("count", 0)
            })
        if _is_insufficient(block):
            rows.append({
                "Groupe": group,
                "Statut": _insufficient_text(block)
            })
            continue
        languages = ", ".join(
            f"{lang}: {info.get('share', 0) * 100:.1f}%"
            for lang, info in block.get("exposed_language", {}).items()
        ) or "Données insuffisantes"
        rows.append({
            "Groupe": group,
            "Étudiants": block.get("n_students", 0),
            "Expositions": block.get("n_exposures", 0),
            "Cours exposés distincts": block.get("distinct_exposed_courses", 0),
            "Langue des expositions": languages,
            "Champs exposés": block.get("exposed_n_fields", 0),
            "Entropie disciplines (exposées)": _fmt_value(
                block.get("exposed_discipline_entropy")
            ),
            "Utilisateurs servis": block.get("served_users", 0),
            "ILD@10": _fmt_value(block.get("ild_at_10")),
            "Novelty@10": _fmt_value(block.get("novelty_at_10")),
            "Cours recommandés distincts": block.get(
                "distinct_recommended_courses", 0
            ),
            "Couverture (espace classable)": _fmt_value(
                block.get("coverage_rankable")
            ),
            "Couverture (périmètre M2 SIE éligible)": _fmt_value(
                block.get("coverage_eligible_rankable")
            )
        })
    st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

    overall = diversity.get("overall", {})
    st.caption(
        f"Exposition linguistique globale (participants réels) : "
        + (
            ", ".join(
                f"{lang} {info.get('share', 0) * 100:.1f}% "
                f"({info.get('exposures', 0)} expositions)"
                for lang, info in overall.get("exposed_language", {}).items()
            ) or "Données insuffisantes"
        )
    )
    if top_rows:
        st.caption("Top cours exposés — identifiant accompagné des titres FR et original")
        st.dataframe(pd.DataFrame(top_rows), width="stretch", hide_index=True)


def _render_final_dashboard_offline(data):
    st.markdown("#### 7. Comparaison hors ligne des modèles")
    offline = data.get("offline_comparison", {})
    for key, title in [("test_comparison", "Test final"), ("model_comparison", "Validation")]:
        comparison = offline.get(key, {})
        rows = comparison.get("models", [])
        if not rows:
            st.warning(f"{title} indisponible")
            continue
        st.markdown(f"**{title} · {rows[0]['users']:,} profils historiques**".replace(",", " "))
        st.dataframe(pd.DataFrame([{
            "Modèle": row["model"],
            "Précision@10": round(row["precision_at_10"], 5),
            "Rappel@10": round(row["recall_at_10"], 4),
            "nDCG@10": round(row["ndcg_at_10"], 4),
            "Couverture (%)": round(100 * row["coverage"], 2),
            "Diversité TF-IDF": round(row["ild_tfidf"], 4),
        } for row in rows]), width="stretch", hide_index=True)
    st.caption("Les modèles sont sélectionnés sur la validation. Au test, les cours déjà "
               "vus en entraînement et en validation sont exclus. Ces scores ne mesurent "
               "pas les résultats des nouveaux inscrits.")
    st.markdown("#### Étude d’ablation antérieure")
    offline_study = offline.get("offline_study", {})
    if offline_study.get("status") == "ok":
        st.caption(
            f"Étude d'ablation hors ligne — source : "
            f"{offline_study.get('source')}"
        )
        st.dataframe(
            pd.DataFrame([
                {
                    "Modèle": item.get("model"),
                    "Precision@10": (item.get("precision") or {}).get(10),
                    "Recall@10": (item.get("recall") or {}).get(10),
                    "NDCG@10": (item.get("ndcg") or {}).get(10),
                    "HR@10": (item.get("hr") or {}).get(10),
                    "MRR@10": (item.get("mrr") or {}).get(10),
                    "ILD@10": item.get("ild_at_10"),
                    "Coverage@10": item.get("coverage_at_10"),
                    "Novelty@10": item.get("novelty_at_10"),
                    "Inférence ms/utilisateur": item.get("inference_ms_per_user")
                }
                for item in offline_study.get("models", [])
            ]),
            width="stretch",
            hide_index=True
        )
    else:
        st.warning(offline_study.get("reason") or "Données insuffisantes")


def _render_final_dashboard_technical(data):
    st.markdown("#### Monitoring opérationnel, qualité, dérives, ETL et Feature Store")
    technical = data.get("feature_store_monitoring", {})
    monitoring = technical.get("monitoring", {})
    drift = technical.get("drift", {})
    quality = technical.get("quality", {})

    st.caption(
        "Portée : participants réels de la version courante uniquement. "
        "Les blocs sans volume suffisant affichent « Données insuffisantes »."
    )

    st.markdown("##### Latence (exigence : P95 < 100 ms)")
    latency = monitoring.get("latency", {})
    for label, block in (
        ("Latence recommandation (serveur)", latency.get("recommendation")),
        ("Latence API /recommend", latency.get("api_recommend"))
    ):
        st.markdown(f"**{label}**")
        if not block or _is_insufficient(block):
            st.warning(
                f"{label} : "
                + (_insufficient_text(block) if block else "Données insuffisantes")
            )
            continue
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("P50", _fmt_ms(block, "p50_ms"))
        c2.metric("P95", _fmt_ms(block, "p95_ms"))
        c3.metric("P99", _fmt_ms(block, "p99_ms"))
        c4.metric("Requêtes", block.get("n_requests", 0))
        p95 = block.get("p95_ms")
        if p95 is not None and p95 <= 100:
            st.success(
                f"{label} : P95 = {p95:.2f} ms ≤ 100 ms (conforme). "
                f"Source : {block.get('source')}."
            )
        else:
            st.warning(
                f"{label} : P95 = {_fmt_ms(block, 'p95_ms')} > 100 ms "
                "(seuil dépassé)."
            )

    st.markdown("##### Cache, erreurs API et distribution des scores")
    cache = monitoring.get("cache_hit_rate", {})
    errors = monitoring.get("errors", {})
    scores = monitoring.get("score_distribution", {})
    c1, c2, c3, c4 = st.columns(4)
    if _is_insufficient(cache):
        c1.metric("Cache hit-rate", "Données insuffisantes")
        st.caption(_insufficient_text(cache))
    else:
        c1.metric("Cache hit-rate", f"{(cache.get('hit_rate') or 0) * 100:.1f}%")
    if _is_insufficient(errors):
        c2.metric("Taux d'erreurs API", "Données insuffisantes")
        st.caption(_insufficient_text(errors))
    else:
        c2.metric(
            "Taux d'erreurs API",
            f"{errors.get('error_rate', 0)}%",
            f"5xx : {errors.get('server_error_rate', 0)}%"
        )
    if scores.get("status") == "ok" and scores.get("overall"):
        overall_scores = scores["overall"]
        c3.metric("Score moyen", _fmt_value(overall_scores.get("mean"), digits=4))
        c4.metric("Écart-type des scores", _fmt_value(overall_scores.get("std"), digits=4))
    else:
        c3.metric("Score moyen", "Données insuffisantes")
        c4.metric("Écart-type des scores", "Données insuffisantes")

    evolution = monitoring.get("interaction_evolution", {})
    if evolution.get("status") == "ok" and evolution.get("series"):
        series_df = pd.DataFrame(evolution["series"])
        if "day" in series_df.columns:
            series_df = series_df.set_index("day")
        columns = [
            column for column in
            ("exposures", "clicks", "completions", "feedbacks")
            if column in series_df.columns
        ]
        st.caption(
            f"Volume d'interactions en direct — {evolution.get('n_days', 0)} jour(s), "
            f"{evolution.get('total_events', 0)} interaction(s)"
        )
        st.line_chart(series_df[columns])
    elif _is_insufficient(evolution):
        st.warning(f"Volume d'interactions : {_insufficient_text(evolution)}")

    st.markdown("##### Alertes de dérive (data / feature / concept)")
    alerts = []
    for key, label in (
        ("data_drift", "Data drift"),
        ("feature_drift", "Feature drift"),
        ("concept_drift", "Concept drift")
    ):
        block = drift.get(key, {})
        if _is_insufficient(block):
            st.caption(f"{label} : {_insufficient_text(block)}")
        else:
            risk = block.get("risk")
            if risk in ("modere", "eleve"):
                alerts.append(f"{label} : risque {_risk_label(risk)}")
    if alerts:
        st.warning("Alertes de dérive : " + " ; ".join(alerts))
    else:
        st.caption(
            "Aucune alerte de dérive active (ou blocs en données insuffisantes)."
        )

    data_drift = drift.get("data_drift", {})
    if data_drift.get("status") == "ok":
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Taux OOV", f"{data_drift.get('oov_rate', 0) * 100:.2f}%")
        d2.metric("Distance TV disciplines", data_drift.get("field_tv_distance"))
        d3.metric("Items exposés", data_drift.get("served_items", 0))
        d4.metric("Risque data drift", _risk_label(data_drift.get("risk")))

    feature_drift = drift.get("feature_drift", {})
    if feature_drift.get("status") == "ok":
        f1, f2, f3, f4 = st.columns(4)
        f1.metric(
            "Versions comparées",
            " vs ".join(str(v) for v in feature_drift.get("versions_compared", []))
        )
        f2.metric("Features comparées", feature_drift.get("n_features_compared", 0))
        f3.metric(
            "Features en dérive",
            feature_drift.get("n_drifted_features", 0)
        )
        f4.metric("Risque feature drift", _risk_label(feature_drift.get("risk")))
        if feature_drift.get("features"):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Feature": item.get("feature_name"),
                        "Moyenne récente": item.get("recent_mean"),
                        "Moyenne antérieure": item.get("prior_mean"),
                        "Delta": item.get("delta"),
                        "En dérive": "oui" if item.get("drifted") else "non"
                    }
                    for item in feature_drift.get("features", [])
                ]),
                width="stretch",
                hide_index=True
            )

    concept_drift = drift.get("concept_drift", {})
    if concept_drift.get("status") == "ok":
        recent = concept_drift.get("recent", {})
        prior = concept_drift.get("prior", {})
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Note moy. récente", _fmt_value(recent.get("avg_rating")))
        k2.metric("Note moy. antérieure", _fmt_value(prior.get("avg_rating")))
        k3.metric("Δ note", _fmt_value(concept_drift.get("rating_shift")))
        ctr_shift = concept_drift.get("ctr_shift")
        k4.metric(
            "Δ CTR",
            f"{ctr_shift * 100:.2f} pts" if ctr_shift is not None else "—"
        )

    st.markdown("##### Qualité en ligne (participants réels)")
    if _is_insufficient(quality):
        st.warning(_insufficient_text(quality))
    else:
        q1, q2, q3, q4 = st.columns(4)
        q1.metric("Couverture", _fmt_value(quality.get("coverage"), digits=4))
        q2.metric("ILD@10", _fmt_value(quality.get("ild_at_10"), digits=4))
        q3.metric("Novelty@10", _fmt_value(quality.get("novelty_at_10"), digits=4))
        click_trap = quality.get("click_trap", {})
        q4.metric("Risque piège du clic", _risk_label(click_trap.get("risk")))

    st.markdown("##### ETL, réentraînement et Feature Store")
    etl = technical.get("etl_status", {})
    candidate = technical.get("training_status", {})
    if candidate.get("version"):
        st.write("Dernier candidat MF (hors ligne)",candidate)
    else:
        st.caption("Aucun réentraînement enregistré dans cette base.")
    if etl.get("status") == "ok":
        e1, e2, e3 = st.columns(3)
        e1.metric("Dernier ETL — extraits", etl.get("extracted", 0))
        e2.metric("Chargés", etl.get("loaded", 0))
        rejected = etl.get("rejected") or {}
        rejected_total = (
            sum(v for v in rejected.values() if isinstance(v, int))
            if isinstance(rejected, dict) else rejected
        )
        e3.metric("Rejetés", rejected_total)
        st.caption(f"Durée du cycle : {etl.get('duration_seconds')} s · Nouvelles lignes : {etl.get('inserted_now')}")
        st.caption(
            f"Dernier cycle ETL : {etl.get('run_at')} — détail rejets : "
            + ", ".join(
                f"{key}={value}" for key, value in rejected.items()
            ) if isinstance(rejected, dict) else f"Dernier cycle ETL : {etl.get('run_at')}"
        )
    elif etl.get("status") == "jamais_execute":
        st.warning("Aucun cycle ETL enregistré dans cette base.")
    else:
        st.warning(f"ETL : {etl.get('detail', 'statut indisponible')}")

    registry = technical.get("model_registry", {})
    if registry and not registry.get("error"):
        st.caption(
            f"Registre des modèles (réentraînement / version active) : "
            f"version active {registry.get('active_version')} — "
            f"{registry.get('n_versions', 0)} version(s) — dernière version "
            f"{registry.get('last_version')} créée le "
            f"{registry.get('last_created_at')}."
        )
    elif registry.get("error"):
        st.caption(f"Registre des modèles : {registry.get('error')}")

    feature_store = technical.get("feature_store", {})
    if feature_store.get("status") == "ok":
        s1, s2, s3, s4 = st.columns(4)
        s1.metric("Feature Store — version", feature_store.get("latest_version"))
        s2.metric("Features totales", feature_store.get("n_total_features", 0))
        s3.metric("Entités utilisateur", feature_store.get("n_user_entities", 0))
        s4.metric("Entités cours", feature_store.get("n_course_entities", 0))
        st.caption(
            f"Dernier rafraîchissement du Feature Store : "
            f"{feature_store.get('latest_refreshed_at')}"
        )
    else:
        st.warning(
            "Feature Store : "
            + str(feature_store.get("error", "Données insuffisantes"))
        )


def _render_final_dashboard_ab(data):
    st.markdown("#### 9. Résultats A/B — participants réels, unité statistique = étudiant")
    ab_test = data.get("ab_test", {})
    ab_real = ab_test.get("real", {})
    statistics_report = ab_real.get("statistics", {})
    conclusion = ab_real.get("conclusion", {})
    limits = ab_real.get("sample_limits", {})

    st.caption(
        f"Version : {ab_real.get('experiment_version')} — "
        f"Périmètre : {ab_real.get('scope')} — "
        f"Unité statistique : {ab_real.get('statistical_unit')} — "
        f"Métrique : {ab_real.get('statistical_metric')}."
    )
    st.caption(
        "Limites liées à la taille de l'échantillon : test calculé à partir "
        f"de {limits.get('min_students_per_group_test')} étudiants/groupe, "
        f"conclusion autorisée à partir de "
        f"{limits.get('min_students_per_group_conclusion')} étudiants/groupe, "
        f"{limits.get('recommended_students_per_group')} étudiants/groupe "
        "recommandés pour une puissance suffisante."
    )

    if statistics_report.get("applicable"):
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            st.metric("n A (étudiants)", statistics_report.get("n_a", 0))
        with col2:
            st.metric("n B (étudiants)", statistics_report.get("n_b", 0))
        with col3:
            st.metric(
                "Moyenne A / B",
                f"{statistics_report.get('mean_a')} / {statistics_report.get('mean_b')}"
            )
        with col4:
            st.metric(
                "p (Welch)",
                statistics_report.get("p_value")
            )
        st.dataframe(
            pd.DataFrame([
                {
                    "Test": statistics_report.get("test"),
                    "Unité statistique": statistics_report.get("statistical_unit"),
                    "n A": statistics_report.get("n_a"),
                    "n B": statistics_report.get("n_b"),
                    "Moyenne A": statistics_report.get("mean_a"),
                    "Moyenne B": statistics_report.get("mean_b"),
                    "Différence (A-B)": statistics_report.get("difference"),
                    "t": statistics_report.get("t_stat"),
                    "p": statistics_report.get("p_value"),
                    "d de Cohen": statistics_report.get("cohen_d"),
                    "Taille d'effet": statistics_report.get("effect_size"),
                    "IC 95 % différence": str(
                        statistics_report.get("ci95_difference")
                    ),
                    "Significatif (5 %)": statistics_report.get("significant_95")
                }
            ]),
            width="stretch",
            hide_index=True
        )
        st.caption(statistics_report.get("note", ""))
        power_note = statistics_report.get("sample_limits", {}).get("power_note")
        if power_note:
            st.caption(power_note)
    else:
        st.warning(
            "Données insuffisantes : "
            + str(statistics_report.get("reason") or "test non applicable.")
        )

    if conclusion.get("label") or conclusion.get("insufficient_data"):
        st.warning(conclusion.get("summary") or "Données insuffisantes")
    elif conclusion.get("winner") in ("A", "B"):
        st.success(conclusion.get("summary", ""))
    else:
        st.info(conclusion.get("summary") or "Aucune supériorité revendiquée.")


def _population_count(rows, account_type, field="n_accounts"):
    for row in rows or []:
        if row.get("account_type") == account_type:
            return row.get(field, 0)
    return 0


def _render_strategy_usage_block(strategy_usage, scope_label):
    overall = strategy_usage.get("overall", {})
    if _is_insufficient(overall):
        st.warning(f"{scope_label} — stratégies : {_insufficient_text(overall)}")
        return

    cat_rows = []
    for key, cat in overall.get("categories", {}).items():
        cat_rows.append({
            "Catégorie": cat.get("label", key),
            "Expositions": cat.get("exposures", 0),
            "Part": f"{cat.get('share', 0) * 100:.1f}%",
            "Étudiants": cat.get("students", 0)
        })
    st.caption(
        f"{scope_label} — stratégies réellement utilisées "
        f"({overall.get('n_exposures', 0)} expositions, "
        f"{overall.get('n_students', 0)} étudiants)"
    )
    st.dataframe(pd.DataFrame(cat_rows), width="stretch", hide_index=True)

    if overall.get("strategies"):
        st.dataframe(
            pd.DataFrame([
                {
                    "Stratégie": item.get("strategy"),
                    "Libellé": item.get("label"),
                    "Expositions": item.get("exposures", 0),
                    "Étudiants": item.get("students", 0)
                }
                for item in overall.get("strategies", [])
            ]),
            width="stretch",
            hide_index=True
        )

    group_rows = []
    for group in ("A", "B"):
        block = strategy_usage.get("by_group", {}).get(group, {})
        if _is_insufficient(block):
            group_rows.append({"Groupe": group, "Catégorie": _insufficient_text(block)})
            continue
        for key, cat in block.get("categories", {}).items():
            group_rows.append({
                "Groupe": group,
                "Catégorie": cat.get("label", key),
                "Expositions": cat.get("exposures", 0),
                "Part": f"{cat.get('share', 0) * 100:.1f}%",
                "Étudiants": cat.get("students", 0)
            })
    if group_rows:
        st.caption("Répartition cold-start / warm-start / fold-in par groupe")
        st.dataframe(pd.DataFrame(group_rows), width="stretch", hide_index=True)


def _render_demo_dashboard(demo):
    st.markdown("#### Démonstration · comptes simulés")
    if not demo or demo.get("status") != "demo":
        st.info(
            "Aucun compte de démonstration dans la base courante. "
            "Lancez le script de peuplement en environnement isolé pour "
            "afficher ce bloc."
        )
        return

    st.warning(demo.get("warning"))
    st.caption(
        "Tous les indicateurs ci-dessous portent exclusivement sur des "
        "comptes DEMO et sont exclus des statistiques scientifiques et du "
        "test A/B. " + str(demo.get("note") or "")
    )

    breakdown = demo.get("cohort_group_breakdown", {})
    cells = []
    for cohort in ("TN", "TA", "non_renseigne"):
        for group in ("A", "B"):
            cell = breakdown.get(cohort, {}).get(group, {})
            if cell.get("n_students", 0) > 0:
                cells.append((cohort, group, cell))

    total_feedback = sum(cell.get("n_feedback", 0) for _, _, cell in cells)
    total_interactions = sum(cell.get("interactions", 0) for _, _, cell in cells)
    cohorts = demo.get("cohorts", {})
    groups = demo.get("groups", {})

    col1, col2, col3, col4, col5, col6 = st.columns(6)
    col1.metric("Comptes démo", demo.get("accounts_count", 0))
    col2.metric("TN / TA", f"{cohorts.get('TN', 0)} / {cohorts.get('TA', 0)}")
    col3.metric("Groupe A / B", f"{groups.get('A', 0)} / {groups.get('B', 0)}")
    col4.metric("Évaluations", total_feedback)
    col5.metric("Interactions", total_interactions)
    col6.metric(
        "Version",
        demo.get("experiment_version") or "—"
    )

    st.markdown("##### Matrice cohorte × groupe (démo)")
    matrix_col, table_col = st.columns([1, 2])
    with matrix_col:
        st.dataframe(
            _final_dashboard_matrix_df(demo.get("matrix")),
            width="stretch",
            hide_index=True
        )
    with table_col:
        model_rows = [
            {"Modèle": model, "Libellé": MODEL_LABELS.get(model, model)}
            for model in demo.get("models", {})
        ]
        if model_rows:
            st.dataframe(pd.DataFrame(model_rows), width="stretch", hide_index=True)

    st.markdown("##### Cohortes TN / TA et groupes A / B (démo)")
    cohort_labels = {"TN": "TN", "TA": "TA", "non_renseigne": "Non renseigné"}
    cell_rows = []
    for cohort, group, cell in cells:
        events = cell.get("events_by_type", {})
        cell_rows.append({
            "Cohorte": cohort_labels.get(cohort, cohort),
            "Groupe": group,
            "Modèle": MODEL_LABELS.get(
                "popularity" if group == "A" else "hybrid",
                "popularity" if group == "A" else "hybrid"
            ),
            "Étudiants": cell.get("n_students", 0),
            "Étudiants évaluateurs": cell.get("n_students_with_feedback", 0),
            "Évaluations": cell.get("n_feedback", 0),
            "Note moyenne /5": cell.get("avg_rating"),
            "Interactions": cell.get("interactions", 0),
            "Expositions": events.get("recommendation_exposure", 0),
            "Clics": events.get("click", 0),
            "Temps sur la fiche": events.get("view_time", 0),
            "Complétions": events.get("completion", 0),
            "Taux de clic (%)": (
                round(cell.get("click_through_rate", 0) * 100, 2)
                if cell.get("click_through_rate") is not None else None
            ),
            "Taux de complétion (%)": (
                round(cell.get("completion_rate", 0) * 100, 2)
                if cell.get("completion_rate") is not None else None
            )
        })
    if cell_rows:
        st.dataframe(pd.DataFrame(cell_rows), width="stretch", hide_index=True)

    chart_col1, chart_col2 = st.columns(2)
    with chart_col1:
        if cells:
            labels = [f"{cohort_labels.get(c, c)}-{g}" for c, g, _ in cells]
            fig, ax = plt.subplots(figsize=(6, 3))
            x = range(len(labels))
            width = 0.2
            series = [
                ("Expositions", "recommendation_exposure"),
                ("Clics", "click"),
                ("Complétions", "completion"),
                ("Évaluations", "feedback")
            ]
            for index, (label, key) in enumerate(series):
                values = [
                    cell.get("events_by_type", {}).get(key, 0)
                    for _, _, cell in cells
                ]
                ax.bar(
                    [pos + (index - 1.5) * width for pos in x],
                    values,
                    width=width,
                    label=label
                )
            ax.set_xticks(list(x))
            ax.set_xticklabels(labels)
            ax.set_title("Volume d'événements par cellule (démo)")
            ax.legend(fontsize=7)
            ax.grid(axis="y", alpha=0.25)
            fig.tight_layout()
            st.pyplot(fig)
            plt.close(fig)
    with chart_col2:
        rating_dist = demo.get("rating_distribution", {})
        if rating_dist:
            fig, ax = plt.subplots(figsize=(6, 3))
            keys = [str(star) for star in range(1, 6)]
            ax.bar(
                [f"{key}/5" for key in keys],
                [rating_dist.get(key, 0) for key in keys],
                color="#4c78a8"
            )
            ax.set_title("Distribution des notes (démo)")
            ax.set_ylabel("Nombre d'évaluations")
            ax.grid(axis="y", alpha=0.25)
            fig.tight_layout()
            st.pyplot(fig)
            plt.close(fig)

    st.markdown("##### Comparaison A/B descriptive (démo — aucune conclusion)")
    ab_demo = demo.get("ab_descriptive", {})
    st.caption(ab_demo.get("note") or "")
    groups_data = ab_demo.get("groups", {})
    ab_rows = []
    for group in ("A", "B"):
        metrics = groups_data.get(group, {})
        ab_rows.append({
            "Groupe": group,
            "Modèle": metrics.get("model_label"),
            "Étudiants": metrics.get("students", 0),
            "Évaluations": metrics.get("feedback_count", 0),
            "Note moyenne /5": metrics.get("average_rating", 0),
            "Satisfaction (%)": metrics.get("satisfaction_rate", 0),
            "Expositions": metrics.get("exposures", 0),
            "Clics": metrics.get("clicks", 0),
            "Taux de clic (%)": metrics.get("click_rate", 0),
            "Complétions": metrics.get("completions", 0),
            "Taux de complétion (%)": metrics.get("completion_rate", 0),
            "Latence moy. (ms)": metrics.get("avg_latency_ms", 0)
        })
    if ab_rows:
        st.dataframe(pd.DataFrame(ab_rows), width="stretch", hide_index=True)
        fig, axes = plt.subplots(1, 2, figsize=(9, 2.8))
        axes[0].bar(
            ["A (popularité)", "B (hybride)"],
            [groups_data.get("A", {}).get("average_rating", 0),
             groups_data.get("B", {}).get("average_rating", 0)],
            color=["#9aa5b1", "#4c78a8"]
        )
        axes[0].set_title("Note moyenne (démo)")
        axes[0].set_ylim(0, 5)
        axes[1].bar(
            ["A (popularité)", "B (hybride)"],
            [groups_data.get("A", {}).get("completion_rate", 0),
             groups_data.get("B", {}).get("completion_rate", 0)],
            color=["#9aa5b1", "#4c78a8"]
        )
        axes[1].set_title("Taux de complétion (%) (démo)")
        for axis in axes:
            axis.grid(axis="y", alpha=0.25)
        fig.tight_layout()
        st.pyplot(fig)
        plt.close(fig)
        st.caption(
            "Graphiques descriptifs générés depuis la base de démonstration : "
            "ils ne constituent ni un test statistique ni une preuve de supériorité."
        )

    st.markdown("##### Qualité en ligne, diversité et équité (démo)")
    quality = demo.get("quality", {})
    if _is_insufficient(quality):
        _insufficient_notice(quality)
    else:
        q1, q2, q3, q4 = st.columns(4)
        q1.metric("Couverture", _fmt_value(quality.get("coverage"), digits=4))
        q2.metric("ILD@10", _fmt_value(quality.get("ild_at_10"), digits=4))
        q3.metric("Novelty@10", _fmt_value(quality.get("novelty_at_10"), digits=4))
        discipline = quality.get("discipline_diversity", {})
        q4.metric(
            "Entropie disciplines",
            _fmt_value(discipline.get("entropy"), digits=4)
        )

        click_trap = quality.get("click_trap", {})
        t1, t2, t3, t4, t5 = st.columns(5)
        t1.metric("Expositions", click_trap.get("exposures", 0))
        t2.metric("Clics", click_trap.get("clicks", 0))
        t3.metric("Taux de clic", _fmt_value(click_trap.get("ctr"), digits=4))
        t4.metric(
            "Taux de complétion / clic",
            _fmt_value(click_trap.get("completion_rate"), digits=4)
        )
        t5.metric("Risque piège du clic", _risk_label(click_trap.get("risk")))

        dist_col, eq_col = st.columns(2)
        with dist_col:
            distribution = discipline.get("distribution", [])
            if distribution:
                st.caption("Diversité disciplinaire des cours recommandés (démo)")
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Discipline": item.get("field_fr") or item.get("field"),
                            "Cours": item.get("count", 0),
                            "Part": f"{item.get('share', 0) * 100:.1f}%"
                        }
                        for item in distribution
                    ]),
                    width="stretch",
                    hide_index=True
                )
        with eq_col:
            equity = quality.get("equity", {})
            by_cohort = equity.get("by_cohort", {})
            if by_cohort:
                st.caption("Équité par cohorte (démo)")
                st.dataframe(
                    pd.DataFrame([
                        {
                            "Cohorte": cohort_labels.get(cohort, cohort),
                            "Étudiants": info.get("n_students", 0),
                            "Interactions": info.get("interactions", 0),
                            "Note moyenne /5": info.get("avg_rating")
                        }
                        for cohort, info in by_cohort.items()
                    ]),
                    width="stretch",
                    hide_index=True
                )

    st.markdown("##### Stratégies utilisées (démo)")
    _render_strategy_usage_block(
        demo.get("strategy_usage", {}), "Comptes démo"
    )

    st.markdown("##### Monitoring opérationnel (démo)")
    monitoring = demo.get("monitoring", {})
    latency = monitoring.get("latency", {})
    for label, block in (
        ("Latence recommandation", latency.get("recommendation")),
        ("Latence API /recommend", latency.get("api_recommend")),
        ("Cache hit-rate", monitoring.get("cache_hit_rate")),
        ("Taux d'erreurs API", monitoring.get("errors"))
    ):
        if not block:
            continue
        if _is_insufficient(block):
            st.caption(f"{label} : {_insufficient_text(block)}")
        elif label.startswith("Latence"):
            st.caption(
                f"{label} : P50 {_fmt_ms(block, 'p50_ms')}, "
                f"P95 {_fmt_ms(block, 'p95_ms')}, "
                f"P99 {_fmt_ms(block, 'p99_ms')} "
                f"({block.get('n_requests', 0)} requêtes)"
            )
        else:
            st.caption(
                f"{label} : "
                + ", ".join(
                    f"{key}={value}"
                    for key, value in block.items()
                    if isinstance(value, (int, float))
                )
            )

    evolution = monitoring.get("interaction_evolution", {})
    if evolution.get("status") == "ok" and evolution.get("series"):
        series_df = pd.DataFrame(evolution["series"])
        if "day" in series_df.columns:
            series_df = series_df.set_index("day")
        columns = [
            column for column in
            ("exposures", "clicks", "completions", "feedbacks")
            if column in series_df.columns
        ]
        st.caption("Évolution quotidienne des interactions (démo)")
        st.line_chart(series_df[columns])
    elif _is_insufficient(evolution):
        st.caption(f"Interactions (démo) : {_insufficient_text(evolution)}")

    score_distribution = monitoring.get("score_distribution", {})
    if score_distribution.get("status") == "ok":
        overall_scores = score_distribution.get("overall") or {}
        if overall_scores:
            st.caption(
                "Distribution des scores (démo) : "
                f"moyenne {overall_scores.get('mean')}, "
                f"écart-type {overall_scores.get('std')} "
                f"({overall_scores.get('n_scores', 0)} scores)"
            )

    top_courses = demo.get("top_courses", [])
    if top_courses:
        st.markdown("##### Top cours recommandés (démo)")
        st.dataframe(
            pd.DataFrame([
                {
                    "Rang": rank,
                    "ID cours": item.get("course_id"),
                    "Titre (FR)": item.get("course_name"),
                    "Titre original": item.get("course_name_original"),
                    "Langue": item.get("content_language"),
                    "Occurrences": item.get("count", 0)
                }
                for rank, item in enumerate(top_courses, start=1)
            ]),
            width="stretch",
            hide_index=True
        )

    participants = demo.get("participants", [])
    if participants:
        with st.expander(f"Comptes de démonstration ({len(participants)})"):
            st.dataframe(
                pd.DataFrame([
                    {
                        "Identifiant": item.get("user_id"),
                        "Prénom": item.get("first_name"),
                        "Nom": item.get("last_name"),
                        "Email": item.get("email"),
                        "Cohorte": item.get("cohort"),
                        "Groupe": item.get("group"),
                        "Modèle": item.get("model_label"),
                        "Recommandations": item.get("recommendations_count", 0),
                        "Évaluations": item.get("feedback_count", 0),
                        "Interactions": item.get("interaction_count", 0),
                        "Activé le": item.get("activated_at")
                    }
                    for item in participants
                ]),
                width="stretch",
                hide_index=True
            )


def _render_mmr_preview(data):
    st.markdown("#### Aperçu interactif MMR — contrôle de λ (lecture seule)")
    st.caption(
        "Sélectionnez un étudiant puis faites varier λ ∈ [0, 1] : "
        "λ = 1 privilégie la pertinence, λ proche de 0 favorise la diversité "
        "(MMR). Aperçu en lecture seule : aucune exposition n'est journalisée."
    )

    options = {}
    for item in data.get("assignments", {}).get("students", []):
        name = " ".join(
            part for part in (item.get("first_name"), item.get("last_name")) if part
        ).strip()
        label = (
            f"[RÉEL] {item.get('cohort') or 'Non renseigné'} · "
            f"Groupe {item.get('group')} · {name or item.get('user_id')} · "
            f"{item.get('user_id')}"
        )
        options[label] = item.get("user_id")

    for item in data.get("demo", {}).get("participants", []):
        name = " ".join(
            part for part in (item.get("first_name"), item.get("last_name")) if part
        ).strip()
        label = (
            f"[DÉMO] {item.get('cohort') or 'Non renseigné'} · "
            f"Groupe {item.get('group')} · {name or item.get('user_id')} · "
            f"{item.get('user_id')}"
        )
        options[label] = item.get("user_id")

    if not options:
        st.info("Aucun étudiant affecté à l'expérience pour l'aperçu MMR.")
        return

    labels = list(options.keys())
    default_index = next(
        (
            index for index, label in enumerate(labels)
            if label.startswith("[DÉMO]") and "Groupe B" in label
        ),
        0
    )
    selected_label = st.selectbox(
        "Étudiant",
        options=labels,
        index=default_index,
        key="mmr_student"
    )
    user_id = options[selected_label]

    col_lambda, col_k = st.columns(2)
    with col_lambda:
        lambda_param = st.slider(
            "λ (MMR)",
            min_value=0.0,
            max_value=1.0,
            step=0.05,
            value=0.8,
            key="mmr_lambda"
        )
    with col_k:
        top_k = st.selectbox("Top-K", options=[5, 10, 15], index=1, key="mmr_top_k")

    cache = st.session_state.get("mmr_preview_cache") or {}
    cache_key = f"{user_id}|{lambda_param:.2f}|{top_k}"

    if cache_key in cache:
        preview = cache[cache_key]
    else:
        try:
            response = api_request("GET",
                f"{API_URL}/admin/mmr-preview",
                params={
                    "user_id": user_id,
                    "lambda_param": lambda_param,
                    "top_k": top_k
                },
                headers=auth_headers(),
                timeout=60
            )
            if response.status_code == 200:
                preview = response.json()
            else:
                st.error(
                    "Erreur API : "
                    + str(response.json().get("detail", response.text))
                )
                return
        except requests.RequestException as e:
            st.error(f"Erreur de connexion : {e}")
            return

        if len(cache) > 30:
            cache = {}
        cache[cache_key] = preview
        st.session_state.mmr_preview_cache = cache

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Groupe / modèle", f"{preview.get('group')} · {preview.get('model')}")
    col2.metric("Stratégie", preview.get("strategy") or "—")
    col3.metric("Cold-start", "Oui" if preview.get("cold_start") else "Non")
    col4.metric("ILD de la liste", _fmt_value(preview.get("diversity_ild"), digits=4))
    col5.metric("Latence", f"{preview.get('latency_ms', 0):.2f} ms")

    st.caption(
        f"Modèle : {preview.get('model_label')} — "
        f"λ = {preview.get('lambda_param')} — "
        f"{preview.get('top_k', 0)} cours — "
        + str(preview.get("note") or "")
    )

    rows = []
    for rank, course in enumerate(preview.get("recommendations", []), start=1):
        explanations = course.get("explanations") or []
        rows.append({
            "Rang": rank,
            "ID cours": course.get("course_id"),
            "Titre (FR)": course.get("name"),
            "Titre original": course.get("name_original"),
            "Domaine": course.get("field") or "Non renseigné",
            "Domaines M2 SIE": ", ".join(course.get("m2_sie_domains") or []),
            "Langue": course.get("content_language"),
            "Score": course.get("score"),
            "Explication": " ; ".join(
                str(reason.get("detail")) for reason in explanations
            )
        })
    if rows:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
    else:
        st.info("Aucune recommandation retournée pour cet étudiant.")


def _load_final_dashboard(force=False):
    if not force and st.session_state.get("final_dashboard"):
        return st.session_state.final_dashboard

    try:
        response = api_request("GET",
            f"{API_URL}/admin/final-dashboard",
            headers=auth_headers(),
            timeout=60
        )
        if response.status_code == 200:
            st.session_state.final_dashboard = response.json()
            return st.session_state.final_dashboard
        detail = response.json().get("detail", response.text)
        st.error(f"Erreur API : {detail}")
    except requests.RequestException as e:
        st.error(f"Erreur de connexion : {e}")

    return st.session_state.get("final_dashboard")


def render_admin_dashboard():

    st.header("Dashboard administrateur")

    period = st.selectbox("Actualisation automatique (secondes)", [0, 15, 30, 60],
                          format_func=lambda v: str(v) if v else "Désactivée")
    st.fragment(run_every=period or None)(_live_dashboard)(period)


def _live_dashboard(period):
    col_intro, col_refresh = st.columns([3.2, 1])
    with col_intro:
        st.caption(
            "Vue consolidée alimentée automatiquement depuis la base via "
            "l'API : populations réelles / préparées / historiques / démo, "
            "cohortes TN/TA, groupes A/B (A = popularité témoin, "
            "B = hybride MF + TF-IDF), qualité, diversité, monitoring, "
            "dérives, ETL et résultats A/B."
        )
    with col_refresh:
        force_refresh = st.button(
            "Actualiser les données",
            type="primary",
            width="stretch",
            key="refresh_admin_dashboard"
        )

    with st.spinner("Chargement des indicateurs..."):
        data = _load_final_dashboard(force=force_refresh or bool(period))

    if not data:
        st.info(
            "Dashboard indisponible : vérifiez que l'API FastAPI est démarrée."
        )
        return

    policy = data.get("policy", {})
    st.caption(
        f"Généré le {data.get('generated_at')} — "
        f"expérience : {policy.get('experiment_version')} — "
        f"unité statistique A/B : {policy.get('statistical_unit')} — "
        f"métrique : {policy.get('statistical_metric')}."
    )
    pedagogical = policy.get("pedagogical_filter") or {}
    if pedagogical:
        st.caption(
            "Périmètre pédagogique et linguistique M2 SIE (identique A/B) : "
            f"{pedagogical.get('eligible_rankable_size')} cours éligibles "
            f"classables sur {pedagogical.get('eligible_catalog_size')} "
            f"éligibles ({pedagogical.get('catalog_size')} au catalogue) — "
            f"{pedagogical.get('linguistic_rule')}"
        )

    rows = data.get("populations", {}).get("rows", [])
    campaign = data.get("campaign", {})
    objectives = campaign.get("objectives", {})
    students_obj = objectives.get("students", {})
    interactions_obj = objectives.get("interactions", {})
    demo = data.get("demo", {})

    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("Participants réels", _population_count(rows, "real"))
    col2.metric(
        "Objectif étudiants réels",
        f"{students_obj.get('current', 0)} / {students_obj.get('min', 0)}–"
        f"{students_obj.get('max', 0)}"
    )
    col3.metric(
        "Interactions réelles",
        f"{interactions_obj.get('current', 0)} / {interactions_obj.get('min', 0)}–"
        f"{interactions_obj.get('max', 0)}"
    )
    col4.metric("Comptes préparés", _population_count(rows, "prepared"))
    col5.metric("Comptes démo (simulés)", demo.get("accounts_count", 0))

    real_current = campaign.get("students_real_current_version", 0)
    real_feedback = sum(
        cell.get("n_ratings", 0)
        for cohort in data.get("equity", {}).get("cohorts", {}).values()
        for cell in cohort.values()
    )
    if real_current == 0:
        st.warning(
            "Données réelles insuffisantes : aucun participant réel n'est "
            "encore activé dans la version courante. Les blocs scientifiques "
            "affichent « Données insuffisantes » ; les comptes de "
            "démonstration sont présentés séparément dans leur onglet et ne "
            "comptent dans aucune statistique réelle."
        )
    elif real_feedback < 10:
        st.warning(
            "Données réelles encore limitées : "
            f"{real_current} participant(s) réel(s), "
            f"{interactions_obj.get('current', 0)} interaction(s), "
            f"{real_feedback} évaluation(s). Les conclusions A/B restent "
            "soumises aux seuils minimaux par groupe."
        )

    tab_real, tab_ab, tab_monitoring, tab_offline, tab_demo, tab_mmr = st.tabs([
        "Vue réelle (terrain)",
        "A/B réel, équité & diversité",
        "Qualité, monitoring & dérives",
        "Comparaison hors ligne",
        f"Démonstration ({demo.get('accounts_count',0)} comptes)",
        "Aperçu MMR (λ)"
    ])

    with tab_real:
        _render_final_dashboard_populations(data)
        st.divider()
        _render_final_dashboard_campaign(data)

    with tab_ab:
        _render_final_dashboard_online(data)
        st.divider()
        _render_final_dashboard_equity(data)
        st.divider()
        _render_final_dashboard_diversity(data)
        st.divider()
        _render_final_dashboard_ab(data)

    with tab_monitoring:
        _render_final_dashboard_technical(data)
        st.subheader("Apprentissage · participants réels")
        try:
            res=api_request("GET", API_URL+"/admin/learning",headers=auth_headers(),timeout=15)
            res.raise_for_status()
            summary=res.json()
            st.dataframe(pd.DataFrame(summary["groups"]).T)
            st.caption("Dernier score par personne · Réussite dès 60/100 · Progression premier–dernier essai pour les participants ayant répété le quiz. Complétion déclarée d’au moins un cours.")
            for field,label in [("parity","Écart de parité de complétion TN − TA"),
                                ("satisfaction","Écart des notes moyennes TN − TA")]:
                value=summary[field]
                st.write(label, value if value is not None else "Données insuffisantes")
            if summary["exposure"]:
                st.write("Expositions par cohorte",summary["totals"])
                st.dataframe(summary["exposure"],hide_index=True)
                st.caption("Parts par langue estimée et premier domaine identifié. Écart TN − TA.")
            st.caption("Égalité des chances non estimée sans critère indépendant de pertinence.")
        except requests.RequestException:
            st.warning("Données de progression indisponibles.")

    with tab_offline:
        _render_final_dashboard_offline(data)

    with tab_demo:
        _render_demo_dashboard(demo)

    with tab_mmr:
        _render_mmr_preview(data)


# =====================================================
# FLUX OBLIGATOIRE DES COMPTES PREPARES
# =====================================================

def render_forced_password_change():
    """Changement obligatoire du mot de passe temporaire (1re connexion).

    Un compte prepare pour la campagne est cree avec un mot de passe
    temporaire individuel. Il doit etre remplace avant tout acces.
    """

    with st.container(key="mc_auth_wrap"):

        st.markdown(
            """
            <div class="mc-auth-hero">
                <div class="mc-auth-brand">MC</div>
                <h1>Changement de mot de passe</h1>
                <p>Première connexion à votre compte préparé</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.warning(
            "Votre mot de passe est temporaire. Pour des raisons de sécurité "
            "(loi 09-08), vous devez le remplacer avant d'accéder à la plateforme."
        )

        with st.container(border=True, key="mc_auth_card"):

            show_passwords = st.toggle(
                "Afficher les mots de passe",
                key="cp_show_password",
            )
            password_type = "default" if show_passwords else "password"

            current_password = st.text_input(
                "Mot de passe temporaire actuel",
                type=password_type,
                key="cp_current",
            )

            st.caption(
                "Le nouveau mot de passe doit contenir au moins 8 caractères. "
                "Les chiffres, les lettres et les caractères spéciaux sont "
                "acceptés."
            )

            new_password = st.text_input(
                "Nouveau mot de passe",
                type=password_type,
                key="cp_new",
            )

            confirm_password = st.text_input(
                "Confirmer le nouveau mot de passe",
                type=password_type,
                key="cp_confirm",
            )

            if st.button(
                "Valider le nouveau mot de passe",
                type="primary",
                width="stretch",
                key="cp_submit",
            ):
                current_value = (
                    current_password if isinstance(current_password, str)
                    else str(current_password or "")
                )
                new_value = (
                    new_password if isinstance(new_password, str)
                    else str(new_password or "")
                )
                confirm_value = (
                    confirm_password if isinstance(confirm_password, str)
                    else str(confirm_password or "")
                )

                if not current_value:
                    st.error("Veuillez saisir votre mot de passe temporaire.")
                elif len(new_value) < 8:
                    st.error(
                        "Le nouveau mot de passe doit contenir au moins "
                        "8 caractères."
                    )
                elif new_value != confirm_value:
                    st.error(
                        "Les deux mots de passe ne correspondent pas."
                    )
                else:
                    try:
                        response = api_request("POST",
                            f"{API_URL}/auth/change-password",
                            json={
                                "current_password": current_value,
                                "new_password": new_value,
                            },
                            headers=auth_headers(),
                            timeout=30,
                        )

                        if response.status_code == 200:
                            st.session_state.must_change_password = False
                            st.success("Mot de passe modifié.")
                            st.rerun()

                        st.error(
                            _api_error(
                                response,
                                "Impossible de modifier votre mot de passe. "
                                "Veuillez réessayer.",
                            )
                        )

                    except requests.RequestException:
                        st.error(
                            "Connexion au serveur impossible. Vérifiez votre "
                            "connexion puis réessayez."
                        )

        if st.button("Se déconnecter", key="cp_logout"):
            logout()


def render_activation_gate():
    """Activation d'un compte prepare : consentement + centres d'interet.

    Ce n'est qu'apres cette etape que le compte devient un participant
    reel (account_type='real') comptabilise dans les statistiques.
    """

    with st.container(key="mc_auth_wrap"):

        st.markdown(
            """
            <div class="mc-auth-hero">
                <div class="mc-auth-brand">MC</div>
                <h1>Activation de votre compte</h1>
                <p>Dernière étape avant de découvrir vos cours</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.info(
            "Votre compte a été préparé pour la campagne. Pour commencer, "
            "veuillez donner votre consentement et choisir vos centres d'intérêt."
        )

        theme_options, min_themes, max_themes = load_theme_catalog()

        with st.container(border=True, key="mc_auth_card"):

            st.caption("Les données de profil, notes, durées sur la fiche et essais de quiz servent à la personnalisation et à la comparaison pédagogique A/B. En ligne, Render et Supabase traitent ces données. La cohorte est facultative. Vous pouvez effacer votre historique dans Mon profil.")
            consent = st.checkbox(
                "Je consens au traitement de mes données d'usage à des fins de "
                "recherche (loi 09-08). Je peux demander leur effacement à "
                "tout moment.",
                key="activate_consent",
            )

            selected_themes = st.multiselect(
                f"Choisissez entre {min_themes} et {max_themes} centres d'intérêt",
                options=list(theme_options.keys()),
                format_func=lambda value: theme_options.get(value, value),
                max_selections=max_themes,
                key="activate_themes",
            )

            if st.button(
                "Activer mon compte",
                type="primary",
                width="stretch",
                key="activate_submit",
            ):
                chosen = list(dict.fromkeys(selected_themes or []))

                if not consent:
                    st.error("Le consentement est obligatoire.")
                elif len(chosen) < min_themes:
                    st.error(
                        f"Choisissez au moins {min_themes} centres d'intérêt."
                    )
                elif len(chosen) > max_themes:
                    st.error(
                        f"Choisissez au maximum {max_themes} centres d'intérêt."
                    )
                else:
                    try:
                        response = api_request("POST",
                            f"{API_URL}/auth/activate",
                            json={
                                "consent": True,
                                "themes": chosen,
                            },
                            headers=auth_headers(),
                            timeout=30,
                        )

                        if response.status_code == 200:
                            data = response.json()
                            st.session_state.account_type = (
                                data.get("account_type") or "real"
                            )
                            st.session_state.needs_activation = False
                            st.session_state.activated_at = data.get(
                                "activated_at"
                            )
                            st.session_state.group = data.get("group")
                            st.session_state.model = data.get("model")
                            st.session_state.themes = data.get("themes", [])
                            st.session_state.needs_interest_selection = False
                            st.session_state.student_dirty = True
                            st.session_state.student_recs_user = None
                            st.session_state.student_recs_lambda = None
                            st.session_state.student_feedback_user = None
                            st.session_state.student_diversity_level = (
                                "preferences"
                            )
                            st.session_state.student_discipline_filter = (
                                "Toutes les disciplines"
                            )
                            st.session_state.pending_student_nav = (
                                "Accueil et recommandations"
                            )
                            st.session_state.feedback_flash = (
                                "Compte activé. Bienvenue dans l'expérience."
                            )
                            st.rerun()

                        st.error(
                            _api_error(
                                response,
                                "Impossible d'activer votre compte. "
                                "Veuillez réessayer.",
                            )
                        )

                    except requests.RequestException:
                        st.error(
                            "Connexion au serveur impossible. Vérifiez votre "
                            "connexion puis réessayez."
                        )

        if st.button("Se déconnecter", key="activate_logout"):
            logout()


# =====================================================
# POINT D'ENTREE
# =====================================================

# 1. Page d'authentification si non connecte
sync_browser_session()

if not is_authenticated():

    render_auth_page()

# 2. Sinon, espaces securises
else:

    # Flux obligatoire des comptes PREPARES : tant que l'etudiant n'a pas
    # change son mot de passe temporaire puis active son compte (consentement
    # + centres d'interet), l'acces aux autres espaces est bloque.
    if (
        st.session_state.role == "student"
        and st.session_state.must_change_password
    ):

        render_forced_password_change()
        st.stop()

    if (
        st.session_state.role == "student"
        and st.session_state.needs_activation
    ):

        render_activation_gate()
        st.stop()

    if (
        st.session_state.role == "student"
        and st.session_state.needs_interest_selection
    ):

        render_interest_onboarding()
        st.stop()

    if (
        st.session_state.role == "student"
        and st.session_state.get("pending_student_nav")
    ):
        st.session_state.student_nav = st.session_state.pending_student_nav
        st.session_state.pending_student_nav = None

    with st.sidebar:

        if st.session_state.role == "admin":

            st.title("MOOCCubeX")
            st.markdown(
                '<span class="role-badge">Administrateur</span>',
                unsafe_allow_html=True,
            )
            st.caption(f"Connecté : {st.session_state.user_id}")
            st.divider()

            if st.button(
                "Se déconnecter",
                key="sidebar_logout",
                width="stretch",
            ):
                logout()

        else:

            st.markdown(
                '<div class="mc-sidebar-brand">MOOCCubeX</div>'
                '<div class="mc-sidebar-tag">Espace étudiant</div>',
                unsafe_allow_html=True,
            )

            first_name = (st.session_state.first_name or "").strip()
            if first_name:
                st.caption(f"Bonjour, {first_name}")

            st.divider()

            if st.session_state.get("student_nav") not in STUDENT_SECTIONS:
                st.session_state.student_nav = STUDENT_SECTIONS[0]

            st.radio(
                "Navigation",
                STUDENT_SECTIONS,
                key="student_nav",
                label_visibility="collapsed",
            )

            st.divider()

            if st.button(
                "Se déconnecter",
                key="sidebar_logout",
                width="stretch",
            ):
                logout()

    if st.session_state.role == "admin":

        st.title("MOOCCubeX")
        st.subheader("Plateforme intelligente de recommandation de cours")
        st.divider()
        render_admin_dashboard()

    else:

        render_student_space()
