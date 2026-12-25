# Phase 3 — Pertinence pédagogique & affichage du titre français partout

Date : 2026-12-21
Statut : implémenté et vérifié. Aucune donnée supprimée, aucun identifiant ni
mapping d'entraînement modifié, aucune traduction/description/prérequis inventé.

Preuves reproductibles : `analysis/phase3_catalog_audit.py` →
`analysis/phase3_catalog_audit_results.json`.

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Objectif

1. Auditer le catalogue MOOCCubeX et sa pertinence pour les étudiants du
   **Master 2 SIE** (IA, ML, DL, Data Science, Python, Maths/Stats, Systèmes de
   recommandation, NLP, Blockchain, technologies éducatives, Learning Analytics,
   ingénierie pédagogique).
2. Afficher le **titre français à côté du `course_id`** dans toutes les
   interfaces, tout en **conservant le titre original**.
3. **Distinguer la langue réelle du contenu** de la langue de traduction du
   titre.

Aucune donnée non vérifiée n'a été produite : les métadonnées de cours
n'exposent **aucun champ de prérequis** vérifié, aucun prérequis n'est donc
affiché.

---

## 2. Fichiers modifiés

| Fichier | Nature |
|---|---|
| `deployment/app/services/recommender.py` | **Ajout** de `name_original`, `title_translated`, `content_language` à chaque recommandation ; nouvelle méthode `course_original_name()` (+ raccourci module) ; détection d'écriture CJK |
| `deployment/app/main.py` | `/feedback/{user_id}`, `/admin/metrics` (top recommandés / mieux notés), `/admin/feedback` renvoient désormais `course_name` **et** `course_name_original` |
| `deployment/frontend/streamlit_app.py` | Affichage du **titre original** sous le titre français + mention explicite « contenu en chinois (zh) — titre en français » ; colonne « Titre original » dans les évaluations admin |
| `analysis/phase3_catalog_audit.py` | Script d'audit (lecture seule) |

---

## 3. Audit de pertinence du catalogue [M]

Source : `course_metadata_light(1).csv` (3 781 cours, données réelles).

### 3.1 Couverture des métadonnées

| Indicateur | Valeur | Taux |
|---|---|---|
| Cours au total | **3 781** | — |
| Titre original présent | 3 781 | **100 %** |
| Description présente | 3 692 | **97,6 %** |
| **Discipline (`field`) présente** | **547** | **14,5 %** |
| Titre français présent | 3 781 | **100 %** |
| Prérequis (champ structuré) | **0** | — (non fourni dans le dataset) |

> **[M] Limitation majeure** : seuls **547 / 3 781** cours (14,5 %) possèdent une
> **discipline** renseignée. Les analyses disciplinaires (Phase 6 : diversité
> disciplinaire, exposition par discipline) et la recommandation par thèmes
> d'onboarding ne peuvent donc s'appuyer que sur ce sous-ensemble. Ce n'est pas
> un défaut du système mais une **limite de la source**.

### 3.2 Disciplines (top-n et richesse)

- **81 disciplines distinctes** ; 112 cours rattachés à plusieurs disciplines.
- Top disciplines (valeur réelle) : Informatique (63), Arts (35),
  Langues étrangères (34), Mathématiques (21), Histoire (20),
  Langue et littérature chinoises (20), Physique (20), Ingénierie de gestion (20),
  Économie appliquée (19), Médecine clinique (19)…

### 3.3 Domaines cibles du Master SIE (détection par mots-clés réels)

Comptage sur le **titre + description d'origine** (données réelles ; un cours
peut appartenir à plusieurs domaines) :

| Domaine | Nb de cours | Exemple réel (titre FR) |
|---|---|---|
| Intelligence artificielle | 75 | « Frontières de l'intelligence artificielle et tendances de l'industrie » |
| Machine Learning | 24 | « Apprentissage automatique des mégadonnées » |
| Deep Learning | 20 | « Cadres et outils d'apprentissage en profondeur (Microsoft IA) » |
| Data Science | 107 | « Exploration de données : théorie et algorithmes » |
| Programmation Python | 14 | « Introduction à la programmation interactive Python » |
| Maths et statistiques | 165 | « Calcul — théorie des limites et fonctions d'une variable » |
| Systèmes de recommandation | 2 | « Camp de formation sur le système de recommandation » |
| NLP | 8 | « Traitement du langage naturel (Baidu Yunzhi Academy) » |
| Blockchain | 7 | « Introduction à la technologie Blockchain » |
| Technologies éducatives | 136 | « Technologie et pratique de l'éducation chinoise » |
| Learning Analytics | **0** | — (aucun cours détecté) |
| Ingénierie pédagogique | 56 | « Conception de cours STEM et analyse de cas » |
| Systèmes d'information | 8 | « Système d'information comptable » |

