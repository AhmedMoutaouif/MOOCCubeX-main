# Livrables finaux de finalisation — MOOCCubeX

Date de finalisation : **23/12/2026** — ENS Meknès, M2 SIE (Pr. Abdelaaziz Hessane).
Périmètre : finaliser l'existant sans ajouter de fonctionnalités hors sujet.
Référence principale : `C:\Users\Ahmed\Desktop\RecSys_miniProjet.pdf` ;
gabarit de rapport : `Gabarit du Rapport de Mini-Projet Master SIE 10 à 15 pages.pdf`.

Sauvegarde préalable à tout nettoyage :
`backups/pre_final_simplification_20261223_014313/` (manifeste SHA-256 :
**694 fichiers**).
Base production (état après suppression des 40 comptes préparés le 23/12/2026) :
`23b9836fbb1993cdc84af885382f861f1b74dcd52d661abbd7caa5482780502d`.
Base démonstration isolée :
`b806ad8a58624ed7b9ac4eed3dbab473906b2803eb4f9ed3d7e014e49650dd92`.
Sauvegarde avant suppression des comptes préparés :
`backups/pre_delete_prepared_accounts_20261223_174133/` (base, Excel de
campagne, manifeste SHA-256).

---

## 1. Matrice de conformité au cahier des charges (`RecSys_miniProjet.pdf`)

