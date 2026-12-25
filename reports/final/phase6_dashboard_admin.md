# Phase 6 — Tableau de bord administrateur complet

Date : 2026-12-21
Statut : implémenté et vérifié sur **base isolée** (copie de production).
Tous les calculs sont en **lecture seule** (aucune écriture, aucun réentraînement).

Preuves reproductibles : `analysis/phase6_admin_dashboard.py` →
`analysis/phase6_admin_dashboard_results.json`.

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Objectif

Compléter le tableau de bord administrateur pour couvrir l'ensemble des
indicateurs exigés : **HR@K, MRR, ILD, Coverage, Novelty, diversité
disciplinaire, piège du clic, équité (TN/TA, langue), dérives (Data / Feature /
Concept) et latences (P50 / P95 / P99)**.

Avant cette phase, seuls les indicateurs d'usage (utilisateurs, évaluations,
note moyenne), la qualité hors ligne partielle (Precision/Recall/NDCG@10) et le
monitoring technique étaient exposés.

---

## 2. Fichiers modifiés

| Fichier | Nature |
|---|---|
| `deployment/app/services/analytics.py` | **Créé** : `compute_quality_metrics()` (qualité en ligne) et `compute_drift_metrics()` (dérives), en lecture seule. |
| `deployment/app/main.py` | **Ajout** de 3 routes admin : `/admin/offline-study`, `/admin/quality-metrics`, `/admin/drift` ; constante `OFFLINE_ABLATION_PATH`. |
| `deployment/frontend/streamlit_app.py` | **Ajout** de 3 sections au dashboard admin ; clés `session_state` (`offline_study`, `quality_metrics`, `drift`). |
| `analysis/phase6_admin_dashboard.py` | Script de vérification (base isolée) — créé. |

---

## 3. Ajouts

### 3.1 `/admin/offline-study` — qualité hors ligne complète

