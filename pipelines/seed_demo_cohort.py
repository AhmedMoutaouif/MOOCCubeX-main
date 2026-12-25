"""Seed isole de 40 comptes etudiants de DEMONSTRATION pour MOOCCubeX.

Objectif : disposer d'un environnement de demonstration complet et fluide
(20 TN / 20 TA, 10 A + 10 B par cohorte) sans jamais presenter ces donnees
comme des observations de participants reels.

Principes :
- la base cible par defaut est `deployment/app/database/recommendations_demo.db`
  (base ISOLEE, distincte de la production) ;
- les 40 comptes existants `account_type='prepared'` sont reutilises (meme
  user_id, meme email demo) puis marques `is_demo=1` et `account_type='demo'`
  uniquement dans la base isolee ;
- un meme mot de passe demo est applique aux 40 comptes ; il n'est ecrit que
  dans le fichier Excel confidentiel local et n'apparait jamais dans les
  rapports/logs ;
- les recommandations sont produites par le VRAI moteur (A=popularite,
  B=hybride) ; les comportements simules utilisent une regle identique pour
  les groupes A et B (aucun favoritisme artificiel de l'hybride) ;
- le script est en LECTURE SEULE par defaut, idempotent (`--apply` sur une
  base deja seedee ne modifie rien) et reversible (`--rollback` deplace la
  base/Excel/rapport dans backups/).

Usage :
    python pipelines/seed_demo_cohort.py                # dry-run
    python pipelines/seed_demo_cohort.py --apply        # construit si absent
    python pipelines/seed_demo_cohort.py --apply --rebuild
    python pipelines/seed_demo_cohort.py --apply --rollback

Variable d'environnement optionnelle : MOOCCUBEX_DEMO_PASSWORD
"""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deployment"))

from app.database import db as db_module  # noqa: E402
from app.database.db import (  # noqa: E402
    CURRENT_EXPERIMENT_VERSION,
    get_user_consumed_courses,
    get_user_interaction_signals,
)
from app.security import hash_password, verify_password  # noqa: E402
from app.services.recommender import (  # noqa: E402
    GROUP_MODEL_MAP,
    MODEL_HYBRID,
    MODEL_LABELS,
    MODEL_POPULARITY,
    recommender,
)
from app.themes import THEME_CATALOG  # noqa: E402


PRODUCTION_DB = ROOT / "deployment" / "app" / "database" / "recommendations.db"
DEFAULT_DEMO_DB = ROOT / "deployment" / "app" / "database" / "recommendations_demo.db"
DEFAULT_EXCEL = ROOT / "data" / "demo" / "accounts_demo_40.xlsx"
DEFAULT_REPORT = ROOT / "data" / "demo" / "seed_demo_40_report.json"
BACKUPS_DIR = ROOT / "backups"

# Mot de passe partage DEMO uniquement (base isolee). Surchargeable par env.
DEFAULT_DEMO_PASSWORD = "DemoM2SIE-2026!"
PASSWORD_ENV_VAR = "MOOCCUBEX_DEMO_PASSWORD"

SEED_TABLE = "demo_seed_state"
SEED_VERSION = "demo40-v2"
# Date de reference deterministe du jeu de demonstration (avant le 22/12/2026).
ANCHOR = datetime(2026, 12, 22, 8, 0, 0)

# 10 archetypes de profils M2 SIE ; chaque cellule cohorte x groupe en recoit 10.
ARCHETYPES = [
    {
        "focus": "IA & Machine Learning",
        "themes": ["计算机科学与技术", "数学", "管理科学与工程"],
    },
    {
        "focus": "Data Science & Analyse",
        "themes": ["计算机科学与技术", "数学", "应用经济学"],
    },
    {
        "focus": "Deep Learning",
        "themes": ["计算机科学与技术", "数学", "物理学"],
    },
    {
        "focus": "Python & Genie logiciel",
        "themes": ["计算机科学与技术", "管理科学与工程", "工商管理"],
    },
    {
        "focus": "Systemes de recommandation",
        "themes": ["计算机科学与技术", "数学", "心理学"],
    },
    {
        "focus": "Technologies educatives",
        "themes": ["计算机科学与技术", "教育学", "心理学"],
    },
    {
        "focus": "NLP & Langues",
        "themes": ["计算机科学与技术", "外国语言文学", "教育学"],
    },
    {
        "focus": "Blockchain & Securite",
        "themes": ["计算机科学与技术", "应用经济学", "工商管理"],
    },
    {
        "focus": "Mathematiques & Statistiques",
        "themes": ["数学", "计算机科学与技术", "应用经济学"],
    },
    {
        "focus": "Economie numerique & Management",
        "themes": ["应用经济学", "工商管理", "管理科学与工程", "计算机科学与技术"],
    },
]

# Repartition identique dans chaque cellule (2 faible, 5 moyen, 3 fort).
ENGAGEMENT_PLAN = [
    "low", "medium", "medium", "high", "medium",
    "low", "high", "medium", "medium", "high",
]

