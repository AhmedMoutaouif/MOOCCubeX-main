# Système de recommandation éducatif hybride (MF + TF-IDF) pour les étudiants M2 SIE : déploiement, tableau de bord temps réel et conformité Loi 09-08

**Sous-titre** : Architecture hybride pondérée (Weighted) MF + contenu TF-IDF,
avec commutation cold-start et re-classement MMR ; plateau expérimental A/B
`exp_campaign_v1` prêt pour le terrain TN/TA.

N° du groupe : [Groupe n° …]

**Réalisé par (Binôme)**
- [Prénom NOM 1] — Cohorte : [M2 – TN/TA]
- [Prénom NOM 2] — Cohorte : [M2 – TN/TA]

**Encadrant** : Pr. Abdelaaziz Hessane (ENS Meknès)

**Piste technologique** : Piste 2 — Passage à l'échelle & recherche
vectorielle (Two-Tower / ANN), traitée expérimentalement (FAISS séparé,
résultat négatif Two-Tower hybride) ; architecture retenue : hybride
Weighted + Switching + Cascade (MF + TF-IDF + MMR).

**Dataset & Modèles** : MOOCCube / MOOCCubeX (Tsinghua & XuetangX) —
Popularité, Matrix Factorization (BPR/SVD), CBF TF-IDF, Item-KNN, Hybride
MF + TF-IDF + MMR.

**Lien du dépôt / Démo** : [https://…]

**Date de dépôt** : 25 décembre 2026 (Soutenance : 26–27 décembre 2026)

---

## Résumé

Les étudiants du Master SIE font face au **paradoxe du choix** sur des
catalogues massifs, accentués par le multilinguisme et des prérequis
inégaux. Ce projet conçoit, déploie et évalue un **système de
recommandation éducatif hybride** sur le dataset public **MOOCCubeX**. Après
validation et split **temporel** strict, la sparsité du train atteint
**99,4 %**. L'architecture retenue combine une **pondération** MF (BPR/SVD) +
TF-IDF (`α = 0,5`), une **commutation** cold-start par thèmes et un
**re-classement MMR** (`λ = 0,8`). Hors ligne (K = 10), l'hybride de production
obtient NDCG@10 = **0,0832** ; le comparatif montre qu'Item-KNN (**0,1169**) et
une variante étendue + MMR (**0,1222**) font mieux, sans remplacer le modèle
servi. Le système est **déployé** (FastAPI, Streamlit, SQLite, cache Top-K,
Feature Store versionné, monitoring, ETL, A/B au niveau étudiant) avec P50 ≈
**30 ms** et P95 ≈ **40 ms**. La conformité **Loi 09-08** est outillée
(consentement, pseudonymisation, sessions 24 h, effacement). La campagne réelle
(A = popularité, B = hybride) compte **2 comptes réels sans interaction** : le
tableau de bord affiche **« Données insuffisantes »** ; un environnement démo
isolé de 40 comptes ne compte jamais dans les résultats.

**Mots-clés** : Systèmes de recommandation éducatifs ; Hybridation ; Matrix
Factorization ; TF-IDF ; Déploiement FastAPI ; Tableau de bord temps réel ;
Éthique et Loi 09-08.

## Abstract

Master's students in Information Systems face a **paradox of choice** on
large catalogues, worsened by multilingualism and uneven prior knowledge. This
project designs, deploys and evaluates an **educational hybrid recommender
system** built on the public **MOOCCubeX** dataset. After k-core filtering and
a strict **temporal** split, train sparsity reaches **99.4 %**. The retained
architecture combines **Weighted** MF (BPR/SVD) + TF-IDF (`α = 0.5`),
**cold-start switching** through themes and **MMR re-ranking** (`λ = 0.8`).
Offline (K = 10), the production hybrid reaches NDCG@10 = **0.0832**; a
benchmark shows Item-KNN (**0.1169**) and an extended hybrid + MMR (**0.1222**)
perform better, without replacing the served model. The system is **deployed**
(FastAPI, Streamlit, SQLite, Top-K cache, versioned Feature Store, monitoring,
ETL, student-level A/B test) with P50 ≈ **30 ms** and P95 ≈ **40 ms**. **Law
09-08** safeguards are implemented (consent, pseudonymisation, 24 h sessions,
erasure). The real campaign (A = popularity, B = hybrid) has only **2 real
accounts without interaction**: the dashboard reports **"Insufficient data"**;
an isolated 40-account demo environment is never counted.

**Keywords**: Educational Recommender Systems; Hybrid Architecture; Matrix
Factorization; TF-IDF; Real-Time Monitoring; Ethical AI.

## Table des matières

1. Introduction, problématique éducative et justification de l'hybridation
2. Stratégie de données, prétraitement et engagement terrain TN/TA
3. Méthodologie algorithmique et évaluation offline
4. Déploiement en production et tableau de bord administrateur
5. Carte du modèle, analyse éthique et conformité Loi 09-08
6. Conclusion, limites et perspectives
- Références

---

## 1 Introduction, problématique éducative et justification de l'hybridation

### 1.1 Contexte pédagogique et formulation du problème

Le scénario retenu est l'**orientation pédagogique** d'étudiants de Master 2
SIE vers des ressources en ligne pertinentes (MOOCs, parcours d'apprentissage,
tutorat). Le catalogue utilisé (MOOCCubeX, Tsinghua/XuetangX) est **massif et
majoritairement sinophone** : sur 3 781 cours, **89,9 %** des titres d'origine
sont en écriture CJK (contenu **zh**) et **100 %** disposent d'un titre
**français** ; seuls **14,5 %** exposent une discipline renseignée. Ce contexte
cumule les difficultés classiques d'un système éducatif marocain :
multilinguisme (contenu en chinois vs interface en français), hétérogénéité des
niveaux préalables, et contrainte d'accès réseau.

**Formalisation.** On note :
- `U` = ensemble des utilisateurs (étudiants), `|U|` jusqu'à **373 320** sur le
  noyau entraînable ;
- `I` = ensemble des items (cours), catalogue d'évaluation commun de
  **3 003 cours** ;
- `R ∈ ℝ^{|U|×|I|}` = matrice d'utilité, **très creuse** (sparsité mesurée
  **99,4 %** sur le train) ;
