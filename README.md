# MOOCCubeX — Plateforme de recommandation éducative (M2 SIE, ENS Meknès)

## Test temporel du 31 décembre 2026

Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé.

L’étude antérieure sur 512 profils inclut aussi KNN et MMR. Ses scores ne se comparent pas directement à ceux du nouveau test. Les deux études portent sur des profils historiques avec des inscriptions connues.

[Résultats détaillés](data/processed/comparison_temporal.csv) · [Protocole et entraînement](analysis/retrain_offline.py) · [Rapport, annexe p. 14](reports/final/Rapport_SIE.pdf)

## Révision SIE du 27 décembre 2026

**Commencer par [le guide d’exploitation](docs/EXPLOITATION_SIE.md)** pour Windows et Linux, le mode compact, les variables, les sauvegardes et les tests. La branche de révision est locale. Le service Render existant utilise Supabase ; les commandes SQLite ci-dessous concernent le poste de travail. Ne jamais lancer un scénario simulé avec la variable PostgreSQL de production définie.

Navigateur → Streamlit → FastAPI → PostgreSQL (Render) ou SQLite (local). La révision ajoute un index FAISS HNSW des vecteurs Two-Tower pour les profils hybrides disposant d’un signal positif. Le modèle exact reste accessible. Les captures du rapport sont issues de tests isolés.

[Rapport](reports/final/Rapport_SIE.pdf) · [Soutenance](reports/final/Soutenance_SIE.pptx) · [Questions du jury](reports/final/Jury_et_demo.md) · [Audit](reports/final/AUDIT_SIE.md)

## Repères de la version locale historique

Plateforme de recommandation de cours basée sur le dataset public **MOOCCubeX**
(Tsinghua / XuetangX), développée pour le mini-projet **Systèmes de
Recommandation — M2 SIE** (Pr. Abdelaaziz Hessane).

- **Expérience A/B officielle (`exp_campaign_v1`)** : **Groupe A = Popularité
  (témoin)** ; **Groupe B = Hybride MF (BPR/SVD) + TF-IDF + MMR**.
- **Modèle servi** : hybride pondéré `α = 0,5`, commutation cold-start par
  thèmes, re-classement MMR `λ = 0,8`, filtre pédagogique M2 SIE partagé A/B
  (235 cours éligibles / 173 classables), titres français + titres originaux
  chinois, aucun cours inventé.
- **Piste technologique déclarée** : Piste 2 (Two-Tower / ANN) explorée hors
  ligne (FAISS Flat/HNSW, Two-Tower) ; **FAISS n'est pas servi en production**.
- **Séparation stricte des données** : les résultats scientifiques reposent
  uniquement sur MOOCCubeX et, le cas échéant, sur des interactions réelles
  consenties. Les comptes `demo`, `historical` et `prepared` sont exclus des
  statistiques réelles ; le tableau de bord affiche **« Données insuffisantes »**
  quand le volume réel est insuffisant.

> **État terrain au 23/12/2026** : les 40 comptes préparés initialement créés
> ont été **supprimés de la production** sur demande (sauvegarde dans
> `backups/pre_delete_prepared_accounts_20261223_174133/`). Il reste **2 comptes
> réels** créés (1 TN-A popularité, 1 TN-B hybride) avec **0 interaction réelle**
> collectée ; les nouveaux participants peuvent s'inscrire librement via
> l'onglet « Créer un compte » (affectation A/B automatique conservée). L'objectif
> professeur (20–30 étudiants, 150–250 interactions réelles) reste **non atteint**
> et la déclaration CNDP reste **à finaliser** avant toute collecte réelle.

---

## 1. Architecture simplifiée finale