> **[M]** Le catalogue **couvre** les domaines clés du Master SIE en **volume**
> (IA 75, Data Science 107, Maths/Stats 165, technologies éducatives 136).
> Deux **angles morts** apparaissent : **Learning Analytics = 0** cours et
> **Systèmes de recommandation = 2** cours — pourtant cœurs du mini-projet
> RecSys. C'est un argument honnête pour **contextualiser** (et non masquer)
> l'usage du dataset chinois pour un public marocain.
>
> **[H]** La détection par mots-clés sous-estime les thèmes abordés dans les
> descriptions longues ; le décompte reste un **indicateur de volume**, pas une
> taxonomie exacte.

### 3.4 Thèmes d'onboarding ↔ disciplines

Les **16 thèmes** d'onboarding correspondent exactement à des disciplines
présentes dans le catalogue (ex. Informatique = 63 cours, Mathématiques = 21,
Sciences de l'éducation = 12). Aucun thème proposé n'est vide.

---

## 4. Langue réelle du contenu vs langue du titre [M]

| Indicateur | Valeur |
|---|---|
| Titres d'origine en écriture CJK (contenu **zh**) | 3 398 (**89,9 %**) |
| Titres français différents de l'original | 3 781 (100 %) |
| Traductions orphelines (id absent des métadonnées) | **0** |
| Traductions vides | **0** |

Le contenu pédagogique d'origine est en **chinois (zh)** ; le titre affiché est
une **traduction française**. Les deux sont conservés et l'interface indique
explicitement : *« Contenu pédagogique en chinois (zh) — titre affiché en
français »*.

> **[H]** La langue réelle est déduite de l'**écriture du titre d'origine**
> (plages Unicode CJK). Ce n'est pas une détection de langue du contenu complet,
> mais un indicateur dérivé de données réelles, non inventé.

---

## 5. Affichage du titre FR partout (implémentation)

| Interface | Source du titre | Statut |
|---|---|---|
| Recommandations (`/recommend`) | `name` (FR) + `name_original` + `content_language` | ✅ |
| Détail recommandation (frontend) | Titre FR + **titre original** + mention langue | ✅ |
| Évaluations étudiant (`/feedback/{user_id}`) | `course_name` + `course_name_original` | ✅ **ajouté** |
| Dashboard admin — top recommandés | `course_name` + `course_name_original` | ✅ |
| Dashboard admin — mieux notés | `course_name` + `course_name_original` | ✅ |
| Dernières évaluations admin (`/admin/feedback`) | `course_name` + colonne « Titre original » | ✅ **ajouté** |
| Catalogue / thèmes / A-B / participants | pas de `course_id` affiché seul → non concernés | ✅ |

L'`course_id` **n'est jamais modifié** ; seule l'étiquette affichée est
enrichie. Le titre original est **conservé** à côté de la traduction.

---

## 6. Tests exécutés

| Test | Résultat |
|---|---|
| `py_compile` (recommender, main, streamlit) | ✅ EXIT=0 |
| Audit catalogue (3 781 cours) | ✅ exécuté, JSON produit |
| Cohérence traductions (0 orpheline, 0 vide) | ✅ |
| Thèmes d'onboarding tous non vides | ✅ |
| `course_original_name()` renvoie le titre source | ✅ |

---

## 7. Problèmes restants / limites

1. **[M]** Discipline renseignée pour **14,5 %** seulement des cours → les
   métriques disciplinaires (Phase 6) porteront sur un sous-ensemble.
2. **[M]** Aucun cours **Learning Analytics** et seulement **2** cours
   « systèmes de recommandation » détectés → à présenter comme limite d'usage
   d'un catalogue tiers.
3. **[M]** Aucun **prérequis** structuré dans la source → non affiché (pas
   d'invention).
4. **[H]** La détection de domaine par mots-clés est un indicateur de volume.
5. **[R]** Enrichir les descriptions FR est **hors périmètre** (nécessite une
   source de traduction fiable) ; conserver la distinction titre/contenu.

---

## 8. Synthèse Phase 3

| Exigence | Statut |
|---|---|
| Auditer le catalogue et sa pertinence SIE | ✅ (mesuré) |
| Vérifier titres originaux / traductions / descriptions / disciplines / thèmes | ✅ |
| Prérequis affichés **uniquement si disponibles** | ✅ (aucun → aucun affiché) |
| Ne pas supprimer les autres disciplines | ✅ (81 conservées) |
| Préserver identifiants et mappings | ✅ |
| Titre FR à côté du `course_id` dans toutes les interfaces | ✅ |
| Conserver le titre original | ✅ |
| Distinguer langue du contenu / langue du titre | ✅ |
| Ne rien inventer | ✅ (0 traduction orpheline/vide) |