COMMENTS_BY_RATING = {
    5: [
        "Cours passionnant et tres bien structure.",
        "Explications limpides, exemples concrets et pertinents.",
        "Contenu directement utile pour mon projet de fin d'etudes.",
        "Tres bonne progression pedagogique, je recommande.",
    ],
    4: [
        "Bon cours, clair et bien organise.",
        "Contenu solide, quelques passages un peu rapides.",
        "Utile pour consolider mes bases dans ce domaine.",
        "Bonne combinaison entre theorie et mise en pratique.",
    ],
    3: [
        "Cours correct dans l'ensemble, rythme inegal.",
        "Interessant mais certains exemples restent generiques.",
        "Contenu utile, j'aurais souhaite plus d'exercices guides.",
        "Introduction correcte, a approfondir avec d'autres ressources.",
    ],
    2: [
        "Le contenu s'eloigne un peu de mes attentes.",
        "Explications parfois trop rapides pour un debutant.",
        "Peu d'applications concretes malgre un bon plan general.",
        "Niveau mal adapte a mes prerequis actuels.",
    ],
    1: [
        "Contenu difficile a suivre et peu aligne avec mon parcours.",
        "Trop theorique et eloigne des besoins de ma specialite.",
        "Je n'ai pas trouve de fil conducteur clair dans ce cours.",
    ],
}


class SeedError(RuntimeError):
    pass


def _ts(dt):
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hash_unit(*parts):
    text = "|".join(str(part) for part in parts)
    value = int(hashlib.sha256(text.encode("utf-8")).hexdigest()[:8], 16)
    return value / 0xFFFFFFFF


def _demo_password():
    return os.getenv(PASSWORD_ENV_VAR) or DEFAULT_DEMO_PASSWORD


def _open_ro(path):
    conn = sqlite3.connect(f"file:{quote(str(Path(path).as_posix()))}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _validate_prepared(source_db):
    conn = _open_ro(source_db)
    try:
        rows = conn.execute(
            """
            SELECT
                u.user_id, u.internal_id, u.created_at,
                s.first_name, s.last_name, s.email, s.cohort,
                a.group_name, a.model_name, a.experiment_version, a.cohort AS a_cohort
            FROM users u
            JOIN students s ON s.user_id = u.user_id
            JOIN ab_assignments a ON a.user_id = u.user_id
            WHERE u.role = 'student'
              AND COALESCE(u.is_demo, 0) = 0
              AND s.account_type = 'prepared'
              AND s.last_name LIKE 'SIE-%'
              AND a.experiment_version = ?
            ORDER BY s.last_name
            """,
            (CURRENT_EXPERIMENT_VERSION,),
        ).fetchall()
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        conn.close()

    if integrity != "ok":
        raise SeedError(f"Integrite SQLite source invalide : {integrity}")

    accounts = [dict(row) for row in rows]
    if len(accounts) != 40:
        raise SeedError(
            f"40 comptes prepares attendus dans la source, trouves : {len(accounts)}"
        )

    cohorts = Counter(account["cohort"] for account in accounts)
    if cohorts != {"TN": 20, "TA": 20}:
        raise SeedError(f"Repartition cohortes inattendue : {dict(cohorts)}")

    cells = Counter((account["cohort"], account["group_name"]) for account in accounts)
    expected_cells = {
        ("TN", "A"): 10, ("TN", "B"): 10,
        ("TA", "A"): 10, ("TA", "B"): 10,
    }
    if dict(cells) != expected_cells:
        raise SeedError(f"Repartition cohorte x groupe inattendue : {dict(cells)}")

    for account in accounts:
        expected_model = (
            MODEL_POPULARITY if account["group_name"] == "A" else MODEL_HYBRID
        )
        if account["model_name"] != expected_model:
            raise SeedError(
                f"Modele incoherent pour {account['user_id']} : "
                f"{account['group_name']} -> {account['model_name']}"
            )
        if account["a_cohort"] is not None and account["a_cohort"] != account["cohort"]:
            raise SeedError(f"Cohorte incoherente pour {account['user_id']}")

    return accounts


def _read_seed_state(db_path):
    if not Path(db_path).exists():
        return None
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
            (SEED_TABLE,),
        ).fetchone()
        if not exists:
            return None
        row = conn.execute(f"SELECT * FROM {SEED_TABLE} WHERE id = 1").fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _print_plan(source_db, demo_db, excel, report, accounts):
    cohorts = Counter(account["cohort"] for account in accounts)
    groups = Counter(account["group_name"] for account in accounts)
    cells = Counter((account["cohort"], account["group_name"]) for account in accounts)
    print("SEED DEMO 40 - PLAN")
    print(f"Source (lecture seule) : {source_db}")
    print(f"Base isolee cible      : {demo_db}")
    print(f"Excel confidentiel     : {excel}")
    print(f"Rapport sans secret    : {report}")
    print(f"Comptes prepares reutilises : {len(accounts)}")
    print(f"Cohortes : {dict(sorted(cohorts.items()))}")
    print(f"Groupes  : {dict(sorted(groups.items()))}")
    print(
        "Matrice cohorte x groupe : "
        + ", ".join(f"{cohort}-{group}={cells[(cohort, group)]}"
                    for cohort in ("TN", "TA") for group in ("A", "B"))
    )
    print("Profils thematiques : 10 archetypes x 4 cellules (variation identique A/B)")
    print("Mode : base isolee, comptes marques DEMO, aucun impact sur la production.")


def _backup_existing_files(demo_db, excel, report, prefix):
    existing = [Path(p) for p in (demo_db, excel, report) if Path(p).exists()]
    if not existing:
        return None
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUPS_DIR / f"{prefix}_{stamp}"
    dest.mkdir(parents=True, exist_ok=True)
    for path in existing:
        target = dest / path.name
        shutil.move(str(path), str(target))
    return dest


