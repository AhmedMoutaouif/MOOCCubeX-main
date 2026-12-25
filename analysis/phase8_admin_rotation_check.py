"""Phase 8 - Verification de la rotation du mot de passe administrateur.

Objectif : prouver, sur une base ISOLÉE (copie de production), que
`init_db()` declenche la rotation d'un ancien mot de passe administrateur par
defaut faible, et que la variable d'environnement MOOCCUBEX_ADMIN_PASSWORD
fait autorite. Aucune ecriture ne touche la base de production ni le fichier
`deployment/.admin_password` reel (redirection vers des fichiers temporaires
sous analysis/).

Sortie : analysis/phase8_admin_rotation_results.json
"""

import json
import os
import shutil
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
ISOLATED_DB = BASE_DIR / "analysis" / "_phase8_admin_rotation.db"
TMP_PW_FILE = BASE_DIR / "analysis" / "_phase8_admin_password.tmp"
RESULTS_PATH = BASE_DIR / "analysis" / "phase8_admin_rotation_results.json"

WEAK_PASSWORD = "admin123"


def _set_admin_hash(db_module, password, security):
    """Force le hash du compte admin de la base isolee a `password`."""

    conn = db_module.get_connection()
    try:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT 1 FROM users WHERE user_id = ? AND role = 'admin'",
            (db_module.DEFAULT_ADMIN_USER_ID,),
        ).fetchone()

        new_hash = security.hash_password(password)

        if row is None:
            cur.execute(
                "INSERT INTO users (user_id, password_hash, role) "
                "VALUES (?, ?, 'admin')",
                (db_module.DEFAULT_ADMIN_USER_ID, new_hash),
            )
        else:
            cur.execute(
                "UPDATE users SET password_hash = ? "
                "WHERE user_id = ? AND role = 'admin'",
                (new_hash, db_module.DEFAULT_ADMIN_USER_ID),
            )
        conn.commit()
    finally:
        conn.close()


def _admin_hash(db_module):
    conn = db_module.get_connection()
    try:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE user_id = ? AND role = 'admin'",
            (db_module.DEFAULT_ADMIN_USER_ID,),
        ).fetchone()
        return row["password_hash"] if row else None
    finally:
        conn.close()


def main():

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # --- 0. Base isolee + redirection du fichier mot de passe ------------
    shutil.copy2(PROD_DB, ISOLATED_DB)

    import app.database.db as db_module
    from app import security

    db_module.DATABASE_PATH = ISOLATED_DB
    db_module.ADMIN_PASSWORD_FILE = TMP_PW_FILE

    if TMP_PW_FILE.exists():
        TMP_PW_FILE.unlink()

    # S'assurer qu'aucune variable d'environnement n'interfere pour A.
    os.environ.pop(db_module.ADMIN_PASSWORD_ENV_VAR, None)

    results = {"isolated_db": ISOLATED_DB.name}

    # ------------------------------------------------------------------
    # A. Rotation d'un mot de passe faible existant
    # ------------------------------------------------------------------
    _set_admin_hash(db_module, WEAK_PASSWORD, security)

    before_hash = _admin_hash(db_module)
    results["A_rotation"] = {
        "weak_password_present_before": security.verify_password(
            WEAK_PASSWORD, before_hash
        ),
        "env_var_set": bool(os.getenv(db_module.ADMIN_PASSWORD_ENV_VAR)),
    }

    db_module.init_db()

    after_hash = _admin_hash(db_module)
    rotated_password = (
        TMP_PW_FILE.read_text(encoding="utf-8") if TMP_PW_FILE.exists() else None
    )

    results["A_rotation"].update(
        {
            "weak_password_accepted_after": security.verify_password(
                WEAK_PASSWORD, after_hash
            ),
            "password_file_written": TMP_PW_FILE.exists(),
            "new_password_verifies": bool(
                rotated_password
                and security.verify_password(rotated_password, after_hash)
            ),
            "new_password_not_weak": rotated_password != WEAK_PASSWORD,
            "hash_changed": before_hash != after_hash,
        }
    )

    # ------------------------------------------------------------------
    # B. Idempotence : une 2e initialisation ne re-genere PAS le mot de passe
    # ------------------------------------------------------------------
    if TMP_PW_FILE.exists():
        TMP_PW_FILE.unlink()

    db_module.init_db()

    results["B_idempotence"] = {
        "password_file_recreated": TMP_PW_FILE.exists(),
        "rotated_password_still_valid": bool(
            rotated_password
            and security.verify_password(rotated_password, _admin_hash(db_module))
        ),
    }

    # ------------------------------------------------------------------
    # C. La variable d'environnement fait autorite
    # ------------------------------------------------------------------
    env_password = "EnvStrong!Pass2026"
    os.environ[db_module.ADMIN_PASSWORD_ENV_VAR] = env_password

    db_module.init_db()

    after_env_hash = _admin_hash(db_module)
    results["C_env_authority"] = {
        "env_password_verifies": security.verify_password(
            env_password, after_env_hash
        ),
        "previous_rotated_password_rejected": not (
            rotated_password
            and security.verify_password(rotated_password, after_env_hash)
        ),
    }

    os.environ.pop(db_module.ADMIN_PASSWORD_ENV_VAR, None)

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )

    print(json.dumps(results, indent=2, ensure_ascii=False))
    print(f"\nResultats ecrits dans : {RESULTS_PATH}")

    # Nettoyage des artefacts temporaires (la base isolee reste pour inspection).
    if TMP_PW_FILE.exists():
        TMP_PW_FILE.unlink()


if __name__ == "__main__":
    main()