| Couche | Composant | Rôle |
|---|---|---|
| Frontend | `deployment/frontend/streamlit_app.py` | Espace étudiant fluide (connexion → thèmes → recommandations → interactions → évaluation → « Mes recommandations ») + dashboard admin à onglets |
| API REST | `deployment/app/main.py` (FastAPI) | Auth, `/recommend/{user_id}`, `/feedback`, `/events`, `/admin/final-dashboard`, `/admin/mmr-preview`, `/admin/monitoring`, `/admin/models`, effacement |
| Moteur | `deployment/app/services/recommender.py` | Hybride MF + TF-IDF + MMR, fold-in `STU_`, cold-start par thèmes, explications XAI |
| Données | `deployment/app/database/recommendations.db` (local) / `recommendations_demo.db` (démo isolée) | SQLite : comptes, thèmes, affectations A/B, recommandations, événements, feedback, Feature Store, registre, archives |
| Services | `deployment/app/services/experiment.py`, `analytics.py`, `final_dashboard.py`, `feature_store.py`, `model_registry.py`, `pedagogy.py` | A/B (Welch, d de Cohen, IC 95 %), métriques, dérives, monitoring, ETL, filtre pédagogique |
| Pipelines | `pipelines/etl_interactions.py`, `retrain.py`, `prepare_campaign.py`, `seed_demo_cohort.py` | ETL incrémental, réentraînement/registre, comptes de campagne, seeding démo isolé |
| Sécurité | `deployment/app/security.py`, `db.py` | PBKDF2 100 000 itérations, sessions Bearer 24 h, rôles admin/étudiant, CORS/XSRF, aucun jeton en URL, effacement de l’historique |

Modèles et artefacts scientifiques conservés : `models/` (MF, Two-Tower,
embeddings, FAISS expérimental, `versions/registry.json`), `notebooks/01..18`,
`reports/final/` (rapport scientifique, résultats et preuves par phase).

---

## 2. Installation

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
python -m pip install -r requirements.txt
```

Dépendances principales : FastAPI, Uvicorn, Pydantic, Streamlit, Requests,
Pandas, Matplotlib, NumPy, SciPy, PyTorch, XlsxWriter (et HTTPX pour les tests).

---

## 3. Lancement — environnement de développement local

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"

# Mot de passe administrateur fort (jamais écrit dans les logs)
$env:MOOCCUBEX_ADMIN_PASSWORD = "un-mot-de-passe-long-et-unique"

# Terminal 1 — API FastAPI
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Terminal 2 — Interface Streamlit
python -m streamlit run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

- API par défaut : `http://127.0.0.1:8000` (surcharge frontend :
  `MOOCCUBEX_API_URL`).
- Base par défaut : `deployment/app/database/recommendations.db` (surcharge :
  `MOOCCUBEX_DB_PATH`).
- Accès terrain : remplacer `127.0.0.1` par l'IP locale du serveur et limiter
  le pare-feu à `LocalSubnet` (voir `docs/GUIDE_ADMINISTRATEUR.md`) ; ne jamais
  exposer les ports sur Internet.

---

## 4. Lancement — démonstration isolée (40 comptes démo)

La démonstration utilise une **base SQLite isolée** (`recommendations_demo.db`)
contenant **exactement 40 comptes étudiants de démonstration** : 20 TN + 20 TA,
avec **TN A=10, TN B=10, TA A=10, TA B=10** (totaux A=20, B=20). Les comptes
réutilisent les profils initialement préparés pour la campagne (désormais
supprimés de la production), sont marqués
`account_type='demo'` et **`is_demo=1`**, et toutes leurs interactions simulées
sont **explicitement identifiées comme données de démonstration** : elles ne
comptent jamais dans les statistiques réelles ou le test A/B.

Identifiants, mots de passe de démonstration, cohorte, groupe A/B et profil
sont dans le classeur **confidentiel** `data/demo/accounts_demo_40.xlsx`
(feuilles « Comptes demo 40 » et « Avertissement »). Le mot de passe démo
partagé n'est présent que dans cette base isolée et ce classeur local ; il
n'est jamais journalisé ni exporté dans les rapports scientifiques.