def _cleanup_target_isolation(conn, prepared_ids, historical_ids):
    """Retire de la copie demo les comptes reels, anciens demos et orphelins."""

    cur = conn.cursor()
    cur.execute("SELECT user_id FROM students WHERE account_type = 'historical'")
    historical_ids = {row[0] for row in cur.fetchall()} | set(historical_ids)
    cur.execute("SELECT user_id FROM students")
    all_student_ids = {row[0] for row in cur.fetchall()}
    keep_student_ids = set(prepared_ids) | historical_ids
    remove_ids = all_student_ids - keep_student_ids

    cur.execute("SELECT user_id FROM users WHERE role = 'student'")
    remove_ids |= {row[0] for row in cur.fetchall()} - keep_student_ids

    remove_ids = sorted(remove_ids)
    prepared_list = sorted(prepared_ids)

    if remove_ids:
        ph = ",".join("?" for _ in remove_ids)
        for table in (
            "feature_store", "events", "recommendations", "feedback",
            "student_themes", "ab_assignments", "students", "users",
        ):
            if table == "feature_store":
                cur.execute(
                    f"DELETE FROM feature_store WHERE entity_type='user' "
                    f"AND entity_id IN ({ph})",
                    remove_ids,
                )
            else:
                cur.execute(f"DELETE FROM {table} WHERE user_id IN ({ph})", remove_ids)
        for archive_table in (
            "events_archive", "recommendations_archive", "feedback_archive",
            "ab_assignments_archive",
        ):
            exists = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (archive_table,),
            ).fetchone()
            if exists:
                cur.execute(
                    f"DELETE FROM {archive_table} WHERE user_id IN ({ph})",
                    remove_ids,
                )

    # Nettoyage des traces non rattachees a un compte conserve (logs admin,
    # anciens evenements anonymes) et des sessions copiees de la production.
    keep_all = sorted(set(prepared_list) | set(historical_ids))
    ph = ",".join("?" for _ in keep_all)
    cur.execute(f"DELETE FROM events WHERE user_id IS NULL OR user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM recommendations WHERE user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM feedback WHERE user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM student_themes WHERE user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM ab_assignments WHERE user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM students WHERE user_id NOT IN ({ph})", keep_all)
    cur.execute(f"DELETE FROM users WHERE role='student' AND user_id NOT IN ({ph})", keep_all)
    cur.execute("DELETE FROM sessions")

    # Feature store : ne conserver que les entites historiques du dataset.
    if historical_ids:
        hist_ph = ",".join("?" for _ in historical_ids)
        cur.execute(
            f"DELETE FROM feature_store WHERE entity_type='user' "
            f"AND entity_id NOT IN ({hist_ph})",
            sorted(historical_ids),
        )
    else:
        cur.execute("DELETE FROM feature_store WHERE entity_type='user'")

    # Table ETL : conserver uniquement les traces historiques.
    try:
        if historical_ids:
            hist_ph = ",".join("?" for _ in historical_ids)
            cur.execute(
                f"DELETE FROM interactions_clean WHERE user_id NOT IN ({hist_ph})",
                sorted(historical_ids),
            )
        else:
            cur.execute("DELETE FROM interactions_clean")
    except sqlite3.OperationalError:
        pass

    # Les comptes reutilises doivent demarrer propres.
    if prepared_list:
        ph = ",".join("?" for _ in prepared_list)
        cur.execute(f"DELETE FROM events WHERE user_id IN ({ph})", prepared_list)
        cur.execute(f"DELETE FROM recommendations WHERE user_id IN ({ph})", prepared_list)
        cur.execute(f"DELETE FROM feedback WHERE user_id IN ({ph})", prepared_list)
        cur.execute(f"DELETE FROM student_themes WHERE user_id IN ({ph})", prepared_list)
        cur.execute(
            f"DELETE FROM feature_store WHERE entity_type='user' AND entity_id IN ({ph})",
            prepared_list,
        )

    conn.commit()


def _build_account_plans(accounts):
    """Associe archetype et engagement de facon equilibree dans chaque cellule."""

    by_cell = {}
    for account in accounts:
        by_cell.setdefault((account["cohort"], account["group_name"]), []).append(account)

    plans = []

    for cell in sorted(by_cell):
        cell_accounts = sorted(by_cell[cell], key=lambda item: item["last_name"])
        if len(cell_accounts) != 10:
            raise SeedError(f"Cellule {cell} : 10 comptes attendus, {len(cell_accounts)}")

        for pos, account in enumerate(cell_accounts):
            archetype = ARCHETYPES[pos % len(ARCHETYPES)]
            engagement = ENGAGEMENT_PLAN[pos % len(ENGAGEMENT_PLAN)]
            themes = list(archetype["themes"])
            for theme in themes:
                if theme not in THEME_CATALOG:
                    raise SeedError(f"Theme inconnu : {theme}")
            plans.append({
                "account": account,
                "archetype": archetype,
                "engagement": engagement,
                "themes": themes,
                "position": pos,
            })

    # Index global deterministe pour les dates (independant du groupe).
    ordered_index = {
        plan["account"]["user_id"]: idx
        for idx, plan in enumerate(
            sorted(plans, key=lambda item: item["account"]["last_name"])
        )
    }
    for plan in plans:
        idx = ordered_index[plan["account"]["user_id"]]
        activation = ANCHOR - timedelta(
            days=2 + (idx % 8),
            hours=(idx * 7) % 10,
            minutes=(idx * 13) % 60,
        )
        onboarded = activation - timedelta(hours=24 + (idx % 12))
        plan["index"] = idx
        plan["activation"] = activation
        plan["onboarded"] = onboarded
        plan["wave1_at"] = activation + timedelta(minutes=5)
        plan["wave2_at"] = activation + timedelta(
            days=1, hours=1 + (idx % 4), minutes=(idx * 11) % 50
        )

    return plans


