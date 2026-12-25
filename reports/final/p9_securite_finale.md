# P9 — Sécurité finale (rapport)

Date : 2026-12-22
Script de vérification : `analysis/phase9_security_final_check.py`
Résultats JSON : `analysis/phase9_security_final_results.json`
Statut : **25/25 contrôles OK** (base isolée + lecture seule production)

---

## 1. Objectif

Finaliser la sécurité de la plateforme expérimentale conformément à l'étape
P9 :

- révoquer tout mot de passe administrateur par défaut faible ;
- isoler les rôles (`admin` / `student`) ;
- faire expirer les sessions et révoquer les sessions invalidées ;
- supprimer tout jeton des URL ;
- activer CORS restrictif et protection CSRF/XSRF ;
- garantir le droit à l'effacement ;
- documenter politique de confidentialité, durées de conservation
  (loi 09-08) et étapes CNDP.

---

## 2. Sauvegarde et isolation

- Sauvegarde pré-P9 : `backups/pre_p9_security_20261222_183922/`
  (copie SQLite via API backup, snapshots de `deployment/app/security.py`,
  `deployment/app/main.py`, `deployment/app/database/db.py`,
  `deployment/frontend/streamlit_app.py`,
  `docs/POLITIQUE_CONFIDENTIALITE.md`, `docs/GUIDE_ADMINISTRATEUR.md`,
  `models/versions/registry.json`, manifeste et `backups/LAST_BACKUP.txt`).
  Aucun secret (mot de passe / jeton) n'a été copié dans la sauvegarde.
- Tous les tests fonctionnels P9 ont été exécutés sur des copies SQLite
  temporaires isolées ; la base de production n'a été ouverte qu'en lecture
  seule (hors purge contrôlée des sessions expirées, effectuée après
  sauvegarde).

---

## 3. Fichiers modifiés / créés

| Fichier | Nature | Changement |
|---|---|---|
| `deployment/app/database/db.py` | modifié | `get_session` refuse et purge un jeton expiré/malformé (normalisation UTC) ; ajout `delete_expired_sessions()` (appelée au démarrage) et `delete_user_sessions(user_id, except_token)` |
| `deployment/app/security.py` | modifié | purge des sessions expirées à la création de session ; `get_current_user` recharge l'utilisateur et revérifie le rôle à chaque requête (401 + suppression de session si compte supprimé ou rôle modifié) ; ajout `require_student` |
| `deployment/app/main.py` | modifié | CORS explicite (`MOOCCUBEX_CORS_ORIGINS`, défaut `localhost:8501` / `127.0.0.1:8501`, sans wildcard, sans credentials) ; middleware refusant (403) toute requête mutante d'une origine inconnue ; `/feedback` et `/events` réservés aux étudiants et limités à leur propre `user_id` ; `change_password` révoque les autres sessions ; correction du filtre `is_demo` de `/admin/metrics` (`tuple` de paramètres SQLite) |
| `deployment/frontend/streamlit_app.py` | modifié | suppression de toute lecture/écriture de jeton dans l'URL (`restore_session_from_url` retiré, écriture `st.query_params["token"]` retirée) ; conservation d'un simple nettoyage défensif `strip_legacy_token_from_url()` |
| `docs/POLITIQUE_CONFIDENTIALITE.md` | réécrit | politique complète : données traitées, finalités/consentement, pseudonymisation, transferts, durées de conservation (campagne + 12 mois max, logs 90 jours, sessions 24 h), droits (dont effacement et `feature_store`), sécurité, cadre loi 09-08 / CNDP |
| `docs/CNDP_DECLARATION.md` | créé | étapes opérationnelles et checklist CNDP : responsable du traitement, registre, transfert international, dépôt de déclaration/récépissé, information/consentement, droits/incidents |
| `docs/GUIDE_ADMINISTRATEUR.md` | modifié | description exacte de la rotation automatique du mot de passe admin, du fichier `deployment/.admin_password`, de l'idempotence et de l'autorité de `MOOCCUBEX_ADMIN_PASSWORD` ; détail des protections sessions/CORS/XSRF/rôles |
| `analysis/phase9_security_final_check.py` | créé | script de vérification P9 (25 contrôles) |
| `analysis/phase9_security_final_results.json` | créé | preuves JSON (sans secret) |

---

## 4. Mécanismes de sécurité vérifiés

### 4.1 Mot de passe administrateur

- Aucun mot de passe par défaut faible n'est conservé : la production ne
  correspond à aucun mot de passe de `LEGACY_WEAK_ADMIN_PASSWORDS`.
- Le mot de passe administrateur de production (stocké haché PBKDF2) correspond
  au secret local `deployment/.admin_password` (longueur 24) ; la valeur n'est
  ni affichée ni journalisée.
- Sur base isolée :
  - un hash faible (`admin123`) est **révoqué automatiquement** au démarrage
    (`init_db`), remplacé par un mot de passe aléatoire fort déposé dans le
    fichier local ;
  - une 2e initialisation est **idempotente** (hash et fichier inchangés) ;
  - `MOOCCUBEX_ADMIN_PASSWORD` **fait autorité** : nouveau hash accepté, ancien
    mot de passe refusé.