| Exigence du PDF | État | Preuve / emplacement | Écart ou commentaire |
|---|---|---|---|
| §2.1 Baselines rigoureux (Popularité, Item-Based CF, SVD/MF, TF-IDF), split temporel strict | **Conforme** | Notebooks 01–04 ; `analysis/phase2_ablation.py`, `phase2b_extended_comparison.py` ; résultats `analysis/phase2*` | 8 modèles comparés hors ligne, K = 10 ; sparsité train 99,4 % / 99,33 % selon périmètre documenté. |
| §2.1 Hybridation justifiée (Weighted / Switching / Cascade), cold-start, parcimonie, diversité, précision-complexité | **Conforme** | `deployment/app/services/recommender.py`, `docs/...`, rapport §3 | Architecture retenue : Weighted + Switching + Cascade (MF + TF-IDF + MMR), `α = 0,5`, `λ = 0,8` ; fold-in MF pour comptes `STU_` ; fallback thèmes puis popularité. |
| §2.2 Choix d'une piste principale parmi 5 ; Piste 2 (Two-Tower/ANN, FAISS) explorée hors ligne | **Conforme** | Rapport §1.2 et §3 ; résultats FAISS offline | Piste 2 déclarée ; FAISS reste expérimental, non servi ; le modèle servi ne remplace pas le modèle `v1` validé. |
| §3.1 Dataset public éducatif MOOCCubeX | **Conforme** | Données brutes `scripts/`, `data/processed/`, `models/` ; 3 781 cours avec titres FR | Cours, IDs et titres originaux réels ; aucun cours inventé. |
| §3.2 Option données synthétiques avec évaluation critique et séparation obligatoire hors ligne / simulé / réel | **Conforme** | Base `recommendations_demo.db` isolée, 40 comptes `demo` (`is_demo=1`), `pipelines/seed_demo_cohort.py`, rapport §2.2 et §4.1 | Les données simulées sont marquées démo, exclues des statistiques et tests A/B ; jamais présentées comme participants réels. |
| §3.3 Terrain : minimum 20–30 étudiants M2 SIE TN + TA, 150–250 interactions réelles | **Non satisfait à ce jour** | Base production : **0 compte `prepared`** (les 40 comptes préparés ont été supprimés le 23/12/2026), 2 comptes `real` (1 TN-A popularité, 1 TN-B hybride) créés le 22/12, **0 feedback / clic / temps / complétion réels** ; nouveaux participants via inscription libre | Exigence structurelle non masquée : le dashboard et le rapport affichent **« Données insuffisantes »**. Les 40 comptes démo ne remplacent jamais le terrain. Collecte réelle à réaliser avant soutenance. |
| §3.3 Onboarding 3–5 thèmes | **Conforme** | `/themes`, `RegisterRequest`, interface étudiant, `student_themes` | Validation 3 à 5 thèmes parmi 16 disciplines canoniques. |
| §3.3 Loi marocaine 09-08 : consentement, pseudonymisation, reset/delete | **Conforme (outillage)** | Consentement obligatoire, `STU_<hex>`, sessions 24 h, aucun jeton en URL, `DELETE /students/{id}/history`, `docs/POLITIQUE_CONFIDENTIALITE.md` | Déclaration CNDP à déposer par l'établissement : voir `docs/CNDP_DECLARATION.md` ; récépissé non encore obtenu. |
| §4 Architecture imposée : frontend étudiant + admin temps réel, FastAPI `/recommend/{user_id}`, `/feedback`, `/admin/metrics`, exclusion des cours consultés/validés, cache Top-K, P95 < 100 ms | **Conforme** | `deployment/app/main.py`, `deployment/frontend/streamlit_app.py`, `analysis/phase5_benchmark_results.json` | Routes présentes ; exclusion vérifiée (feedback + événements) ; cache TTL 300 s ; P50 ≈ 30 ms, P95 ≈ 40 ms (serveur, < 100 ms). |
| §4 Feature Store versionné, modèle sérialisé hybride + ANN optionnel, logs horodatés, monitoring/dérives, Data Warehouse/ETL & retraining | **Conforme** | `feature_store` / `feature_versions`, `models/versions/registry.json` (actif `v1`), `pipelines/etl_interactions.py`, `data/processed/etl_report.json`, `final_dashboard.py` | ETL : 113 extraits / 93 chargés / 20 démo rejetés ; statut ETL `ok` ; dérives exposées dans le dashboard. |
| §5 Dashboard admin : qualité ranking (Precision/Recall/nDCG/HR/MRR) hybride vs baselines | **Conforme** | Onglet « Comparaison hors ligne » ; `analysis/phase2*`, `/admin/model-comparison`, `/admin/quality-metrics` | Métriques hors ligne réelles ; NDCG@10 production hybride 0,0832 ; Item-KNN 0,1169 et hybride étendu + MMR 0,1222 documentés honnêtement. |
| §5 Diversité ILD/Coverage/Novelty et MMR λ interactif ∈ [0, 1] | **Conforme** | `GET /admin/mmr-preview`, onglet « Aperçu MMR (λ) », `recommender.intra_list_diversity` | Curve interactive testée (λ = 0,0 / 0,5 / 1,0 → ILD variable) ; aperçu en lecture seule, sans journalisation. |
| §5 Métriques éducatives : complétion, progression mini-quiz, diversité disciplinaire, satisfaction déclarée, cohortes TN/TA, click-trap | **Partiellement conforme** | Complétion, diversité disciplinaire, satisfaction déclarée, exposition par langue/catégorie, cohortes TN/TA et click-trap disponibles dans `final_dashboard.py` | **Progression mini-quiz non implémentée** (hors périmètre finalisation) : à signaler honnêtement en soutenance ; aucun résultat inventé. |
| §5 Table A/B : Baseline A vs Hybride B, test t de Student/Welch, p-value, Cohen d, équité, exposition langue/catégorie | **Conforme (moteur), Données insuffisantes (réel)** | `deployment/app/services/experiment.py`, onglet « A/B réel, équité & diversité », `compute_ab_test` | Implémentation complète ; avec 2 comptes réels et 0 évaluateur par groupe, le statut est **Données insuffisantes**. Le bloc démo est descriptif et explicitement exclu des tests/conclusions. |
| §5 Monitoring opérationnel : latence moyenne/P95 vs 100 ms, volume d'interactions live, alertes dérive, dernier cycle ETL/retraining | **Conforme** | `compute_monitoring_metrics`, `feature_store_monitoring`, onglet « Qualité, monitoring & dérives » | Latences mesurées, volume, alertes dérives, statut ETL et registre modèles affichés. |
| §7 Rubrique : rigueur scientifique (5), données + terrain TN/TA + audit critique (3), déploiement + dashboard (5), éthique/diversité/Model Card (3), livrables/défense (4) | **Partiellement atteint** | Rapport final, dashboard, `docs/`, ce document | Le point « terrain réel » et la soutenance restent à compléter ; tous les manques sont explicitement listés section 8. |
| Gabarit du rapport : page de garde, résumés FR/EN, table des matières, sections 1–6, tableaux 1–4, références [1]–[12], 10–15 pages hors annexes | **Conforme (à compléter par le binôme)** | `reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md` | Résumé FR 150–200 mots, abstract EN 120–180 mots, tableaux 1–4 et 12 références présents ; nom du groupe, membres et lien du dépôt à renseigner avant dépôt du 25/12/2026. |
| Livrables : notebooks exécutés/commentés, code plateforme déployée, rapport, support oral 20 min | **Partiellement prêt** | Notebooks `notebooks/`, code `deployment/`, rapport final | Support de présentation orale 20 min non inclus dans ce dépôt (à préparer par le binôme). |

