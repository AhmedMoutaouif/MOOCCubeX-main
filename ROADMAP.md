# Feuille de route MOOCCubeX — état final (finalisation 23/12/2026)

> Plateforme éducative de recommandation de cours (M2 SIE, ENS Meknès), avec
> expérience A/B officielle `exp_campaign_v1` : **Groupe A = Popularité
> (témoin)**, **Groupe B = Hybride (MF + TF-IDF)**. La campagne réelle compte
> **2 comptes réels** créés (1 TN-A popularité, 1 TN-B hybride) avec **0
> interaction réelle** enregistrée à ce jour ; les nouveaux participants
> s'inscrivent librement via « Créer un compte » (affectation A/B automatique).
> Les 40 comptes préparés initialement créés ont été supprimés de la production
> le 23/12/2026 (sauvegarde `backups/pre_delete_prepared_accounts_20261223_174133/`).
> Un environnement de **démonstration isolé** contient **40 comptes démo**
> (mêmes équilibres) explicitement exclus des statistiques scientifiques.

---

## 1. Cadrage & conformité Loi 09-08

- Stack : **FastAPI** (API), **Streamlit** (frontend), **SQLite**
  (`deployment/app/database/recommendations.db`), **PyTorch** (MF),
  TF-IDF/NumPy + MMR ; **FAISS** expérimental (non servi).
- Dataset : **MOOCCubeX** (Tsinghua / XuetangX).
- Loi 09-08 : consentement obligatoire, pseudonymisation `STU_<hex>`,
  sessions **24 h**, aucun jeton en URL, rôles isolés, CORS/XSRF, droit à
  l'effacement complet (dont Feature Store et cache), rétention campagne + 12
  mois max / logs 90 jours. Politique : `docs/POLITIQUE_CONFIDENTIALITE.md`.
- **Déclaration CNDP** : procédure documentée (`docs/CNDP_DECLARATION.md`) ;
  dépôt et récépissé **à finaliser par l'établissement** avant toute collecte
  réelle.

---

## 2. Données & préparation

| Étape | Script / fichier | Résultat |
|---|---|---|
| Inscriptions | `build_enrollment_dataset.py`, `build_user_course.py` (historique) | 11,8 M lignes brutes |
| Validation / k-core / split temporel | notebooks 01–04 | 373 320 utilisateurs, 3 004 cours, sparsité 99,33 % |
| Ablation α/λ | `analysis/phase2_ablation.py` | α = 0,5, λ = 0,8 retenus |
| Comparatif étendu 8 modèles | `analysis/phase2b_extended_comparison.py` | Hybride production 0,0832 ; Item-KNN 0,1169 ; #8 + MMR 0,1222 |
| Classement des comptes de campagne | `pipelines/prepare_campaign.py` | 40 comptes préparés supprimés de la production le 23/12/2026 ; Excel archivé dans `backups/pre_delete_prepared_accounts_20261223_174133/` |
| Seeding démo isolé | `pipelines/seed_demo_cohort.py` | 40 comptes démo (20 TN / 20 TA, 10 A / 10 B par cellule), base `recommendations_demo.db` |

**Décision** : le modèle de production (`v1`) n'est pas remplacé ; Item-KNN et
l'hybride étendu restent des résultats offline documentés sans favoritisme
artificiel.

---

## 3. Modélisation & personnalisation

- Modèle servi : **Hybride MF (BPR/SVD) + TF-IDF + MMR** (`α = 0,5`,
  `λ = 0,8`), switching cold-start par thèmes, fold-in MF pour les comptes
  `STU_`, XAI.
- Filtre pédagogique partagé A/B : **235 cours éligibles M2 SIE** (6,2 %),
  **173 classables** ; titres FR + originaux chinois, langue réelle `zh`,
  aucun cours inventé.
- Feature Store versionné (`feature_store`, `feature_versions`), registre de
  modèles (`models/versions/registry.json`, actif `v1`), cache Top-K TTL 300 s.