- signaux **explicites** : évaluations 1–5 étoiles (feedback) ;
- signaux **implicites** : clics, temps de visionnage, complétions.

Le **paradoxe du choix** (trop de ressources) et le **cold-start** utilisateur
(nouveaux comptes `STU_` absents des mappings historiques) imposent une approche
**robuste à la sparsité** et capable de personnalisation progressive.

### 1.2 Choix de la piste et justification de l'architecture hybride

Trois familles de patrons d'hybridation (Burke, 2002) sont mobilisées et une
quatrième est documentée comme écartée :

| Patron | Rôle dans le système | Statut |
|---|---|---|
| **Weighted** (pondération) | Cœur du modèle : `score = α·MF + (1−α)·TF-IDF` | **RETENU** (`α = 0,5`) |
| **Switching** (commutation) | Cold-start utilisateur → TF-IDF thématique | **Implémenté** |
| **Cascade** (étagement) | Génération de candidats → re-classement **MMR** | **Implémenté** (λ = 0,8) |
| **Feature Combination** | Concaténation MF + TF-IDF (Hybrid Two-Tower) | **Écarté** (embedding collapsé, NDCG@10 = 0,0071) |

**Justification.** La sparsité extrême (> 99 %) affaiblit le collaboratif pur :
le **contenu TF-IDF** apporte le signal nécessaire au démarrage et aux items
froids, tandis que la **Matrix Factorization (BPR/SVD)** capte les préférences
latentes des utilisateurs chauds. La pondération `α = 0,5`, **calibrée sur la
validation** (balayage α ∈ {0 ; 0,3 ; 0,4 ; 0,5 ; 0,6 ; 0,8 ; 1}), maximise le
NDCG@10 hors ligne. Le **MMR** limite la sur-spécialisation (« bulles de
filtre ») et la **commutation** couvre le cold-start sans injecter les comptes
réels dans les mappings d'entraînement. La piste **Piste 2** (passage à
l'échelle, ANN/Two-Tower) a été explorée séparément (FAISS Flat/HNSW, Two-Tower
hybride) : le résultat **négatif** du patron *Feature Combination* est
**conservé** comme preuve d'honnêteté scientifique et **FAISS n'est pas servi
en production**.

---

## 2 Stratégie de données, prétraitement et engagement terrain TN/TA

### 2.1 Dataset public et analyse exploratoire

Le pipeline MOOCCubeX comporte les étapes suivantes (chiffres **mesurés**,
`analysis/phase1_dataset_coherence.py`) :

| Étape | Fichier | Interactions | Utilisateurs | Cours | Densité |
|---|---|---|---|---|---|
| 0. Fusion brute | `user-course-enrollments.csv` | 11 807 090 | 3 330 294 | 4 701 | 0,000754 |
| 1. Validation | `enrollments_valid.csv` | 11 523 119 | 3 211 048 | 3 781 | 0,000949 |
| 1b. Rejets | `enrollments_invalid.csv` | 283 971 | 209 558 | 920 | 0,001473 |
| 2. k-core (≥5 users, ≥10 cours) | `enrollments_filtered.csv` | 7 470 021 | 373 320 | 3 004 | 0,006661 |
| 3. Split **train** (temporel) | `train.csv` | 6 723 381 | 373 320 | 3 003 | 0,005997 |
| 3. Split **validation** | `validation.csv` | 373 320 | 373 320 | 2 894 | 0,000346 |
| 3. Split **test** | `test.csv` | 373 320 | 373 320 | 2 895 | 0,000345 |

**Sparsité** (sur couples `(user, item)` **uniques**) :
`1 − interactions observées / (|U|·|I|)` :
- train : **99,400 %** ; noyau k-core : **99,334 %** ; agrégat EDA :
  **99,932 %**. Aucune ligne dupliquée (`n_duplicate_rows = 0`).

**Protocole.** Split **temporel strict** (entraînement / validation / test) :
les hyperparamètres sont choisis **sur la validation uniquement** ; `test.csv`
n'est jamais utilisé pour le réglage (aucune fuite). Échantillonnage négatif :
une seule cible pertinente par utilisateur (le « next » de validation),
exclusion des items vus dans le train.

### 2.2 Évaluation critique des données synthétiques

