# Phase 5 — Déploiement & mesures opérationnelles

Date : 2026-12-21
Statut : cache, registre de modèles, feature store versionné et monitoring
implémentés et vérifiés sur **base isolée**. Aucun réentraînement, aucune
migration destructive, artefacts de production intacts.

Preuves reproductibles :
- `analysis/phase5_benchmark.py` → `analysis/phase5_benchmark_results.json`,
  `reports/final/phase5_latency_summary.csv`, `reports/final/phase5_latency.png`
- `analysis/phase5_admin_smoke.py` → `analysis/phase5_admin_smoke_results.json`

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Fichiers concernés

### 1.1 Déjà implémentés (vérifiés, non modifiés)

| Élément | Emplacement | Rôle |
|---|---|---|
| Cache Top-K API | `deployment/app/main.py` (`_CACHE`, `_cache_key/get/set`, `_cache_invalidate_user/all`, TTL 300 s, max 5000) | Éviter le recalcul répété |
| Middleware de log | `deployment/app/main.py` (`log_requests`) | Événements `api_request` (latence/status/endpoint) |
| Monitoring DB | `deployment/app/database/db.py` (`get_monitoring_stats`) | Latence P50/P95/P99, 4xx vs 5xx, volume |
| Feature store | `deployment/app/services/feature_store.py` + tables `feature_store`, `feature_versions` | Features dérivées versionnées |
| Registre de modèles | `deployment/app/services/model_registry.py` + `models/versions/registry.json` | Versions + rollback |
| Endpoints admin | `main.py` : `/admin/monitoring` (1337), `/admin/models` (1399), `/admin/models/activate` (1405), `/admin/models/rollback` (1422), `/admin/feature-store/refresh` (1439) | Supervision / exploitation |
| Effacement | `main.py` `DELETE /students/{user_id}/history` (1456) | Droit à l'effacement + purge dérivées/cache |

### 1.2 Créés cette phase

- `analysis/phase5_benchmark.py` — harnais de latence (base isolée).
- `analysis/phase5_admin_smoke.py` — smoke-test des endpoints admin + purge.
- `analysis/phase5_benchmark_results.json`, `analysis/phase5_admin_smoke_results.json`.
- `reports/final/phase5_latency_summary.csv`, `reports/final/phase5_latency.png`.

### 1.3 Expérimenté puis **reverté** (aucun effet persistant)

- `deployment/app/database/db.py` : ajout temporaire de `PRAGMA journal_mode=WAL`
  et `synchronous=NORMAL`. **Constats [M]** : le `PRAGMA journal_mode=WAL` coûte
  ≈ 2,35 ms **par connexion** et n'a apporté aucun gain (voire une dégradation).
  Le goulot réel n'est pas le mode journal mais le **nombre de connexions par
  requête**. Décision : `get_connection()` **revenu à sa forme d'origine** (évite
  aussi le piège du fichier `-wal` lors des sauvegardes par copie).

---

## 2. Corrections effectuées

1. **Cache Top-K** : clé = `(user_id, model_name, top_k, lambda_param, signature
   de profil)`. Invalidation ciblée après feedback/profil (`_cache_invalidate_user`)
   et globale après changement de modèle, de λ ou de feature store
   (`_cache_invalidate_all`). ✔ Vérifié (§4.3).
2. **Distinction latence** : le monitoring sépare la latence de production de
   recommandation (`recommendation_exposure`) de la latence **complète de l'API**
   (`api_request`). Le rapport ne confond jamais latence FAISS / latence de
   calcul / latence API. ✔ Vérifié (§3).
3. **Statut ETL & registre réels** : `/admin/monitoring` lit le rapport ETL
   (`data/processed/etl_report.json`) et le manifeste du registre ; aucune valeur
   inventée (état « jamais_execute » si absent). ✔ Vérifié (§4.1).
4. **Feature store versionné** : chaque rafraîchissement incrémente la version
   et journalise `feature_versions` (users/courses mis à jour, note, horodatage).
   ✔ Vérifié (§4.2).
5. **Purge à l'effacement** : `DELETE /history` supprime recommendations, feedback,
   events **et** les features dérivées (`purge_feature_store`) **et** le cache de
   l'utilisateur. ✔ Vérifié (§4.4).
6. **Registre / rollback** : l'activation invalide tout le cache ; le rollback
   réactive la version précédente. ✔ Vérifié (§4.2).

---

## 3. Mesures de performance [M]