def _prepare_demo_accounts(conn, plans, password_hash):
    cur = conn.cursor()

    for plan in plans:
        account = plan["account"]
        user_id = account["user_id"]
        cur.execute(
            """
            UPDATE users
            SET is_demo = 1, password_hash = ?, created_at = ?
            WHERE user_id = ?
            """,
            (password_hash, _ts(plan["onboarded"]), user_id),
        )
        cur.execute(
            """
            UPDATE students
            SET account_type = 'demo',
                consent = 1,
                must_change_password = 0,
                activated_at = ?,
                created_at = ?
            WHERE user_id = ?
            """,
            (_ts(plan["activation"]), _ts(plan["onboarded"]), user_id),
        )
        cur.execute(
            "UPDATE ab_assignments SET assigned_at = ? WHERE user_id = ?",
            (_ts(plan["activation"]), user_id),
        )
        cur.execute("DELETE FROM student_themes WHERE user_id = ?", (user_id,))
        for theme in plan["themes"]:
            cur.execute(
                """
                INSERT INTO student_themes (user_id, theme, created_at)
                VALUES (?, ?, ?)
                """,
                (user_id, theme, _ts(plan["onboarded"])),
            )

    conn.commit()


def _course_relevance(course_id, themes):
    info = recommender.metadata.get(course_id) or {}
    field = info.get("field")
    disciplines = {
        part.strip() for part in str(field or "").split("|") if part.strip()
    }
    theme_set = set(themes)
    if not disciplines or not theme_set:
        return 0.30
    matched = len(disciplines & theme_set)
    ratio = min(1.0, matched / max(1, len(theme_set)))
    return 0.30 + 0.70 * ratio


def _select_courses(results, user_id, themes, engagement, wave, already=()):
    limits = {
        ("wave1", "evaluate"): {"low": 1, "medium": 1, "high": 2},
        ("wave2", "evaluate"): {"low": 0, "medium": 1, "high": 2},
        ("wave1", "extra"): {"low": 0, "medium": 1, "high": 2},
        ("wave2", "extra"): {"low": 0, "medium": 1, "high": 1},
    }
    tag = "wave1" if wave == 1 else "wave2"
    pool = [course for course in results if course["course_id"] not in already]
    candidates = pool[: min(len(pool), 7)]

    def ranked(kind):
        scored = []
        for course in candidates:
            cid = course["course_id"]
            score = (
                0.55 * _course_relevance(cid, themes)
                + 0.45 * _hash_unit(user_id, cid, kind, wave)
            )
            scored.append((score, course))
        scored.sort(key=lambda item: item[0], reverse=True)
        chosen = []
        for _, course in scored:
            if len(chosen) >= limits[(tag, kind)][engagement]:
                break
            if course["course_id"] in {c["course_id"] for c in already_chosen}:
                continue
            chosen.append(course)
        return chosen

    already_chosen = []
    evaluated = ranked("evaluate")
    already_chosen.extend(evaluated)
    extra = ranked("extra")
    return evaluated, extra


def _rating_for(user_id, course_id, themes):
    relevance = _course_relevance(course_id, themes)
    critique = _hash_unit(user_id, course_id, "critique")
    if critique < 0.06:
        return 1 if critique < 0.03 else 2
    noise = _hash_unit(user_id, course_id, "rating") - 0.5
    value = 3.65 + 0.5 * (relevance - 0.3) + noise * 2.8
    return int(max(1, min(5, round(value))))


