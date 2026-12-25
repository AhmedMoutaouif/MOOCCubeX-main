"""P7 - Verification de la pertinence pedagogique et linguistique M2 SIE.

Le script ne touche JAMAIS la base de production : toute la partie API est
executee sur une base SQLite temporaire (chemins rediriges avant import de
l'application) et l'empreinte de la base de production est verifiee avant/apres.

Controles :
  1. Audit du perimetre a partir des SEULES metadonnees reelles (titre
     original + translations FR existantes) ; aucune metadonnee inventee ;
     couverture honnete des 12 domaines (dont Learning Analytics = 0 cours reel).
  2. Filtre d'eligibilite effectif pour TOUS les modeles (popularite, hybride,
     personnalise), profils cold-start / fold-in / warm, lambda 1.0 et 0.5 :
     100 % des cours servis sont eligibles, en chinois (zh), avec titre
     original conserve et traduction francaise.
  3. Avant / apres : taux de pertinence M2 SIE (part des cours servis dans le
     perimetre reel) avant et apres application du filtre, pour les deux
     groupes A (popularite) et B (hybride).
  4. Integration API (base isolee) : reponses /recommend des groupes A et B,
     filtre identique, journalisation des expositions, endpoint admin
     /admin/pedagogy-audit (403 pour un etudiant, 200 pour l'admin).
  5. Base de production inchangee (empreinte SHA-256 identique avant/apres).

Sortie : analysis/phase7_pedagogical_relevance_results.json ; code retour 1
si un controle echoue.
"""

import csv
import hashlib
import json
import os
import re
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE_DIR / "deployment"))

RESULTS_PATH = BASE_DIR / "analysis" / "phase7_pedagogical_relevance_results.json"
PROD_DB = BASE_DIR / "deployment" / "app" / "database" / "recommendations.db"
METADATA_CSV = BASE_DIR / "course_metadata_light(1).csv"
GENERATED_CSV = BASE_DIR / "data" / "processed" / "course_names_fr.csv"

EXPECTED_DOMAIN_LABELS = [
    "Intelligence artificielle",
    "Machine Learning",
    "Deep Learning",
    "Data Science",
    "Python",
    "Systemes de recommandation",
    "Learning Analytics",
    "Traitement du langage naturel (NLP)",
    "Technologies educatives",
    "Bases de donnees",
    "Blockchain",
    "Mathematiques et statistiques",
]