```powershell
# Script de seeding : dry-run par défaut, idempotent, réversible
python pipelines\seed_demo_cohort.py
python pipelines\seed_demo_cohort.py --apply          # construit si absent
python pipelines\seed_demo_cohort.py --apply --rebuild
python pipelines\seed_demo_cohort.py --apply --rollback

# Lancement de la démo isolée
cd deployment
$env:MOOCCUBEX_DB_PATH = "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment\app\database\recommendations_demo.db"
$env:MOOCCUBEX_ADMIN_PASSWORD = "un-mot-de-passe-admin-demo"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Terminal 2 : définir le même MOOCCUBEX_DB_PATH puis lancer Streamlit
python -m streamlit run frontend\streamlit_app.py
```

> Ne jamais pointer la base de démonstration vers un usage scientifique réel.
> Le tableau de bord admin sépare les onglets « Vue réelle (terrain) » et
> « Démonstration (40 comptes) ».

---

## 5. Parcours et espaces

- **Étudiant** : inscription/connexion → consentement Loi 09-08 → 3–5 thèmes
  → recommandations chargées automatiquement (curseur λ, bouton
  « Actualiser mes recommandations ») → clic / temps de visionnage /
  complétion / note 1–5 + commentaire → le cours évalué quitte la liste et
  apparaît dans « Mes recommandations » → gestion/suppression de l'historique.
- **Administrateur** : dashboard auto-alimenté depuis SQLite/API avec 6 onglets
  — *Vue réelle (terrain)*, *A/B réel, équité & diversité*, *Qualité,
  monitoring & dérives*, *Comparaison hors ligne*, *Démonstration (40 comptes)*,
  *Aperçu MMR (λ)*. Les noms de cours (FR + original) accompagnent les IDs.

---

## 6. Conformité, éthique et limites connues

- **Loi 09-08** : consentement obligatoire, pseudonymisation `STU_<hex>`,
  sessions 24 h, aucun jeton en URL, rôles isolés, CORS/XSRF, droit à
  l'effacement (`DELETE /students/{user_id}/history`), rétention campagne + 12
  mois maximum / logs 90 jours. Voir `docs/POLITIQUE_CONFIDENTIALITE.md`.
- **Limites explicites** : échantillon réel insuffisant (0 interaction réelle ;
  « Données insuffisantes »), déclaration CNDP à déposer par l'établissement,
  mini-quiz non implémenté (exigence du PDF non couverte), interface vérifiée
  via `AppTest`/tests API et non par test navigateur de bout en bout.
- **Livrables** : `reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md` (rapport
  scientifique) et `reports/final/LIVRABLES_FINAUX_FINALISATION.md` (matrice de
  conformité, nettoyage, architecture, tests, commandes, limites).

---

## 7. Documentation

- `reports/final/LIVRABLES_FINAUX_FINALISATION.md` — synthèse finale et matrice
  de conformité au PDF professeur.
- `reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md` — rapport scientifique 10–15
  pages (gabarit Master SIE).
- `docs/GUIDE_ADMINISTRATEUR.md`, `docs/GUIDE_ETUDIANT.md` — guides pratiques.
- `docs/POLITIQUE_CONFIDENTIALITE.md`, `docs/CNDP_DECLARATION.md` — Loi 09-08.
- `analysis/final_platform_check.py` — vérification finale en lecture seule.

---

## Dataset original MOOCCubeX (référence)

Le contenu ci-dessous est la documentation d'origine du dataset public
MOOCCubeX (Tsinghua / XuetangX), conservée pour référence.

### MOOCCubeX (dataset original — documentation upstream)