[décision] **Aucune donnée synthétique générée par agents IA n'est utilisée
pour la démonstration scientifique ni pour le terrain.** Un **environnement de
démonstration isolé** (`deployment/app/database/recommendations_demo.db`) a été
constitué pour la démonstration devant jury : il réutilise les **profils
initialement préparés pour la campagne** (désormais supprimés de la production,
mêmes identifiants, marqués `account_type='demo'` et `is_demo=1`), répartis en
**20 TN / 20 TA** et **10 A / 10 B par cohorte**
(totaux A = 20 popularité, B = 20 hybride). Les recommandations sont issues du
**vrai moteur** ; les interactions simulées (expositions, clics, temps de
visionnage, complétions, notes 1–5, commentaires) utilisent une **règle
comportementale identique pour A et B**, sans favoritisme artificiel de
l'hybride, et sont datées de façon cohérente. Elles sont **explicitement
marquées comme données de démonstration** et **exclues** de toutes les
statistiques réelles et du test A/B scientifique. Le script
`pipelines/seed_demo_cohort.py` est reproductible, **idempotent** et
**réversible** ; il ne modifie jamais la base de production ni les données
historiques MOOCCubeX. Les identifiants et le mot de passe démo partagé
(exclusivement pour cet environnement isolé) figurent dans le classeur
confidentiel `data/demo/accounts_demo_40.xlsx`. Les comptes **historiques** et
**préparés** ne sont jamais comptés comme participants réels ; les 40 comptes
préparés initialement créés pour la campagne ont été supprimés de la production
le 23/12/2026 (sauvegarde conservée), les nouveaux participants s'inscrivant
librement via « Créer un compte ». Cette séparation
stricte évite trois risques classiques : l'**homogénéité** artificielle des
profils, le **piège du clic** artificiel et le **biais circulaire
d'évaluation**. Les résultats présentés reposent donc **exclusivement** sur le
dataset public et, le cas échéant, sur des interactions réelles consenties.

### 2.3 Protocole d'engagement des étudiants M2 (TN et TA)

- **Onboarding** : consentement éclairé obligatoire (Loi 09-08), puis sélection
  de **3 à 5 thèmes** d'intérêt (16 thèmes alignés sur des disciplines réelles).
- **Interactions collectées** : évaluations (1–5★), clics, temps de visionnage,
  complétions ; exclusion automatique des cours déjà consultés.
- **Affectation A/B officielle `exp_campaign_v1`** : **Groupe A = Popularité
  (témoin)**, **Groupe B = Hybride (MF + TF-IDF)**. L'affectation est
  **équilibrée et stratifiée par cohorte** (le nouvel inscrit rejoint le groupe
  le moins représenté de sa cohorte parmi les participants réels, départage
  déterministe par hash). Un jeu initial de **40 comptes préparés** (10 A +
  10 B en TN, 10 A + 10 B en TA ; `account_type = prepared`,
  `must_change_password = 1`, `consent = 0`, `activated_at = NULL`) et son
  classeur confidentiel `data/campaign/accounts_campaign_v1.xlsx` ont été
  **supprimés de l'arborescence active le 23/12/2026** sur demande
  (sauvegarde `backups/pre_delete_prepared_accounts_20261223_174133/`) ;
  l'inscription libre via « Créer un compte » reste active et aucune donnée
  d'identification n'apparaît dans les rapports, logs ou résultats JSON.
- **Gel des protocoles antérieurs** : l'ancien protocole intermédiaire
  `exp_tn_ta` (ancienne convention A=hybride, B=popularité) et les affectations
  `legacy_v1` sont **gelés et exclus** des statistiques de la campagne. Le
  changement de groupe est **persistant** (aucune réattribution).
- **Suivi** : tableau de bord d'avancement (objectifs 20–30 étudiants,
  150–250 interactions ; participants, consentements, cohérence groupe/modèle,
  maturité du funnel clic/temps/complétion/évaluation).

**Tableau 1 — Synthèse quantitative des sources de données mobilisées.**

| Source | |U| | |I| | Interactions | Sparsité & remarques |
|---|---|---|---|---|---|---|
| Dataset public (MOOCCube, noyau k-core) | 373 320 | 3 004 | 7 470 021 | 99,33 % — noyau entraînable, split temporel strict |
| Agents synthétiques en production | — | — | 0 | Non utilisés (base de production intacte) |
| Démonstration isolée (40 comptes simulés) | 40 (20 TN / 20 TA) | 235 éligibles | 1 364 simulées | Base `recommendations_demo.db` **séparée**, `is_demo=1` — jamais comptées |
| **Terrain SIE (M2 TN)** | 2 comptes réels (0 préparé) | — | 0 interaction métier | 2 comptes réels TN (A et B) créés, 0 évaluation/clic/temps/complétion |
| **Terrain SIE (M2 TA)** | 0 compte réel (0 préparé) | — | 0 | Campagne non lancée — aucune interaction réelle |

> État au 23 décembre 2026 : **0 compte préparé** (les 40 comptes préparés ont
> été supprimés de la production) et **2 comptes réels de test** (1 TN-A
> popularité, 1 TN-B hybride) sans aucune interaction métier (0 feedback,
> 0 clic/temps/complétion) ; l'objectif de **20–30 étudiants réels et
> 150–250 interactions** reste **non atteint**. Le tableau de bord et le test
> A/B affichent donc **« Données insuffisantes »** et ne comptent jamais les
> 40 comptes démo ; les nouveaux participants s'inscrivent librement.

---

## 3 Méthodologie algorithmique et évaluation offline

### 3.1 Baselines et architecture hybride implémentée

**Baselines** (split temporel commun) :
- **Popularité** (témoin) : items les plus fréquents ;
- **Matrix Factorization (BPR/SVD)** : `embedding_dim = 32`, `epochs = 3`,
  perte **BPR** (relèvement par paires), valeurs fixées a priori (non
  optimisées sur le test) ;