- Mesures : P50 ≈ 30 ms, P95 ≈ 40 ms (serveur), 0 % 5xx ; FAISS ≈ 0,08 ms
  (expérimental, à ne pas confondre avec la latence API).

---

## 4. Déploiement & dashboard simplifié

| Composant | Emplacement | Rôle |
|---|---|---|
| API FastAPI | `deployment/app/main.py` | Auth, `/recommend`, feedback, events, admin |
| Frontend Streamlit | `deployment/frontend/streamlit_app.py` | Espace étudiant fluide + dashboard admin à 6 onglets |
| Base SQLite production | `deployment/app/database/recommendations.db` | Données réelles/préparées/historiques |
| Base SQLite démo isolée | `deployment/app/database/recommendations_demo.db` | 40 comptes démo simulés uniquement |
| ETL | `pipelines/etl_interactions.py` | 113 extraits / 93 chargés / 20 démo rejetés (rapport `data/processed/etl_report.json`) |
| Analytics & dashboard | `deployment/app/services/analytics.py`, `final_dashboard.py` | Métriques, dérives, populations, A/B |
| Expérience A/B | `deployment/app/services/experiment.py` | Affectation persistante stratifiée, Welch, d de Cohen, IC 95 %, garde-fou « Données insuffisantes » |

**Dashboard administrateur final** (`GET /admin/final-dashboard` + Streamlit) :
onglets *Vue réelle (terrain)*, *A/B réel, équité & diversité*, *Qualité,
monitoring & dérives*, *Comparaison hors ligne*, *Démonstration (40 comptes)*,
*Aperçu MMR (λ)* ; noms de cours (FR/original) à côté des IDs, graphes
auto-alimentés depuis SQLite/API, séparation visuelle réel / démo.

---

## 5. Sécurité finale

- Mot de passe admin **fort** (aucun défaut faible) ; rotation automatique
  d'un ancien hash faible ; `MOOCCUBEX_ADMIN_PASSWORD` prioritaire ; secret
  local jamais affiché.
- Sessions Bearer **24 h**, jetons expirés/malformés refusés et purgés,
  révocation des autres sessions au changement de mot de passe, rôle revérifié
  à chaque requête.
- Rôles isolés (`admin` / `student`), routes `/admin/*` protégées,
  cloisonnement entre étudiants.
- CORS explicite (`MOOCCUBEX_CORS_ORIGINS`), refus **403** des requêtes
  mutantes d'origine inconnue (CSRF/XSRF), **aucun jeton dans les URL**.
- Effacement : `DELETE /students/{id}/history` purge recommandations,
  feedback, events, Feature Store et cache ; compte/consentement/A-B
  pseudonymisés conservés.
- Preuves : `analysis/phase9_security_final_check.py` (base isolée) et
  `reports/final/p9_securite_finale.md`.

---

## 6. Nettoyage & livrables finaux

- **Nettoyage** : caches Python / notebooks, anciens `.tools`, anciens
  artefacts démo, bases SQLite de test temporaires et rapports P10 obsolètes
  archivés dans `backups/pre_final_simplification_20261223_014313/` (manifeste
  SHA-256, 694 fichiers) puis retirés de l'arborescence active.
- **Rapport scientifique final** : `reports/final/RAPPORT_MINIPROJET_MOOCCUBEX.md`.
- **Livrables finaux & matrice de conformité** :
  `reports/final/LIVRABLES_FINAUX_FINALISATION.md`.
- **Vérification finale** : `analysis/final_platform_check.py` +
  `analysis/final_platform_check_results.json`.