---

## 2. Éléments supprimés / archivés et justification

Sauvegarde complète préalable :
`backups/pre_final_simplification_20261223_014313/` avec
`BACKUP_INFO.txt` et `MANIFEST_SHA256.json` (694 fichiers).
Aucun élément scientifique, modèle, notebook, donnée historique MOOCCubeX ni
base de production n'a été supprimé lors de cette étape.

### Suppression des 40 comptes préparés (23/12/2026)

À la demande explicite de l'utilisateur, les **40 comptes `prepared`** de la
campagne, leurs **40 affectations** `exp_campaign_v1` et leurs données
artificielles pré-campagne archivées (400 événements, 236 feedbacks,
400 recommandations, 40 affectations dans `*_archive`) ont été supprimés de la
base de production. Sauvegarde complète préalable :
`backups/pre_delete_prepared_accounts_20261223_174133/`
(`recommendations.db.before`, `accounts_campaign_v1.xlsx`, manifeste SHA-256).
Les 2 comptes réels, les 4 comptes historiques, l'administrateur, les
recommandations/événements historiques et le Feature Store sont intacts.
L'ancien Excel `data/campaign/accounts_campaign_v1.xlsx` est archivé dans cette
sauvegarde et ne doit plus être distribué ; les nouveaux participants
s'inscrivent via l'onglet « Créer un compte ».

### Supprimés de l'arborescence active (copies conservées dans la sauvegarde)

| Élément | Raison |
|---|---|
| `.tools/`, `deployment/.tools/` | Outils locaux/caches sans référence dans le code de production. |
| `.ipynb_checkpoints/`, `notebooks/.ipynb_checkpoints/`, tous `__pycache__/` | Caches régénérés automatiquement, sans valeur scientifique. |
| `user_course.db` (≈ 40 Mo) | Intermédiaire dérivé non référencé par la plateforme. |
| `analysis/_phase5_admin_isolated.db`, `_phase6_isolated.db`, `_phase7_isolated.db`, `_phase8_isolated.db`, `_phase8_admin_rotation.db` | Bases SQLite temporaires de tests de phases antérieures, remplacées par les copies isolées à la volée. |
| `analysis/_phase10_validation_log.txt` | Journal temporaire obsolète. |
| `data/demo/accounts_demo_5tn_5ta.xlsx`, `data/demo/seed_demo_report.json` | Anciens artefacts démo (5 TN / 5 TA) remplacés par le jeu officiel de 40 comptes. |
| `data/campaign/prepare_campaign_report.log` | Journal obsolète, remplacé par les rapports structurés. |
| 4 sessions admin de test dans `recommendations_demo.db` | Nettoyage de la base démo isolée (sessions = 0) ; sauvegarde antérieure conservée ; empreinte mise à jour. |
| 3 sessions de test (2 admin, 1 étudiant réel) dans `recommendations.db` | Jetons d'authentification éphémères créés lors des tests des 22/12 ; sauvegarde préalable dans `backups/prod_sessions_cleanup_20261223/recommendations.db.before` ; aucune donnée métier modifiée ; `sessions = 0`. |
| Doublons de notebooks `01_EDA.ipynb.ipynb`, `15_hybrid_content_features.ipynb.ipynb` | Renommés en noms propres, sans perte de contenu. |

### Archivés hors arborescence active (copies dans `archived_pre_p11/`)

| Élément | Raison |
|---|---|
| `reports/final/p10_livrables_finaux.md` | Rapport P10 obsolète, remplacé par le présent document. |
| `reports/final/phase10_validation_finale.md`, `analysis/phase10_final_deliverables_check.py`, `analysis/phase10_final_deliverables_results.json` | Validation P10 remplacée par `analysis/final_platform_check.py` et `analysis/final_platform_check_results.json`. |

### Conservés volontairement