Protocole commun : base SQLite **copiée** (isolée), 20 utilisateurs warm-start
(embedding MF) + 40 utilisateurs cold-start (`STU_`), modèle servi = `hybrid`,
graine 42, 15 répétitions par (mode, utilisateur). `TestClient` en portail
persistant.

### 3.1 Table de latence

| Niveau mesuré | n | moyenne | **P50** | P95 | P99 | max |
|---|---|---|---|---|---|---|
| Recommandeur seul (calcul NumPy, sans HTTP) | 180 | 0.390 | **0.0175** | 1.373 | 1.776 | 2.659 |
| Client `/health` (plancher transport TestClient) | 50 | 13.80 | 13.66 | 15.40 | 15.63 | 15.72 |
| API **serveur** SANS cache (middleware) | 900 | 32.73 | **30.15** | 38.76 | 82.68 | 459.22 |
| API **serveur** AVEC cache (middleware) | 900 | 33.63 | 29.66 | 40.26 | 96.90 | 1619.07 |
| API **client** SANS cache (transport inclus) | 900 | 46.56 | 43.24 | 54.67 | 115.12 | 473.18 |
| API **client** AVEC cache (transport inclus) | 900 | 47.77 | 42.81 | 59.84 | 138.99 | 1749.90 |

*(Unité : millisecondes.)*

### 3.2 Erreurs HTTP [M]

| Mode | requêtes | 5xx serveur | 4xx client | taux 5xx |
|---|---|---|---|---|
| Sans cache | 900 | **0** | 0 | 0.0 |
| Avec cache | 900 | **0** | 0 | 0.0 |

### 3.3 Mémoire [M]

`tracemalloc` sur un lot de recommandations hybrides : pic **0.093 Mo**,
courant 0.006 Mo (mesure Python du lot, pas RSS du process).

### 3.4 Cache [M]