- **Comptes de campagne réelle** : les 40 comptes préparés et l'Excel
  `data/campaign/accounts_campaign_v1.xlsx` ont été supprimés de l'arborescence
  active le 23/12/2026 et archivés dans
  `backups/pre_delete_prepared_accounts_20261223_174133/` (ne plus distribuer ;
  inscription libre dans l'application).
- **Comptes de démonstration (40)** : `data/demo/accounts_demo_40.xlsx`
  (**confidentiel** — base isolée uniquement) + rapport sans secret
  `data/demo/seed_demo_40_report.json`.
- **Guides** : `docs/GUIDE_ADMINISTRATEUR.md`, `docs/GUIDE_ETUDIANT.md`,
  `docs/POLITIQUE_CONFIDENTIALITE.md`, `docs/CNDP_DECLARATION.md`.

---

## 7. État final des bases (23/12/2026)

### Production — `deployment/app/database/recommendations.db`

- SHA-256 : `23b9836fbb1993cdc84af885382f861f1b74dcd52d661abbd7caa5482780502d`
- Intégrité SQLite : `ok`
- `users = 7` (1 admin, 6 étudiants) ; `students = 6` : **0 `prepared`**,
  4 `historical`, 2 `real` (consentement 1, activés, **0 interaction réelle**).
- Les 40 comptes `prepared` et leurs 40 affectations, 400 événements archivés,
  236 feedbacks archivés et 400 recommandations archivées (données artificielles
  pré-campagne) ont été supprimés ; sauvegarde complète dans
  `backups/pre_delete_prepared_accounts_20261223_174133/` (manifeste SHA-256).
- `exp_campaign_v1 = 2` affectations réelles (TN-A, TN-B) ; `legacy_v1 = 4`
  (gelées, exclues).
- `events = 762` (521 `api_request`, 225 `recommendation_exposure`, 7 `click`,
  6 `view_time`, 3 `completion`), `recommendations = 320`,
  `feedback = 2` (comptes historiques uniquement).
- `sessions = 4` (sessions admin actives de consultation) ; Feature Store =
  108 lignes / 1 version.
- **Aucune interaction artificielle** dans la base de production ; aucun
  réentraînement lourd.
- Excel de campagne `data/campaign/accounts_campaign_v1.xlsx` archivé dans la
  sauvegarde (identifiants supprimés, ne plus distribuer).

### Démonstration isolée — `deployment/app/database/recommendations_demo.db`

- SHA-256 : `b806ad8a58624ed7b9ac4eed3dbab473906b2803eb4f9ed3d7e014e49650dd92`
- Intégrité SQLite : `ok`
- 40 comptes `demo` (20 TN / 20 TA ; 10 TN-A, 10 TN-B, 10 TA-A, 10 TA-B ;
  A=popularité 20, B=hybride 20) + 4 comptes `historical` ; aucun `real` ni
  `prepared`.
- Recommandations issues du vrai moteur, événements simulés marqués demo
  (1 602 événements au total dont 1 364 pour les comptes démo), 98 feedbacks
  (96 démo + 2 historiques), 1 100 recommandations (800 démo + 300 historiques).
- Aucun `sessions` actif ; données strictement séparées de la production.

---

## 8. Actions restantes avant terrain réel

1. Finaliser la **déclaration CNDP** (responsable du traitement, registre,
   transfert international, dépôt, récépissé).
2. Lancer API + Streamlit sur le réseau local (pare-feu `LocalSubnet`, pas de
   NAT Internet), partager le lien de l'application ; les étudiants créent leur
   compte via « Créer un compte » (les anciens identifiants préparés ont été
   supprimés).
3. Collecter les interactions réelles (objectif 20–30 étudiants, 150–250
   interactions) sans jamais modifier l'affectation A/B.
4. Attendre ≥ 5 étudiants évaluateurs par groupe avant toute conclusion A/B ;
   sinon conserver « Données insuffisantes ».
5. Exigence PDF non couverte : **mini-quiz / progression quiz** (non
   implémenté, à signaler honnêtement en soutenance) ; support de présentation
   20 min à préparer par le binôme.