### 4.2 Isolation des rôles

- **13 routes `/admin/*` testées** avec un jeton étudiant : toutes répondent
  **403**.
- Verrou statique AST : les **16 routes `/admin/*`** de `main.py` déclarent
  `Depends(require_admin)` (aucune manquante).
- Un jeton **admin** est refusé (**403**) sur `POST /feedback` et
  `POST /events` (routes étudiantes).
- Un étudiant obtient **403** sur les données d'un autre étudiant :
  `POST /feedback`, `POST /events`, `GET /recommend/{autre}`,
  `DELETE /students/{autre}/history`, `GET /feedback/{autre}`.
- Accès légitimes confirmés : admin `GET /admin/metrics` **200**, étudiant et
  admin `GET /auth/me` **200** avec le bon rôle.
- **Revalidation du rôle** : si le rôle de l'utilisateur change en base après
  connexion, la session existante devient **401** et est supprimée.

### 4.3 Sessions

- Durée de vie : **24 h** (`SESSION_DURATION_HOURS == 24`).
- Jeton expiré inséré en base → **401** et ligne **purgée**.
- Jeton avec date d'expiration malformée → **401** et ligne **purgée**.
- Déconnexion (`POST /auth/logout`) → **200**, puis jeton **401**.
- Jeton inconnu → **401**.
- Changement de mot de passe : **1 autre session révoquée**, session courante
  toujours valide (**200**), ancien mot de passe refusé (**401**), nouveau
  accepté (**200**).
- Production : **47 sessions expirées** (22 admin, 25 étudiantes) purgées après
  sauvegarde → **0 session** restante ; événements, recommandations, comptes
  et hash admin inchangés.

### 4.4 Aucun jeton dans les URL

- Frontend : aucune écriture `st.query_params["token"] = ...`, aucun
  `restore_session_from_url` ; seule subsiste une lecture défensive unique dans
  `strip_legacy_token_from_url()` pour effacer un ancien jeton d'URL.
- API : un jeton passé en query string (`?token=...`) sans en-tête
  `Authorization` est **ignoré** → `GET /auth/me` **401** et
  `GET /admin/metrics` **401**.

### 4.5 CORS / XSRF

- Origines autorisées explicites :
  `["http://localhost:8501", "http://127.0.0.1:8501"]` (aucun `*`).
- `POST /auth/login` avec `Origin: http://evil.example` → **403**
  (`Origine non autorisée (protection CSRF/XSRF)`).
- Origine autorisée → **200** avec
  `Access-Control-Allow-Origin: http://localhost:8501`.
- Préflight `OPTIONS` autorisé → **200** avec en-tête ACAO exact.
- Préflight / GET d'origine inconnue → **aucun** en-tête ACAO.
- Appel serveur-à-serveur sans en-tête `Origin` (ex. Streamlit → API) →
  **200** (non bloqué).

### 4.6 Droit à l'effacement

Sur base isolée, avec recommandations, évaluations, événements, features et
cache préalablement alimentés :

- `DELETE /students/{user_id}/history` (étudiant propriétaire) → **200** ;
- `recommendations = 0`, `feedback = 0`, `events = 0`,
  `feature_store = 0` pour cet étudiant ;
- cache de recommandations : **1 → 0** entrée ;
- conservés pseudonymisés : compte, consentement (`1`), cohorte (`TN`),
  affectation A/B (`A`) ;
- accès croisé refusé (**403**, vérifié au §4.2) ;
- l'administrateur peut purger l'historique d'un étudiant (**200**,
  recommandations restantes = 0).

### 4.7 Politique de confidentialité, rétention, CNDP

- `docs/POLITIQUE_CONFIDENTIALITE.md` vérifiée : loi **09-08**, **CNDP**,
  rétention **12 mois**, logs **90 jours**, sessions **24 heures**, droit
  d'effacement, `feature_store`, aucun jeton URL, CORS/CSRF,
  pseudonymisation `STU_`. Les 2 emplacements `[à compléter par
  l'établissement avant le lancement terrain]` (responsable/contact) sont
  volontairement laissés à l'établissement (non inventés).
- `docs/CNDP_DECLARATION.md` vérifiée : responsable du traitement, registre,
  déclaration, récépissé, transfert international, consentement, checklist
  `- [ ]`.
- Aucun mot de passe sensible (`admin123`, `demo1234`) dans ces documents.

### 4.8 Correction d'un bug latent découvert en P9

`GET /admin/metrics` échouait en **500** (`sqlite3.ProgrammingError:
parameters are of unsupported type`) lorsque le filtre des comptes de
démonstration recevait un `set`/`list` comme paramètres SQLite. Corrigé en
convertissant les identifiants démo en `tuple` (`deployment/app/main.py`,
`get_admin_metrics`). Vérifié sur copie de production : **200**,
`total_students = 46`, `total_recommendations = 300` (démonstration exclue).

