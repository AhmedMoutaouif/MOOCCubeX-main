# MOOCCubeX · Recommandation de cours

**Master 2 Systèmes intelligents pour l’éducation · ENS de Meknès · 2026–2027**
Piste 2 — Recherche vectorielle et recommandation hybride

[Démo sur Render](https://mooccubex-demo.onrender.com/) · [Résultats CSV](data/processed/comparison_temporal.csv)

Comment proposer dix cours utiles à un étudiant qui vient de s’inscrire ? La plateforme utilise ses centres d’intérêt, puis ses interactions. Elle combine la factorisation matricielle (MF) et le contenu textuel (TF-IDF). Le reclassement MMR réduit les suggestions répétitives.

## Explorer le projet

| Dossier | Contenu |
|---|---|
| [notebooks](notebooks/) | 18 notebooks, de l’exploration à la démo FAISS et MMR |
| [analysis](analysis/) | [Réentraînement temporel](analysis/retrain_offline.py), comparaison et contrôles |
| [deployment](deployment/) | [Interface Streamlit](deployment/frontend/streamlit_app.py), [API FastAPI](deployment/app/main.py) et tests |
| [pipelines](pipelines/) | Préparation des interactions et versionnement des modèles |

## Lancer la démo en local

Le [guide d’installation Windows et Linux](docs/EXPLOITATION_SIE.md) décrit les deux terminaux à ouvrir avec Python 3.12. Le mode compact utilise les artefacts fournis et une nouvelle base SQLite locale. Aucune connexion à la base hébergée n’est nécessaire.

Le réentraînement complet nécessite les fichiers historiques et les poids d’origine, exclus du dépôt. Les notebooks décrivent leur préparation. Les résultats agrégés restent consultables directement dans le CSV. Les journaux et sorties JSON des contrôles techniques sont générés localement.

[Guide étudiant](docs/GUIDE_ETUDIANT.md) · [Guide administrateur](docs/GUIDE_ADMINISTRATEUR.md) · [Confidentialité](docs/POLITIQUE_CONFIDENTIALITE.md)

## Source des données

Le corpus MOOCCubeX est issu des travaux du groupe Knowledge Engineering de l’Université Tsinghua et de XuetangX. Voir la [documentation originale](DATASET.md), la [citation](CITATION.bib) et la [licence](LICENSE).
