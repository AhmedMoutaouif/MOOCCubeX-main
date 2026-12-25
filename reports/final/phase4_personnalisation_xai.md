# Phase 4 — Personnalisation réelle des nouveaux étudiants & XAI

Date : 2026-12-21
Statut : implémenté et vérifié sur **base isolée**. Aucun réentraînement,
aucune modification des mappings historiques, aucun compte `STU_` injecté dans
les mappings MF.

Preuves reproductibles : `analysis/phase4_personalization.py` →
`analysis/phase4_personalization_results.json`.

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Problème

Les comptes étudiants `STU_` (inscription libre) **n'existent pas** dans le
mapping Matrix Factorization : ils n'ont donc aucun *embedding* collaboratif
pré-entraîné. Auparavant, leur seule personnalisation était le **TF-IDF
thématique** issu de l'onboarding, qui **n'évoluait jamais** avec leurs
interactions. C'est exactement le point que la Phase 4 devait corriger.

---

## 2. Fichiers modifiés

| Fichier | Nature |
|---|---|
| `deployment/app/database/db.py` | **Ajout** de `get_user_interaction_signals()` (profil dynamique pondéré, positifs/négatifs) |
| `deployment/app/services/recommender.py` | **Ajout** du *fold-in* MF, profil de contenu pondéré, pénalité négative, classement, **XAI** ; refactor de `_content_scores` |
| `deployment/app/main.py` | `/recommend/{user_id}` : construit et transmet le profil d'interaction ; expose `n_positive_interactions` / `n_negative_interactions` |
| `deployment/frontend/streamlit_app.py` | Affichage des **explications XAI** sous chaque recommandation ; message cold-start dépendant de la **stratégie réelle** |
| `analysis/phase4_personalization.py` | Script de vérification (base isolée) |

`deployment/app/services/recommender.py` — signatures ajoutées :
`recommend_with_meta(..., interaction_profile=None)`, `_cold_start_hybrid`,
`_fold_in_user_vector`, `_fold_in_content_profile`, `_apply_negative_penalty`,
`_topk_from_scores`, `_explain_course`.

---

## 3. Méthode retenue : fold-in dans l'espace latent MF

Comparaison des trois approches d'intégration des nouveaux utilisateurs :

| Approche | Risque | Coût | Verdict |
|---|---|---|---|
| Extension du mapping + réentraînement | **Élevé** (modifie les mappings/A-B, réentraînement lourd) | élevé | **écarté** (interdit par la consigne) |
| Apprentissage incrémental des embeddings | moyen (dérive, oublis catastrophiques) | moyen | non retenu |
| **Fold-in utilisateur** | faible (artefacts figés) | quasi nul | **retenu** |

**Fold-in [M].** Le nouvel utilisateur est projeté dans l'espace latent MF
existant comme **moyenne pondérée des embeddings des cours** avec lesquels il a
interagi positivement :

```
p_u = normalize( Σ_i w_i · e_i / Σ_i w_i )
```

où `e_i` sont les embeddings **items figés** du modèle de production. Aucun
réentraînement, aucune écriture dans `user_to_idx`. La stratégie est étiquetée
`mf_foldin` (ou `mf_foldin_tfidf` si le contenu TF-IDF pondéré est aussi
disponible) : **jamais** présentée comme du TF-IDF.

[H] Le fold-in est une **approximation** de l'embedding que le modèle aurait
appris (il ne passe pas par la perte BPR) ; il fournit néanmoins une
personnalisation **réellement collaborative** (espace MF) pour les comptes
`STU_`, sans les injecter dans les mappings historiques.

---

## 4. Pondération des signaux (profil dynamique)

`get_user_interaction_signals()` agrège les interactions **réelles** :

| Signal | Contribution |
|---|---|
| Completion | +3.0 (signal fort) |
| Évaluation 5★ / 4★ | +3.0 / +2.0 |
| Évaluation 3★ | neutre |
| **Évaluation 1-2★** | **NÉGATIF** (jamais positif) |
| Temps de visionnage | +min(secondes/60, 1) × 1.5 |
| Clic | +0.3 (signal **faible**) |

- Un cours mal noté est retiré du profil positif et sert de **signal négatif**.
- **Pénalité négative** : les cours proches des cours mal notés voient leur score
  réduit de `0.2 × minmax(similarité MF)`.
- **Exclusion** : tous les cours déjà consultés (clic, visionnage, completion,
  évaluation) sont exclus des recommandations.

