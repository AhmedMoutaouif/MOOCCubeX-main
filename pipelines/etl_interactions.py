"""Pipeline ETL des interactions (Extract - Transform - Validate - Load).

Extrait les interactions brutes du journal `events`, les nettoie, les valide,
puis les charge dans une table propre `interactions_clean` (SQLite) exploitable
pour le reentrainement.

Principes :
- les interactions RELLES proviennent de vrais comptes etudiants : soit des
  identifiants du dataset (format `U_<chiffres>`), soit des identifiants
  internes pseudonymises generes a l'inscription libre (format `STU_<hex>`) ;
- les comptes explicitement marques `is_demo=1` (comptes de demonstration) sont
  ECARTES et comptabilises separement ("demo_account") ;
- tout evenement dont l'utilisateur n'est pas un compte etudiant connu (ex :
  compte de test au format libre) est ECARTE ("test_or_unknown_user") ;
- aucune interaction n'est inventee : seules les lignes existantes sont traitees.

Usage :
    python pipelines/etl_interactions.py
"""

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deployment"))

from app.database.db import (  # noqa: E402
    get_connection,
    get_demo_user_ids,
    get_real_participant_ids,
)

# Interactions reelles prises en compte (exclut le bruit de monitoring)
INTERACTION_TYPES = {
    "recommendation_exposure",
    "click",
    "view_time",
    "completion",
    "feedback",
}

# Plafond de coherence pour une duree de visionnage (secondes)
MAX_VIEW_TIME_SECONDS = 24 * 3600

DATASET_USER_PATTERN = re.compile(r"^U_\d+$")

REPORT_PATH = ROOT / "data" / "processed" / "etl_report.json"


def is_real_dataset_user(user_id):
    """Vrai si l'identifiant suit le format pseudonyme du dataset (U_chiffres)."""
    return bool(user_id) and bool(DATASET_USER_PATTERN.match(user_id))


# =====================================================
# EXTRACT
# =====================================================

def extract_events():
    """Recupere les evenements bruts candidats depuis la table `events`."""

    placeholders = ",".join("?" for _ in INTERACTION_TYPES)

    conn = get_connection()

    try:
        rows = conn.execute(
            f"""
            SELECT id, user_id, course_id, event_type, score,
                   model_name, group_name, created_at
            FROM events
            WHERE event_type IN ({placeholders})
            """,
            tuple(INTERACTION_TYPES),
        ).fetchall()

        return [dict(row) for row in rows]

    finally:
        conn.close()


# =====================================================
# TRANSFORM + VALIDATE
# =====================================================