- **CBF TF-IDF** : vecteurs TF-IDF (3 003 × 5 000), similarité cosinus ;
- **Item-KNN** : similarité item-item cosinus sur la matrice train, top-K
  voisins (baseline *Item-Based* légère, hors ligne) ;
- **NCF** (Neural Collaborative Filtering) : **exploratoire** (split aléatoire
  positives/négatives) — **non comparable** au protocole temporel, isolé.

**Architecture hybride retenue** : fusion **Weighted** `α = 0,5` entre MF et
TF-IDF (normalisation min-max), **commutation** cold-start (thèmes), puis
**re-classement MMR** (λ = 0,8). Personnalisation progressive des comptes
`STU_` par **fold-in** dans l'espace latent MF (aucun réentraînement, aucune
écriture dans `user_to_idx`). Un **filtre d'éligibilité pédagogique et
linguistique partagé A/B** (P7) restreint le catalogue à **235 cours
éligibles M2 SIE** (6,2 % ; **173 classables** dans l'espace MF), sans
inventer aucune métadonnée ; 100 % des recommandations servies en P7 sont
éligibles, en chinois (`zh`), avec titre français + titre original.

### 3.2 Métriques d'évaluation au-delà de la RMSE

Qualité de classement et diversité/couverture :

- `Precision@K`, `Recall@K`, `nDCG@K`, `HR@K`, `MRR@K` ;
- `ILD(L) = 2 / (|L|(|L|−1)) · Σ_{i<j} d(i,j)` (diversité intra-liste) ;
- `Coverage = |⋃_u Top-K(u)| / |I|` ;
- `Novelty(i) = −log₂ p(i)` (auto-information, popularité normalisée).

### 3.3 Résultats comparatifs offline et étude d'ablation

**Tableau 2 — Comparaison offline étendue (split temporel, K = 10, 10 000
utilisateurs communs, graine 42).**

| Modèle | Prec@10 | Recall@10 | nDCG@10 | ILD@10 | Coverage@10 |
|---|---|---|---|---|---|
| Baseline 1 : Popularité | 0,0066 | 0,0657 | 0,0368 | 0,312 | 0,013 |
| Baseline 2 : Item-CF / SVD (MF BPR) | 0,0096 | 0,0960 | 0,0528 | 0,166 | 0,067 |
| Baseline 3 : CBF (TF-IDF) | 0,0106 | 0,1055 | 0,0610 | 0,771 | 0,835 |
| **Modèle fort : Item-KNN** | **0,0198** | **0,1975** | **0,1169** | 0,228 | 0,579 |
| **Hybride de production (sans MMR)** | 0,0144 | 0,1435 | **0,0832** | 0,347 | 0,459 |
| Hybride de production + MMR (λ = 0,8) | 0,0143 | 0,1435 | 0,0832 | **0,401** | 0,469 |
| Item-KNN + MF + TF-IDF (étendu #7) | 0,0209 | 0,2091 | 0,1211 | 0,260 | 0,597 |
| **Étendu #7 + MMR (λ = 0,7)** | **0,0210** | **0,2102** | **0,1222** | 0,311 | 0,619 |

**Constats [M].**
1. **Item-KNN** obtient le meilleur nDCG@10 des baselines (**0,1169**), soit
   +40,5 % sur l'hybride de production : la baseline *Item-Based* exigée
   **dépasse** le modèle servi — découverte honnête signalée comme axe
   d'amélioration, **sans remplacement du modèle de production**.
2. **α = 0,5** est optimal pour le nDCG@10 (calibré sur validation) ; **λ = 0,8**
   augmente l'ILD de **0,347 → 0,401** **à précision constante**.
3. **theme_boost** dégrade légèrement la précision hors ligne (0,0832 → 0,0786) :
   seuls **447 / 3 003** cours ont une discipline exploitable.
4. Le **coût du MMR** est élevé (~5 ms/utilisateur vs 0,03 ms), à réserver aux
   requêtes demandant de la diversité.
5. Le classement étendu est monotone : `Popularité (0,037) < MF (0,053) <
   TF-IDF (0,061) < MF+TF-IDF (0,083) < Item-KNN (0,117) < Item-KNN+TF-IDF
   (0,121) ≈ Item-KNN+MF+TF-IDF (0,121) < +MMR (0,122)`. L'hybride étendu #8
   gagne **+46,9 %** vs hybride de production ; le gain vs Item-KNN seul est
   plus modeste (+4,5 %).
6. Limite méthodologique : les poids et λ sont choisis sur la **validation**
   uniquement (pas de jeu test tenu à part) ; aucun utilisateur cold-start
   n'existe dans l'échantillon hors ligne (0) → les scores ne décrivent que
   des profils warm-start.
7. Contrôle de fidélité : Popularité (0,0368), MF (0,0528) et Hybride (0,0832)
   **reproduisent exactement** `comparison_validation_common.csv`.

> Résultats **exploratoires** (non comparables au protocole temporel) :
> NCF (nDCG@10 = 0,0359) ; Two-Tower ID (0,0366) ; **Hybrid Two-Tower**
> (0,0071, embedding collapsé) — conservé comme **résultat négatif**.

---

## 4 Déploiement en production et tableau de bord administrateur

### 4.1 Architecture système déployée

- **Frontend** : application **Streamlit** (étudiant + administrateur),
  titre français + titre original chinois, langue du contenu affichée,
  explications XAI, **aucun jeton dans l'URL** (nettoyage défensif d'un
  éventuel ancien paramètre `token`) ;
- **API REST FastAPI** : authentification, recommandation, feedback, events,
  administration ; **cache Top-K** (clé `user_id, modèle, top_k, λ, profil`,
  TTL 300 s, invalidation ciblée/globale) ; filtrage des items déjà vus ;
  rôles `admin` / `student` isolés, `require_admin` / `require_student`,
  revalidation du rôle à chaque requête ;
- **Feature Store** versionné (tables `feature_store`, `feature_versions` ;
  108 lignes, 1 version en production) ;
- **Couche Modèle** : moteur hybride sérialisé **PyTorch MF** + TF-IDF/NumPy
  + MMR (pas de FAISS en production) ; **registre de versions**
  (`models/versions/registry.json`, version active `v1`, `v2` disponible) ;
  **fold-in** progressive des comptes `STU_` sans réentraînement ;
- **Logs + Monitoring** : latences API (P50/P95/P99), 4xx/5xx, volume, cache,
  Feature Store, ETL, registre, dérives (Data / Feature / Concept) ;
- **Data Warehouse & ETL** : SQLite (`recommendations.db`, 17 tables) ;
  dernier cycle ETL réel : **113 extraits → 93 chargés** (20 comptes démo
  rejetés) ; les données de l'ancien protocole ont été archivées
  (`events_archive=400`, `recommendations_archive=400`,
  `feedback_archive=236`, `ab_assignments_archive=40`) sans suppression de
  l'historique brut ;
- **Sécurité (P9)** : mot de passe admin fort (rotation automatique d'un hash
  faible, `MOOCCUBEX_ADMIN_PASSWORD` prioritaire, fichier local jamais
  affiché), sessions Bearer **24 h** expirées/malformées purgées, révocation
  des autres sessions au changement de mot de passe, **CORS explicite**
  (`MOOCCUBEX_CORS_ORIGINS`, sans wildcard) et refus **403** des requêtes
  mutantes d'origine inconnue (CSRF/XSRF), jeton en query string ignoré ;
- **Tableau de bord administrateur final (P8)** : route
  `GET /admin/final-dashboard` + interface Streamlit, populations
  `real / prepared / historical / demo`, équité TN/TA, diversité, exposition
  linguistique, comparaison hors ligne, avancement de campagne et A/B au
  niveau étudiant.

**État final vérifié de la base de production (23 décembre 2026).**

| Élément | Valeur |
|---|---|
| SHA-256 | `23b9836fbb1993cdc84af885382f861f1b74dcd52d661abbd7caa5482780502d` |
| Intégrité SQLite | `ok` |
| `events` | 762 (521 `api_request`, 225 `recommendation_exposure`, 7 `click`, 6 `view_time`, 3 `completion`) |
| `recommendations` | 320 |
| `feedback` | 2 (comptes historiques uniquement) |
| `users` | 7 (1 admin + 6 étudiants) |
| Comptes étudiants classés | 0 préparé, 4 historiques, 2 réels (6) |
| Comptes réels | 2 comptes TN (1 TN-A popularité, 1 TN-B hybride), consentement actif, **0 interaction métier** (0 feedback, 0 clic/temps/complétion) |
| Affectations `exp_campaign_v1` | 2 (TN-A popularité, TN-B hybride) |
| Affectations `legacy_v1` | 4 (gelées, exclues) |
| `sessions` | 4 (sessions admin actives de consultation) |
| Feature Store | 108 lignes, 1 version |
| Modèle / mappings / registre | inchangés (`v1` active) |

**Environnement de démonstration isolé (même date).** Base séparée
`recommendations_demo.db` (SHA-256
`b806ad8a58624ed7b9ac4eed3dbab473906b2803eb4f9ed3d7e014e49650dd92`, intégrité
`ok`) : **40 comptes `demo`** (20 TN / 20 TA ; 10 TN-A, 10 TN-B, 10 TA-A,
10 TA-B ; A = popularité 20, B = hybride 20) + 4 comptes historiques, aucun
compte réel/préparé ; 1 100 recommandations (800 démo + 300 historiques),
1 602 événements (1 364 démo + 221 historiques + 17 non rattachés), 98
feedback (96 démo + 2 historiques), 0 session active. Ces données simulées
sont étiquetées `is_demo=1` et affichées uniquement dans l'onglet
« Démonstration (40 comptes) » ; elles sont strictement exclues des
statistiques réelles.

### 4.2 Tableau de bord administrateur temps réel et latence

Le dashboard admin expose : **HR@K, MRR, ILD, Coverage, Novelty**, diversité
disciplinaire (entropie normalisée), **piège du clic** (CTR, aboutissement,
risque), **équité** (cohorte TN/TA, langue du contenu), **dérives** (Data /
Feature / Concept), **monitoring** (P50/P95/P99, cache, Feature Store, ETL,
registre), **comparaison hors ligne** (7 modèles holdout + 8 ablations),
**gestion des populations** et **avancement de campagne**. Le dashboard
Streamlit simplifié comporte 6 onglets : *Vue réelle (terrain)*, *A/B réel,
équité & diversité*, *Qualité, monitoring & dérives*, *Comparaison hors ligne*,
*Démonstration (40 comptes)* et *Aperçu MMR (λ)* (λ ∈ [0, 1] interactif,
lecture seule, titres FR/originaux à côté des IDs). Sur la production
(copie lecture seule), le dashboard renvoie : `real = 2`, `prepared = 0`,
`historical = 4`, `demo = 0` (les 40 comptes démo sont dans la base isolée) ;
les métriques en ligne réelles et le bloc A/B sont au statut **`insufficient`
/ « Données insuffisantes »** (aucune valeur artificielle). Les mesures en
ligne historiques antérieures décrites en P6 (Coverage ≈ 2,33 %, ILD@10 ≈
0,436, Novelty@10 ≈ 2,39, 16 disciplines, entropie 0,64, piège du clic risque
faible, équité TN/TA proche) portent sur les **données historiques** et ne
constituent pas des résultats de campagne. L'affichage et les interactions
Streamlit (dashboard admin, espace étudiant démo, MMR λ) ont été vérifiés avec
`streamlit.testing.v1.AppTest` sur base isolée (0 exception), en complément
des tests API.

**Tableau 3 — Performances opérationnelles mesurées (base isolée, TestClient).**

| Indicateur opérationnel | Cible cours | Valeur mesurée | Commentaire / optimisation |
|---|---|---|---|
| Latence médiane API (P50) | < 50 ms | **≈ 29,7–30,2 ms** (serveur, 900 req) | Dominée par SQLite (~8 connexions/requête) ; calcul recommandeur ≈ 0,02 ms |
| Latence API (P95) | < 100 ms | **≈ 38,8–40,3 ms** (serveur) | + ~13,7 ms de transport `TestClient` côté client |
| Durée d'un cycle ETL / ré-entraînement | — | ETL : extraits 113 → chargés 93 (2026-12-19) ; **aucun réentraînement lourd** | ETL incrémental ; registre `v1` inchangé |
| Taux d'erreur HTTP (5xx) | 0 % | **0 %** (0 / 1 800 requêtes) | ✅ |
| Taux d'erreur HTTP (5xx) — smoke P9 | 0 % | **0 %** sur les contrôles de sécurité P9 | ✅ |

> Note [R] : ne jamais confondre la latence **FAISS** (≈ 0,08 ms, expérimental),
> la latence de **calcul** (≈ 0,02 ms) et la latence **API** complète (~30 ms).

### 4.3 Évaluation online : A/B test sur les cohortes TN/TA

**Protocole officiel `exp_campaign_v1`.** Randomisation **persistante**,
équilibrée et **stratifiée par cohorte** : **Groupe A = Popularité (témoin)**,
**Groupe B = Hybride (MF + TF-IDF)**. L'affectation reste équilibrée et
stratifiée par cohorte pour les inscriptions libres ; le jeu initial de
40 comptes préparés (10 TN-A, 10 TN-B, 10 TA-A, 10 TA-B) a été supprimé de la
production le 23/12/2026. Les comptes de démonstration, historiques et
préparés non activés sont **exclus** du rapport A/B ; seuls les participants
**réels** de `exp_campaign_v1` sont comptés. Unités et tests implémentés :

- **unité statistique = l'étudiant** (moyenne des notes de feedback par
  étudiant), évitant la pseudo-réplication ;
