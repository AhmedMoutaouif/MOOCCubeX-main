# Phase 8 — Dashboard administrateur final

## 1. Objectif

Fournir un **dashboard administrateur final consolidé** (backend FastAPI +
interface Streamlit) répondant aux exigences du plan de campagne, sans
générer aucune donnée artificielle ni modifier la base de production :

- séparation stricte des comptes **réels / préparés / historiques / démo** ;
- cohortes **TN / TA** et groupes **A / B** ;
- **modèle réellement attribué** à chaque étudiant et cohérence avec la
  stratégie théorique (`A = popularité`, `B = hybride`) ;
- stratégies **réellement utilisées** et répartition
  **cold-start / warm-start / fold-in** ;
- **titres de cours** (français + titre original chinois) à côté des
  identifiants, avec langue du contenu ;
- **comparaison hors ligne** des modèles (holdout + ablations) ;
- **métriques en ligne réelles** (satisfaction, engagement) ;
- **équité TN / TA** par groupe ;
- **diversité** (ILD, nouveauté, couverture) et **exposition linguistique** ;
- **Feature Store, monitoring, dérives** et registre des modèles ;
- **avancement de campagne** (objectifs étudiants / interactions) ;
- **résultats A/B uniquement sur les participants réels** de
  `exp_campaign_v1`, avec **l'étudiant comme unité statistique**, test de
  **Welch**, taille d'effet (d de Cohen), **IC 95 %**, **limites de taille
  d'échantillon** et **aucune revendication de supériorité** si les données
  sont insuffisantes.

## 2. Sauvegarde préalable

Sauvegarde réalisée avant toute modification :
`backups/pre_p8_code_20261222_174516/`

- `recommendations.db` (copie SQLite via l'API backup) ;
- instantané des sources modifiées (`deployment/app/services/experiment.py`,
  `deployment/app/main.py`, `deployment/frontend/streamlit_app.py`,
  `deployment/app/services/analytics.py`, `deployment/app/database/db.py`) ;
- `registry.json` (registre des modèles) ;
- `backup_manifest.json` et mise à jour de `backups/LAST_BACKUP.txt`.

## 3. Fichiers créés / modifiés

| Fichier | Nature | Rôle |
|---|---|---|
| `deployment/app/services/final_dashboard.py` | créé | Service en lecture seule `compute_final_dashboard(recommender)` agrégeant tous les blocs P8 |
| `deployment/app/services/experiment.py` | modifié | A/B au niveau **étudiant** : moyenne des notes par étudiant, test de Welch, d de Cohen, IC 95 %, limites d'échantillon, conclusion prudente |
| `deployment/app/main.py` | modifié | Route `GET /admin/final-dashboard` (admin uniquement) ; `/admin/students` expose `account_type`, `activated_at`, `must_change_password` |
| `deployment/frontend/streamlit_app.py` | modifié | Rendu du dashboard final dans le dashboard administrateur + section statistique détaillée dans l'onglet A/B |
| `analysis/phase8_final_dashboard_check.py` | créé | Vérification automatisée sur bases **isolées** (31 contrôles) |
| `analysis/phase8_final_dashboard_results.json` | généré | Résultats détaillés des contrôles |
| `reports/final/p8_dashboard_admin_final.md` | créé | Présent rapport |

## 4. Choix scientifiques et méthodologiques

### 4.1 Périmètre des populations

Les populations sont comptées à partir des **comptes utilisateurs réels**
(`users.role = 'student'`, 46 comptes en production) et classées ainsi :

1. `demo` si `users.is_demo = 1` ou `students.account_type = 'demo'` ;
2. `real`, `prepared`, `historical` sinon (historique par défaut).

Seuls les comptes `real` (non démo) de la version courante
`exp_campaign_v1` entrent dans le rapport A/B et les conclusions
scientifiques.

> Remarque : la table `students` de production contient 2 lignes orphelines
> antérieures (`string`, `U_100089`) sans compte `users` correspondant ; elles
> ne sont pas des comptes de connexion et ne sont donc pas comptées dans les
> populations. La base de production n'a pas été modifiée.

### 4.2 Unité statistique et tests

- **Unité statistique** : l'**étudiant** (moyenne des notes de feedback par
  étudiant), et non l'évaluation individuelle — évite la pseudo-réplication
  lorsqu'un étudiant donne plusieurs notes.
- **Test** : t-test de **Welch** (variances inégales, bilatéral, seuil 0,05).
- **Taille d'effet** : **d de Cohen** (écart-type combiné) avec libellé
  (`négligeable`, `petit`, `moyen`, `grand`).