def clean_and_validate(raw_rows, demo_ids=None, known_user_ids=None):
    """Nettoie et valide les lignes ; retourne (clean, report).

    `demo_ids` : ensemble des identifiants marques `is_demo=1` a exclure
    explicitement (les comptes de demonstration ne sont jamais des
    interactions reelles d'etudiants).

    `known_user_ids` : ensemble des identifiants de vrais comptes etudiants
    (dataset ou inscription libre). S'il est fourni, il fait autorite : tout
    utilisateur absent est ecarte. Sinon, on se rabat sur le format dataset.
    """

    demo_ids = demo_ids or set()

    clean = []
    seen = set()

    report = {
        "extracted": len(raw_rows),
        "loaded": 0,
        "rejected": {
            "missing_user_or_course": 0,
            "demo_account": 0,
            "test_or_unknown_user": 0,
            "duplicate": 0,
            "invalid_value": 0,
        },
        "by_event_type": {},
    }

    for row in raw_rows:

        user_id = row.get("user_id")
        course_id = row.get("course_id")
        event_type = row.get("event_type")

        # 1. Champs obligatoires
        if not user_id or not course_id:
            report["rejected"]["missing_user_or_course"] += 1
            continue

        # 2. Comptes de demonstration (is_demo=1) : exclusion explicite
        if user_id in demo_ids:
            report["rejected"]["demo_account"] += 1
            continue

        # 3. Utilisateur reel : compte etudiant connu (dataset ou inscription
        #    libre pseudonymisee). Sinon, repli sur le format dataset.
        if known_user_ids is None:
            is_known = is_real_dataset_user(user_id)
        else:
            is_known = user_id in known_user_ids

        if not is_known:
            report["rejected"]["test_or_unknown_user"] += 1
            continue

        # 4. Valeur coherente selon le type d'evenement
        value = row.get("score")

        if event_type == "recommendation_exposure":
            value = None
        elif event_type == "view_time":
            if value is None or value < 0:
                report["rejected"]["invalid_value"] += 1
                continue
            value = min(float(value), float(MAX_VIEW_TIME_SECONDS))
        elif event_type == "completion":
            value = 1.0
        elif event_type == "click":
            value = 1.0
        elif event_type == "feedback":
            if value is None or not (1 <= float(value) <= 5):
                report["rejected"]["invalid_value"] += 1
                continue
            value = float(value)

        # 5. Deduplication (meme evenement source)
        source_id = row.get("id")
        if source_id in seen:
            report["rejected"]["duplicate"] += 1
            continue
        seen.add(source_id)

        clean.append({
            "source_event_id": source_id,
            "user_id": user_id,
            "course_id": course_id,
            "event_type": event_type,
            "value": value,
            "model_name": row.get("model_name"),
            "group_name": row.get("group_name"),
            "event_time": row.get("created_at"),
        })

        report["by_event_type"][event_type] = (
            report["by_event_type"].get(event_type, 0) + 1
        )

    report["loaded"] = len(clean)
    return clean, report


# =====================================================
# LOAD
# =====================================================

def ensure_table():
    conn = get_connection()

    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS interactions_clean (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_event_id INTEGER UNIQUE,
                user_id TEXT NOT NULL,
                course_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                value REAL,
                model_name TEXT,
                group_name TEXT,
                event_time TIMESTAMP,
                loaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

    finally:
        conn.close()


def load(clean_rows):
    """Charge les interactions nettoyees (idempotent via source_event_id)."""

    if not clean_rows:
        return 0

    conn = get_connection()

    try:
        cursor = conn.cursor()

        cursor.executemany(
            """
            INSERT OR IGNORE INTO interactions_clean
            (source_event_id, user_id, course_id, event_type, value,
             model_name, group_name, event_time)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["source_event_id"], row["user_id"], row["course_id"],
                    row["event_type"], row["value"], row["model_name"],
                    row["group_name"], row["event_time"],
                )
                for row in clean_rows
            ],
        )

        inserted = cursor.rowcount
        conn.commit()

        return inserted

    finally:
        conn.close()


def run():
    import time
    start = time.perf_counter()
    ensure_table()

    demo_ids = get_demo_user_ids()

    # Reference des vrais comptes etudiants (dataset + inscription libre),
    # hors comptes de demonstration.
    known_user_ids = get_real_participant_ids()

    raw = extract_events()
    clean, report = clean_and_validate(
        raw, demo_ids=demo_ids, known_user_ids=known_user_ids
    )
    inserted = load(clean)

    report["demo_accounts_excluded"] = len(demo_ids)
    report["known_students"] = len(known_user_ids)
    report["inserted_now"] = inserted
    report["run_at"] = datetime.now(timezone.utc).isoformat()

    report["duration_seconds"]=round(time.perf_counter()-start,4)
    report["status"]="ok"
    conn=get_connection()
    try:
        conn.execute("INSERT INTO pipeline_runs(kind,report) VALUES (?,?)",("etl",json.dumps(report)))
        conn.commit()
    finally:
        conn.close()
    return report


def write_snapshot(report):
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(
        json.dumps(report, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return report


if __name__ == "__main__":

    result = run()

    print(json.dumps(result, indent=2, ensure_ascii=False))
    print(f"\nRapport ecrit : {REPORT_PATH}")