- **test t de Welch** bilatéral (variances inégales), seuil 0,05 :

  `t = (x̄_B − x̄_A) / √(s²_A/n_A + s²_B/n_B)` (calculé sur les groupes réels) ;

- **taille d'effet** `d` de Cohen (écart-type combiné) et **IC 95 %** de la
  différence des moyennes (loi de Student, degrés de liberté de Welch) ;
- **limites explicites** : test calculable à partir de 2 étudiants évaluateurs
  par groupe ; conclusion autorisée à partir de **5 étudiants par groupe** ;
  30 par groupe recommandés (avertissement « Prudence ») ;
- **règle de conclusion** : si moins de 5 étudiants évaluateurs par groupe,
  ou si non-significatif / IC incluant 0, le statut est **« Données
  insuffisantes »**, `winner = null`, et **aucune supériorité n'est
  revendiquée**.

**Statut au 23 décembre 2026** : la production compte **2 comptes réels de
test** (1 TN-A popularité, 1 TN-B hybride), créés le 22/12/2026, avec
seulement 20 expositions techniques issues d'un appel de recommandation et
**0 interaction métier** (0 feedback, 0 clic/temps/complétion) : **0 étudiant
évaluateur par groupe**. Le rapport A/B affiche donc **« Données
insuffisantes »** et aucune conclusion d'efficacité n'est formulée :