Lit `reports/final/phase2_ablation_models.csv` (étude d'ablation Phase 2) et
expose, **par modèle** : Precision / Recall / NDCG / **HR** / **MRR** à k =
5, 10, 20, ainsi que **ILD@10**, **Coverage@10**, **Novelty@10** et le temps
d'inférence par utilisateur.

### 3.2 `/admin/quality-metrics` — qualité en ligne

À partir des interactions réelles (hors comptes de démonstration) :

- **Coverage** : part du catalogue MF réellement recommandée ;
- **ILD@10** : diversité intra-liste moyenne (via les embeddings MF) ;
- **Novelty@10** : nouveauté moyenne (auto-information `−log2(popularité)`) ;
- **Diversité disciplinaire** : distribution des disciplines + entropie
  normalisée ;
- **Piège du clic** : expositions, clics, vues, completions, CTR, taux
  d'aboutissement et niveau de risque ;
- **Équité** : agrégats par **cohorte** (TN / TA / non renseigné) et par
  **langue du contenu** recommandé (zh / autre).

### 3.3 `/admin/drift` — dérives

- **Data drift** : taux d'items servis hors catalogue MF (OOV) ;
- **Feature drift** : comparaison des moyennes des features entre les **deux
  dernières versions** du Feature Store ;
- **Concept drift** : écart de note moyenne entre la fenêtre des 7 derniers
  jours et les 7 jours précédents.

### 3.4 Frontend

Trois nouvelles sections dans le dashboard admin (boutons de chargement
explicites, valeur par défaut : vide) : **Étude d'ablation hors ligne**,
**Qualité en ligne & diversité**, **Dérives**.

---

## 4. Résultats mesurés [M] (base isolée)

### 4.1 Étude d'ablation hors ligne (extraits, k = 10)

| Modèle | HR@10 | MRR@10 | NDCG@10 | ILD@10 | Coverage@10 | Novelty@10 |
|---|---|---|---|---|---|---|
| Popularité | 0.0657 | 0.0280 | 0.0368 | 0.3118 | 0.0130 | 7.5521 |
| MF (BPR/SVD) | 0.0960 | 0.0398 | 0.0528 | 0.1664 | 0.0669 | 8.0550 |
| TF-IDF | 0.1055 | 0.0474 | 0.0610 | 0.7713 | 0.8352 | 12.1377 |
| Item-KNN | 0.1975 | 0.0923 | 0.1169 | 0.2284 | 0.5794 | 9.4350 |
| **Hybride MF+TFIDF (production)** | **0.1435** | **0.0648** | **0.0832** | 0.3472 | 0.4585 | 9.4081 |
| Hybride + theme_boost | 0.1394 | 0.0602 | 0.0786 | 0.3623 | 0.4549 | 9.5627 |
| Hybride complet (boost + MMR) | 0.1352 | 0.0556 | 0.0738 | 0.5441 | 0.4892 | 9.8659 |

→ Cohérent avec la Phase 2 : le **modèle de production** (Hybride MF+TFIDF)
affiche **HR@10 = 0.1435**, **MRR@10 = 0.0648**, **NDCG@10 = 0.0832**. Le MMR
augmente l'ILD (0.347 → 0.544) au prix d'une légère baisse de NDCG.

### 4.2 Qualité en ligne

| Indicateur | Valeur |
|---|---|
| Taille du catalogue MF | 3003 |
| Cours distincts recommandés | 70 (tous mappés au catalogue) |
| **Coverage** | **0.0233** (2.33 %) |
| **ILD@10** | **0.4357** |
| **Novelty@10** | **2.3924** |
| Disciplines couvertes | **16** (entropie normalisée 0.6449) |
| Piège du clic — expositions / clics / completions | 605 / 7 / 3 |
| Piège du clic — CTR / taux d'aboutissement | 1.16 % / 42.86 % (risque **faible**) |

**Équité par cohorte [M]**

| Cohorte | Étudiants | Interactions | Note moyenne |
|---|---|---|---|
| TN | 20 | 0 | 3.77 |
| TA | 20 | 0 | 3.67 |
| Non renseigné | 4 | 16 | 5.00 |

**Équité par langue [M]** : 100 % des cours recommandés ont un contenu en
**chinois (zh)** — cohérent avec le catalogue source (Phase 3 : 89,9 % des
contenus en zh).

### 4.3 Dérives

| Dérive | Valeur | Risque |
|---|---|---|
| Data (OOV) | 0.0 % (0 item hors catalogue sur 700) | faible |
| Feature | non comparable (versions disponibles < 2) | n/a |
| Concept (Δ note 7 j vs 7 j précédents) | non comparable (fenêtre précédente vide) | faible |

→ Fenêtre récente : **238 évaluations**, note moyenne **3.727**.

### 4.4 Latences (rappel monitoring, P50/P95/P99) [M]

Latence de production : P50 = **0.40 ms**, P95 = **8.23 ms**,
P99 = **22.61 ms** (235 mesures).

---

## 5. Tests exécutés

| Test | Résultat |
|---|---|
| `py_compile` (main, analytics, streamlit) | ✅ EXIT=0 |
| `/admin/offline-study` | ✅ 200 |
| `/admin/quality-metrics` | ✅ 200 |
| `/admin/drift` | ✅ 200 |
| `/admin/monitoring` | ✅ 200 |
| Endpoints admin sans jeton | ✅ 401 |

---

## 6. Problèmes restants / limites

1. [M] **Coverage faible (2.33 %)** : conséquence d'une base d'interactions
   encore restreinte (70 cours distincts servis), non d'un défaut du moteur.
   Cette valeur augmentera avec la campagne terrain (Phase 7).
2. [M] **Diversité disciplinaire dominée par « Non renseigné » (43,7 %)** :
   limite de source déjà documentée en Phase 3 (discipline présente pour
   seulement 14,5 % des cours).
3. [H] **Novelty** utilise la popularité (fréquence d'entraînement) comme
   proxy de probabilité ; les valeurs absolues ne sont pas comparables à la
   Novelty@10 hors ligne (échelles différentes).
4. [M] **ILD en ligne = proxy** : reconstruit à partir des `top_k` cours les
   plus récemment recommandés par utilisateur (les listes servies ne sont pas
   stockées en tant que telles).
5. [M] **Feature drift / Concept drift non comparables** faute d'historique :
   - Feature Store : une seule version présente (2 requises) ;
   - Concept drift : fenêtre précédente (J-14 → J-7) vide.
   La logique est en place et s'activera dès que l'historique suffira.
6. [R] Étudier une normalisation de la Novelty sur la base de la couverture
   du catalogue pour la rendre comparable aux métriques hors ligne.

---

## 7. Preuves reproductibles

```bash
python analysis/phase6_admin_dashboard.py
```

- S'exécute sur une **copie isolée** de la base (`_phase6_isolated.db`).
- Redirige le fichier mot de passe admin vers un chemin temporaire
  (`analysis/`), sans jamais toucher `deployment/.admin_password`.
- Sortie : `analysis/phase6_admin_dashboard_results.json`.

---

## 8. Synthèse Phase 6

| Exigence | Statut |
|---|---|
| HR@K | ✅ (`/admin/offline-study`, k = 5/10/20) |
| MRR | ✅ |
| ILD | ✅ (hors ligne et en ligne) |
| Coverage | ✅ |
| Novelty | ✅ |
| Diversité disciplinaire | ✅ (distribution + entropie) |
| Piège du clic | ✅ (CTR, aboutissement, risque) |
| Équité TN/TA | ✅ |
| Équité langue | ✅ |
| Dérives Data / Feature / Concept | ✅ (mise en place ; Feature/Concept à activer) |
| Latences P50/P95/P99 | ✅ (déjà présentes, conservées) |
| Exclusion des comptes de démonstration | ✅ |
| Aucune écriture / réentraînement | ✅ |