- Données brutes MOOCCubeX (`scripts/`, ≈ 16 Go), `data/processed/` (≈ 1,5 Go),
  `models/` (≈ 477 Mo), notebooks exécutés, résultats scientifiques
  (`analysis/phase1*` à `phase9*`, figures, CSV), rapports historiques,
  `backups/` (≈ 2,5 Go), `.venv/` local, `course_metadata_light(1).csv`
  (référencé par le code), `docs/` de l'upstream.

---

## 3. Architecture simplifiée finale

```
                    ┌─────────────────────────────────────────────┐
                    │  Streamlit (port 8501)                      │
                    │  - Espace étudiant (login, thèmes, recos,   │
                    │    feedback, events, gestion données)       │
                    │  - Dashboard admin (6 onglets)              │
                    └───────────────┬─────────────────────────────┘
                                    │ HTTP JSON (Bearer, sans jeton URL)
                    ┌───────────────▼─────────────────────────────┐
                    │  FastAPI (port 8000, deployment/app/main.py)│
                    │  Auth/sessions 24 h · /recommend/{id} ·     │
                    │  /feedback · /events · /admin/*             │
                    └───────┬───────────────────┬─────────────────┘
                            │                   │
          ┌─────────────────▼───────┐   ┌───────▼─────────────────┐
          │ Moteur hybride          │   │ Services analytics      │
          │ MF (BPR/SVD) + TF-IDF   │   │ A/B Welch/Cohen ·       │
          │ α=0,5 · MMR λ=0,8       │   │ qualité, diversité,     │
          │ folding MF + switching  │   │ dérives, monitoring,    │
          │ filtre M2 SIE + cache   │   │ populations réelles/démo│
          └────────────┬────────────┘   └───────────┬─────────────┘
                       └────────────┬───────────────┘
                                    │
              ┌─────────────────────▼─────────────────────┐
              │ SQLite                                    │
              │  PROD : recommendations.db (réel/historique) │
              │  DEMO : recommendations_demo.db (isolée)  │
              │  Feature Store versionné · ETL            │
              └───────────────────────────────────────────┘
```

Règles structurantes :
- **A = popularité (témoin)**, **B = hybride** (`exp_campaign_v1`), affectation
  persistante et jamais modifiée ;
- **production** : comptes `real` et `historical` (0 `prepared` restant) ;
- **démo** : base séparée via `MOOCCUBEX_DB_PATH`, comptes `is_demo=1`,
  toujours exclus des statistiques scientifiques ;
- un seul moteur de recommandation, un seul dashboard admin à 6 onglets
  (`Vue réelle (terrain)`, `A/B réel, équité & diversité`, `Qualité,
  monitoring & dérives`, `Comparaison hors ligne`, `Démonstration (40
  comptes)`, `Aperçu MMR (λ)`).

---

## 4. Fichiers modifiés / créés

### Documentation et pilotage

| Fichier | Nature |
|---|---|
| `README.md` | Réécrit : présentation, architecture, installation, lancement production/démo, seeding, limites, index docs. |
| `ROADMAP.md` | Réécrit : état final 23/12/2026, convention A/B, nettoyage, état des bases, actions restantes. |
| `.gitignore` | Complété (bases démo, Excel confidentiels, backups, environnements, dossiers MOOCCubeX générés). |
| `deployment/requirements.txt` | Nettoyé : dépendances réellement utilisées par la plateforme. |
| `docs/GUIDE_ADMINISTRATEUR.md` | Réécrit : lancement, variables, comptes, 6 onglets, endpoints, sécurité. |
| `docs/GUIDE_ETUDIANT.md` | Réécrit selon l'interface actuelle (parcours fluide, λ, « Mes recommandations », 09-08). |
| `reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md` | Mis à jour : état réel des bases, 2 comptes réels sans interaction, démo isolée, limites et Model Card. |
| `reports/final/LIVRABLES_FINAUX_FINALISATION.md` | **Créé** : ce document. |
| `analysis/final_platform_check.py` | **Créé** : vérification finale lecture seule + parcours API sur copie isolée. |
| `analysis/phase9_security_final_check.py` | Mis à jour : empreinte production attendue et volumes (762 events / 320 recs), contrôle des sessions expirées. |
| `pipelines/seed_campaign_simulation.py` | **Créé** : seed de simulation isolé des 40 comptes de campagne avec évaluations par étudiant (base dédiée, production/démo intactes). |

### Plateforme et données