---

## 5. Synthèse des preuves (25/25)

| # | Contrôle | Résultat |
|---|---|---|
| 1 | Production : intégrité SQLite + événements 685 / recommandations 330 | OK |
| 2 | Production : mot de passe admin fort, fichier cohérent (sans secret) | OK |
| 3 | Production : 0 session expirée restante | OK |
| 4 | Copie production : `/admin/metrics` 200 (filtre démo) | OK |
| 5 | Rotation admin isolée : faible révoqué, aléatoire fort | OK |
| 6 | Rotation admin idempotente | OK |
| 7 | `MOOCCUBEX_ADMIN_PASSWORD` fait autorité | OK |
| 8 | 13 routes `/admin/*` refusées (403) à un étudiant | OK |
| 9 | Verrou AST : 16 routes `/admin/*` protégées `require_admin` | OK |
| 10 | Admin refusé (403) sur `/feedback` et `/events` | OK |
| 11 | Étudiant refusé (403) sur les données d'un autre | OK |
| 12 | Accès légitimes admin/étudiant (200) | OK |
| 13 | Changement de rôle → session invalidée (401) et supprimée | OK |
| 14 | Session 24 h, expirée/malformée refusée et purgée, logout, inconnu | OK |
| 15 | Changement mot de passe : autres sessions révoquées | OK |
| 16 | Frontend : aucun jeton dans l'URL | OK |
| 17 | API : jeton query string ignoré (401) | OK |
| 18 | CORS : liste explicite sans wildcard | OK |
| 19 | XSRF/CORS : origine inconnue 403, origine autorisée admise | OK |
| 20 | Effacement : interactions + features + cache purgés, identité conservée | OK |
| 21 | Effacement : admin autorisé | OK |
| 22 | Politique de confidentialité complète | OK |
| 23 | Étapes CNDP documentées | OK |
| 24 | Aucun secret dans les documents | OK |
| 25 | Production inchangée par le script (SHA-256 identique) | OK |

---

## 6. Non-régression après modifications P9

| Script | Résultat |
|---|---|
| `analysis/phase8_final_dashboard_check.py` | **EXIT 0 — 31/31** |
| `analysis/phase7_pedagogical_relevance_check.py` | **EXIT 0 — 21/21** |
| `analysis/phase6_monitoring_check.py` | **EXIT 0 — 30/30** |
| `analysis/phase4_feature_store_check.py` | **EXIT 0 — 22/22** |
| `analysis/phase5_retrain_mapping_check.py` | **EXIT 0 — 17/17** |
| `analysis/phase8_ethics_security.py` | **EXIT 0** |
| `analysis/phase8_admin_rotation_check.py` | **EXIT 0** |
| `analysis/phase4_personalization.py` | **EXIT 0** |
| `analysis/phase5_admin_smoke.py` | **EXIT 0** |
| `analysis/phase6_admin_dashboard.py` | **EXIT 0** |
| `analysis/phase7_field_launch_check.py` | **EXIT 0** |

---

## 7. État final de la base de production

| Élément | Valeur |
|---|---|
| SHA-256 avant/après P9 | `c800047e1737d3dc1d9235c1785ca186c0017cb2fd0fd53f031410921e430e57` |
| Intégrité SQLite | `ok` |
| `events` | 685 |
| `recommendations` | 330 |
| `users` | 47 |
| `students` | 48 (dont comptes préparés/historiques/démo ; aucune interaction réelle créée) |
| `sessions` | 0 |
| Mot de passe admin | fort, fichier local cohérent, hash inchangé par la purge |
| Modèles / mappings / registre | inchangés |

Aucune interaction artificielle n'a été générée. Aucun mot de passe ni jeton
n'est présent dans les résultats JSON ou ce rapport.

---

## 8. Limites et actions restantes

1. **Déclaration CNDP** : la démarche administrative (dépôt, récépissé, numéro
   de déclaration) reste à réaliser par l'établissement avant toute collecte
   de participants réels ; aucun récépissé n'existe à ce jour.
2. **Coordonnées du responsable du traitement / contact** : à compléter dans
   `docs/POLITIQUE_CONFIDENTIALITE.md` (§1 et §9) — deux emplacements
   volontairement non inventés.
3. **Transfert international du dataset MOOCCubeX** (origine chinoise) : à
   documenter dans la déclaration CNDP.
4. **Interface Streamlit** : vérifiée par compilation et analyse statique
   (absence de jeton URL) ainsi que par les tests API ; pas de test navigateur
   de bout en bout après la modification du flux de session. Un test manuel de
   connexion/déconnexion reste recommandé avant le lancement terrain.
5. **Sécurité d'exploitation** : protéger l'accès local à
   `deployment/.admin_password` et au dossier `backups/` (qui contient des
   copies de la base avec hashes de mots de passe) ; ne pas exposer les ports
   8000/8501 hors réseau local (voir `docs/GUIDE_ADMINISTRATEUR.md`).
