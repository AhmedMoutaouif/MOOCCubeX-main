"""Perimetre pedagogique et linguistique M2 Systemes Intelligents pour l'Education.

Definit les 12 domaines cibles du master et evalue quels cours REELLEMENT
presents dans le catalogue MOOCCubeX sont eligibles, a partir des seules
metadonnees d'origine (titre original) et des tables de traduction francaises
existantes.

Aucune metadonnee n'est inventee : la detection repose uniquement sur des
mots-cles presents dans le titre original du cours et sur la langue reelle de
ce titre. Les descriptions (`about`) ne sont volontairement PAS utilisees pour
l'eligibilite : dans le catalogue reel, certaines descriptions sont generiques
ou dupliquees d'un cours a l'autre (ex. texte partenaire mentionnant
"intelligence artificielle" ou "science des donnees" sur des cours sans
rapport, mention quasi systematique de "MOOC"/"慕课"). Les utiliser
introduirait des cours hors sujet. Les memes contraintes d'eligibilite
s'appliquent aux groupes A (popularite, temoin) et B (hybride personnalise).
"""

import re


_CJK_PATTERN = re.compile(r"[\u4e00-\u9fff]")


# Domaines cibles du Master Systemes Intelligents pour l'Education.
# Les mots-cles sont ceux de l'audit catalogue (phase3) completes pour les
# bases de donnees ; ils ne servent qu'a reperer une preuve textuelle reelle
# dans le titre ou la description d'origine.
TARGET_DOMAINS = [
    {
        "key": "ia",
        "label": "Intelligence artificielle",
        "keywords": ["人工智能", "artificial intelligence"],
    },
    {
        "key": "ml",
        "label": "Machine Learning",
        "keywords": ["机器学习", "machine learning"],
    },
    {
        "key": "dl",
        "label": "Deep Learning",
        "keywords": ["深度学习", "神经网络", "deep learning"],
    },
    {
        "key": "data_science",
        "label": "Data Science",
        "keywords": [
            "数据科学", "数据分析", "大数据", "数据挖掘", "data science",
        ],
    },
    {
        "key": "python",
        "label": "Python",
        "keywords": ["python"],
    },
    {
        "key": "recsys",
        "label": "Systemes de recommandation",
        "keywords": ["推荐系统", "推荐算法", "协同过滤", "推荐引擎"],
    },
    {
        "key": "learning_analytics",
        "label": "Learning Analytics",
        "keywords": [
            "学习分析", "学习行为分析", "learning analytics",
        ],
    },
    {
        "key": "nlp",
        "label": "Traitement du langage naturel (NLP)",
        "keywords": [
            "自然语言处理", "自然语言", "文本挖掘", "natural language processing",
        ],
    },
    {
        "key": "edtech",
        "label": "Technologies educatives",
        "keywords": [
            "教育技术", "在线教育", "慕课", "mooc", "在线课程",
        ],
    },
    {
        "key": "databases",
        "label": "Bases de donnees",
        "keywords": ["数据库", "base de donnees", "database"],
    },
    {
        "key": "blockchain",
        "label": "Blockchain",
        "keywords": ["区块链", "blockchain"],
    },
    {
        "key": "math_stats",
        "label": "Mathematiques et statistiques",
        "keywords": [
            "数学", "统计学", "数理统计", "概率统计", "概率论", "微积分",
            "线性代数",
        ],
    },
]

DOMAIN_LABELS = {domain["key"]: domain["label"] for domain in TARGET_DOMAINS}

# Regle linguistique appliquee de facon identique aux deux groupes A/B :
# le contenu pedagogique doit etre en chinois (langue reelle deduite du titre
# original), le titre original est conserve et une traduction francaise du
# titre est disponible pour l'affichage bilingue.
LINGUISTIC_RULE_LABEL = (
    "contenu pedagogique en chinois (zh) d'apres le titre original, titre "
    "original conserve et traduction francaise du titre disponible"
)

EXCLUSION_LABELS = {
    "hors_perimetre": "Hors perimetre pedagogique M2 SIE",
    "langue_non_determinee": (
        "Langue reelle du contenu non determinee (titre original non chinois)"
    ),
    "traduction_fr_manquante": "Traduction francaise du titre manquante",
}


def content_language(title):
    """Langue reelle du contenu pedagogique deduite du titre original."""

    if isinstance(title, str) and _CJK_PATTERN.search(title):
        return "zh"

    return "und"


def detect_domains(name):
    """Domaines M2 SIE dont un mot-cle figure dans le TITRE original du cours.

    Seul le titre original (metadonnee reelle) est utilise : les descriptions
    contiennent du texte generique/duplique qui fausserait la detection.
    """

    text = (name or "").lower()

    return [
        domain["key"]
        for domain in TARGET_DOMAINS
        if any(keyword.lower() in text for keyword in domain["keywords"])
    ]


def evaluate_catalog(metadata, translations):
    """Evalue l'eligibilite pedagogique et linguistique du catalogue reel.

    Parametres :
    - `metadata` : dict course_id -> {"name", "about", "field", ...} issu de
      `course_metadata_light(1).csv` ;
    - `translations` : dict course_id -> titre francais (`course_names_fr.csv`).

    Retourne `(eligible, stats)` :
    - `eligible` : dict course_id -> {"domains": [...], "content_language": "zh"} ;
    - `stats` : compteurs globaux, exclusions et compteurs par domaine.
    """

    eligible = {}

    excluded = {
        "hors_perimetre": 0,
        "langue_non_determinee": 0,
        "traduction_fr_manquante": 0,
    }

    catalog_domain_counts = {domain["key"]: 0 for domain in TARGET_DOMAINS}

    for course_id, info in metadata.items():

        info = info or {}

        name = info.get("name")

        domains = detect_domains(name)

        if not domains:
            excluded["hors_perimetre"] += 1
            continue

        for key in domains:
            catalog_domain_counts[key] += 1

        if content_language(name) != "zh":
            excluded["langue_non_determinee"] += 1
            continue

        if not translations.get(course_id):
            excluded["traduction_fr_manquante"] += 1
            continue

        eligible[course_id] = {
            "domains": domains,
            "content_language": "zh",
        }

    stats = {
        "catalog_size": len(metadata),
        "n_eligible": len(eligible),
        "n_excluded": sum(excluded.values()),
        "excluded": excluded,
        "catalog_domain_counts": catalog_domain_counts,
        "linguistic_rule": LINGUISTIC_RULE_LABEL,
    }

    return eligible, stats


def domain_report(eligible, catalog_domain_counts, rankable_ids=None):
    """Tableau par domaine cible : occurrences catalogue, eligibles, classables.

    `rankable_ids` : ensemble des identifiants effectivement classables par
    les modeles (espace du modele MF). Un cours eligible hors de cet espace
    reste declare eligible mais ne peut pas etre servi (aucune donnee n'est
    inventee pour l'y ajouter).
    """

    rankable_ids = set(rankable_ids or ())

    rows = []

    for domain in TARGET_DOMAINS:

        key = domain["key"]

        eligible_ids = [
            course_id
            for course_id, item in eligible.items()
            if key in item["domains"]
        ]

        rows.append({
            "key": key,
            "label": domain["label"],
            "keywords": list(domain["keywords"]),
            "n_catalog_courses": int(catalog_domain_counts.get(key, 0)),
            "n_eligible_courses": len(eligible_ids),
            "n_rankable_courses": sum(
                1 for course_id in eligible_ids if course_id in rankable_ids
            ),
        })

    return rows