---

## 5. Résultats mesurés [M] (base isolée)

### 5.1 Deux profils différents → recommandations différentes (A1)

| Profil | Thèmes | Stratégie | Chevauchement (Jaccard) |
|---|---|---|---|
| Étudiant A | Informatique | `tfidf_themes` | **0.0** (aucun recouvrement) |
| Étudiant B | Mathématiques | `tfidf_themes` | |

→ Deux étudiants ayant des intérêts différents reçoivent des listes
**totalement distinctes**.

### 5.2 Un même étudiant évolue avec ses interactions (A2)

Discipline d'interaction utilisée : **艺术学 (Arts)**, 8 cours.

| Étape | Stratégie | Cours de la discipline d'interaction dans le top-10 |
|---|---|---|
| Avant interactions (thèmes) | `tfidf_themes` | **0 %** |
| Après interactions (fold-in) | `mf_foldin_tfidf` | **100 %** |

Chevauchement avant/après = **0.0** (la liste change). À noter : ici les thèmes
(Informatique) et la discipline d'interaction (Arts) sont volontairement
disjoints pour prouver que la liste suit les interactions réelles.

### 5.3 Préférences négatives (A4)

- `n_negative_interactions = 3`.
- Les cours mal notés sont **exclus** : `disliked_excluded = true`.
- La pénalité négative **modifie le classement** : `ranking_changed_by_penalty
  = true` (chevauchement positif-seul vs positif+négatif = 0.818).

### 5.4 Explicabilité (A3)

100 % des recommandations possèdent des explications. Types produits :
`similar` (cours apprécié proche), `latent` (fold-in MF), `popularity`
(popularité réelle), `theme` (correspondance thématique), `diversity` (MMR).
Exemples réels (extraits) :

> • Similaire à « Art immortel : entrer dans les maîtres et les classiques », que vous avez consulté
> • Profil latent (factorisation) construit à partir de vos interactions
> • Cours fréquemment suivi (popularité)

### 5.5 Intégration API (B)

| Étape | Stratégie | `n_positive_interactions` | Explications |
|---|---|---|---|
| Avant événement | `tfidf_themes` | 0 | ✔ |
| Après 1 completion | `mf_foldin_tfidf` | 1 | ✔ |

→ L'API `/recommend` renvoie la **stratégie réellement appliquée**, le mode
cold-start, le nombre d'interactions positives/négatives et les explications.

---

## 6. Tests exécutés

| Test | Résultat |
|---|---|
| `py_compile` (recommender, main, db, streamlit) | ✅ EXIT=0 |
| A1 — profils différents → listes différentes | ✅ Jaccard 0.0 |
| A2 — évolution après interactions (fold-in) | ✅ `tfidf_themes` → `mf_foldin_tfidf`, 0 % → 100 % |
| A3 — XAI sur signaux réels | ✅ 100 % des items expliqués |
| A4 — préférences négatives | ✅ exclusion + pénalité |
| B — intégration `/recommend` | ✅ 200, stratégie + explications exposées |

---

## 7. Problèmes restants / limites

1. [M] Le fold-in ne bénéficie qu'aux utilisateurs avec ≥ 1 interaction
   positive sur un cours **présent dans l'espace MF** ; sinon repli
   `tfidf_themes` puis `popularité`.
2. [H] Les poids des signaux (0.3 / 1.5 / 3.0, seuil de similarité 0.15, pénalité
   0.2) sont des choix **documentés** ; une calibration sur données de terrain
   (Phase 7) les affinerait.
3. [R] Étudier une variante pondérée par la récence des interactions.

---

## 8. Synthèse Phase 4

| Exigence | Statut |
|---|---|
| Onboarding 3-5 thèmes | ✅ (existant) |
| Recommandation initiale TF-IDF/themes | ✅ |
| Mise à jour du profil sur interactions réelles | ✅ |
| Pondération clics / temps / completions / évaluations | ✅ |
| Préférences positives ET négatives | ✅ |
| Exclusion des cours déjà consultés | ✅ |
| Recommandations actualisées après interactions | ✅ (mesuré) |
| Intégration fiable dans l'espace MF (fold-in) | ✅ |
| Pas d'injection dans les mappings historiques | ✅ |
| Pas de TF-IDF présenté comme MF | ✅ (stratégie explicite) |
| Deux profils → deux résultats | ✅ (Jaccard 0.0) |
| Explications XAI sur signaux réels | ✅ |
