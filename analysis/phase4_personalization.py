"""Phase 4 - Personnalisation progressive des comptes STU_ + XAI.

Verifie, sur une COPIE isolee de la base (aucune ecriture en production) :

Partie A - Logique de recommandation (service direct, sans HTTP) :
  A1. Deux etudiants avec des themes differents recoivent des
      recommandations differentes.
  A2. Un meme etudiant voit ses recommandations EVOLUER apres interaction
      (passage tfidf_themes -> mf_foldin_tfidf via fold-in MF).
  A3. Explicabilite (XAI) presente, fondee sur des signaux reels.
  A4. Preferences negatives prises en compte.

Partie B - Integration API (TestClient, base isolee) :
  B1. /recommend expose la strategie et les explications.
  B2. La strategie evolue apres l'enregistrement d'evenements reels.

Sortie : analysis/phase4_personalization_results.json
"""

import json
import shutil
import sys
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
ISOLATED_DB = BASE_DIR / "analysis" / "_phase4_isolated.db"
RESULTS_PATH = BASE_DIR / "analysis" / "phase4_personalization_results.json"


def jaccard(a, b):
    a, b = set(a), set(b)
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


def main():

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    from app.services.recommender import recommender as R

    # ------------------------------------------------------------------
    # Selection de disciplines reelles (issues des metadonnees des cours)
    # ------------------------------------------------------------------
    discipline_courses = defaultdict(list)

    for course_id, idx in R.course_to_idx.items():
        field = R.metadata.get(course_id, {}).get("field")
        if isinstance(field, str) and field:
            for discipline in {f.strip() for f in field.split("|")}:
                discipline_courses[discipline].append(course_id)

    rich = {
        d: courses
        for d, courses in discipline_courses.items()
        if len(courses) >= 8
    }

    theme_a = "计算机科学与技术"   # Informatique (theme d'onboarding valide)
    theme_b = "数学"               # Mathematiques

    # Discipline distincte pour les interactions (evolution du profil).
    interaction_discipline = None
    for d in sorted(rich, key=lambda k: -len(rich[k])):
        if d not in (theme_a, theme_b):
            interaction_discipline = d
            break

    interaction_courses = rich[interaction_discipline][:8]

    def discipline_fraction(items, discipline):
        if not items:
            return 0.0
        hits = 0
        for item in items:
            field = R.metadata.get(item["course_id"], {}).get("field")
            if isinstance(field, str) and discipline in {
                f.strip() for f in field.split("|")
            }:
                hits += 1
        return round(hits / len(items), 4)

    results = {
        "config": {
            "theme_a": theme_a,
            "theme_b": theme_b,
            "interaction_discipline": interaction_discipline,
            "n_interaction_courses": len(interaction_courses),
        }
    }

    # ------------------------------------------------------------------
    # A1. Themes differents -> recommandations differentes
    # ------------------------------------------------------------------
    recs_a, meta_a = R.recommend_with_meta(
        user_id="STU_profileA", model_name="hybrid", top_k=10,
        themes=[theme_a],
    )
    recs_b, meta_b = R.recommend_with_meta(
        user_id="STU_profileB", model_name="hybrid", top_k=10,
        themes=[theme_b],
    )

    ids_a = [c["course_id"] for c in recs_a]
    ids_b = [c["course_id"] for c in recs_b]

    results["A1_different_themes_different_recs"] = {
        "strategy_a": meta_a["strategy"],
        "strategy_b": meta_b["strategy"],
        "overlap_jaccard": round(jaccard(ids_a, ids_b), 4),
        "distinct": jaccard(ids_a, ids_b) < 1.0,
    }

    # ------------------------------------------------------------------
    # A2. Evolution apres interactions (fold-in MF)
    # ------------------------------------------------------------------
    student = "STU_evolve"
    before, meta_before = R.recommend_with_meta(
        user_id=student, model_name="hybrid", top_k=10, themes=[theme_a],
    )
    ids_before = [c["course_id"] for c in before]

    profile = {
        "positive_items": {cid: 3.0 for cid in interaction_courses},
        "negative_items": set(),
    }
    after, meta_after = R.recommend_with_meta(
        user_id=student, model_name="hybrid", top_k=10, themes=[theme_a],
        interaction_profile=profile,
    )
    ids_after = [c["course_id"] for c in after]

    results["A2_recs_evolve_after_interactions"] = {
        "strategy_before": meta_before["strategy"],
        "strategy_after": meta_after["strategy"],
        "overlap_jaccard": round(jaccard(ids_before, ids_after), 4),
        "changed": ids_before != ids_after,
        "discipline_fraction_before": discipline_fraction(
            before, interaction_discipline
        ),
        "discipline_fraction_after": discipline_fraction(
            after, interaction_discipline
        ),
        "strategy_is_foldin": meta_after["strategy"].startswith("mf_foldin"),
    }

    # ------------------------------------------------------------------
    # A3. Explicabilite (XAI)
    # ------------------------------------------------------------------
    all_have_reasons = all(
        course.get("explanations") for course in after
    )
    reason_types = sorted({
        reason["type"]
        for course in after
        for reason in course.get("explanations", [])
    })
    example = [
        {"course_id": c["course_id"], "explanations": c["explanations"]}
        for c in after[:3]
    ]

    results["A3_xai"] = {
        "all_have_explanations": all_have_reasons,
        "reason_types": reason_types,
        "example": example,
    }

    # ------------------------------------------------------------------
    # A4. Preferences negatives
    # ------------------------------------------------------------------
    # Scenario realiste : les cours mal notes sont aussi des cours CONSOMMES
    # (donc exclus) ; la penalite negative s'applique aux cours SIMILAIRES.
    disliked = interaction_courses[:3]
    exclude = set(disliked)

    profile_pos = {
        "positive_items": {cid: 3.0 for cid in interaction_courses},
        "negative_items": set(),
    }
    profile_neg = {
        "positive_items": {cid: 3.0 for cid in interaction_courses},
        "negative_items": set(disliked),
    }

    recs_pos, _ = R.recommend_with_meta(
        user_id=student, model_name="hybrid", top_k=10, themes=[theme_a],
        interaction_profile=profile_pos, exclude_course_ids=exclude,
    )
    recs_neg, meta_neg = R.recommend_with_meta(
        user_id=student, model_name="hybrid", top_k=10, themes=[theme_a],
        interaction_profile=profile_neg, exclude_course_ids=exclude,
    )

    ids_pos = [c["course_id"] for c in recs_pos]
    ids_neg = [c["course_id"] for c in recs_neg]

    results["A4_negative_preferences"] = {
        "n_negative_interactions": meta_neg["n_negative_interactions"],
        "disliked_excluded": all(cid not in ids_neg for cid in disliked),
        "ranking_changed_by_penalty": ids_pos != ids_neg,
        "overlap_jaccard_pos_vs_neg": round(jaccard(ids_pos, ids_neg), 4),
    }

    # ------------------------------------------------------------------
    # B. Integration API (base isolee)
    # ------------------------------------------------------------------
    shutil.copy2(PROD_DB, ISOLATED_DB)

    import app.database.db as db_module
    db_module.DATABASE_PATH = ISOLATED_DB

    from app.main import app
    from app.security import start_session, hash_password
    from starlette.testclient import TestClient

    student_id = "STU_apitest0001"
    db_module.create_user(student_id, hash_password("x"), role="student")
    db_module.set_student_themes(student_id, [theme_a])
    db_module.save_assignment(student_id, "B", "hybrid")
    token = start_session(student_id, "student")
    headers = {"Authorization": f"Bearer {token}"}

    api = {}

    with TestClient(app, raise_server_exceptions=False) as client:

        r1 = client.get(f"/recommend/{student_id}?top_k=10", headers=headers)
        body1 = r1.json()
        api["before"] = {
            "status_code": r1.status_code,
            "strategy": body1.get("strategy"),
            "cold_start": body1.get("cold_start"),
            "n_positive_interactions": body1.get("n_positive_interactions"),
            "first_has_explanations": bool(
                body1.get("recommendations", [{}])[0].get("explanations")
            ),
        }

        # Enregistrer une completion reelle sur un cours de l'espace MF.
        target = interaction_courses[0]
        r_event = client.post(
            "/events",
            headers=headers,
            json={
                "user_id": student_id,
                "course_id": target,
                "event_type": "completion",
                "value": 1,
            },
        )
        api["event_status"] = r_event.status_code

        r2 = client.get(f"/recommend/{student_id}?top_k=10", headers=headers)
        body2 = r2.json()
        api["after"] = {
            "status_code": r2.status_code,
            "strategy": body2.get("strategy"),
            "n_positive_interactions": body2.get("n_positive_interactions"),
            "first_has_explanations": bool(
                body2.get("recommendations", [{}])[0].get("explanations")
            ),
        }

    results["B_api_integration"] = api

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    print(json.dumps(results, indent=2, ensure_ascii=False))

    # Nettoyage de la base isolee de test.
    if ISOLATED_DB.exists():
        ISOLATED_DB.unlink()


if __name__ == "__main__":
    main()
