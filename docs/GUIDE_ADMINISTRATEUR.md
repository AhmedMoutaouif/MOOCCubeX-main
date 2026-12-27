# Guide administrateur — MOOCCubeX (M2 SIE)

## Révision SIE · hébergement et mesures

Avant toute opération, consulter [la procédure de sauvegarde et de déploiement](EXPLOITATION_SIE.md). La base de référence en ligne est PostgreSQL, schéma mooccubex. La suite décrit aussi les archives locales. Isoler la démo dans un processus sans MOOCCUBEX_DATABASE_URL.

Le tableau propose une actualisation manuelle ou à 15, 30 et 60 secondes. En suivi technique, les quiz utilisent le dernier score par personne, le seuil de 60/100 et la progression des seuls participants ayant plusieurs tentatives. Les écarts TN − TA exigent les deux dénominateurs. Une valeur absente ne vaut pas zéro. Les observations isolées et l’ancien fichier etl_report.json ne sont pas des résultats de campagne.

Ce guide décrit l'installation, le lancement en production et en démonstration
isolée, les comptes, le dashboard administrateur et les règles de sécurité.

---

## 1. Contenu de la plateforme

| Composant | Rôle | Port par défaut |
|---|---|---|
| **API FastAPI** (`deployment/app/main.py`) | Authentification, recommandations, événements, feedback, administration | **8000** |
| **Interface Streamlit** (`deployment/frontend/streamlit_app.py`) | Parcours étudiant + dashboard administrateur | **8501** |
| **Base SQLite locale** (`deployment/app/database/recommendations.db`) | Comptes réels/préparés/historiques, affectations A/B, interactions | — |
| **Base SQLite démo isolée** (`deployment/app/database/recommendations_demo.db`) | 40 comptes `demo` simulés uniquement | — |

Variables d'environnement utiles :

| Variable | Effet |
|---|---|
| `MOOCCUBEX_ADMIN_PASSWORD` | Mot de passe administrateur (prioritaire, jamais journalisé) |
| `MOOCCUBEX_ADMIN_ID` | Identifiant admin (défaut `admin`) |
| `MOOCCUBEX_DB_PATH` | Chemin de la base SQLite à utiliser |
| `MOOCCUBEX_API_URL` | URL de l'API pour le frontend (défaut `http://127.0.0.1:8000`) |
| `MOOCCUBEX_CORS_ORIGINS` | Origines CORS autorisées séparées par des virgules |
| `MOOCCUBEX_DEMO_PASSWORD` | Surcharge optionnelle du mot de passe démo (base isolée uniquement) |

---

## 2. Installation

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
python -m pip install -r requirements.txt
```

---

## 3. Lancement — production (campagne réelle)

### Terminal 1 — API FastAPI

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
$env:MOOCCUBEX_ADMIN_PASSWORD = "un-mot-de-passe-long-et-unique"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

### Terminal 2 — Interface Streamlit

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment"
python -m streamlit run frontend\streamlit_app.py --server.address 127.0.0.1 --server.port 8501
```

- **Étudiants** : `http://<IP_DU_SERVEUR>:8501`
- **API (santé)** : `http://<IP_DU_SERVEUR>:8000/health`

> **Réseau local seulement** : écouter sur `0.0.0.0` uniquement si les postes
> étudiants doivent s'y connecter, et créer les règles de pare-feu limitées à
> `LocalSubnet`. Ne jamais configurer de redirection NAT/Internet ; les
> protections CORS/XSRF Streamlit restent activées.

```powershell
New-NetFirewallRule -DisplayName "MOOCCubeX Streamlit 8501" -Direction Inbound -Protocol TCP -LocalPort 8501 -RemoteAddress LocalSubnet -Action Allow
New-NetFirewallRule -DisplayName "MOOCCubeX API 8000" -Direction Inbound -Protocol TCP -LocalPort 8000 -RemoteAddress LocalSubnet -Action Allow
```

### Mot de passe administrateur

Le mot de passe n'est **jamais** codé en dur ni affiché dans les logs :

- si `MOOCCUBEX_ADMIN_PASSWORD` est défini, le compte `admin` est créé ou son
  mot de passe est remplacé par cette valeur ;
- si la variable est absente et qu'aucun admin fort n'existe, un mot de passe
  aléatoire est généré et déposé dans `deployment\.admin_password` (fichier
  local confidentiel, jamais versionné) ;
