"""Verification fonctionnelle P4 - Feature Store operationnel (base ISOLÉE).

Ce script ne touche JAMAIS la base de production : `DATABASE_PATH` est
redirige vers une base isolee, detruite a la fin. Il sert de preuve
reproductible pour la phase P4 (feature store réellement opérationnel) et de
test de non-regression sur l'ecriture de `feature_versions`.

Verifie :
  - une version est TOUJOURS creee (registre `feature_versions` non vide) ;
  - calcul des features utilisateurs ET cours ;
  - les comptes de demonstration sont EXCLUS ;
  - fonctionne avec des identifiants U_ ET STU_ ;
  - rafraichissement automatique (`maybe_refresh`) et bootstrap idempotent.
"""

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "deployment"))

import app.database.db as db  # noqa: E402

ISOLATED = BASE / "analysis" / "_phase4_check_isolated.db"
if ISOLATED.exists():
    ISOLATED.unlink()

# Isolation COMPLETE : on redirige aussi le fichier de mot de passe admin.
# Sans cela, `init_db()` (base isolee neuve) declencherait une rotation et
# ECRIRAIT le mot de passe genere dans le fichier REEL de production
# (`deployment/.admin_password`) — effet de bord a proscrire.
ISOLATED_PW_FILE = BASE / "analysis" / "_phase4_check_admin_password"

db.DATABASE_PATH = ISOLATED
db.ADMIN_PASSWORD_FILE = ISOLATED_PW_FILE
db.init_db()

from app.services import feature_store as fs  # noqa: E402

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("OK  " if cond else "FAIL"), name, detail)


# --- Jeu de donnees isole -------------------------------------------------
db.create_user("STU_aaaa11112222", "x", role="student")
db.create_user("U_1000129", "x", role="student")
db.create_user("DEMO_test", "x", role="student")

conn = db.get_connection()
conn.execute("UPDATE users SET is_demo = 1 WHERE user_id = 'DEMO_test'")
conn.commit()
conn.close()

# STU_ : interactions completes
db.log_event("STU_aaaa11112222", "recommendation_exposure", course_id="C1", score=0.5)
db.log_event("STU_aaaa11112222", "click", course_id="C1", score=1)
db.log_event("STU_aaaa11112222", "view_time", course_id="C1", score=120)
db.log_event("STU_aaaa11112222", "completion", course_id="C1")
db.log_event("STU_aaaa11112222", "feedback", course_id="C1", score=5)
# U_ : quelques interactions
db.log_event("U_1000129", "recommendation_exposure", course_id="C2", score=0.4)
db.log_event("U_1000129", "click", course_id="C2", score=1)
# DEMO : interactions a EXCLURE
db.log_event("DEMO_test", "recommendation_exposure", course_id="C3")
db.log_event("DEMO_test", "click", course_id="C3")

# --- Refresh (version 1) --------------------------------------------------
r = fs.refresh_all(note="test P4")
check("refresh_all cree la version 1", r["version"] == 1, str(r))
check("2 utilisateurs reels mis a jour (DEMO exclu)", r["users_updated"] == 2, str(r))
check("cours mis a jour (C1, C2 ; C3 demo exclu)", r["courses_updated"] == 2, str(r))

# --- Features utilisateurs ------------------------------------------------
fu = fs.get_features("user", "STU_aaaa11112222")
check("STU_ : n_exposures=1", fu.get("n_exposures") == 1, str(fu))
check("STU_ : n_clicks=1", fu.get("n_clicks") == 1, str(fu))
check("STU_ : n_completions=1", fu.get("n_completions") == 1, str(fu))
check("STU_ : total_view_time=120", fu.get("total_view_time") == 120.0, str(fu))
check("STU_ : ctr=1.0", fu.get("ctr") == 1.0, str(fu))

fU = fs.get_features("user", "U_1000129")
check("U_ fonctionne (n_exposures=1)", fU.get("n_exposures") == 1, str(fU))

fdemo = fs.get_features("user", "DEMO_test")
check("DEMO exclu (aucune feature)", fdemo == {}, str(fdemo))

# --- Features cours -------------------------------------------------------
check("cours C1 present", fs.get_features("course", "C1") != {})
check("cours C3 (demo seul) exclu", fs.get_features("course", "C3") == {})

# --- Registre de versions -------------------------------------------------
versions = db.get_feature_store_versions()
check("feature_versions non vide", len(versions) == 1, str(versions))

# --- Resume dashboard -----------------------------------------------------
s = fs.get_feature_store_summary()
check("summary : version active = 1", s["active_version"] == 1, str(s))
check("summary : 2 entites utilisateurs", s["n_user_entities"] == 2, str(s))
check("summary : features utilisateurs > 0", s["n_user_features"] > 0, str(s))
check("summary : features cours > 0", s["n_course_features"] > 0, str(s))
check("summary : total = user + cours",
      s["n_total_features"] == s["n_user_features"] + s["n_course_features"], str(s))

# --- maybe_refresh : pas de nouvel evenement -> aucun refresh -------------
m = fs.maybe_refresh()
check("maybe_refresh sans nouvel evenement : pas de refresh",
      m["refreshed"] is False, str(m))

# --- maybe_refresh : force -> nouvelle version ----------------------------
m2 = fs.maybe_refresh(min_new_events=0, min_interval_seconds=0)
check("maybe_refresh force -> version 2",
      m2["refreshed"] is True and m2["version"] == 2, str(m2))

# --- bootstrap : registre vide -> cree une version ------------------------
conn = db.get_connection()
conn.execute("DELETE FROM feature_versions")
conn.commit()
conn.close()
b = fs.bootstrap_feature_store()
check("bootstrap sur registre vide -> cree une version",
      b is not None and b["version"] == 1, str(b))
check("bootstrap idempotent (2e appel -> None)",
      fs.bootstrap_feature_store() is None, "")

# --- Resultat global ------------------------------------------------------
passed = sum(1 for _, ok, _ in checks if ok)
total = len(checks)
print(f"\nTOTAL : {passed}/{total} OK")

ISOLATED.unlink(missing_ok=True)
ISOLATED_PW_FILE.unlink(missing_ok=True)

if passed != total:
    sys.exit(1)
