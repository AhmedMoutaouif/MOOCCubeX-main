"""Verification fonctionnelle P5 - Integration des comptes STU_ au reentrainement.

Base ISOLÉE : `DATABASE_PATH` ET `ADMIN_PASSWORD_FILE` sont rediriges, la base
de production n'est jamais touchee (et aucune rotation admin n'est declenchee).

Verifie :
  - `collect_new_user_ids` : detecte les comptes reels presents dans
    `interactions_clean` et absents du mapping ; EXCLUT les comptes demo et
    ceux deja presents dans le mapping ;
  - `extend_mapping` : indices existants PRESERVES, nouveaux ajoutes en fin ;
  - `extend_state_dict` : anciennes lignes copiees, dimensions etendues,
    parametres COURS inchanges, nouvelles lignes initialisees petitement ;
  - le modele s'instancie et charge le state_dict etendu.
"""

import sys
from pathlib import Path

import torch

BASE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE / "pipelines"))
sys.path.insert(0, str(BASE / "deployment"))

import app.database.db as db  # noqa: E402

ISOLATED = BASE / "analysis" / "_phase5_check_isolated.db"
ISOLATED_PW = BASE / "analysis" / "_phase5_check_admin_password"
for path in (ISOLATED, ISOLATED_PW):
    if path.exists():
        path.unlink()

db.DATABASE_PATH = ISOLATED
db.ADMIN_PASSWORD_FILE = ISOLATED_PW
db.init_db()

import retrain  # noqa: E402  (importe apres redirection des chemins)

checks = []


def check(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("OK  " if cond else "FAIL"), name, detail)


# --- Jeu de donnees isole -------------------------------------------------
db.create_user("U_1000129", "x", role="student")       # historique (dataset)
db.create_user("STU_test1111", "x", role="student")    # participant reel
db.create_user("DEMO_test", "x", role="student")       # demonstration
db.create_user("STU_prepared1", "x", role="student")   # compte PREPARE (non active)

conn = db.get_connection()
conn.execute("UPDATE users SET is_demo = 1 WHERE user_id = 'DEMO_test'")
# Ligne `students` pour le compte PREPARE (necessaire pour le LEFT JOIN).
conn.execute(
    "INSERT INTO students (user_id, account_type) VALUES (?, ?)",
    ("STU_prepared1", db.ACCOUNT_TYPE_PREPARED),
)
conn.execute(
    """
    CREATE TABLE IF NOT EXISTS interactions_clean (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        course_id TEXT NOT NULL,
        event_type TEXT NOT NULL
    )
    """
)
conn.executemany(
    "INSERT INTO interactions_clean (user_id, course_id, event_type) "
    "VALUES (?, ?, ?)",
    [
        ("STU_test1111", "C1", "click"),
        ("STU_test1111", "C2", "completion"),
        ("U_1000129", "C1", "click"),
        ("DEMO_test", "C3", "click"),
        ("STU_prepared1", "C4", "click"),
    ],
)
conn.commit()
conn.close()

# --- collect_new_user_ids -------------------------------------------------
user_to_idx = {"U_1000129": 0}
new_ids = retrain.collect_new_user_ids(user_to_idx)
check("STU_ detecte comme nouveau compte", new_ids == ["STU_test1111"], str(new_ids))
check("compte historique deja mappe exclu", "U_1000129" not in new_ids, str(new_ids))
check("compte demo exclu", "DEMO_test" not in new_ids, str(new_ids))
check("compte PREPARE exclu", "STU_prepared1" not in new_ids, str(new_ids))

# deterministe
check("collect_new_user_ids deterministe",
      retrain.collect_new_user_ids(user_to_idx) == new_ids, "")

# --- extend_mapping -------------------------------------------------------
new_mapping = retrain.extend_mapping(user_to_idx, new_ids)
check("indice existant preserve (U_1000129 -> 0)",
      new_mapping["U_1000129"] == 0, str(new_mapping))
check("nouveau compte ajoute en fin (STU_test1111 -> 1)",
      new_mapping["STU_test1111"] == 1, str(new_mapping))
check("mapping d'origine non modifie",
      user_to_idx == {"U_1000129": 0}, str(user_to_idx))
check("extend_mapping sans nouveau id -> copie inchangee",
      retrain.extend_mapping(user_to_idx, []) == user_to_idx, "")

# --- extend_state_dict ----------------------------------------------------
dim = 32
sd = {
    "user_embedding.weight": torch.zeros(1, dim),
    "user_bias.weight": torch.zeros(1, 1),
    "course_embedding.weight": torch.randn(3, dim),
    "course_bias.weight": torch.randn(3, 1),
}
sd["user_embedding.weight"][0] = 1.0  # sentinelle de preservation

ext = retrain.extend_state_dict(sd, n_old_users=1, n_new_users=2, dim=dim)

check("user_embedding etendu -> 3 lignes",
      tuple(ext["user_embedding.weight"].shape) == (3, dim),
      str(tuple(ext["user_embedding.weight"].shape)))
check("user_bias etendu -> 3 lignes",
      tuple(ext["user_bias.weight"].shape) == (3, 1),
      str(tuple(ext["user_bias.weight"].shape)))
check("ancienne ligne copiee telle quelle",
      torch.equal(ext["user_embedding.weight"][0], sd["user_embedding.weight"][0]),
      "")
check("parametres COURS inchanges",
      torch.equal(ext["course_embedding.weight"], sd["course_embedding.weight"])
      and torch.equal(ext["course_bias.weight"], sd["course_bias.weight"]),
      "")
check("nouvelles lignes initialisees petitement (< 0.1)",
      float(ext["user_embedding.weight"][1:].abs().max()) < 0.1,
      f"max={float(ext['user_embedding.weight'][1:].abs().max()):.4f}")
check("pas de nouveau compte -> state_dict inchange",
      retrain.extend_state_dict(sd, 1, 0, dim)["user_embedding.weight"].shape[0] == 1,
      "")

# --- integration modele ---------------------------------------------------
model = retrain.MatrixFactorization(3, 3, dim)
model.load_state_dict(ext)
check("modele etendu instancie + charge sans erreur", True, "")

scores = model(torch.tensor([1, 2]), torch.tensor([0, 1]))
check("forward fonctionne avec les nouveaux indices",
      tuple(scores.shape) == (2,), str(tuple(scores.shape)))

# --- Resultat global ------------------------------------------------------
passed = sum(1 for _, ok, _ in checks if ok)
total = len(checks)
print(f"\nTOTAL : {passed}/{total} OK")

ISOLATED.unlink(missing_ok=True)
ISOLATED_PW.unlink(missing_ok=True)

if passed != total:
    sys.exit(1)
