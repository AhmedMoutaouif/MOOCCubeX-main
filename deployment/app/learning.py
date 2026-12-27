"""Parcours, quiz thématique et indicateurs. Aucun identifiant dans les agrégats."""
from collections import defaultdict
from contextlib import closing
from statistics import mean
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.database.db import get_connection, get_real_participant_ids
from app.security import require_admin, require_student

router = APIRouter()
TOPIC = "Mathématiques · probabilités et moyennes"
QUESTIONS = [
    ("Un dé équilibré à six faces donne un nombre pair avec quelle probabilité ?",
     ["1/6", "1/2", "2/3"], 1, "Les trois faces 2, 4 et 6 sont paires sur six issues équiprobables."),
    ("Quelle est la moyenne de 4, 6 et 11 ?", ["7", "6", "8"], 0, "La somme vaut 21. On divise par trois."),
    ("Deux lancers indépendants d’une pièce équilibrée donnent deux piles avec quelle probabilité ?",
     ["1/2", "1/3", "1/4"], 2, "Le produit des probabilités vaut 1/2 × 1/2 = 1/4."),
]


def migrate(cursor):
    cursor.execute("""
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
            """)
    cursor.execute("""CREATE TABLE IF NOT EXISTS pipeline_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
        report TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS recent_sequence (
        user_id TEXT NOT NULL, pos INTEGER NOT NULL, course_id TEXT NOT NULL,
        event_type TEXT NOT NULL, version INTEGER NOT NULL,
        PRIMARY KEY(user_id,pos))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS quiz_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL,
        request_id TEXT NOT NULL, topic TEXT NOT NULL, score INTEGER NOT NULL,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id,request_id))""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS course_completions (
        user_id TEXT NOT NULL, course_id TEXT NOT NULL, PRIMARY KEY(user_id,course_id))""")
    cursor.execute("""INSERT INTO course_completions SELECT DISTINCT user_id,course_id
        FROM events WHERE event_type='completion' AND course_id IS NOT NULL AND user_id IS NOT NULL
        ON CONFLICT DO NOTHING""")


class Answers(BaseModel):
    request_id: UUID
    answers: list[int]


@router.get("/learning/quiz")
def quiz(user=Depends(require_student)):
    with closing(get_connection()) as conn:
        attempts = conn.execute("""SELECT score,created_at FROM quiz_attempts
            WHERE user_id=? AND topic=? ORDER BY id""", (user["user_id"], TOPIC))
        return dict(topic=TOPIC, questions=[dict(label=q, choices=c) for q,c,_,_ in QUESTIONS],
                    history=[dict(r) for r in attempts.fetchall()])


@router.post("/learning/quiz")
def grade(payload: Answers, user=Depends(require_student)):
    if len(payload.answers) != len(QUESTIONS) or any(i not in range(3) for i in payload.answers):
        raise HTTPException(422, "Réponses incomplètes")
    correct = [i == q[2] for i,q in zip(payload.answers, QUESTIONS)]
    score = round(100 * sum(correct) / len(correct))
    with closing(get_connection()) as conn:
        result = conn.execute("""INSERT INTO quiz_attempts(user_id,request_id,topic,score)
            VALUES (?,?,?,?) ON CONFLICT DO NOTHING""",
            (user["user_id"], str(payload.request_id), TOPIC, score))
        if not result.rowcount:
            raise HTTPException(409, "Tentative déjà enregistrée")
        conn.commit()
    return dict(score=score, corrections=[dict(correct=ok, explanation=q[3])
                for ok,q in zip(correct, QUESTIONS)])


def stats(people, scores, ratings, finished):
    series = [scores[u] for u in people if scores[u]]
    latest = [s[-1] for s in series]
    gains = [s[-1]-s[0] for s in series if len(s)>1]
    def avg(values):
        return round(mean(values), 3) if values else None
    return dict(participants=len(people), essais=sum(map(len,series)), évalués=len(series),
                score_final=avg(latest), réussite=avg([int(x>=60) for x in latest]),
                progression_points=avg(gains), répétés=len(gains),
                note=avg([mean(ratings[u]) for u in people if ratings[u]]),
                avec_note=sum(bool(ratings[u]) for u in people),
                complétion=avg([int(u in finished) for u in people]))


@router.get("/admin/learning")
def learning(user=Depends(require_admin)):
    from app.services.recommender import recommender
    ids = set(get_real_participant_ids())
    distribution = defaultdict(lambda: {"TN":0, "TA":0})
    seen_catalog = {}
    totals = {"TN":0, "TA":0}
    scores, ratings = defaultdict(list), defaultdict(list)
    groups = {"Ensemble":ids, "TN":set(), "TA":set(), "A":set(), "B":set(),
              "Avec complétion":set(), "Sans complétion":set()}
    with closing(get_connection()) as conn:
        for r in conn.execute("SELECT user_id,score FROM quiz_attempts WHERE topic=? ORDER BY id",(TOPIC,)):
            if r["user_id"] in ids:
                scores[r["user_id"]].append(r["score"])
        for r in conn.execute("SELECT user_id,rating FROM feedback"):
            if r["user_id"] in ids:
                ratings[r["user_id"]].append(r["rating"])
        exposures=conn.execute("""SELECT s.cohort,e.course_id,COUNT(*) AS n
            FROM events e JOIN students s ON s.user_id=e.user_id
            JOIN users u ON u.user_id=e.user_id
            WHERE e.event_type='recommendation_exposure' AND s.account_type='real'
            AND s.consent=1 AND s.cohort IN ('TN','TA') AND u.is_demo=0 AND u.role='student'
            GROUP BY s.cohort,e.course_id""")
        for row in exposures:
            cid=row["course_id"]
            if cid not in seen_catalog:
                seen_catalog[cid]=recommender._build_recommendation(cid,0)
            card=seen_catalog[cid]
            cohort=row["cohort"]
            totals[cohort]+=row["n"]
            for category in ["Langue estimée · "+card["content_language"],
                             "Domaine · "+next(iter(card["m2_sie_domains"]),"Indéterminé")]:
                distribution[category][cohort]+=row["n"]
        finished = {r["user_id"] for r in conn.execute("SELECT DISTINCT user_id FROM course_completions")}
        for r in conn.execute("""SELECT s.user_id,s.cohort,a.group_name FROM students s
                                LEFT JOIN ab_assignments a ON a.user_id=s.user_id"""):
            if r["user_id"] in ids:
                for key in (r["cohort"],r["group_name"]):
                    if key in ("TN","TA","A","B"):
                        groups[key].add(r["user_id"])
    groups["Avec complétion"] = ids & finished
    groups["Sans complétion"] = ids - finished
    result = {k:stats(v,scores,ratings,finished) for k,v in groups.items()}
    def gap(key):
        a,b = result["TN"][key],result["TA"][key]
        return round(a-b,3) if None not in (a,b) else None
    exposure=[]
    for category,counts in sorted(distribution.items()):
        parts={g:counts[g]/totals[g] if totals[g] else None for g in totals}
        diff=parts["TN"]-parts["TA"] if all(totals.values()) else None
        exposure.append(dict(indicateur=category,**parts,ecart=diff))
    return dict(groups=result,exposure=exposure,totals=totals, parity=gap("complétion"), satisfaction=gap("note"))



def last_run(kind, conn=None):
    if conn is None:
        with closing(get_connection()) as db:
            return last_run(kind,db)
    import json
    row=conn.execute("SELECT report FROM pipeline_runs WHERE kind=? ORDER BY id DESC LIMIT 1",
                     (kind,)).fetchone()
    return json.loads(row["report"]) if row else {"status":"jamais_execute"}