| Fichier | Nature |
|---|---|
| `deployment/frontend/streamlit_app.py` | Parcours étudiant simplifié et fluide ; dashboard admin final à 6 onglets ; « Mes recommandations » ; MMR interactif ; séparation réel/démo. |
| `deployment/app/services/final_dashboard.py` | Bloc démo séparé, statut ETL, métriques de démonstration descriptives, libellés de monitoring. |
| `pipelines/seed_demo_cohort.py` | Seeding démo 40 comptes, réutilisable/idempotent/réversible (voir section 5). |
| `deployment/app/database/recommendations_demo.db` | **Créée** : base démo isolée (40 comptes démo + 4 historiques), empreinte `b806ad8a…`. |
| `data/demo/accounts_demo_40.xlsx` | **Créé** : Excel confidentiel des 40 comptes démo (non versionné). |
| `data/demo/seed_demo_40_report.json` | **Créé** : rapport de seeding sans secret. |
| `data/demo/accounts_demo_5tn_5ta.xlsx`, `data/demo/seed_demo_report.json` | Supprimés (remplacés par le jeu de 40). |
| `notebooks/01_EDA.ipynb`, `notebooks/15_hybrid_content_features.ipynb` | Renommés (suppression du double `.ipynb`). |

Les autres modules (`main.py`, `recommender.py`, `experiment.py`,
`analytics.py`, `feature_store.py`, ETL, notebooks et résultats scientifiques)
sont conservés dans leur état validé.

---

## 5. Script de seeding et résultats

Script : `pipelines/seed_demo_cohort.py`.

Commandes (depuis la racine du projet) :

```powershell
python pipelines\seed_demo_cohort.py                    # dry-run (lecture seule)
python pipelines\seed_demo_cohort.py --apply            # construit si absent
python pipelines\seed_demo_cohort.py --apply --rebuild  # reconstruit la base démo
python pipelines\seed_demo_cohort.py --apply --rollback # retire la base démo
```

Caractéristiques vérifiées :
- **40 comptes de démonstration** réutilisés depuis les profils initialement
  préparés pour la campagne (désormais supprimés de la production) :
  20 TN + 20 TA ; matrice exacte **TN-A=10, TN-B=10, TA-A=10, TA-B=10**
  (A=20 popularité, B=20 hybride) ;
- 10 archétypes thématiques cohérents avec la formation (IA, ML, Deep
  Learning, Python, Data Science, systèmes de recommandation, technologies
  éducatives, NLP, Blockchain, mathématiques/statistiques), 4 cellules par
  profil avec variation identique A/B ;
- recommandations produites par le **moteur réel** (`recommend_with_meta`),
  expositions/clics/temps/complétions/notes 1–5/commentaires variés,
  historiques datés et cohérents ; aucune fabrication favorisant
  artificiellement l'hybride ;
- données strictement marquées démo (`users.is_demo=1`,
  `students.account_type='demo'`, rapport `demo_only` /
  `not_real_participants` / `excluded_from_scientific_stats`) ;
- aucune écriture dans la base de production : source lue en lecture seule,
  cible isolée `deployment/app/database/recommendations_demo.db` ;
- mot de passe démo partagé uniquement dans l'Excel confidentiel (jamais
  journalisé ni imprimé ; surcharge possible via `MOOCCUBEX_DEMO_PASSWORD`) ;
- **idempotence confirmée** : l'exécution de contrôle finale a affiché
  `IDEMPOTENT : base demo deja seedee et conforme (40 comptes, demo40-v2).
  Aucune ecriture.` et les empreintes production/démo sont restées inchangées
  pendant le seed (`b806ad8a…` pour la démo). L'empreinte production actuelle
  après suppression des comptes préparés est `23b9836f…`.