[Paper](https://lfs.aminer.cn/misc/moocdata/publications/mooccubex.pdf) | [中文版](./README-cn.md)

MOOCCubeX is maintained by the the Knowledge Engineering Group of Tsinghua Univerisity, and supported by [XuetangX](https://www.xuetangx.com/), one of the largest MOOC websites in China. This repository consists of 4,216 courses, 230,263 videos, 358,265 exercises, 637,572 fine-grained concepts and over 296 million raw behavioral data of 3,330,294 students, for supporting the research topics on adaptive learning in MOOCs. 

We summarize the contributions of MOOCCubeX as follows:

* High Coverage: MOOCCubeX obtains diverse MOOC resources and external educational resources, as well as the data records of the students' learning, exercising and discussion.
* Large-scale: Compared with other open-access educational data repository, the scale of MOOCCubeX is larger, thereby supporting the exploration of deep models with high data requirements.
* Concept-centric: Heterogeneous data is organized using fine-grained concepts, which makes resources more relevant and easier to represent, find and model.

## News !!

* The prerequisite relations of mathematics, psychology and Computer science are refined !!
* Our paper is submitted to CIKM2021 resource track !!
* The MOOCCubeX Dataset Builder toolkit is updated !!
* Our paper is accepted by CIKM2021 resource track !!

## Repository Framework

The framework of MOOCCubeX is shown as bellow.

![Framework](./docs/img/framework.png)

The data of MOOCCubeX are organized with a large fine-grained concept graph. The resources of MOOCCubeX are listed in the tables.

The course resources (more details are introduced in [course.md](./docs/course-en.md)).

| Course Resource Type | Description | Download | Size |
| -------------------- | ----------- | -------- | ---- |
| Course Info          | Course video and exercise organization. | [entities/course.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/course.json) | 43M |
| Video                | Video name and captions. | [entities/video.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/video.json) | 580M |
| Exercise              | [A group of problems](./docs/course-en.md#exercise) of the course | [relations/exercise-problem.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/exercise-problem.txt) | 129M |
| Problem             | Practice problems of a group of exercise. | [entities/problem.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/problem.json) | 1.2G |
| School               | School information. | [entities/school.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/school.json) | 613K |
| Teacher              | Teacher information. | [entities/teacher.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/teacher.json) | 8.7M |
| Field/Discipline     | The fields a course belongs to. Annotated by human. | [relations/course-field.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/course-field.json) | 62K |

The student behavioral data (more details are introduced in [user.md](./docs/user-en.md)).

| Student Behavior Type | Description | Download | Size |
| --------------------- | ----------- | -------- | ---- |
| Student Profile       | User id, school, course register order, etc. | [entities/user.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/user.json) | 770M |
| Video Watching        | The speed and jumps of time of users watching video. | [relations/user-video.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/user-video.json) | 3.0G |
| Exercising            | Users doing exercise problems. | [relations/user-problem.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/user-problem.json) | 21G |
| Comment               | Users' comment on a video or an exercise. | [entities/comment.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/comment.json) | 2.1G |
| Reply                 | Users' replies on comments of other users. | [entities/reply.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/reply.json) | 50M |
| Xiaomu        | User interaction with Xiaomu (the QA bot of XuetangX). | [relations/user-xiaomu.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/user-xiaomu.json) | 9.7M |

The fine-grained concepts and their links with other types of MOOC resources, as well as the external resources are introduced in concept.md.

| Concept and Links                      | Description | Download | Size |
| -------------------------------------- | ----------- | -------- | ---- |
| Concept                                | Concepts extracted from video captions. | [entities/concept.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/entities/concept.json) | 156M |
| Concept-prerequisite    | Prediction and human annotation of prerequisites of Psychology, Math and Computer Science. | [prerequisites/psy.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/prerequisites/psy.json) [prerequisites/math.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/prerequisites/math.json) [prerequisites/cs.json](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/prerequisites/cs.json) | 87M 59M 133M |
| Concept-course                         | Linked concepts of a course. | [relations/concept-course.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/concept-course.txt) | 19M |
| Concept-video                          | Linked concepts of a video. | [relations/concept-video.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/concept-video.txt) | 39M |
| Concept-problem                        | Linked concepts of a problem. | [relations/concept-problem.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/concept-problem.txt) | 1.3M |
| Concept-comment                        | Linked concepts of a comment. | [relations/concept-comment.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/concept-comment.txt) | 1.2M |
| Concept-others                         | Linked concepts of [other resource](./docs/concept-en.md#entitiesotherjson). | [relations/concept-other.txt](https://lfs.aminer.cn/misc/moocdata/data/mooccube2/relations/concept-other.txt) | 19M |

## Toolkit

We provide 2 toolkits for convenient usage. They are built for the refinement or DIY employment of our data.

* MOOCCubeX Dataset Builder

  | Name | Description | Usage Example |
  | ------------ | --------------------- | ------------------------- |
  | [download_dataset.sh](./scripts/download_dataset.sh) | Download the full dataset. | `./scripts/download_dataset.sh` |
  | [count.sh](./scripts/count.sh) | Count the number of courses/videos/... | `./scripts/count.sh` |
  | [user_freq_histgram.py](./scripts/user_freq_histgram.py) | Plot usage frequency of videos/problems/... (Figure 4 in paper) | `python3 scripts/user_freq_histgram.py` |
  | [concept_course.py](./scripts/concept_course.py) | The script used to generate `relations/concept-course.txt`. | `python scripts/concept_course.py` |
  | [concept_finder.sh](./scripts/concept_finder.sh) | Find [`ccid`](./docs/course-en.md#video)s related to the given concept. | `./scripts/concept_finder.sh K_晶体三极管组态放大器_电子科学与技术` |
  | [course_info_finder.sh](./scripts/course_info_finder.sh) | Find course information whose name contains the given string | `./scripts/course_info_finder.sh 数据结构` |
  | [video_viewed_by_user_and_course.sh](./scripts/video_viewed_by_user_and_course.sh) | Get all [`resource_id`s](./docs/course-en.md#resource) of videos viewed by a given user of a given course | `./scripts/video_viewed_by_user_and_course.sh U_94015 C_1824928` |
  | [problems_by_user.sh](./scripts/problems_by_user.sh) | Get all problems attempted to solve by a given user. | `./scripts/problems_by_user.sh U_10000835` |
  | [concepts_of_video.sh](./scripts/concepts_of_video.sh) | Get all concepts of given video | `./scripts/concepts_of_video.sh V_479945` |
  | [who_replied.sh](./scripts/who_replied.sh) | Get all other users who replied a given user's comment | `./scripts/who_replied.sh U_10006544` |

_Some tools above have dependency on [`jq`](https://stedolan.github.io/jq/) or Python packages like `matplotlib` and `tqdm`._

* MOOCube Concept Helper

  * Concept Extraction Pipeline: https://github.com/yujifan0326/Concept-Acquisition-Pipeline
  * Prerequisite Discovery: https://github.com/luogan1234/prerequisite-prediction-co-training

## Hints and Features

MOOCCubeX has some statistical features of its concepts and behavirol data.

* MOOCCubeX contains more fine-grained concept compared with the previous version MOOCCube.
* The video watching behaviors are long-tail, while the exercising is normal distribution.

![Plots](./docs/img/three-figures-which-have-to-be-grouped-like-this-otherwise-will-not-align-in-markdown.png)

## Reference

```bib
@inproceedings{yu2021mooccubex,
  title={{MOOCCubeX}: A Large Knowledge-centered Repository for Adaptive Learning in {MOOCs}},
  author={Yu, Jifan and Wang, Yuquan and Zhong, Qingyang and Luo, Gan and Mao, Yiming and Sun, Kai and Feng, Wenzheng and Xu, Wei and Cao, Shulin and Zeng, Kaisheng and others},
  booktitle={Proceedings of the 30th ACM International Conference on Information \& Knowledge Management},
  pages={4643--4652},
  year={2021}
}
```