| Groupe | Modèle | n (étudiants évaluateurs réels) | Note moyenne | Satisfaction | t / p / d |
|---|---|---|---|---|---|
| A | Popularité (témoin) | 0 (1 compte créé sans évaluation) | — | Données insuffisantes | — |
| B | Hybride (MF+TF-IDF) | 0 (1 compte créé sans évaluation) | — | Données insuffisantes | — |

---

## 5 Carte du modèle, analyse éthique et conformité Loi 09-08

### 5.1 Carte du modèle (Model Card)

**Tableau 4 — Model Card du système de recommandation hybride déployé.**

| Rubrique | Description |
|---|---|
| **Nom & version** | `hybrid` (Hybride MF + TF-IDF + MMR) — modèle de production `v1` au registre versionné (`v2` disponible, non activé) |
| **Usage prévu** | Orientation pédagogique d'étudiants M2 SIE vers des MOOCs pertinents (recommandation top-K explicable, périmètre M2 SIE P7) |
| **Usages hors périmètre** | Notation/hiérarchisation des personnes ; décisions certificatives ; tout usage nominatif non pédagogique |
| **Données d'entraînement** | MOOCCubeX (Tsinghua/XuetangX) — interactions historiques ; période : dataset public ; **aucune donnée de terrain utilisée pour l'entraînement** |
| **Architecture & patron hybride** | Weighted (α = 0,5) MF+TF-IDF + Switching (cold-start thèmes) + Cascade (MMR, λ = 0,8) ; fold-in pour les comptes `STU_` |
| **Performances clés** | Offline : nDCG@10 = **0,0832**, HR@10 = 0,1435 ; comparatif étendu : Item-KNN 0,1169, meilleur étendu + MMR 0,1222 ; online : P50 ≈ 30 ms, P95 ≈ 40 ms, 5xx = 0 % ; A/B production : **Données insuffisantes** (2 comptes réels sans interaction, 0 évaluateur par groupe) |
| **Limites & biais** | Discipline renseignée pour 14,5 % des cours ; catalogue majoritairement zh (100 % des contenus servis en P7 = `zh`) ; biais de popularité ; échantillon terrain non encore collecté (2 comptes réels sans interaction) ; split validation unique |
| **Mesures de mitigation** | Filtre pédagogique partagé A/B (235 éligibles / 173 classables), MMR (diversité), XAI (explications), exclusion des items vus, équité suivie par cohorte/langue, pseudonymisation, consentement obligatoire, droit à l'effacement, sécurité P9, rétention bornée, séparation stricte des 40 comptes démo isolés |

