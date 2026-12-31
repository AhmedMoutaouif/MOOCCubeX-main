# MOOCCubeX · Recommandation de cours

**Master 2 Systèmes intelligents pour l’éducation · ENS de Meknès · 2026–2027**
Piste 2 — Recherche vectorielle et recommandation hybride

[Démo sur Render](https://mooccubex-demo.onrender.com/) · [Rapport PDF](reports/final/Rapport_SIE.pdf) · [Présentation PowerPoint](reports/final/Soutenance_SIE.pptx) · [Résultats CSV](data/processed/comparison_temporal.csv)

Comment proposer dix cours utiles à un étudiant qui vient de s’inscrire ? La plateforme utilise ses centres d’intérêt, puis ses interactions. Elle combine la factorisation matricielle (MF) et le contenu textuel (TF-IDF). Le reclassement MMR réduit les suggestions répétitives.

![Fiche d’un cours de la plateforme](reports/final/cours_render.png)

## Résultats du 31 décembre 2026

Sur **10 000 profils historiques**, la fusion MF + TF-IDF obtient le meilleur nDCG@10 des sept modèles comparés. Le Two-Tower hybride propose une plus grande variété de cours à l’échelle du catalogue.

| Modèle | Rappel@10 | nDCG@10 | Couverture |
|---|---:|---:|---:|
| MF + TF-IDF (50/50) | 11,76 % | 0,0651 | 44,72 % |
| Two-Tower hybride | 9,16 % | 0,0486 | 66,67 % |
| MF | 8,61 % | 0,0478 | 6,83 % |
| TF-IDF | 8,41 % | 0,0461 | 82,02 % |

**Sur la plateforme**, 20 participants ont réalisé 139 actions. Parmi les 14 évaluateurs, la satisfaction moyenne atteint 4,185/5 pour la popularité et 4,214/5 pour le groupe hybride. Le test de Welch ne permet pas de conclure à une différence (p = 0,949). Le rapport présente les effectifs, les limites et les captures anonymisées.

## Explorer le projet

| Dossier | Contenu |
|---|---|
| [notebooks](notebooks/) | 18 notebooks, de l’exploration à la démo FAISS et MMR |
| [analysis](analysis/) | [Réentraînement temporel](analysis/retrain_offline.py), comparaison et contrôles |
| [deployment](deployment/) | [Interface Streamlit](deployment/frontend/streamlit_app.py), [API FastAPI](deployment/app/main.py) et tests |
| [pipelines](pipelines/) | Préparation des interactions et versionnement des modèles |
| [reports/final](reports/final/) | Rapport, présentation et études antérieures, dont le test distinct sur 512 profils |

## Lancer la démo en local

Le [guide d’installation Windows et Linux](docs/EXPLOITATION_SIE.md) décrit les deux terminaux à ouvrir avec Python 3.12. Le mode compact utilise les artefacts fournis et une nouvelle base SQLite locale. Aucune connexion à la base hébergée n’est nécessaire.

Le réentraînement complet nécessite les fichiers historiques et les poids d’origine, exclus du dépôt. Les notebooks décrivent leur préparation. Les résultats agrégés restent consultables directement dans le CSV. Les journaux et sorties JSON des contrôles techniques sont générés localement.

[Guide étudiant](docs/GUIDE_ETUDIANT.md) · [Guide administrateur](docs/GUIDE_ADMINISTRATEUR.md) · [Confidentialité](docs/POLITIQUE_CONFIDENTIALITE.md)

## Source des données

Le corpus MOOCCubeX est issu des travaux du groupe Knowledge Engineering de l’Université Tsinghua et de XuetangX. Voir la [documentation originale](DATASET.md), la [citation](CITATION.bib) et la [licence](LICENSE).
