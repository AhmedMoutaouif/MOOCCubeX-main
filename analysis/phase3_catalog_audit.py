"""Phase 3 - Audit de pertinence pedagogique du catalogue MOOCCubeX.

Objectif : mesurer, sur les donnees REELLES (aucune valeur inventee), la
qualite et la couverture du catalogue pour des etudiants du Master SIE :

  A. Couverture des metadonnees (titre original, traduction FR, description,
     discipline) ;
  B. Repartition des disciplines et sous-ensembles lies au Master SIE ;
  C. Detection par mots-cles reels (titres + descriptions en chinois) des
     domaines cibles : IA, ML, DL, Data Science, Python, Maths/Stats,
     Systemes de recommandation, NLP, Blockchain, technologies educatives,
     Learning Analytics, ingenierie pedagogique ;
  D. Distinction langue reelle du contenu (ecriture du titre d'origine) vs
     langue de traduction du titre ;
  E. Correspondance entre les themes d'onboarding et les disciplines ;
  F. Controle d'integrite : aucune traduction inventee / aucun identifiant
     orphelin.

Sortie : analysis/phase3_catalog_audit_results.json
Lecture seule : aucun fichier de donnees n'est modifie.
"""

import json
import re
import sys
from pathlib import Path

import pandas as pd


BASE_DIR = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(BASE_DIR / "deployment"))

METADATA_PATH = BASE_DIR / "course_metadata_light(1).csv"
TRANSLATIONS_PATH = BASE_DIR / "data" / "processed" / "course_names_fr.csv"
DISCIPLINE_FR_PATH = BASE_DIR / "data" / "processed" / "discipline_names_fr.csv"
RESULTS_PATH = Path(__file__).resolve().parent / "phase3_catalog_audit_results.json"

CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")

# Domaines cibles du Master SIE -> mots-cles reels (chinois / latin).
# Recherche dans le titre d'origine ET la description d'origine uniquement.
TARGET_DOMAINS = {
    "Intelligence artificielle": ["人工智能"],
    "Machine Learning": ["机器学习"],
    "Deep Learning": ["深度学习", "神经网络"],
    "Data Science": ["数据科学", "数据分析", "大数据", "数据挖掘"],
    "Programmation Python": ["python"],
    "Maths et statistiques": ["数学", "统计学", "概率论", "微积分", "线性代数"],
    "Systemes de recommandation": ["推荐系统", "推荐算法", "协同过滤"],
    "NLP": ["自然语言处理", "自然语言", "文本挖掘"],
    "Blockchain": ["区块链"],
    "Technologies educatives": ["教育技术", "在线教育", "慕课", "mooc", "在线课程"],
    "Learning Analytics": ["学习分析", "学习行为分析"],
    "Ingenierie pedagogique": ["教学设计", "课程设计", "教学法", "教学策略"],
    "Systemes d'information": ["管理信息系统", "信息系统"],
}


def _has_cjk(text):
    return isinstance(text, str) and bool(CJK_PATTERN.search(text))


def _match(text, keywords):
    if not isinstance(text, str) or not text:
        return False
    low = text.lower()
    return any(keyword.lower() in low for keyword in keywords)