### 5.2 Audit des biais, équité et gouvernance des données

1. **Biais de popularité / longue traîne** [M] : la Popularité (témoin) couvre
   seulement **1,3 %** du catalogue en top-10, contre **45,9 %** pour l'hybride
   et **83,5 %** pour TF-IDF — l'hybridation **expose davantage la longue
   traîne** que le collaboratif pur.
2. **Bulles de filtre** [M] : le **MMR** (λ = 0,8) augmente l'ILD de 0,347 à
   **0,401** à précision constante ; sur le meilleur hybride étendu, MMR
   (λ = 0,7) porte l'ILD de 0,228 (Item-KNN) à 0,311 sans dégrader la
   pertinence (0,1222).
3. **Équité entre sous-groupes** [M] : suivi dédié par **cohorte (TN/TA)** et
   par **langue du contenu**. Aucune évaluation en ligne réelle n'existe à ce
   jour (Données insuffisantes) ; les notes historiques TN (≈ 3,77) et TA
   (≈ 3,67) ne sont pas des résultats de campagne. ⚠️ **100 %** des contenus
   recommandés sont en **zh** (limite de la source, non du moteur) : le filtre
   P7 garantit 100 % d'éligibilité M2 SIE (part Top-10 : A 0,1143 → **1,0000**,
   B 0,2714 → **1,0000**) mais la langue reste une limite à contextualiser
   pour un public marocain.
4. **Conformité Loi 09-08 / CNDP** [M] :
   - **consentement obligatoire** (inscription sans consentement → refusée) ;
   - **pseudonymisation** `STU_<hex>` (jamais le format dataset `U_<chiffres>`) ;
   - **minimisation** : seuls les signaux d'interaction nécessaires sont agrégés ;
   - **hachage** PBKDF2-HMAC-SHA256 (100 000 itérations, salt), sessions Bearer
     expirant après **24 h**, jetons expirés/malformés refusés et purgés,
     aucun jeton dans les URL, révocation des autres sessions au changement de
     mot de passe, rôle revérifié à chaque requête ;
   - **rôles isolés** : 16 routes `/admin/*` protégées `require_admin`,
     étudiant refusé (403) sur les données d'un autre étudiant, admin refusé
     sur les routes étudiantes ;
   - **CORS / CSRF-XSRF** : origines explicites (`localhost:8501`,
     `127.0.0.1:8501`, surcharge `MOOCCUBEX_CORS_ORIGINS`), origine inconnue
     → **403** pour toute requête mutante ;
   - **droit à l'effacement** : `DELETE /students/{id}/history` supprime
     recommendations, feedback, events **et** les données dérivées du Feature
     Store, avec purge du cache ; le compte, le consentement et l'affectation
     A/B **pseudonymisée** sont conservés pour l'intégrité de l'analyse ;
   - **rétention** : campagne + **12 mois maximum**, logs **90 jours**,
     sessions **24 h** ; **politique de confidentialité** et **étapes CNDP**
     documentées (`docs/POLITIQUE_CONFIDENTIALITE.md`,
     `docs/CNDP_DECLARATION.md`) ;
   - **déclaration CNDP** : démarche administrative (dépôt, récépissé, numéro)
     et coordonnées du responsable du traitement à **finaliser par
     l'établissement** avant toute collecte réelle ; le transfert
     international du dataset (origine chinoise) est à documenter dans la
     déclaration. Ces points sont des **limites explicites**, pas des acquis.

---

## 6 Conclusion, limites et perspectives

**Acquis majeurs.** Le projet livre un **système de recommandation éducatif
hybride complet** : pipeline de données rigoureux (split temporel, sparsité
99,4 % documentée), architecture hybride justifiée (Weighted + Switching +
Cascade, α = 0,5, λ = 0,8), évaluation hors ligne reproductible (nDCG@10 =
0,0832 ; comparatif étendu 8 variantes), **déploiement réel** (FastAPI /
Streamlit / SQLite, cache, Feature Store, registre, monitoring, ETL)
performant (P50 ≈ 30 ms, 0 % 5xx), **tableau de bord administrateur final**
(P8) avec A/B au niveau étudiant et garde-fous « Données insuffisantes »,
**sécurité finale P9** (25/25 contrôles, sessions 24 h, CORS/XSRF, rôles,
effacement, admin fort) et **conformité technique Loi 09-08** outillée avec
politique de confidentialité et procédure CNDP documentée. Les **livrables
finaux** comprennent le présent rapport, la **matrice de conformité** au
cahier des charges (`reports/final/LIVRABLES_FINAUX_FINALISATION.md`), le
classeur confidentiel des **40 comptes démo isolés**
(`data/demo/accounts_demo_40.xlsx`), le script de seeding reproductible
(`pipelines/seed_demo_cohort.py`) et la procédure de lancement (`README.md`,
`docs/GUIDE_ADMINISTRATEUR.md`). L'ancien classeur de campagne
`accounts_campaign_v1.xlsx` est archivé hors arborescence active avec la
sauvegarde de suppression des comptes préparés.

