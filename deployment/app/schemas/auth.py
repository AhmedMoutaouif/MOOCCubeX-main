from typing import List, Optional
from uuid import UUID
import re
import unicodedata

from pydantic import BaseModel, Field, field_validator


def _password_as_string(value):
    """Normalise un mot de passe en chaine sans jamais lever sur un nombre.

    Les champs de formulaire envoient deja des chaines (les zeros de tete et
    les caracteres speciaux sont donc conserves). Certains clients JSON
    peuvent cependant serialiser un mot de passe numerique comme un nombre :
    Pydantic v2 refuse alors la valeur (`string_type`), ce qui faisait echouer
    l'inscription. On convertit explicitement les nombres en chaine (sans
    jamais transformer une chaine en entier).
    """

    if isinstance(value, bool):
        raise ValueError("Le mot de passe doit être une chaîne de caractères.")

    if isinstance(value, (int, float)):
        return str(value)

    return value


class RegisterRequest(BaseModel):
    # The same browser submission keeps this key across retries/reloads.
    request_id: Optional[UUID] = None
    # Identifiant facultatif. S'il est omis, un identifiant interne
    # pseudonymise est genere automatiquement (format STU_<hex>, independant
    # des identifiants du dataset). Un identifiant au format MOOCCubeX
    # (U_<chiffres>) est refuse : ces identifiants sont reserves.
    user_id: Optional[str] = Field(default=None, min_length=3, max_length=64)
    password: str
    # Identite obligatoire de l'etudiant.
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    # Email : obligatoire et unique (sert aussi d'identifiant de connexion).
    email: str = Field(min_length=3, max_length=254)
    consent: bool = Field(default=False, strict=True, validate_default=True)
    themes: List[str] = Field(default_factory=list)
    # Cohorte facultative declaree volontairement par l'etudiant : 'TN', 'TA'
    # ou None (non renseigne).
    cohort: Optional[str] = None

    @field_validator("first_name", "last_name", mode="before")
    @classmethod
    def validate_name(cls, value, info):
        label = "Le prénom" if info.field_name == "first_name" else "Le nom"
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{label} est obligatoire.")
        value = unicodedata.normalize("NFC", value.strip())
        if len(value) > 100:
            raise ValueError(f"{label} ne doit pas dépasser 100 caractères.")
        if not any(c.isalpha() for c in value) or any(
            not (c.isalpha() or unicodedata.category(c).startswith("M")
                 or c in " '-’") for c in value
        ):
            raise ValueError(f"{label} doit contenir des lettres, espaces, apostrophes ou traits d'union.")
        return " ".join(value.split())

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("L'adresse email est obligatoire.")
        value = value.strip().lower()
        if len(value) > 254:
            raise ValueError("L'adresse email ne doit pas dépasser 254 caractères.")
        parts = value.split("@")
        if len(parts) != 2:
            raise ValueError("Adresse email invalide.")
        local, domain = parts
        labels = domain.split(".")
        if (not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]{1,64}", local)
                or local.startswith(".") or local.endswith(".") or ".." in local
                or len(labels) < 2 or len(domain) > 253
                or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                       for label in labels)
                or labels[-1].isdigit()):
            raise ValueError("Adresse email invalide.")
        return value

    @field_validator("user_id", mode="before")
    @classmethod
    def validate_user_id(cls, value):
        if value is None or (isinstance(value, str) and not value.strip()):
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{3,64}", value.strip()):
            raise ValueError("Identifiant : 3 à 64 lettres, chiffres, points, tirets ou underscores.")
        value = value.strip()
        if re.fullmatch(r"U_\d+", value):
            raise ValueError("Cet identifiant est réservé au dataset MOOCCubeX.")
        return value

    @field_validator("consent")
    @classmethod
    def validate_consent(cls, value):
        if not value:
            raise ValueError("Le consentement est obligatoire.")
        return value

    @field_validator("cohort", mode="before")
    @classmethod
    def validate_cohort(cls, value):
        if value is None:
            return None
        if not isinstance(value, str) or value.strip().upper() not in ("", "TN", "TA"):
            raise ValueError("Cohorte invalide : valeurs admises TN ou TA.")
        return value.strip().upper() or None

    @field_validator("password", mode="before")
    @classmethod
    def coerce_password(cls, value):
        return _password_as_string(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if len(value) < 8 or len(value) > 128 or not value.strip():
            raise ValueError(
                "Le mot de passe doit contenir entre 8 et 128 caractères et ne peut pas être composé uniquement d'espaces."
            )
        return value


class LoginRequest(BaseModel):
    # Identifiant de connexion OU adresse email.
    user_id: str
    password: str

    @field_validator("password", mode="before")
    @classmethod
    def coerce_password(cls, value):
        return _password_as_string(value)


class ChangePasswordRequest(BaseModel):
    # Mot de passe actuel (verifie) et nouveau mot de passe.
    current_password: str
    new_password: str

    @field_validator("current_password", mode="before")
    @classmethod
    def coerce_current_password(cls, value):
        return _password_as_string(value)

    @field_validator("new_password", mode="before")
    @classmethod
    def coerce_new_password(cls, value):
        return _password_as_string(value)

    @field_validator("new_password")
    @classmethod
    def validate_new_password(cls, value):
        if len(value) < 8 or len(value) > 128:
            raise ValueError(
                "Le nouveau mot de passe doit contenir entre 8 et 128 caractères."
            )
        return value


class ActivateRequest(BaseModel):
    # Activation d'un compte PREPARE par l'etudiant lui-meme : consentement
    # personnel (loi 09-08) + centres d'interet (onboarding).
    consent: bool = False
    themes: List[str] = Field(default_factory=list)
    # Cohorte facultative (information volontaire) : 'TN', 'TA' ou None.
    cohort: Optional[str] = None


class ThemesUpdateRequest(BaseModel):
    # Mise a jour des centres d'interet (3 a 5 themes valides).
    themes: List[str] = Field(default_factory=list)
