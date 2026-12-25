from typing import List, Optional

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
    consent: bool = False
    themes: List[str] = Field(default_factory=list)
    # Cohorte facultative declaree volontairement par l'etudiant : 'TN', 'TA'
    # ou None (non renseigne).
    cohort: Optional[str] = None

    @field_validator("password", mode="before")
    @classmethod
    def coerce_password(cls, value):
        return _password_as_string(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value):
        if len(value) < 6 or len(value) > 128:
            raise ValueError(
                "Le mot de passe doit contenir entre 6 et 128 caractères."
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