- **Intervalle de confiance à 95 %** de la différence des moyennes (loi de
  Student avec degrés de liberté de Welch).
- **Limites de taille d'échantillon** explicites :
  - test calculable à partir de **2 étudiants évaluateurs par groupe** ;
  - conclusion autorisée à partir de **5 étudiants évaluateurs par groupe** ;
  - **30 étudiants par groupe** recommandés pour une puissance suffisante
    (avertissement « Prudence » tant que ce seuil n'est pas atteint).
- **Règle de conclusion** : aucune supériorité revendiquée si :
  - moins de 5 étudiants évaluateurs dans un groupe → statut
    `Données insuffisantes`, `winner = None`, mention explicite
    « Aucune supériorité n'est revendiquée » ;
  - test non applicable (variance nulle, effectifs < 2, valeurs non finies) ;
  - différence non statistiquement significative au seuil 0,05 ou IC 95 %
    incluant 0 → `winner = None`, libellé « Aucune supériorité revendiquée ».

## 5. Preuves fonctionnelles (31/31 contrôles)

Script : `analysis/phase8_final_dashboard_check.py`

Exécution : `python analysis/phase8_final_dashboard_check.py` →
**31/31 contrôles OK**, code retour 0, résultats dans
`analysis/phase8_final_dashboard_results.json`.

### 5.1 État réel de production (copie isolée, lecture seule)

| Bloc | Résultat |
|---|---|
| `GET /admin/final-dashboard` (admin) | HTTP 200 |
| Populations | `real = 0`, `prepared = 40`, `historical = 4`, `demo = 2` (total 46) |
| Rapport A/B réel | 0 étudiant par groupe |
| Conclusion A/B | libellé **« Données insuffisantes »**, `insufficient_data = true`, `winner = null`, message « Aucune évaluation n'a encore été collectée… » |
| Métriques en ligne / équité / diversité / stratégies | statut `insufficient` (aucune valeur artificielle) |
| Comparaison hors ligne | 7 modèles holdout + 8 modèles ablation, statut `ok` |
| Feature Store | statut `ok` (108 lignes, 1 version) |
| Monitoring / dérives | blocs présents, statuts `insufficient` faute de participants réels |

### 5.2 Scénario isolé avec participants réels (données synthétiques de test)

Base SQLite isolée temporaire (jamais la production) :
12 participants **réels** (6 A / 6 B, cohortes TN/TA équilibrées) + 2 comptes
préparés, 1 historique, 1 démo avec évaluations volontairement défavorables
pour vérifier leur **exclusion totale**.

Contrôles validés :

- sécurité : `403` pour un étudiant, `200` pour un admin ;
- populations : 12 réels, 2 préparés, 1 historique, 1 démo (total 16) ;
  comptes non réels exclus des compteurs A/B ;
- matrice cohorte × groupe des réels : TN `A=3, B=3`, TA `A=3, B=3` ;
  matrice des préparés affichée séparément : TN `A=1`, TA `B=1` ;
- modèle attribué : `A = popularity` (6), `B = hybrid` (6), cohérence
  **100 %** ;
- stratégies réellement utilisées (60 expositions) : `popularity`,
  `mf_foldin`, `mf_tfidf`, `tfidf_themes` ; répartition globale
  `warm_start = 10`, `fold_in = 10`, `cold_start = 40` ; groupe A :
  `cold_start = 30` ; groupe B : `warm_start = 10`, `fold_in = 10`,
  `cold_start = 10` ;
- métriques en ligne par groupe : A = 6 étudiants, 8 évaluations, note
  moyenne 4,5, 30 recommandations, 30 expositions ; B = 6 étudiants,
  6 évaluations, note moyenne 2,33, 30 recommandations, 30 expositions,
  6 clics, 2 complétions ;
- équité TN/TA par groupe : TN A (3 étudiants, 5 notes, moyenne 4,2),
  TN B (3 étudiants, 3 notes, moyenne 2,33), TA A (3 étudiants, note
  moyenne 5,0) ;
- diversité et langue : 30 expositions par groupe, exposition linguistique
  `zh = 100 %`, ILD@10 et couverture des cours classables calculés ;
- titres : chaque cours du top 5 affiche `course_id`, titre français, titre
  original chinois (`content_language = zh`) ;
- comparaison hors ligne : 7 modèles holdout + 8 ablations ;
- Feature Store / monitoring / dérives : blocs présents et alimentés ;
- avancement de campagne : 12 étudiants réels, 17 interactions réelles
  (6 clics, 3 temps de visionnage, 2 complétions, 6 feedbacks), objectif
  étudiants `insuffisant` (< 20) ;
- `/admin/students` expose `account_type`, `activated_at`,
  `must_change_password` ; `/admin/ab-test` expose l'unité statistique, les
  effectifs étudiants et la conclusion.

### 5.3 Vérification statistique indépendante

Scénario 6 vs 6 étudiants (moyennes par étudiant) :

| Élément | Valeur |
|---|---|
| Groupe A | 6 étudiants, 8 évaluations, moyenne étudiante **4,667** |
| Groupe B | 6 étudiants, 6 évaluations, moyenne étudiante **2,333** |
| Moyenne brute des évaluations A (pour comparaison) | 4,500 (≠ 4,667 → l'unité est bien l'étudiant) |
| Différence A − B | 2,333 points |
| t de Welch | **7,8262** (identique à `scipy.stats.ttest_ind(equal_var=False)` recalculé dans le script) |
| p-value | 0,0000 (< 0,05) |
| d de Cohen | **4,518** (`grand`) |
| IC 95 % de la différence | **[1,669 ; 2,998]** (exclut 0) |
| Conclusion | groupe A supérieur, significatif, avec avertissement « Prudence : échantillon réduit (6 et 6 étudiants évaluateurs, moins de 30 par groupe recommandés…) » |

### 5.4 Scénario « échantillon insuffisant » (4 vs 4)

4 étudiants réels par groupe, notes A = [4, 5, 5, 5], B = [1, 1, 2, 1] :

- le test de Welch est **calculable et significatif** ;
- la conclusion applique néanmoins la limite de 5 étudiants évaluateurs par
  groupe : libellé **« Données insuffisantes »**, `insufficient_data = true`,
  `winner = null`, message « Il faut au moins 5 étudiants évaluateurs par
  groupe pour conclure (A : 4, B : 4). **Aucune supériorité n'est
  revendiquée** ; les résultats descriptifs ne constituent pas une preuve
  d'efficacité. »

## 6. Preuves de non-régression

Tous les scripts existants ont été réexécutés après les modifications :

| Script | Résultat |
|---|---|
| `analysis/phase7_pedagogical_relevance_check.py` | EXIT 0 — **21/21** |
| `analysis/phase6_monitoring_check.py` | EXIT 0 — **30/30** |
| `analysis/phase4_feature_store_check.py` | EXIT 0 — **22/22** |
| `analysis/phase5_retrain_mapping_check.py` | EXIT 0 — **17/17** |
| `analysis/phase4_personalization.py` | EXIT 0 |
| `analysis/phase5_admin_smoke.py` | EXIT 0 |
| `analysis/phase6_admin_dashboard.py` | EXIT 0 |
| `analysis/phase7_field_launch_check.py` | EXIT 0 |

Compilation Python : `deployment/frontend/streamlit_app.py`,
`deployment/app/main.py`, `deployment/app/services/final_dashboard.py`,
`deployment/app/services/experiment.py` → OK.

## 7. Intégrité de la base de production

- SHA-256 avant/après : `13e0fadda54f59e96df08a0509d476c84ec678ceb3c7061e0c575cb24c584f8c`
  (identique) ;
- compteurs inchangés : `events = 685`, `recommendations = 330`,
  affectations `exp_campaign_v1 = 40`, `legacy_v1 = 6` ;
- aucune interaction artificielle ajoutée, aucun mot de passe
  administrateur écrit dans les exports ou les logs ;
- aucune modification du mapping historique ni du modèle de production.

## 8. Limites restantes et suites

- La production ne compte **aucun participant réel** (`real = 0`) : le
  dashboard affiche donc logiquement « Données insuffisantes » pour l'A/B et
  toutes les métriques en ligne ; il faudra recruter les **20 à 30 étudiants
  réels** avec consentement pour obtenir une conclusion statistique.
- L'interface Streamlit a été vérifiée par compilation statique et par les
  réponses JSON de l'API ; aucun test navigateur automatisé n'a été exécuté
  dans cet environnement.
- Phase 9 (sécurité finale : rotation du mot de passe admin par défaut,
  isolation des rôles, expiration de session, absence de jetons dans les
  URL, CORS/XSRF, droit à l'effacement, conformité Loi 09-08 / CNDP) et
  Phase 10 (livrables finaux) restent à réaliser.