- Stress test : 60 entrées, 60 hits, 60 misses, taux de hit = 0.5, TTL = 300 s,
  capacité max = 5000. (Le taux 0.5 est propre au scénario : misses initiaux puis
  hits ; ce n'est pas le taux de production.)
- **Correction fonctionnelle** : `same_topk = true` (contenu servi identique avec
  et sans cache), `cache_hit_second_call = true`.
- **Invalidation** : entrées 1 → 0 après invalidation utilisateur.

### 3.5 FAISS [M]

- `faiss_used_by_served_model = **false**` : le modèle servi (`recommender.py`)
  utilise des **produits matriciels NumPy**, pas FAISS. FAISS est une
  **expérimentation séparée** (notebooks 10-12, artefacts `models/faiss/`).
- Benchmark FAISS isolé (`models/faiss/benchmark_flat_vs_hnsw.csv`) :
  **Flat** P50 = 0.0833 ms, **HNSW** P50 = 0.0758 ms, recall vs Flat = 0.9999.
- [R] Ne jamais présenter la latence FAISS (≈ 0,08 ms) comme la latence de l'API.

---

## 4. Smoke-test des endpoints admin & purge [M]

Exécuté via `analysis/phase5_admin_smoke.py` sur base **isolée** ; le registre de
modèles a été redirigé vers une **copie temporaire** (production jamais écrite).

### 4.1 `GET /admin/monitoring` → 200

- **ETL réel** : `run_at = 2026-12-19T18:45:05`, `extracted = 113`,
  `loaded = 93`, `rejected = {demo_account: 20, autres: 0}`,
  `by_event_type = {recommendation_exposure: 85, click: 4, view_time: 4}`.
  → **Provenance exacte des 93 interactions** exigée en Phase 7 (voir §5).
- **Registre** : `active_version = v1`, `n_versions = 2`, `last_version = v2`.
- **Cache** : TTL 300 s, max 5000, hits/misses/invalidations exposés.
- **Feature store** : version la plus récente + horodatage de rafraîchissement.
- **Requêtes** : total, erreurs 4xx, erreurs 5xx, taux ; latences API par endpoint.

### 4.2 Registre de modèles

| Test | Résultat |
|---|---|
| `GET /admin/models` | 200 — active `v1`, 2 versions |
| `POST /admin/models/activate?version=v1` | 200 — cache 1 → **0** (invalidation OK) |
| `POST /admin/models/rollback` (après activation v2) | 200 — retour `v1` |
| `POST /admin/feature-store/refresh` | 200 — version 1, 45 users, 81 cours |
| Registre de **production** après tests | **inchangé** (active `v1`, 2 versions) |

### 4.3 Accès & sécurité

| Test | Résultat |
|---|---|
| Étudiant → `GET /admin/models` | **403** (réservé admin) |
| Étudiant → `DELETE /students/{autre}/history` | **403** (accès non autorisé) |

### 4.4 `DELETE /students/{id}/history` → 200

Retour : `deleted_recommendations = 11`, `deleted_feedback = 1`,
`deleted_events = 13`, `deleted_feature_rows = 10`.
Comptes après purge : recommendations **0**, feedback **0**, events **0**,
features utilisateur **0**.
→ L'effacement couvre bien les **données d'historique**, les **features dérivées**
du feature store et le **cache** ; le compte/consentement/thèmes/affectation
A/B sont conservés (effacement vs suppression de compte, cf. Phase 8).

---

## 5. Provenance des 93 interactions chargées par l'ETL [M]

Le smoke-test (§4.1) **identifie formellement** l'origine :

| Étape | Volume |
|---|---|
| Lignes extraites de la source | **113** |
| Rejetées car comptes de **démonstration** (`demo_account`) | **20** |
| Rejetées pour autre motif (user/cours manquant, doublon, valeur invalide) | **0** |
| **Chargées** | **93** |
| Dont `recommendation_exposure` | 85 |
| Dont `click` | 4 |
| Dont `view_time` | 4 |

**Conclusion [M]** : les 93 interactions proviennent d'un fichier d'entrée de
**113 lignes**, dont **20 correspondant à des comptes de démonstration** ont été
exclues ; les 93 restantes sont des **expositions/clics/temps de visionnage**
authentiquement issus de cette source. Aucune interaction de synthèse présentée
comme terrain.

---

## 6. Diagnostic du goulot de latence [M] et [H]

- [M] Le **calcul** du recommandeur = **0.0175 ms** (P50) ; l'API serveur
  complète = **≈ 30 ms** (P50). Le cache ne réduit presque pas la latence car le
  coût dominant est ailleurs.
- [M] Profilage (`cProfile`, script temporaire supprimé) : `sqlite3.close`
  (2.48 s/800 appels), `commit` (1.75 s/300), `execute` (1.12 s/2100),
  `connect` (0.594 s/800) → **≈ 8 cycles connexion+commit+fermeture SQLite par
  requête**, ≈ 15 ms chacun dans cet environnement.
- [H] Réduire le nombre de connexions par requête (une seule connexion réutilisée
  par requête, écritures d'événements groupées) serait l'optimisation à gain réel.
  **WAL n'apporte rien ici** (mesuré).

---

## 7. Tests exécutés

| Test | Statut |
|---|---|
| `py_compile` des modules modifiés | ✅ EXIT=0 |
| Import de l'app FastAPI | ✅ 27 routes (dont 11 admin) |
| Benchmark latence cache on/off (base isolée) | ✅ §3 |
| Taux 5xx / 4xx | ✅ 0 erreur serveur |
| Correction & invalidation du cache | ✅ §3.4 |
| Endpoints admin (monitoring, models, activate, rollback, refresh) | ✅ §4.1-4.2 |
| Contrôle d'accès admin | ✅ §4.3 |
| `DELETE /history` + purge dérivées/cache | ✅ §4.4 |
| Registre de production non modifié | ✅ §4.2 |

---

## 8. Problèmes restants / perspectives

1. **Goulot SQLite** : ≈ 8 connexions/requête dominent la latence API (~30 ms
   serveur) ; piste de réduction par mutualisation de connexion [R].
2. **FAISS non servi** : à présenter explicitement comme expérimentation séparée
   (ne pas l'associer à la latence de l'API).
3. **Latences de transport TestClient** (~13,7 ms `/health`) : plancher propre au
   harnais local, à ne pas confondre avec la latence réseau réelle.
4. **Cache de production** : mesurer le vrai taux de hit après la campagne
   terrain TN/TA (phase 7).

---

## 9. Synthèse Phase 5

| Exigence | Statut |
|---|---|
| Cache Top-K API | ✅ implémenté + vérifié |
| Invalidation (feedback / profil / λ / modèle) | ✅ vérifié |
| Feature store versionné | ✅ vérifié |
| Statut réel dernier ETL | ✅ exposé (93/113, 20 démo) |
| Statut réel dernier réentraînement (registre) | ✅ exposé |
| Registre des modèles + rollback | ✅ vérifié (prod intacte) |
| Monitoring erreurs (4xx vs 5xx) | ✅ 0 erreur serveur |
| Latence P50/P95/P99 (avec/sans cache) | ✅ mesurée |
| Consommation mémoire | ✅ mesurée (lot) |
| Distinction FAISS / API | ✅ documentée |