def _insert_exposure(cursor, user_id, group_name, model_name, results, created_at,
                     latency_ms, cold_start, strategy):
    for item in results:
        cursor.execute(
            """
            INSERT INTO recommendations (user_id, course_id, score, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (user_id, item["course_id"], item["score"], _ts(created_at)),
        )
        cursor.execute(
            """
            INSERT INTO events
            (user_id, course_id, model_name, group_name, score, latency_ms,
             event_type, cold_start, strategy, cache_hit, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'recommendation_exposure', ?, ?, 0, ?)
            """,
            (
                user_id, item["course_id"], model_name, group_name,
                item["score"], latency_ms, 1 if cold_start else 0,
                strategy, _ts(created_at),
            ),
        )


def _insert_interaction(cursor, user_id, course_id, event_type, model_name,
                        group_name, score, created_at):
    cursor.execute(
        """
        INSERT INTO events
        (user_id, course_id, model_name, group_name, score, event_type,
         cold_start, strategy, created_at)
        VALUES (?, ?, ?, ?, ?, ?, 0, NULL, ?)
        """,
        (user_id, course_id, model_name, group_name, score, event_type,
         _ts(created_at)),
    )


def _simulate_wave(cursor, plan, results, wave, start_at):
    account = plan["account"]
    user_id = account["user_id"]
    group_name = account["group_name"]
    model_name = account["model_name"]
    engagement = plan["engagement"]
    themes = plan["themes"]

    evaluated, extra = _select_courses(
        results, user_id, themes, engagement, wave
    )

    cursor_time = start_at + timedelta(minutes=12 + int(_hash_unit(user_id, "start", wave) * 12))

    for course in evaluated:
        cid = course["course_id"]
        rating = _rating_for(user_id, cid, themes)
        view_minutes = 8 + int(_hash_unit(user_id, cid, "view", wave) * 62)
        complete_prob = {"low": 0.35, "medium": 0.60, "high": 0.85}[engagement]
        completed = _hash_unit(user_id, cid, "complete", wave) < complete_prob

        click_at = cursor_time
        view_at = click_at + timedelta(minutes=min(view_minutes, 45))
        completion_at = view_at + timedelta(minutes=2)
        feedback_at = (completion_at if completed else view_at) + timedelta(minutes=5)

        _insert_interaction(cursor, user_id, cid, "click", model_name, group_name, None, click_at)
        _insert_interaction(
            cursor, user_id, cid, "view_time", model_name, group_name,
            float(view_minutes * 60), view_at,
        )
        if completed:
            _insert_interaction(
                cursor, user_id, cid, "completion", model_name, group_name,
                1.0, completion_at,
            )
        comments = COMMENTS_BY_RATING[rating]
        comment = comments[int(_hash_unit(user_id, cid, "comment", wave) * len(comments)) % len(comments)]
        cursor.execute(
            """
            INSERT INTO feedback (user_id, course_id, rating, comment, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, cid, rating, comment, _ts(feedback_at)),
        )
        _insert_interaction(
            cursor, user_id, cid, "feedback", model_name, group_name,
            float(rating), feedback_at,
        )
        cursor_time = feedback_at + timedelta(
            minutes=8 + int(_hash_unit(user_id, cid, "next", wave) * 18)
        )

    for course in extra:
        cid = course["course_id"]
        view_minutes = 5 + int(_hash_unit(user_id, cid, "xview", wave) * 40)
        complete_prob = {"low": 0.20, "medium": 0.45, "high": 0.65}[engagement]
        completed = _hash_unit(user_id, cid, "xcomplete", wave) < complete_prob
        click_at = cursor_time
        view_at = click_at + timedelta(minutes=min(view_minutes, 35))
        _insert_interaction(cursor, user_id, cid, "click", model_name, group_name, None, click_at)
        _insert_interaction(
            cursor, user_id, cid, "view_time", model_name, group_name,
            float(view_minutes * 60), view_at,
        )
        if completed:
            _insert_interaction(
                cursor, user_id, cid, "completion", model_name, group_name,
                1.0, view_at + timedelta(minutes=2),
            )
            cursor_time = view_at + timedelta(minutes=12)
        else:
            cursor_time = view_at + timedelta(minutes=10)


def _seed_account_plan(conn, plan):
    account = plan["account"]
    user_id = account["user_id"]
    group_name = account["group_name"]
    model_name = account["model_name"]
    themes = plan["themes"]
    cursor = conn.cursor()

    start = time.perf_counter()
    first_results, first_meta = recommender.recommend_with_meta(
        user_id=user_id,
        model_name=model_name,
        top_k=10,
        lambda_param=1.0,
        themes=themes,
        exclude_course_ids=set(),
        interaction_profile=None,
    )
    latency1 = round((time.perf_counter() - start) * 1000.0, 3)
    if len(first_results) < 5:
        raise SeedError(f"Catalogue insuffisant pour {user_id}")

    _insert_exposure(
        cursor, user_id, group_name, model_name, first_results,
        plan["wave1_at"], latency1, first_meta.get("cold_start", True),
        first_meta.get("strategy"),
    )
    _simulate_wave(cursor, plan, first_results, 1, plan["wave1_at"])
    conn.commit()

    # Deuxieme salve : exclusions + profil dynamique issus de la 1re salve.
    consumed = get_user_consumed_courses(user_id)
    interaction_profile = get_user_interaction_signals(user_id)

    start = time.perf_counter()
    second_results, second_meta = recommender.recommend_with_meta(
        user_id=user_id,
        model_name=model_name,
        top_k=10,
        lambda_param=1.0,
        themes=themes,
        exclude_course_ids=consumed,
        interaction_profile=interaction_profile,
    )
    latency2 = round((time.perf_counter() - start) * 1000.0, 3)
    if not second_results:
        raise SeedError(f"Aucune recommandation en 2e salve pour {user_id}")
    overlap = {item["course_id"] for item in second_results} & set(consumed)
    if overlap:
        raise SeedError(
            f"Cours deja consomme reapparu dans les recommandations de {user_id}"
        )

    _insert_exposure(
        cursor, user_id, group_name, model_name, second_results,
        plan["wave2_at"], latency2, second_meta.get("cold_start", True),
        second_meta.get("strategy"),
    )
    _simulate_wave(cursor, plan, second_results, 2, plan["wave2_at"])
    conn.commit()

    return {
        "strategies": [first_meta.get("strategy"), second_meta.get("strategy")],
        "first_results": len(first_results),
        "second_results": len(second_results),
    }