_CJK = re.compile(r"[\u4e00-\u9fff]")


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_real_sources():
    with open(METADATA_CSV, encoding="utf-8-sig", newline="") as handle:
        metadata = {
            row["course_id"]: row for row in csv.DictReader(handle)
        }
    with open(GENERATED_CSV, encoding="utf-8-sig", newline="") as handle:
        translations = {
            row["course_id"]: row["name_fr"]
            for row in csv.DictReader(handle)
        }
    return metadata, translations


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    prod_hash_before = _sha256(PROD_DB)

    tmpdir = Path(tempfile.mkdtemp(prefix="phase7_pedagogy_"))
    iso_db = tmpdir / "phase7_isolated.db"
    pw_file = tmpdir / "admin_password.tmp"

    import app.database.db as db

    db.DATABASE_PATH = iso_db
    db.ADMIN_PASSWORD_FILE = pw_file
    os.environ.pop(db.ADMIN_PASSWORD_ENV_VAR, None)

    from app.security import hash_password, start_session
    from app.services.experiment import save_assignment
    from app.services import pedagogy
    from app.services.recommender import (
        recommender as R,
        MODEL_POPULARITY,
        MODEL_HYBRID,
        MODEL_PERSONALIZED,
    )
    from app.themes import THEME_CATALOG

    # L'import de app.main execute init_db() sur la base ISOLEE.
    from app.main import app
    from starlette.testclient import TestClient

    checks = []

    def check(name, condition, detail=None):
        ok = bool(condition)
        checks.append({"name": name, "ok": ok, "detail": detail})
        suffix = f" -> {detail}" if detail is not None else ""
        print(f"[{'OK' if ok else 'FAIL'}] {name}{suffix}")
        return ok

    results = {
        "phase": "P7",
        "objective": (
            "Pertinence pedagogique et linguistique M2 SIE, identique groupes A/B"
        ),
        "patterns": {},
    }

    # ==============================================================
    # 1. AUDIT DU PERIMETRE A PARTIR DES METADONNEES REELLES
    # ==============================================================

    audit = R.get_pedagogy_audit()
    results["audit"] = audit

    csv_metadata, csv_translations = _load_real_sources()

    # Verification INDEPENDANTE (sans passer par le service) :
    # eligibilite = mot-cle dans le titre original + titre chinois + traduction FR.
    independent_domains = {}
    independent_eligible = {}

    for course_id, row in csv_metadata.items():
        name = row.get("name") or ""
        text = name.lower()
        domains = [
            domain["key"]
            for domain in pedagogy.TARGET_DOMAINS
            if any(keyword.lower() in text for keyword in domain["keywords"])
        ]
        if not domains:
            continue
        independent_domains[course_id] = domains
        if not _CJK.search(name):
            continue
        if not (csv_translations.get(course_id) or "").strip():
            continue
        independent_eligible[course_id] = domains

    audit_labels = [row["label"] for row in audit["domains"]]

    check(
        "12 domaines cibles M2 SIE presents",
        audit_labels == EXPECTED_DOMAIN_LABELS,
        detail=f"{len(audit_labels)} domaines",
    )
    check(
        "Eligibilite calculee = reconstruction independante sur CSV reels",
        set(R.eligible_course_ids) == set(independent_eligible.keys())
        and len(R.eligible_course_ids) == len(independent_eligible),
        detail=(
            f"service={len(R.eligible_course_ids)}, "
            f"independant={len(independent_eligible)}"
        ),
    )
    check(
        "Aucune metadonnee inventee (cours eligibles tous presents au catalogue)",
        all(cid in csv_metadata for cid in R.eligible_course_ids),
        detail=f"{len(R.eligible_course_ids)} cours verifies",
    )
    check(
        "Titres reels conserves (original + traduction FR identiques aux CSV)",
        all(
            R.metadata[cid]["name"] == csv_metadata[cid]["name"]
            and R.course_names_fr[cid] == csv_translations[cid]
            for cid in R.eligible_course_ids
        ),
        detail="comparaison champ a champ",
    )
    check(
        "Tous les cours eligibles ont un titre original chinois + traduction FR",
        all(
            _CJK.search(R.metadata[cid]["name"])
            and R.course_names_fr.get(cid)
            for cid in R.eligible_course_ids
        ),
        detail=(
            f"zh 100%, traduction manquante="
            f"{audit['excluded']['traduction_fr_manquante']}"
        ),
    )
    check(
        "Exclusions coherentes (somme = catalogue - eligibles)",
        audit["n_excluded_courses"]
        == audit["catalog_size"] - audit["n_eligible_courses"]
        and sum(audit["excluded"].values()) == audit["n_excluded_courses"],
        detail=str(audit["excluded"]),
    )
    check(
        "Titre non chinois exclus par la regle linguistique (non inventes)",
        audit["excluded"]["langue_non_determinee"] >= 1
        and audit["excluded"]["langue_non_determinee"]
        == sum(
            1
            for cid, domains in independent_domains.items()
            if cid not in independent_eligible
            and not _CJK.search(csv_metadata[cid].get("name") or "")
        ),
        detail=(
            f"{audit['excluded']['langue_non_determinee']} titres non chinois "
            "dans le perimetre"
        ),
    )

    zero_domains = [
        row["label"] for row in audit["domains"] if row["n_catalog_courses"] == 0
    ]
    check(
        "Couverture honnete : domaines sans cours reel signales (aucune invention)",
        zero_domains == ["Learning Analytics"],
        detail=f"domaines a 0 cours reel : {zero_domains}",
    )
    check(
        "Compteurs par domaine coherents avec les CSV reels",
        all(
            row["n_catalog_courses"]
            == sum(
                1
                for domains in independent_domains.values()
                if row["key"] in domains
            )
            and row["n_eligible_courses"]
            == sum(
                1
                for domains in independent_eligible.values()
                if row["key"] in domains
            )
            and row["n_rankable_courses"] <= row["n_eligible_courses"]
            for row in audit["domains"]
        ),
        detail=f"eligibles={audit['n_eligible_courses']}, "
               f"classables={audit['n_eligible_rankable_courses']}",
    )
    check(
        "Regle identique annoncee pour les groupes A et B",
        audit["applies_to_groups"] == ["A", "B"]
        and audit["no_invented_metadata"] is True,
        detail=audit["linguistic_rule"],
    )

    # ==============================================================
    # 2. FILTRE EFFECTIF POUR TOUS LES MODELES / PROFILS
    # ==============================================================

    def validate_items(items, label):
        problems = []

        if len(items) != len({c["course_id"] for c in items}):
            problems.append(f"{label}: doublons")

        for course in items:
            cid = course["course_id"]

            if cid not in R.eligible_course_ids:
                problems.append(f"{label}: {cid} hors perimetre")

            if course.get("content_language") != "zh":
                problems.append(f"{label}: {cid} langue={course.get('content_language')}")

            if not course.get("name_original"):
                problems.append(f"{label}: {cid} sans titre original")

            if not course.get("title_translated"):
                problems.append(f"{label}: {cid} sans traduction FR")

            expected_fr = csv_translations.get(cid)
            if course.get("name") != expected_fr:
                problems.append(f"{label}: {cid} titre FR divergent")

            if course.get("name_original") != csv_metadata[cid]["name"]:
                problems.append(f"{label}: {cid} titre original divergent")

            if not course.get("m2_sie_domains"):
                problems.append(f"{label}: {cid} sans domaine M2 SIE")

            if not (csv_translations.get(cid) or "").strip():
                problems.append(f"{label}: {cid} traduction CSV absente")

        return problems

    cold_profiles = [
        {"user_id": "STU_p7_sie1", "themes": ["计算机科学与技术", "数学", "教育学"]},
        {"user_id": "STU_p7_sie2", "themes": ["数学", "计算机科学与技术", "心理学"]},
        {"user_id": "STU_p7_sie3", "themes": ["教育学", "心理学", "外国语言文学"]},
        {"user_id": "STU_p7_sie4", "themes": ["数学", "物理学"]},
        {"user_id": "STU_p7_empty", "themes": []},
    ]

    warm_users = [
        user_id
        for user_id in sorted(R.known_users)
        if R.user_history.get(user_id)
    ][:3]

    warm_profiles = [
        {"user_id": user_id, "themes": ["计算机科学与技术", "数学"]}
        for user_id in warm_users
    ]

    # Profil fold-in : interactions reelles simulees sur 2 cours eligibles
    foldin_courses = [
        cid
        for cid in sorted(R.eligible_course_ids)
        if cid in R.course_to_idx
        and "python" in (independent_eligible.get(cid) or [])
    ][:2]

    foldin_profile = {
        "user_id": "STU_p7_foldin",
        "themes": ["计算机科学与技术"],
        "interaction_profile": {
            "positive_items": {cid: 3.0 for cid in foldin_courses},
            "negative_items": set(),
        },
    }

    all_profiles = (
        [(p, "cold") for p in cold_profiles]
        + [(p, "warm") for p in warm_profiles]
        + [(foldin_profile, "foldin")]
    )

    filter_matrix = []
    all_problems = []
    total_items_checked = 0

    for model_name in (MODEL_POPULARITY, MODEL_HYBRID, MODEL_PERSONALIZED):
        for profile, kind in all_profiles:
            for lambda_param in (1.0, 0.5):
                items, meta = R.recommend_with_meta(
                    user_id=profile["user_id"],
                    model_name=model_name,
                    top_k=10,
                    lambda_param=lambda_param,
                    themes=profile.get("themes"),
                    interaction_profile=profile.get("interaction_profile"),
                )
                label = (
                    f"{model_name}/{kind}/{profile['user_id']}/lambda={lambda_param}"
                )
                problems = validate_items(items, label)
                if len(items) != 10:
                    problems.append(f"{label}: seulement {len(items)} cours")
                if lambda_param < 1.0:
                    # MMR : le vivier de candidats ne doit contenir que
                    # des cours eligibles (verifie via les resultats).
                    pass
                if not (
                    meta.get("pedagogical_filter", {}).get("applied") is True
                    and meta["pedagogical_filter"].get("applies_to_groups")
                    == ["A", "B"]
                    and meta["pedagogical_filter"].get("eligible_catalog_size")
                    == audit["n_eligible_courses"]
                ):
                    problems.append(f"{label}: meta pedagogical_filter invalide")

                all_problems.extend(problems)
                total_items_checked += len(items)
                filter_matrix.append({
                    "model": model_name,
                    "kind": kind,
                    "user_id": profile["user_id"],
                    "lambda": lambda_param,
                    "strategy": meta.get("strategy"),
                    "n_items": len(items),
                    "n_ineligible": sum(
                        1 for c in items if c["course_id"] not in R.eligible_course_ids
                    ),
                    "ok": not problems,
                })

    check(
        "Tous modeles / profils / lambda : 100% des cours servis sont eligibles",
        not all_problems,
        detail=(
            f"{len(filter_matrix)} scenarios, {total_items_checked} cours "
            f"verifies, problemes={len(all_problems)}"
        )
        if not all_problems
        else "; ".join(all_problems[:5]),
    )

    # Exclusion des cours deja consultes (filtre conserve)
    first_recs, _ = R.recommend_with_meta(
        user_id="STU_p7_excl",
        model_name=MODEL_HYBRID,
        top_k=10,
        themes=["计算机科学与技术", "数学"],
    )
    excluded_id = first_recs[0]["course_id"]
    after_excl, _ = R.recommend_with_meta(
        user_id="STU_p7_excl",
        model_name=MODEL_HYBRID,
        top_k=10,
        themes=["计算机科学与技术", "数学"],
        exclude_course_ids={excluded_id},
    )
    check(
        "Exclusion des cours deja consultes conservee avec le filtre",
        excluded_id not in {c["course_id"] for c in after_excl}
        and len(after_excl) == 10
        and all(c["course_id"] in R.eligible_course_ids for c in after_excl),
        detail=f"cours exclu {excluded_id} absent des 10 recommandations",
    )

    results["functional_filter"] = {
        "n_scenarios": len(filter_matrix),
        "n_recommendations_checked": total_items_checked,
        "n_problems": len(all_problems),
        "models": [MODEL_POPULARITY, MODEL_HYBRID, MODEL_PERSONALIZED],
        "profiles": {
            "cold": len(cold_profiles),
            "warm": len(warm_profiles),
            "foldin": 1,
        },
        "all_ok": not all_problems,
    }

    # ==============================================================
    # 3. AVANT / APRES : PERTINENCE M2 SIE DES RECOMMANDATIONS
    # ==============================================================

    # Reconstruction exacte de l'ancien comportement (avant P7) : aucun
    # filtrage d'eligibilite, profils de contenu thematiques complets.
    legacy_rows = {}

    for course_id, idx in R.course_to_idx.items():
        row = R.content_row_of.get(idx)
        if row is None:
            continue
        field = R.metadata.get(course_id, {}).get("field")
        if not isinstance(field, str) or not field:
            continue
        for discipline in {f.strip() for f in field.split("|")}:
            legacy_rows.setdefault(discipline, []).append(row)

    eligible_ids = set(R.eligible_course_ids)
    original_rows = R.discipline_content_rows
    original_rankable = R.eligible_rankable_ids

    def relevance_rate(items):
        if not items:
            return 0.0
        return round(
            sum(1 for c in items if c["course_id"] in eligible_ids)
            / len(items),
            4,
        )

    comparison_profiles = cold_profiles[:4] + warm_profiles

    before_after = []
    try:
        # --- AVANT (comportement pre-P7, sans filtre) ---
        R.eligible_course_ids = set(R.metadata.keys())
        R.discipline_content_rows = legacy_rows
        R.eligible_rankable_ids = set(R.course_to_idx.keys())

        before_results = {}

        for profile, kind in [(p, "cold") for p in cold_profiles[:4]] + [
            (p, "warm") for p in warm_profiles
        ]:
            for group, model_name in (("A", MODEL_POPULARITY), ("B", MODEL_HYBRID)):
                items, meta = R.recommend_with_meta(
                    user_id=profile["user_id"],
                    model_name=model_name,
                    top_k=10,
                    themes=profile.get("themes"),
                )
                before_results[(profile["user_id"], group)] = {
                    "rate": relevance_rate(items),
                    "items": [c["course_id"] for c in items],
                    "strategy": meta.get("strategy"),
                }
    finally:
        # --- Restauration du perimetre P7 ---
        R.eligible_course_ids = eligible_ids
        R.discipline_content_rows = original_rows
        R.eligible_rankable_ids = original_rankable

    # --- APRES (perimetre P7 en place) ---
    before_rates = {"A": [], "B": []}
    after_rates = {"A": [], "B": []}
    served_after = set()

    for profile, kind in [(p, "cold") for p in cold_profiles[:4]] + [
        (p, "warm") for p in warm_profiles
    ]:
        for group, model_name in (("A", MODEL_POPULARITY), ("B", MODEL_HYBRID)):
            items, meta = R.recommend_with_meta(
                user_id=profile["user_id"],
                model_name=model_name,
                top_k=10,
                themes=profile.get("themes"),
            )
            after_rate = relevance_rate(items)
            after_rates[group].append(after_rate)
            before_rates[group].append(
                before_results[(profile["user_id"], group)]["rate"]
            )
            served_after.update(c["course_id"] for c in items)
            before_after.append({
                "user_id": profile["user_id"],
                "kind": kind,
                "group": group,
                "model": model_name,
                "before_rate": before_results[(profile["user_id"], group)]["rate"],
                "after_rate": after_rate,
                "before_strategy": before_results[
                    (profile["user_id"], group)
                ]["strategy"],
                "after_strategy": meta.get("strategy"),
            })

    mean_before = {
        group: round(sum(values) / len(values), 4)
        for group, values in before_rates.items()
    }
    mean_after = {
        group: round(sum(values) / len(values), 4)
        for group, values in after_rates.items()
    }

    check(
        "Avant P7 : pertinence M2 SIE insuffisante (cours hors perimetre servis)",
        mean_before["A"] < 1.0 and mean_before["B"] < 1.0,
        detail=f"moyenne A={mean_before['A']}, B={mean_before['B']}",
    )
    check(
        "Apres P7 : taux de pertinence M2 SIE = 100% pour A et B",
        mean_after["A"] == 1.0 and mean_after["B"] == 1.0,
        detail=f"moyenne A={mean_after['A']}, B={mean_after['B']}",
    )
    check(
        "Amelioration effective de la pertinence (avant < apres) pour A et B",
        mean_before["A"] < mean_after["A"]
        and mean_before["B"] < mean_after["B"],
        detail=(
            f"A: {mean_before['A']} -> {mean_after['A']} ; "
            f"B: {mean_before['B']} -> {mean_after['B']}"
        ),
    )
    check(
        "Couverture du perimetre : plusieurs cours eligibles distincts servis",
        len(served_after) >= 10,
        detail=f"{len(served_after)} cours eligibles distincts recommandes",
    )

    results["before_after_relevance"] = {
        "metric": (
            "part moyenne des cours du Top-10 appartenant au perimetre "
            "pedagogique et linguistique M2 SIE reel"
        ),
        "n_profiles": len(comparison_profiles),
        "mean_before_by_group": mean_before,
        "mean_after_by_group": mean_after,
        "distinct_eligible_courses_served_after": len(served_after),
        "eligible_rankable_pool": len(original_rankable),
        "details": before_after,
    }

    # ==============================================================
    # 4. INTEGRATION API (BASE ISOLEE)
    # ==============================================================

    api_results = {}

    with TestClient(app, raise_server_exceptions=False) as client:

        admin_headers = {
            "Authorization": f"Bearer {start_session('admin', 'admin')}"
        }

        shared_themes = ["计算机科学与技术", "数学", "教育学"]
        student_specs = [
            ("STU_p7api0001", "A", MODEL_POPULARITY),
            ("STU_p7api0002", "B", MODEL_HYBRID),
        ]

        for user_id, group_name, model_name in student_specs:
            db.create_user(user_id, hash_password("x"), role="student")
            db.set_student_themes(user_id, shared_themes)
            save_assignment(user_id, group_name, model_name)

        tokens = {
            user_id: start_session(user_id, "student")
            for user_id, _, _ in student_specs
        }

        api_ok_items = True
        responses = {}

        for user_id, group_name, model_name in student_specs:
            resp = client.get(
                f"/recommend/{user_id}?top_k=10",
                headers={"Authorization": f"Bearer {tokens[user_id]}"},
            )
            body = resp.json() if resp.status_code == 200 else {}

            responses[group_name] = {
                "status_code": resp.status_code,
                "model": body.get("model"),
                "strategy": body.get("strategy"),
                "total": body.get("total"),
                "pedagogical_filter": body.get("pedagogical_filter"),
            }

            items = body.get("recommendations") or []

            if resp.status_code != 200 or len(items) != 10:
                api_ok_items = False
                continue

            problems = validate_items(items, f"api/{group_name}")

            if not (
                body.get("pedagogical_filter", {}).get("applied") is True
                and body.get("pedagogical_filter", {}).get("applies_to_groups")
                == ["A", "B"]
            ):
                problems.append(f"api/{group_name}: pedagogical_filter absent")

            if problems:
                api_ok_items = False
                api_results.setdefault("errors", []).extend(problems)

        check(
            "API /recommend (groupes A et B) : 10 cours eligibles conformes",
            api_ok_items
            and responses["A"]["status_code"] == 200
            and responses["B"]["status_code"] == 200,
            detail=(
                f"A={responses['A']['total']} cours "
                f"({responses['A']['model']}), "
                f"B={responses['B']['total']} cours "
                f"({responses['B']['model']})"
            ),
        )

        filter_a = responses["A"].get("pedagogical_filter") or {}
        filter_b = responses["B"].get("pedagogical_filter") or {}

        check(
            "Contraintes d'eligibilite STRICTEMENT identiques pour A et B",
            filter_a == filter_b
            and filter_a.get("eligible_catalog_size") == audit["n_eligible_courses"]
            and filter_a.get("eligible_rankable_size")
            == audit["n_eligible_rankable_courses"],
            detail=(
                f"eligibles={filter_a.get('eligible_catalog_size')}, "
                f"classables={filter_a.get('eligible_rankable_size')}"
            ),
        )

        # Expositions journalisees : uniquement des cours eligibles.
        conn = db.get_connection()
        try:
            rows = conn.execute(
                """
                SELECT user_id, course_id, event_type
                FROM events
                WHERE user_id IN ('STU_p7api0001', 'STU_p7api0002')
                  AND event_type = 'recommendation_exposure'
                """
            ).fetchall()
        finally:
            conn.close()

        n_exposure_rows = len(rows)

        check(
            "Expositions journalisees : 10 par groupe, toutes dans le perimetre",
            n_exposure_rows == 20
            and all(row["course_id"] in eligible_ids for row in rows),
            detail=f"{n_exposure_rows} lignes d'exposition",
        )

        # Endpoint admin : 403 pour etudiant, 200 pour admin.
        forbidden = client.get(
            "/admin/pedagogy-audit",
            headers={"Authorization": f"Bearer {tokens['STU_p7api0001']}"},
        )
        admin_resp = client.get("/admin/pedagogy-audit", headers=admin_headers)

        admin_body = admin_resp.json() if admin_resp.status_code == 200 else {}

        check(
            "Endpoint /admin/pedagogy-audit : 403 etudiant, 200 admin",
            forbidden.status_code == 403
            and admin_resp.status_code == 200
            and admin_body.get("n_eligible_courses")
            == audit["n_eligible_courses"]
            and admin_body.get("no_invented_metadata") is True,
            detail=(
                f"etudiant={forbidden.status_code}, admin={admin_resp.status_code}, "
                f"eligibles={admin_body.get('n_eligible_courses')}"
            ),
        )

        api_results["responses"] = responses
        api_results["n_exposure_rows"] = n_exposure_rows
        api_results["exposures_all_eligible"] = all(
            row["course_id"] in eligible_ids for row in rows
        )
        api_results["forbidden_status"] = forbidden.status_code
        api_results["admin_route_status"] = admin_resp.status_code

    results["api_integration"] = api_results

    # ==============================================================
    # 5. BASE DE PRODUCTION INCHANGEE
    # ==============================================================

    prod_hash_after = _sha256(PROD_DB)

    check(
        "Base de production inchangee (aucune ecriture P7)",
        prod_hash_before == prod_hash_after,
        detail=f"sha256={prod_hash_after[:16]}...",
    )

    results["production_db_unchanged"] = prod_hash_before == prod_hash_after

    results["summary"] = {
        "total_checks": len(checks),
        "passed": sum(1 for c in checks if c["ok"]),
        "failed": sum(1 for c in checks if not c["ok"]),
        "all_ok": all(c["ok"] for c in checks),
    }
    results["checks"] = checks

    RESULTS_PATH.write_text(
        json.dumps(results, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    print()
    print(
        f"Resultat : {results['summary']['passed']}/"
        f"{results['summary']['total_checks']} controles OK"
    )
    print(f"Resultats ecrits : {RESULTS_PATH}")

    # Nettoyage de la base isolee.
    for path in (iso_db, pw_file):
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass
    try:
        tmpdir.rmdir()
    except OSError:
        pass

    return 0 if results["summary"]["all_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
