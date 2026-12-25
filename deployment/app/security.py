import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Header, HTTPException

from app.database.db import (
    create_session,
    delete_expired_sessions,
    delete_session,
    get_session,
    get_user
)

# =====================================================
# CONFIGURATION
# =====================================================

PBKDF2_ITERATIONS = 100_000
SESSION_DURATION_HOURS = 24


# =====================================================
# MOTS DE PASSE
# =====================================================

def hash_password(password: str) -> str:
    """Retourne 'salt$hash' calcule avec PBKDF2-HMAC-SHA256."""

    salt = os.urandom(16)

    derived_key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS
    )

    return f"{salt.hex()}${derived_key.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifie un mot de passe contre le hash stocke."""

    try:
        salt_hex, hash_hex = stored_hash.split("$")
        salt = bytes.fromhex(salt_hex)
    except (ValueError, AttributeError):
        return False

    derived_key = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        PBKDF2_ITERATIONS
    )

    return secrets.compare_digest(derived_key.hex(), hash_hex)


# =====================================================
# SESSIONS / JETONS
# =====================================================

def start_session(user_id: str, role: str) -> str:
    """Cree une session et retourne le jeton d'authentification."""

    token = secrets.token_urlsafe(32)

    expires_at = (
        datetime.now(timezone.utc)
        + timedelta(hours=SESSION_DURATION_HOURS)
    ).isoformat()

    try:
        delete_expired_sessions()
    except Exception:
        pass

    create_session(token, user_id, role, expires_at)

    return token


def end_session(token: str) -> None:
    delete_session(token)


# =====================================================
# DEPENDANCES FASTAPI
# =====================================================

def get_current_user(
    authorization: str = Header(default=None)
) -> dict:
    """Recupere l'utilisateur a partir de l'en-tete Authorization: Bearer <token>."""

    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Authentification requise."
        )

    token = authorization[len("Bearer "):].strip()

    session = get_session(token)

    if session is None:
        raise HTTPException(
            status_code=401,
            detail="Session invalide ou expirée."
        )

    # Isolation des roles : le role effectif est revalide contre le compte
    # utilisateur a chaque requete (un role modifie revoque la session).
    user = get_user(session["user_id"])

    if (
        user is None
        or user.get("role") != session["role"]
        or session["role"] not in ("student", "admin")
    ):
        delete_session(token)
        raise HTTPException(
            status_code=401,
            detail="Session invalide ou expirée."
        )

    session["role"] = user["role"]
    session["token"] = token

    return session


def require_admin(
    current_user: dict = Depends(get_current_user)
) -> dict:
    """Reserve l'acces aux administrateurs."""

    if current_user["role"] != "admin":
        raise HTTPException(
            status_code=403,
            detail="Accès réservé à l'administrateur."
        )

    return current_user


def require_student(
    current_user: dict = Depends(get_current_user)
) -> dict:
    """Reserve l'acces aux comptes etudiants."""

    if current_user["role"] != "student":
        raise HTTPException(
            status_code=403,
            detail="Accès réservé aux comptes étudiants."
        )

    return current_user