def _write_excel(rows, excel_path, demo_db):
    import pandas as pd

    excel_path = Path(excel_path)
    excel_path.parent.mkdir(parents=True, exist_ok=True)
    columns = [
        "user_id", "first_name", "last_name", "email", "cohort", "group",
        "model", "model_label", "experiment_version", "account_type",
        "profil_thematique", "interets_fr", "login_identifier",
        "demo_password", "must_change_password",
    ]
    dataframe = pd.DataFrame(rows, columns=columns)
    info = pd.DataFrame([
        {"Information": "Environnement", "Valeur": "Base SQLite ISOLEE de demonstration"},
        {"Information": "Base", "Valeur": str(demo_db)},
        {"Information": "Comptes", "Valeur": "40 comptes DEMO (20 TN / 20 TA ; 10 A + 10 B par cohorte)"},
        {"Information": "Hypothese A/B", "Valeur": "Groupe A = Popularite (temoin) ; Groupe B = Hybride (MF + TF-IDF)"},
        {"Information": "Mot de passe", "Valeur": "Mot de passe demo identique pour les 40 comptes (colonne demo_password)"},
        {"Information": "Avertissement", "Valeur": "Donnees SIMULEES de demonstration : ne jamais les presenter comme des participants reels."},
        {"Information": "Confidentialite", "Valeur": "Fichier local confidentiel : ne pas diffuser ni versionner."},
    ])
    with pd.ExcelWriter(excel_path, engine="xlsxwriter") as writer:
        dataframe.to_excel(writer, sheet_name="Comptes demo 40", index=False)
        info.to_excel(writer, sheet_name="Avertissement", index=False)
        workbook = writer.book
        header_fmt = workbook.add_format({
            "bold": True, "bg_color": "#1F4E78", "font_color": "white",
        })
        warn_fmt = workbook.add_format({"bold": True, "font_color": "#9C0006"})
        for sheet_name, frame in (("Comptes demo 40", dataframe), ("Avertissement", info)):
            sheet = writer.sheets[sheet_name]
            for col_idx, col_name in enumerate(frame.columns):
                sheet.write(0, col_idx, col_name, header_fmt)
                width = max(14, min(48, int(frame[col_name].astype(str).str.len().max()) + 2))
                sheet.set_column(col_idx, col_idx, width)
            sheet.freeze_panes(1, 0)
        writer.sheets["Avertissement"].write(6, 1, info.iloc[5]["Valeur"], warn_fmt)
    return excel_path