- sessions Bearer **24 h**, purge des jetons expirés, révocation des autres
  sessions lors d'un changement de mot de passe, rôle revérifié à chaque
  requête, CORS restrictif et refus (403) des requêtes mutantes d'origine
  inconnue, aucun jeton accepté dans l'URL.

---

## 4. Lancement — démonstration isolée (40 comptes démo)

La démonstration repose sur une base **strictement séparée**
(`recommendations_demo.db`) : **40 comptes étudiants**, **20 TN + 20 TA**, avec
**TN A=10, TN B=10, TA A=10, TA B=10** (totaux A=20, B=20). Les comptes
réutilisent les 40 profils préparés existants et sont marqués
`account_type='demo'` / `is_demo=1` ; **aucune donnée démo n'entre dans les
statistiques réelles ou le test A/B scientifique**.

Le classeur **confidentiel** `data/demo/accounts_demo_40.xlsx` contient les
identifiants, le mot de passe démo partagé, la cohorte, le groupe A/B et le
profil thématique (feuilles « Comptes demo 40 » et « Avertissement »). Ne
jamais diffuser ce fichier ni son mot de passe dans un rapport ou un journal.

```powershell
cd "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main"
python pipelines\seed_demo_cohort.py                 # dry-run (lecture seule)
python pipelines\seed_demo_cohort.py --apply         # construit si absent
python pipelines\seed_demo_cohort.py --apply --rebuild
python pipelines\seed_demo_cohort.py --apply --rollback

cd deployment
$env:MOOCCUBEX_DB_PATH = "C:\Users\Ahmed\Desktop\msi\S3\SR & Technologie Blockchaine\Project\MOOCCubeX-main\deployment\app\database\recommendations_demo.db"
$env:MOOCCUBEX_ADMIN_PASSWORD = "un-mot-de-passe-admin-demo"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Dans un second terminal, définir le **même** `MOOCCUBEX_DB_PATH` puis lancer :

```powershell
python -m streamlit run frontend\streamlit_app.py
```

Le script de seeding est reproductible, **idempotent** (`--apply` sur une base
déjà seedée ne modifie rien), **réversible** (`--rollback` déplace base, Excel
et rapport dans `backups/`) et ne touche jamais à la base de production.

---

## 5. Comptes

| Type | Identifiant | Accès / mot de passe | Usage |
|---|---|---|---|
| Administrateur | `admin` (ou `MOOCCUBEX_ADMIN_ID`) | `MOOCCUBEX_ADMIN_PASSWORD` ou secret local | Dashboard admin |
| Comptes campagne réels | `STU_<hex>` réels | Inscription libre via l'onglet « Créer un compte » | Terrain réel TN/TA ; les 40 comptes préparés ont été supprimés le 23/12/2026 |
| Comptes démo (40) | `STU_<hex>` | Excel confidentiel `data/demo/accounts_demo_40.xlsx` (mot de passe démo partagé) | Démonstration en base isolée uniquement |
| Comptes historiques (4) | `U_…` | — | Données historiques, exclus des stats de campagne |

Les mots de passe ne sont jamais affichés par l'API ni écrits dans les
rapports/logs. Les comptes `prepared`, `historical` et `demo` sont exclus des
statistiques réelles ; seuls les comptes `real` de `exp_campaign_v1` comptent.
L'ancien Excel `accounts_campaign_v1.xlsx` est archivé dans
`backups/pre_delete_prepared_accounts_20261223_174133/` et ne doit plus être
distribué.

---

## 6. Dashboard administrateur (Streamlit)

Le dashboard se charge automatiquement depuis `GET /admin/final-dashboard`
(bouton « Actualiser les données » pour forcer un rechargement) et comporte
6 onglets :

1. **Vue réelle (terrain)** — populations (`real`, `prepared`, `historical`,
   `demo`), objectifs 20–30 étudiants / 150–250 interactions, alertes
   « Données insuffisantes ».
2. **A/B réel, équité & diversité** — A/B par étudiant (Welch, p-value,
   d de Cohen, IC 95 %), équité cohortes TN/TA, langue, diversité (ILD,
   Coverage, Novelty), piège du clic.
3. **Qualité, monitoring & dérives** — latences P50/P95/P99 (cible
   P95 < 100 ms), cache, erreurs API, distribution des scores, évolution des
   interactions, data/feature/concept drift, qualité en ligne, ETL, registre
   des modèles, Feature Store.
4. **Comparaison hors ligne** — modèles holdout et ablations α/λ.
5. **Démonstration (40 comptes)** — synthèse réservée aux comptes démo
   (matrice TN/TA × A/B, notes, interactions, stratégies, coverage/ILD/novelty,
   top cours) avec avertissement explicite « données simulées ».
6. **Aperçu MMR (λ)** — aperçu interactif λ ∈ [0, 1] pour un étudiant réel ou
   démo, avec titres FR/original, domaines M2 SIE, scores, explications et ILD ;
   lecture seule (aucune écriture/exposition en base).

### API principales (accès admin requis)

| Endpoint | Description |
|---|---|
| `GET /admin/final-dashboard` | Données consolidées du dashboard (réel + démo) |
| `GET /admin/mmr-preview?user_id=…&lambda_param=…&top_k=…` | Aperçu MMR lecture seule |
| `GET /admin/monitoring` | Monitoring, ETL, registre |
| `GET /admin/ab-test` | Rapport A/B (version `exp_campaign_v1`) |
| `GET /admin/experiment-progress` | Avancement terrain (objectifs, funnel) |
| `GET /admin/metrics`, `/admin/quality-metrics`, `/admin/drift` | Métriques globales, qualité, dérives |
| `GET /admin/model-comparison`, `/admin/offline-study`, `/admin/pedagogy-audit` | Comparaison hors ligne, étude, audit pédagogique |
| `GET /admin/models`, `POST /admin/models/activate`, `/rollback` | Registre des modèles |
| `POST /admin/feature-store/refresh` | Rafraîchissement Feature Store |
| `GET /admin/students`, `/admin/feedback` | Suivi des comptes et feedbacks |
| `DELETE /students/{user_id}/history` | Effacement historique (Loi 09-08) |

---

## 7. Protocole A/B de la campagne

- **Groupe A = Popularité** (baseline / témoin) ; **Groupe B = Hybride
  personnalisé (MF + TF-IDF)** ; **version `exp_campaign_v1`**.
- Affectation **équilibrée et stratifiée** (10 A / 10 B par cohorte TN et TA),
  **persistante** (aucun changement de groupe).
- Les affectations `legacy_v1` / ancien protocole `exp_tn_ta` sont **gelées et
  exclues**.
- Les comptes de démonstration, historiques et préparés non activés sont
  **toujours exclus** des statistiques scientifiques.
- Tant que le volume réel est insuffisant (< 5 étudiants évaluateurs par
  groupe), le dashboard affiche **« Données insuffisantes »** et aucune
  supériorité n'est revendiquée.

---

## 8. Sécurité et bonnes pratiques

- **Ne jamais créer d'interactions artificielles** pour atteindre les objectifs.
- **Ne jamais modifier** une affectation A/B déjà attribuée.
- **Sauvegarder** la base avant toute opération sensible (copie SQLite dans
  `backups/`) ; vérifier `PRAGMA integrity_check;` (`ok`).
- Conserver `deployment\.admin_password`, le classeur Excel confidentiel démo
  (`data/demo/accounts_demo_40.xlsx`), la sauvegarde de l'ancien Excel de
  campagne (`backups/pre_delete_prepared_accounts_20261223_174133/`) et
  `backups/` hors de tout dépôt public.
- L'ETL (`pipelines/etl_interactions.py`) est idempotent et exclut les comptes
  `is_demo=1`.

---

## 9. Distribution de l'accès aux étudiants (terrain réel)

1. Finaliser la déclaration **CNDP** et la politique de confidentialité avant
   toute collecte réelle (voir `docs/CNDP_DECLARATION.md`).
2. Démarrer API + Streamlit (§3) sur le poste serveur et autoriser les ports
   en `LocalSubnet`.
3. Partager l'URL `http://<IP>:8501` ; chaque étudiant crée son compte via
   l'onglet **« Créer un compte »** (identifiant pseudonymisé `STU_…` généré,
   email, mot de passe, consentement, 3–5 thèmes et cohorte facultative).
4. L'affectation A/B est attribuée automatiquement et équilibrée par cohorte
   (A = popularité, B = hybride) puis conservée de façon permanente.
5. Suivre l'avancement via le dashboard (onglet *Vue réelle (terrain)*) sans
   jamais altérer les affectations. Les anciens identifiants préparés
   (`accounts_campaign_v1.xlsx`) sont supprimés/archivés et ne doivent plus
   être distribués.

### Vérification finale (lecture seule)

```powershell
python analysis\final_platform_check.py
```