**Limites.**
- **Échantillon terrain** : la campagne `exp_campaign_v1` est **ouverte à
  l'inscription libre** (les 40 comptes préparés initialement créés ont été
  supprimés le 23/12/2026) mais **pas lancée** : 2 comptes réels de test créés
  sans aucune interaction métier (0 feedback, 0 clic/temps/complétion) ;
  l'objectif de **20–30 étudiants et 150–250 interactions réelles** reste
  **non atteint** ; le test A/B et les métriques en ligne restent **« Données
  insuffisantes »** et aucune supériorité n'est revendiquée. Les 40 comptes
  démo isolés ne comptent jamais.
- **Déclaration CNDP** : dépôt et récépissé à obtenir par l'établissement ;
  coordonnées du responsable du traitement à compléter ; transfert
  international du dataset à documenter.
- **Mini-quiz / progression quiz** : exigence du PDF **non implémentée**
  (aucune table ni endpoint de quiz) ; seuls complétion, temps de visionnage,
  clics et évaluations sont collectés — limite à signaler en soutenance.
- **Interface Streamlit** : vérifiée par compilation, analyse statique, tests
  API et scénarios `streamlit.testing.v1.AppTest` sur base isolée (0
  exception) ; **aucun test navigateur de bout en bout** n'a été exécuté dans
  cet environnement.
- **Compromis précision / diversité** : le MMR diversifie au coût d'un temps
  de calcul ~150× supérieur.
- **Découverte honnête** : la baseline **Item-KNN dépasse** l'hybride de
  production hors ligne (0,1169 vs 0,0832), et l'hybride étendu + MMR atteint
  0,1222 — non masqué, sans remplacement du modèle de production.
- **Goulot de latence** : le nombre de connexions SQLite par requête domine
  la latence API (et non le calcul).
- **Catalogue** : discipline pour 14,5 % des cours, contenu majoritairement
  zh ; aucune donnée synthétique n'est présentée comme résultat réel (les
  interactions de démonstration sont dans une base isolée marquée `is_demo`).

**Perspectives.**
1. **Intégrer Item-KNN** (moteur de candidats ou 3ᵉ composante) — nouvelle
   version expérimentale, sans toucher aux mappings MF historiques.
2. **Finaliser la conformité CNDP** puis **lancer la campagne terrain**
   (20–30 étudiants, 150–250 interactions réelles) et publier le **test A/B**
   (t, p, d, IC 95 %) sur les métriques métier éducatives.
3. **Optimiser les connexions SQLite** (mutualisation) pour abaisser la latence.
4. **Enrichir la couverture disciplinaire** et étudier des **embeddings
   sémantiques multilingues** pour la pertinence cross-langue.
5. Viser un **déploiement à l'échelle de l'ENT de l'ENS Meknès**.

---

## Références

[1] Ricci, F., Rokach, L., & Shapira, B. (Eds.). (2022). *Recommender Systems
Handbook* (3e éd.). Springer.
[2] Urdaneta-Ponte, M. C., Mendez-Zorrilla, A., & Oleagordia-Ruiz, I. (2021).
Recommendation systems for education: Systematic review. *Electronics*, 10(14),
1611.
[3] Koren, Y., Bell, R., & Volinsky, C. (2009). Matrix factorization techniques
for recommender systems. *IEEE Computer*, 42(8), 30–37.
[4] Burke, R. (2002). Hybrid recommender systems: Survey and experiments.
*User Modeling and User-Adapted Interaction*, 12(4), 331–370.
[5] He, X., Liao, L., Zhang, H., Nie, L., Hu, X., & Chua, T.-S. (2017). Neural
Collaborative Filtering. *Proceedings of WWW 2017*.
[6] Vaswani, A. et al. (2017). Attention is All You Need. *Proceedings of
NeurIPS 2017*.
[7] Kang, W.-C., & McAuley, J. (2018). Self-Attentive Sequential
Recommendation. *Proceedings of ICDM 2018*.
[8] Sun, F. et al. (2019). BERT4Rec: Sequential Recommendation with
Bidirectional Encoder Representations from Transformer. *Proceedings of CIKM
2019*.
[9] Järvelin, K., & Kekäläinen, J. (2002). Cumulated gain-based evaluation of IR
techniques. *ACM TOIS*, 20(4), 422–446.
[10] Pariser, E. (2011). *The Filter Bubble: What the Internet Is Hiding from
You*. Penguin Press.
[11] Chouldechova, A. (2017). Fair prediction with disparate impact: A study of
bias in recidivism prediction instruments. *Big Data*, 5(2), 153–163.
[12] Royaume du Maroc. (2009). *Loi n° 09-08 relative à la protection des
personnes physiques à l'égard du traitement des données à caractère personnel*.