def main():

    sys.stdout.reconfigure(encoding="utf-8")

    results = {"source": str(METADATA_PATH.name)}

    # ------------------------------------------------------------------
    # Chargement des donnees reelles
    # ------------------------------------------------------------------
    meta = pd.read_csv(METADATA_PATH, dtype=str).fillna("")

    total_courses = len(meta)

    # Traductions FR (fichier hors ligne, genere une seule fois)
    translations = {}
    if TRANSLATIONS_PATH.exists():
        tr = pd.read_csv(TRANSLATIONS_PATH, dtype=str).fillna("")
        translations = dict(zip(tr["course_id"], tr["name_fr"]))

    # Disciplines FR (affichage)
    disciplines_fr = {}
    if DISCIPLINE_FR_PATH.exists():
        dfr = pd.read_csv(DISCIPLINE_FR_PATH, dtype=str).fillna("")
        disciplines_fr = dict(zip(dfr["field_zh"], dfr["field_fr"]))

    # ------------------------------------------------------------------
    # A. Couverture des metadonnees
    # ------------------------------------------------------------------
    has_name = meta["name"].apply(lambda v: bool(v.strip())).sum()
    has_about = meta["about"].apply(lambda v: bool(v.strip())).sum()
    has_field = meta["field"].apply(lambda v: bool(v.strip())).sum()

    meta_ids = set(meta["course_id"])
    translated_ids = set(translations.keys())
    translated_present = translated_ids & meta_ids

    results["A_metadata_coverage"] = {
        "total_courses": int(total_courses),
        "with_original_title": int(has_name),
        "with_description": int(has_about),
        "with_discipline": int(has_field),
        "with_french_title": int(len(translated_present)),
        "french_title_rate_pct": round(
            100.0 * len(translated_present) / total_courses, 2
        ) if total_courses else 0.0,
    }

    # ------------------------------------------------------------------
    # B. Repartition des disciplines (un cours peut avoir plusieurs champs)
    # ------------------------------------------------------------------
    discipline_counts = {}
    n_multi = 0

    for field in meta["field"]:
        parts = [p.strip() for p in field.split("|") if p.strip()]
        if len(parts) > 1:
            n_multi += 1
        for part in parts:
            discipline_counts[part] = discipline_counts.get(part, 0) + 1

    top_disciplines = sorted(
        discipline_counts.items(), key=lambda kv: -kv[1]
    )[:15]

    results["B_disciplines"] = {
        "n_distinct_disciplines": len(discipline_counts),
        "courses_with_multiple_disciplines": int(n_multi),
        "top_15": [
            {
                "field_zh": f,
                "field_fr": disciplines_fr.get(f, f),
                "count": int(c),
            }
            for f, c in top_disciplines
        ],
    }

    # ------------------------------------------------------------------
    # C. Domaines cibles du Master SIE (detection par mots-cles reels)
    # ------------------------------------------------------------------
    combined = (meta["name"] + " " + meta["about"])

    domain_counts = {}
    domain_examples = {}

    for domain, keywords in TARGET_DOMAINS.items():
        mask = combined.apply(lambda text: _match(text, keywords))
        matched = meta[mask]

        domain_counts[domain] = int(len(matched))

        # Exemples : on privilegie les cours dont le TITRE contient le
        # mot-cle (plus representatif) avant les correspondances de
        # description uniquement.
        title_mask = matched["name"].apply(lambda t: _match(t, keywords))
        title_matches = matched[title_mask]
        description_only = matched[~title_mask]

        examples = []

        for source in (title_matches, description_only):

            for _, row in source.iterrows():

                if len(examples) >= 3:
                    break

                examples.append({
                    "course_id": row["course_id"],
                    "title_fr": translations.get(row["course_id"]),
                    "title_zh": row["name"],
                    "matched_in": (
                        "titre" if title_mask.get(row.name, False)
                        else "description"
                    ),
                })

        domain_examples[domain] = examples

    results["C_target_domains"] = {
        "note": (
            "Comptage par mots-cles dans le titre et la description "
            "d'origine (donnees reelles). Un cours peut appartenir a "
            "plusieurs domaines."
        ),
        "counts": domain_counts,
        "examples": domain_examples,
    }

    # ------------------------------------------------------------------
    # D. Langue reelle du contenu vs langue de traduction du titre
    # ------------------------------------------------------------------
    zh_content = meta["name"].apply(_has_cjk).sum()
    translated_differs = 0

    for _, row in meta.iterrows():
        fr = translations.get(row["course_id"])
        if fr and fr.strip() and fr.strip() != row["name"].strip():
            translated_differs += 1

    results["D_language"] = {
        "courses_with_cjk_original_title": int(zh_content),
        "courses_with_cjk_rate_pct": round(
            100.0 * zh_content / total_courses, 2
        ) if total_courses else 0.0,
        "courses_fr_title_differs_from_original": int(translated_differs),
        "note": (
            "Le contenu pedagogique d'origine est en chinois (zh) lorsque le "
            "titre d'origine contient des caracteres CJK ; le titre affiche "
            "est une traduction francaise. Les deux sont conserves."
        ),
    }

    # ------------------------------------------------------------------
    # E. Themes d'onboarding vs disciplines du catalogue
    # ------------------------------------------------------------------
    from app.themes import THEME_CATALOG

    theme_coverage = {}

    for field_zh, label_fr in THEME_CATALOG.items():
        theme_coverage[label_fr] = {
            "field_zh": field_zh,
            "courses": int(discipline_counts.get(field_zh, 0)),
        }

    results["E_onboarding_themes"] = {
        "n_themes": len(THEME_CATALOG),
        "themes": theme_coverage,
    }

    # ------------------------------------------------------------------
    # F. Controle d'integrite (aucune donnee inventee)
    # ------------------------------------------------------------------
    orphan_translations = sorted(translated_ids - meta_ids)
    empty_translations = [
        cid for cid, name in translations.items()
        if not isinstance(name, str) or not name.strip()
    ]

    results["F_integrity"] = {
        "translations_total": int(len(translations)),
        "orphan_translations_not_in_metadata": len(orphan_translations),
        "orphan_examples": orphan_translations[:10],
        "empty_translations": len(empty_translations),
        "principle": (
            "Aucune traduction / description / prerequis n'a ete inventee. "
            "Les metadonnees de cours n'exposent AUCUN champ de prerequis "
            "verifie ; aucun prerequis n'est donc affiche."
        ),
    }

    RESULTS_PATH.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    print(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"\nResultats ecrits dans : {RESULTS_PATH}")


if __name__ == "__main__":
    main()