def _seed_report(demo_db, source_db, excel_path, report_path, rows, plans, db_counts):
    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "seed_version": SEED_VERSION,
        "demo_only": True,
        "not_real_participants": True,
        "excluded_from_scientific_stats": True,
        "isolated_database": True,
        "database": str(Path(demo_db)),
        "source_database": str(Path(source_db)),
        "source_sha256": _sha256_file(source_db),
        "accounts": len(rows),
        "cohorts": dict(Counter(row["cohort"] for row in rows)),
        "groups": dict(Counter(row["group"] for row in rows)),
        "matrix": {
            f"{cohort}-{group}": sum(
                1 for row in rows
                if row["cohort"] == cohort and row["group"] == group
            )
            for cohort in ("TN", "TA") for group in ("A", "B")
        },
        "models": dict(Counter(row["model"] for row in rows)),
        "profiles_thematiques": dict(sorted(Counter(
            row["profil_thematique"] for row in rows
        ).items())),
        "engagement_distribution": dict(Counter(
            plan["engagement"] for plan in plans
        )),
        "account_type": "demo",
        "activation_period": {
            "start": _ts(min(plan["activation"] for plan in plans)),
            "end": _ts(max(plan["activation"] for plan in plans)),
        },
        "database_counts": db_counts,
        "credentials_file": str(Path(excel_path)),
        "password_policy": "Mot de passe demo identique pour les 40 comptes, present uniquement dans l'Excel confidentiel local.",
        "note": (
            "Donnees de DEMONSTRATION simulees dans une base isolee. "
            "Recommandations produites par le moteur reel ; comportements "
            "simules selon une regle identique pour A et B (aucun favoritisme). "
            "Jamais presentees comme observations de vrais participants."
        ),
    }
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def build_demo_database(source_db, demo_db, excel_path, report_path, password):
    source_db = Path(source_db).resolve()
    demo_db = Path(demo_db).resolve()
    if not source_db.exists():
        raise SeedError(f"Base source introuvable : {source_db}")
    if demo_db == PRODUCTION_DB.resolve() or demo_db == source_db:
        raise SeedError("La base de demonstration doit etre distincte de la production/source.")
    if demo_db.exists():
        raise SeedError(f"La base cible existe deja : {demo_db} (utiliser --rebuild).")

    accounts = _validate_prepared(source_db)
    plans = _build_account_plans(accounts)
    demo_db.parent.mkdir(parents=True, exist_ok=True)

    temp_db = demo_db.with_suffix(demo_db.suffix + ".tmp")
    if temp_db.exists():
        temp_db.unlink()

    src = _open_ro(source_db)
    dst = sqlite3.connect(temp_db)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    conn = sqlite3.connect(temp_db)
    conn.row_factory = sqlite3.Row
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SeedError(f"Integrite de la copie invalide : {integrity}")

        historical_ids = {
            row[0] for row in conn.execute(
                "SELECT user_id FROM students WHERE account_type = 'historical'"
            ).fetchall()
        }
        prepared_ids = [account["user_id"] for account in accounts]
        _cleanup_target_isolation(conn, prepared_ids, historical_ids)

        password_hash = hash_password(password)
        _prepare_demo_accounts(conn, plans, password_hash)
        conn.commit()

        # Le moteur et les helpers DB lisent desormais la base ISOLEE.
        db_module.DATABASE_PATH = demo_db
        # Les helpers ouvrent une connexion sur DATABASE_PATH ; on pointe donc
        # temporairement vers la copie de travail finalisee ci-dessous.
        # (La copie est deplacee apres fermeture ; on utilise donc le chemin final.)
    finally:
        conn.close()

    # Finalisation atomique de la copie avant les appels aux helpers DB.
    if demo_db.exists():
        demo_db.unlink()
    temp_db.replace(demo_db)
    db_module.DATABASE_PATH = demo_db

    conn = sqlite3.connect(demo_db)
    conn.row_factory = sqlite3.Row
    try:
        for plan in plans:
            _seed_account_plan(conn, plan)

        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise SeedError(f"Integrite SQLite apres seed invalide : {integrity}")

        counts = {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "users", "students", "student_themes", "ab_assignments",
                "recommendations", "feedback", "events", "feature_store",
            )
        }
        accounts_by_type = dict(conn.execute(
            "SELECT account_type, COUNT(*) FROM students GROUP BY 1"
        ).fetchall())
        events_by_type = dict(conn.execute(
            "SELECT event_type, COUNT(*) FROM events GROUP BY 1"
        ).fetchall())
        demo_ids = [plan["account"]["user_id"] for plan in plans]
        demo_events = conn.execute(
            f"SELECT event_type, COUNT(*) FROM events WHERE user_id IN "
            f"({','.join('?' for _ in demo_ids)}) GROUP BY 1",
            demo_ids,
        ).fetchall()
        demo_event_counts = {row[0]: row[1] for row in demo_events}
        group_counts = {
            "A_popularity": conn.execute(
                "SELECT COUNT(*) FROM ab_assignments WHERE group_name='A' AND model_name='popularity'"
            ).fetchone()[0],
            "B_hybrid": conn.execute(
                "SELECT COUNT(*) FROM ab_assignments WHERE group_name='B' AND model_name='hybrid'"
            ).fetchone()[0],
        }
        demo_matrix = {
            f"{row[0]}-{row[1]}": row[2]
            for row in conn.execute(
                "SELECT a.cohort, a.group_name, COUNT(*) FROM ab_assignments a "
                "JOIN students s ON s.user_id = a.user_id "
                "WHERE s.account_type='demo' GROUP BY 1,2"
            ).fetchall()
        }
        non_demo_non_historical_events = conn.execute(
            """
            SELECT COUNT(*) FROM events e
            LEFT JOIN students s ON s.user_id = e.user_id
            WHERE s.user_id IS NULL OR s.account_type NOT IN ('demo', 'historical')
            """
        ).fetchone()[0]
        if non_demo_non_historical_events != 0:
            raise SeedError("Evenements residuels hors demo/historique dans la base isolee.")

        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {SEED_TABLE} (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                seed_version TEXT NOT NULL,
                status TEXT NOT NULL,
                seeded_at TEXT NOT NULL,
                source_db TEXT,
                source_sha256 TEXT,
                accounts INTEGER NOT NULL,
                cohorts_json TEXT,
                groups_json TEXT,
                matrix_json TEXT,
                password_policy TEXT,
                note TEXT
            )
            """
        )
        conn.execute(
            f"""
            INSERT OR REPLACE INTO {SEED_TABLE}
            (id, seed_version, status, seeded_at, source_db, source_sha256,
             accounts, cohorts_json, groups_json, matrix_json,
             password_policy, note)
            VALUES (1, ?, 'complete', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                SEED_VERSION,
                datetime.now(timezone.utc).isoformat(),
                str(source_db),
                _sha256_file(source_db),
                len(plans),
                json.dumps(dict(Counter(account["cohort"] for account in accounts)), ensure_ascii=False),
                json.dumps(dict(Counter(account["group_name"] for account in accounts)), ensure_ascii=False),
                json.dumps({k: v for k, v in sorted(demo_matrix.items())}, ensure_ascii=False),
                "same demo password for the 40 isolated demo accounts; Excel only",
                "Donnees de demonstration simulees ; aucune conclusion scientifique.",
            ),
        )
        conn.commit()
    except Exception:
        conn.close()
        if demo_db.exists():
            failed = demo_db.with_suffix(demo_db.suffix + ".failed")
            try:
                demo_db.replace(failed)
            except OSError:
                pass
        raise

    # Rows Excel depuis les comptes reels de la base isolee.
    rows = []
    for plan in sorted(plans, key=lambda item: item["account"]["last_name"]):
        account = plan["account"]
        themes_fr = [THEME_CATALOG[theme] for theme in plan["themes"]]
        rows.append({
            "user_id": account["user_id"],
            "first_name": account["first_name"],
            "last_name": account["last_name"],
            "email": account["email"],
            "cohort": account["cohort"],
            "group": account["group_name"],
            "model": account["model_name"],
            "model_label": MODEL_LABELS.get(account["model_name"], account["model_name"]),
            "experiment_version": CURRENT_EXPERIMENT_VERSION,
            "account_type": "demo",
            "profil_thematique": plan["archetype"]["focus"],
            "interets_fr": " ; ".join(themes_fr),
            "login_identifier": account["user_id"],
            "demo_password": password,
            "must_change_password": 0,
        })

    excel_path = _write_excel(rows, excel_path, demo_db)
    conn.close()

    db_counts = {
        "counts": counts,
        "accounts_by_type": accounts_by_type,
        "events_by_type_all": events_by_type,
        "demo_events_by_type": demo_event_counts,
        "demo_ab_models": group_counts,
        "demo_matrix": demo_matrix,
    }
    report = _seed_report(demo_db, source_db, excel_path, report_path, rows, plans, db_counts)
    return report


