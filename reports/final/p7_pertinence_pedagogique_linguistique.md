# Phase 7 — Pertinence pédagogique et linguistique (M2 Systèmes Intelligents pour l'Éducation)

## 1. Objectif

Améliorer la pertinence des recommandations pour les 12 domaines cibles du
Master SIE (Intelligence artificielle, Machine Learning, Deep Learning, Data
Science, Python, Systèmes de recommandation, Learning Analytics, NLP,
Technologies éducatives, Bases de données, Blockchain, Mathématiques et
statistiques), avec :

- uniquement des cours **réellement présents** dans le catalogue MOOCCubeX
  (`course_metadata_light(1).csv`, 3781 cours) ;
- aucune métadonnée inventée (aucune description/étiquette créée) ;
- conservation des **titres originaux chinois** et des **traductions
  françaises** (`data/processed/course_names_fr.csv`, 3781 titres) ;
- affichage explicite de la **langue réelle du contenu pédagogique** (`zh`
  déduit de l'écriture du titre original, `und` sinon) ;
- **contraintes d'éligibilité strictement identiques pour les groupes A
  (popularité, témoin) et B (hybride personnalisé)** afin de ne pas biaiser la
  comparaison.

## 2. Règles d'éligibilité (partagées A/B)

Implémentées dans `deployment/app/services/pedagogy.py`, appliquées à tous les
modèles et à tous les chemins (populaire, hybride, personnalisé, cold-start
thématique, fold-in MF, MMR) dans `deployment/app/services/recommender.py`.

- **Règle pédagogique** : présence d'au moins un mot-clé du domaine cible dans
  le **titre original** du cours (métadonnée réelle).
  Les descriptions (`about`) ne sont volontairement pas utilisées : le
  catalogue réel contient du texte générique/dupliqué (ex. descriptif commun
  mentionnant « intelligence artificielle » / « science des données » attaché
  à des cours sans rapport ; mention quasi systématique de « MOOC/慕课 » dans
  les descriptions) qui introduirait des cours hors sujet.
- **Règle linguistique** : contenu pédagogique en chinois (`zh` d'après le
  titre original), titre original conservé et traduction française du titre
  disponible.

## 3. Audit du périmètre réel

| Indicateur | Valeur |
|---|---|
| Catalogue total | 3781 cours |
| Éligibles M2 SIE (pédagogique + linguistique) | **235** cours (6,2 %) |
| Éligibles classables par les modèles (espace MF) | **173** cours |
| Exclus — hors périmètre pédagogique | 3541 |
| Exclus — langue non déterminée (titre original non chinois) | 5 |
| Exclus — traduction FR manquante | 0 |

| Domaine M2 SIE | Cours catalogue (mot-clé titre) | Éligibles | Classables |
|---|---:|---:|---:|
| Intelligence artificielle | 28 | 26 | 18 |
| Machine Learning | 6 | 6 | 6 |
| Deep Learning | 11 | 11 | 7 |
| Data Science | 47 | 47 | 32 |
| Python | 11 | 11 | 8 |
| Systèmes de recommandation | 2 | 2 | 1 |
| Learning Analytics | **0** | **0** | **0** |
| Traitement du langage naturel (NLP) | 4 | 4 | 3 |
| Technologies éducatives | 12 | 12 | 10 |
| Bases de données | 16 | 13 | 10 |
| Blockchain | 5 | 5 | 3 |
| Mathématiques et statistiques | 107 | 107 | 81 |

**Limite réelle signalée sans invention** : aucun cours « Learning Analytics »
n'existe dans le catalogue MOOCCubeX ; 2 cours seulement relèvent des
systèmes de recommandation (1 classable). Aucun cours ni métadata n'a été
fabriqué pour combler ces vides.

## 4. Preuve fonctionnelle et scientifique

Script isolé : `analysis/phase7_pedagogical_relevance_check.py`
(résultats : `analysis/phase7_pedagogical_relevance_results.json`,
**21/21 contrôles OK**, base de production inchangée — empreinte SHA-256
identique avant/après).

- **Non-invention** : la reconstruction indépendante de l'éligibilité
  directement depuis les CSV réels donne exactement le même ensemble
  (235 cours) ; titres originaux et traductions FR identiques aux CSV champ
  à champ.
- **Filtre effectif** : 54 scénarios (3 modèles × profils cold-start /
  fold-in / warm × λ = 1.0 et 0.5), **540 recommandations vérifiées** :
  100 % des cours servis sont éligibles, en chinois (`zh`), avec titre
  original conservé, traduction FR et domaines M2 SIE renseignés.
- **Amélioration avant/après** (part moyenne du Top-10 appartenant au
  périmètre M2 SIE réel, 7 profils identiques) :

| Groupe | Modèle | Avant P7 | Après P7 |
|---|---|---:|---:|
| A | popularité (témoin) | 0,1143 | **1,0000** |
| B | hybride personnalisé | 0,2714 | **1,0000** |

  Couverture : 46 cours éligibles distincts servis parmi les 173 classables.
- **Parité A/B** : le dictionnaire `pedagogical_filter` renvoyé par
  `/recommend` est strictement identique pour A et B (235 éligibles,
  173 classables, même règle linguistique) ; 20/20 expositions journalisées
  dans le périmètre en base isolée.
- **API** : `/recommend` expose `pedagogical_filter` et chaque cours fournit
  `name` (FR), `name_original` (zh), `title_translated`, `content_language`,
  `m2_sie_domains`. Nouvel endpoint admin `/admin/pedagogy-audit`
  (403 étudiant / 200 admin).
- **Interface étudiant** : périmètre appliqué affiché, titre FR + titre
  original, langue réelle du contenu affichée systématiquement, domaines M2
  SIE affichés sur chaque carte. (Compilation Python vérifiée ; pas de test
  visuel navigateur effectué dans cet environnement.)

## 5. Non-régression

- `phase7_pedagogical_relevance_check.py` : 21/21 OK
- `phase6_monitoring_check.py` : 30/30 OK
- `phase4_feature_store_check.py` : 22/22 OK
- `phase5_retrain_mapping_check.py` : 17/17 OK
- `phase4_personalization.py` : OK (thèmes distincts, évolution fold-in, XAI,
  préférences négatives, API)
- `phase5_admin_smoke.py`, `phase6_admin_dashboard.py`,
  `phase7_field_launch_check.py` : EXIT=0
- Base de production : 0 participant réel, 40 comptes préparés, événements
  inchangés (685), aucune écriture P7.

## 6. Fichiers touchés / ajoutés

- Ajout : `deployment/app/services/pedagogy.py`
- Modification : `deployment/app/services/recommender.py`
- Modification : `deployment/app/main.py` (`pedagogical_filter` dans
  `/recommend`, endpoint `/admin/pedagogy-audit`)
- Modification : `deployment/frontend/streamlit_app.py`
- Ajout : `analysis/phase7_pedagogical_relevance_check.py` (+ JSON résultats)
- Sauvegarde préalable : `backups/pre_p7_code_20261222_153050/`