Contenu de la base démo : 40 comptes `demo` + 4 `historical` ; 800
recommandations démo, 96 feedbacks démo, 1 364 événements démo
(1 602 événements au total avec l'historique), 0 session.

### Seed de simulation des 40 comptes de campagne (sans toucher la production)

Script : `pipelines/seed_campaign_simulation.py`. Il produit une base
**isolée** `deployment/app/database/recommendations_campagne_simulation.db`
(copie de la production limitée aux 40 comptes de campagne et aux
historiques), avec recommandations issues du moteur réel et évaluations
simulées pour **chaque compte** (1 à 4 notes par compte, 96 feedbacks au
total ; 48 notes par groupe, moyennes A = 3,938 et B = 3,625, sans
favoritisme artificiel). Les hashes des mots de passe campagne existants sont
conservés dans cette base isolée ; l'Excel `accounts_campaign_v1.xlsx` est
désormais archivé dans `backups/pre_delete_prepared_accounts_20261223_174133/`
(comptes correspondants supprimés de la production). Sortie sans secret :
`data/campaign/seed_campaign_simulation_report.json`
(`simulation_only=true`, `not_real_participants=true`). Commandes :
`python pipelines\seed_campaign_simulation.py` (dry-run),
`--apply`, `--apply --rebuild`, `--apply --rollback`. La production et la base
démo (`b806ad8a…`) n'ont pas été modifiées par ce seed ; ces évaluations
simulées ne doivent jamais être comptées dans les résultats scientifiques
réels. Lancement avec cette base :
`$env:MOOCCUBEX_DB_PATH="...\recommendations_campagne_simulation.db"` avant de
démarrer l'API et Streamlit.

---

## 6. Excel des 40 comptes de démonstration

- Chemin : `data/demo/accounts_demo_40.xlsx` (**confidentiel**, ignoré par
  Git) ;
- Feuilles : `Comptes demo 40` et `Avertissement` ;
- 40 lignes, colonnes : `user_id`, `first_name`, `last_name`, `email`,
  `cohort`, `group`, `model`, `model_label`, `experiment_version`,
  `account_type`, `profil_thematique`, `interets_fr`, `login_identifier`,
  `demo_password`, `must_change_password` ;
- Répartition vérifiée : TN=20, TA=20 ; A=20, B=20 ; TN-A=10, TN-B=10,
  TA-A=10, TA-B=10 ; popularité=20, hybride=20 ; 40 identifiants uniques ;
  40 mots de passe non vides ; mot de passe partagé identique pour les 40 ;
- Utilisable **uniquement** avec la base démo isolée
  (`MOOCCUBEX_DB_PATH=...recommendations_demo.db`) et le bandeau
  « Compte de DÉMONSTRATION » ;
- Ancien Excel de campagne : `accounts_campaign_v1.xlsx` (40 comptes préparés
  supprimés le 23/12/2026, mots de passe temporaires individuels) — **archivé**
  dans `backups/pre_delete_prepared_accounts_20261223_174133/`, ne plus
  distribuer ; les participants réels s'inscrivent librement dans
  l'application, affectation A/B automatique et équilibrée par cohorte.

---

## 7. Commandes de lancement

### Production (poste / réseau local de l'établissement)

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
$env:MOOCCUBEX_ADMIN_PASSWORD = "<mot-de-passe-long-et-unique>"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# Second terminal
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
python -m streamlit run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

Accès étudiants : `http://<IP_DU_SERVEUR>:8501` ; santé API :
`http://<IP_DU_SERVEUR>:8000/health`. Pour le réseau local, ouvrir les ports
8501/8000 uniquement vers `LocalSubnet` (jamais de NAT/Internet) :

```powershell
New-NetFirewallRule -DisplayName "MOOCCubeX Streamlit 8501" -Direction Inbound -Protocol TCP -LocalPort 8501 -RemoteAddress LocalSubnet -Action Allow
New-NetFirewallRule -DisplayName "MOOCCubeX API 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress LocalSubnet -Action Allow
```

### Démonstration isolée (40 comptes démo)

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
$env:MOOCCUBEX_DB_PATH = "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment\app\database\recommendations_demo.db"
$env:MOOCCUBEX_ADMIN_PASSWORD = "<mot-de-passe-admin-demo>"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
# Second terminal : même MOOCCUBEX_DB_PATH puis
python -m streamlit run frontend\streamlit_app.py
```

### Vérifications

```powershell
python analysis\final_platform_check.py
python analysis\phase9_security_final_check.py
python pipelines\seed_demo_cohort.py
```

---

## 8. Résultats des tests

Dernière exécution : `analysis/final_platform_check.py` →
`analysis/final_platform_check_results.json` (**35/35 contrôles OK**, aucun
secret dans le JSON).

| Contrôle | Résultat |
|---|---|
| Production : intégrité `ok`, SHA `23b9836f…`, 6 étudiants (0 préparé, 4 historiques, 2 réels), 0 démo, 0 affectation préparée, 2 affectations campagne réelles TN-A/TN-B, 762 events, 320 recs, 2 feedbacks historiques, `legacy_v1=4`, Feature Store 108 / 1 version, 4 sessions admin actives | **OK** |
| Démo : intégrité `ok`, SHA `b806ad8a…`, 40 démo + 4 historiques, 0 réel/préparé, 20 TN / 20 TA, 10/10/10/10, A=20 popularité / B=20 hybride, 800 recs / 96 feedbacks / 1 364 events démo, 0 session | **OK** |
| Excel démo 40 comptes : 2 feuilles, 40 lignes, colonnes attendues, équilibres exacts, 40 identifiants uniques, 40 mots de passe non vides, mot de passe partagé (valeur jamais affichée) | **OK** |
| Excel campagne archivé (comptes supprimés) : 40 lignes, 20 TN / 20 TA, 20 A / 20 B, 10/10/10/10, 40 mots de passe temporaires non vides, dans la sauvegarde | **OK** |
| Rapport de seeding : marqueurs `demo_only`, `not_real_participants`, `excluded_from_scientific_stats`, `isolated_database`, aucun mot de passe | **OK** |
| Documentation et absence de secrets dans les livrables ; anciens comptes démo faibles absents du guide admin | **OK** |
| Nettoyage : éléments obsolètes absents de l'arborescence active, sauvegarde + manifeste SHA-256 (694 fichiers) présents ; notebooks renommés présents | **OK** |
| Parcours API sur copie isolée : login admin, dashboard final (populations 2 réels / 0 préparé / 4 historiques / 0 démo, mention « Données insuffisantes », ETL `ok`), inscription avec affectation A/B persistante, recommandations personnalisées avec titres FR, feedback + commentaire, événements clic/temps/complétion, refus d'un type invalide (400), liste des évaluations avec noms de cours, rafraîchissement excluant les cours évalués/consultés, MMR λ ∈ [0, 1] avec ILD variable, cloisonnement 403 (accès croisé et routes admin), suppression d'historique (events/feedback/recos effacés, compte/consentement/A-B conservés), personnalisation distincte selon thèmes, compilation Python des modules clés | **OK** |
| Production et démo strictement inchangées après vérification (SHA-256 identiques avant/après) | **OK** |

Autres preuves antérieures conservées :
- `analysis/phase9_security_final_check.py` (contrôles sécurité sur base
  isolée) → `analysis/phase9_security_final_results.json` ;
- test de flux backend complet (`TestClient`, base temporaire) et rendu /
  interactions Streamlit via `streamlit.testing.v1.AppTest` : aucun exception
  runtime, seuls des avertissements de dépréciation `use_container_width` ;
- seeding : dry-run + `--apply` idempotent (sortie et empreintes inchangées).

Limite de validation : aucun test navigateur de bout en bout avec un vrai
navigateur n'a été exécuté dans cet environnement ; la validation UI repose sur
`AppTest` et les contrôles API.

---

## 9. Exigences du professeur encore non satisfaites

1. **Terrain réel TN/TA (exigence §3.3 structurante)** : objectif minimum
   20–30 étudiants M2 SIE et 150–250 interactions réelles. État actuel :
   0 compte préparé (les 40 comptes préparés ont été supprimés le 23/12/2026)
   + 2 comptes réels créés (1 TN-A popularité, 1 TN-B hybride) avec **0 feedback
   et 0 interaction implicite réelle**. Le dashboard et le rapport affichent
   **« Données insuffisantes »** ; les 40 comptes démo isolés ne comptent pas.
   Les nouveaux participants s'inscrivent librement via « Créer un compte ».
2. **Déclaration CNDP** : procédure et checklist présentes dans
   `docs/CNDP_DECLARATION.md`, mais le dépôt et le récépissé restent à
   finaliser par l'établissement avant toute collecte réelle.
3. **Progression mini-quiz** : non implémentée ; à signaler honnêtement en
   soutenance, sans fabriquer de métrique.
4. **Rapport** : renseigner les placeholders de page de garde (groupe, noms du
   binôme, cohortes, lien du dépôt) avant le dépôt du 25/12/2026.
5. **Soutenance** : support de présentation orale de 20 minutes (10 min
   présentation + 5 min démonstration + 5 min questions) à préparer par le
   binôme.
6. **Validation navigateur réelle** : non réalisée ici (à faire sur le poste de
   démonstration avant la soutenance).