def idempotent_check(demo_db, source_db, excel_path, report_path, password):
    state = _read_seed_state(demo_db)
    if not state or state.get("status") != "complete" or state.get("seed_version") != SEED_VERSION:
        return False

    conn = sqlite3.connect(demo_db)
    conn.row_factory = sqlite3.Row
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
        demo_count = conn.execute(
            "SELECT COUNT(*) FROM students WHERE account_type='demo'"
        ).fetchone()[0]
        matrix = {
            f"{row[0]}-{row[1]}": row[2]
            for row in conn.execute(
                "SELECT a.cohort, a.group_name, COUNT(*) FROM ab_assignments a "
                "JOIN students s ON s.user_id=a.user_id WHERE s.account_type='demo' "
                "GROUP BY 1,2"
            ).fetchall()
        }
        first_hash = conn.execute(
            "SELECT u.password_hash FROM users u JOIN students s ON s.user_id=u.user_id "
            "WHERE s.account_type='demo' LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()

    ok = (
        integrity == "ok"
        and demo_count == 40
        and matrix == {"TA-A": 10, "TA-B": 10, "TN-A": 10, "TN-B": 10}
        and verify_password(password, first_hash)
    )
    if not ok:
        return False

    accounts = _validate_prepared(source_db)
    rows = []
    plans = _build_account_plans(accounts)
    for plan in sorted(plans, key=lambda item: item["account"]["last_name"]):
        account = plan["account"]
        rows.append({
            "user_id": account["user_id"],
            "first_name": account["first_name"],
            "last_name": account["last_name"],
            "email": account["email"],
            "cohort": account["cohort"],
            "group": account["group_name"],
            "model": account["model_name"],
            "model_label": MODEL_LABELS.get(account["model_name"], account["model_name"]),
            "experiment_version": CURRENT_EXPERIMENT_VERSION,
            "account_type": "demo",
            "profil_thematique": plan["archetype"]["focus"],
            "interets_fr": " ; ".join(THEME_CATALOG[t] for t in plan["themes"]),
            "login_identifier": account["user_id"],
            "demo_password": password,
            "must_change_password": 0,
        })
    if not Path(excel_path).exists():
        _write_excel(rows, excel_path, demo_db)
    if not Path(report_path).exists():
        conn = sqlite3.connect(demo_db)
        try:
            counts = {
                table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in (
                    "users", "students", "student_themes", "ab_assignments",
                    "recommendations", "feedback", "events", "feature_store",
                )
            }
        finally:
            conn.close()
        _seed_report(demo_db, source_db, excel_path, report_path, rows, plans, {"counts": counts})
    return True


def main():
    parser = argparse.ArgumentParser(
        description=(
            "Seed isole de 40 comptes DEMO (20 TN / 20 TA, 10 A + 10 B par "
            "cohorte). Lecture seule par defaut."
        )
    )
    parser.add_argument("--apply", action="store_true", help="Applique reellement.")
    parser.add_argument("--rebuild", action="store_true", help="Sauvegarde puis reconstruit la base demo.")
    parser.add_argument("--rollback", action="store_true", help="Deplace la base/Excel/rapport demo dans backups/.")
    parser.add_argument("--source-db", default=str(PRODUCTION_DB), help="Base source (lecture seule).")
    parser.add_argument("--db", default=str(DEFAULT_DEMO_DB), help="Base SQLite ISOLEE cible.")
    parser.add_argument("--excel", default=str(DEFAULT_EXCEL), help="Excel confidentiel des comptes demo.")
    parser.add_argument("--report", default=str(DEFAULT_REPORT), help="Rapport JSON sans secret.")
    args = parser.parse_args()

    source_db = Path(args.source_db).resolve()
    demo_db = Path(args.db).resolve()
    excel_path = Path(args.excel).resolve()
    report_path = Path(args.report).resolve()
    password = _demo_password()

    if demo_db == PRODUCTION_DB.resolve():
        print("REFUS : la base de demonstration ne peut pas etre la base de production.")
        return 2

    if args.rollback:
        if not args.apply:
            print("DRY-RUN rollback : ajouter --apply pour deplacer la base/Excel/rapport demo.")
            print(f"Base demo : {demo_db}")
            return 0
        dest = _backup_existing_files(demo_db, excel_path, report_path, "demo_rollback")
        if dest is None:
            print("ROLLBACK : aucun fichier demo a deplacer.")
        else:
            print(f"ROLLBACK OK : fichiers deplaces dans {dest}")
        return 0

    accounts = _validate_prepared(source_db)
    _print_plan(source_db, demo_db, excel_path, report_path, accounts)

    if not args.apply:
        print("DRY-RUN : aucune ecriture (ajouter --apply).")
        return 0

    if demo_db.exists() and not args.rebuild:
        if idempotent_check(demo_db, source_db, excel_path, report_path, password):
            state = _read_seed_state(demo_db)
            print(
                "IDEMPOTENT : base demo deja seedee et conforme "
                f"({state.get('accounts')} comptes, {state.get('seed_version')}). "
                "Aucune ecriture."
            )
            return 0
        print(
            "ERREUR : base demo existante non conforme ou mot de passe different. "
            "Utiliser --apply --rebuild (sauvegarde automatique avant reconstruction)."
        )
        return 1

    if args.rebuild:
        dest = _backup_existing_files(demo_db, excel_path, report_path, "pre_demo_rebuild")
        if dest:
            print(f"Sauvegarde ancienne demo : {dest}")

    try:
        report = build_demo_database(
            source_db, demo_db, excel_path, report_path, password
        )
    except Exception as exc:
        print(f"ERREUR SEED : {exc}")
        return 1

    print("SEED DEMO 40 OK")
    print(f"Base isolee : {report['database']}")
    print(f"Comptes demo : {report['accounts']} ({report['cohorts']}, {report['groups']})")
    print(f"Matrice : {report['matrix']}")
    print(f"Excel confidentiel : {report['credentials_file']}")
    print(f"Rapport sans secret : {report_path}")
    print("Rappel : donnees de DEMONSTRATION uniquement, jamais presentees comme reelles.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
