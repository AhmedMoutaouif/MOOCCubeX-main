# Phase 1 — Cohérence scientifique

Date : 2026-12-21
Statut : mesures de lecture seule, aucun réentraînement effectué.
Preuves reproductibles : `analysis/phase1_dataset_coherence.py`,
`reports/final/phase1_dataset_coherence.json`.

Ce document corrige les 8 points de la Phase 1. Chaque chiffre est étiqueté
[M] mesuré, [H] hypothèse, [R] recommandation.

---

## 1. Séparation du NCF des comparaisons sur split temporel

**Constat [M].** Le fichier `data/processed/comparison_validation_common.csv`
annote déjà la ligne NCF : `NCF (exploratoire)`
(NDCG@10 = 0.0358579251438395). Le notebook
`notebooks/17_comparaison_modeles.ipynb` documente explicitement :

> « Le NCF a été entraîné avec un découpage aléatoire positifs/négatifs : ses
> résultats sur la validation temporelle sont donc exploratoires et non
> strictement comparables. »

**Conclusion.** Le NCF n'est **pas** présenté comme un modèle comparable : il
est étiqueté « exploratoire » dans le CSV et dans le notebook. Aucune
conclusion de supériorité ne s'appuie sur lui.

**Table comparative retenue (split temporel strict, modèles comparables) [M]** —
source `comparison_validation_common.csv` :

| Modèle | P@10 | R@10 | NDCG@10 |
|---|---|---|---|
| Hybrid MF + TF-IDF | 0.01435 | 0.1435 | 0.083222 |
| TF-IDF | 0.01054 | 0.1054 | 0.061062 |
| Matrix Factorization | 0.00960 | 0.0960 | 0.052784 |
| Popularité | 0.00657 | 0.0657 | 0.036824 |
| Two-Tower ID | 0.00684 | 0.0684 | 0.036649 |
| ~~NCF (exploratoire)~~ | 0.00654 | 0.0654 | 0.035858 |
| Hybrid Two-Tower | 0.00164 | 0.0164 | 0.007111 |

[R] Dans le rapport final, placer le NCF dans une sous-section « résultats
exploratoires » distincte du tableau principal.

---

## 2. Statistiques du dataset : 289 646 vs 373 320 utilisateurs

**Mystère résolu [M].** Les deux nombres proviennent de **deux fichiers
distincts**, à deux étapes différentes du pipeline :

| Fichier | Utilisateurs | Interactions | Cours | Densité (couples uniques) |
|---|---|---|---|---|
| `user-course-interactions.csv` | **289 646** | 609 857 | 3 080 | 0.000684 |
| `enrollments_filtered.csv` (k-core) | **373 320** | 7 470 021 | 3 004 | 0.006661 |

- `289 646` = statistique EDA (`results/eda/dataset_statistics.csv`), calculée
  sur `user-course-interactions.csv` (jeu agrégé/distinct).
- `373 320` = taille du jeu d'entraînement réel après filtrage **k-core**
  (≥ 5 utilisateurs, ≥ 10 cours), split temporel strict.

**Ce ne sont pas des chiffres contradictoires** : ils décrivent deux artefacts
différents du pipeline (agrégat brut vs. noyau entraînable).

---

## 3. Étapes de prétraitement et chiffres associés

**Traçabilité [M]** (script `analysis/phase1_dataset_coherence.py`) :

| Étape | Notebook | Fichier | Interactions | Users | Cours | Densité |
|---|---|---|---|---|---|---|
| 0. Fusion brute | 01 | `user-course-enrollments.csv` | 11 807 090 | 3 330 294 | 4 701 | 0.000754 |
| 1. Validation | 02 | `enrollments_valid.csv` | 11 523 119 | 3 211 048 | 3 781 | 0.000949 |
| 1b. Rejets | 02 | `enrollments_invalid.csv` | 283 971 | 209 558 | 920 | 0.001473 |
| 2. k-core | 03 | `enrollments_filtered.csv` | 7 470 021 | 373 320 | 3 004 | 0.006661 |
| 3. Train | 04 | `train.csv` | 6 723 381 | 373 320 | 3 003 | 0.005997 |
| 3. Validation | 04 | `validation.csv` | 373 320 | 373 320 | 2 894 | 0.000346 |
| 3. Test | 04 | `test.csv` | 373 320 | 373 320 | 2 895 | 0.000345 |
| EDA agrégée | 01 | `user-course-interactions.csv` | 609 857 | 289 646 | 3 080 | 0.000684 |

**Mappings des checkpoints [M]** — cohérents sur le noyau k-core :
- MF : 373 320 users / 3 003 cours
- NCF : 373 320 / 3 004
- Two-Tower : 373 320 / 3 003
- Two-Tower Hybrid : 373 320 / 3 003

**Catalogue commun d'évaluation entre les 4 modèles = 3 003 cours** (intersection
des `course_to_idx`), utilisé par le harnais d'évaluation.

---

## 4. Sparsité sur les couples utilisateur-item uniques

**Méthode [M].** La densité est calculée sur les **couples (user, item) uniques**
(`drop_duplicates`), pas sur le nombre de lignes brutes.

- Jeu d'entraînement (`train.csv`) : densité = 0.005997 → **sparsité = 99.400 %**.
- Noyau k-core (`enrollments_filtered.csv`) : **sparsité = 99.334 %**.
- Jeu EDA agrégé (`user-course-interactions.csv`) : **sparsité = 99.932 %**.

Aucune ligne dupliquée détectée (`n_duplicate_rows = 0` sur toutes les étapes).

[H] La sparsité extrême (>99,3 %) favorise le signal de contenu (TF-IDF) par
rapport au collaboratif pur (MF), ce qui explique la supériorité de l'hybride.
Cette hypothèse est testée quantitativement en Phase 2 (ablation).

---

## 5. Sélection des hyperparamètres : validation vs test

**Vérifié [M]** (`notebooks/07_matrix_factorization.ipynb`) :

- `EMBEDDING_DIM = 32`, `EPOCHS = 3` — valeurs **fixées a priori**.
- `test.csv` est chargé mais **uniquement pour afficher sa forme**
  (`print("Test:", test_df.shape)`) ; il **n'est jamais utilisé** ni pour
  l'évaluation ni pour le réglage.
- L'évaluation (Precision@10, Recall@10, NDCG@10) est réalisée exclusivement sur
  `validation.csv`. Le notebook 05 (Popularité) suit le même protocole.

**Conclusion.** Aucune fuite du test : les hyperparamètres ne sont pas
sélectionnés sur le test.

[R] Limite honnête à documenter : les hyperparamètres sont **fixés**, non
optimisés par recherche systématique. Une recherche sur grille
(`embedding_dim ∈ {16,32,64}`, `epochs ∈ {3,5,10}`) sur la **validation**
constituerait un gain méthodologique (Phase 2, balayage α/λ déjà prévu).

---

## 6. Conformité BPR-MF vis-à-vis de l'exigence « Item-CF / SVD »

**Exigence officielle [M]** (RecSys_miniProjet.pdf) :
> « Implémenter des baselines solides issues des Chapitres 1 à 3 (Popularité,
> Filtrage Collaboratif **Item-Based ou SVD**, et Filtrage Basé sur le Contenu
> TF-IDF)… »

**Constat [M].** Le modèle `matrix_factorization.pth` est une factorisation de
matrice (décomposition en embeddings latents + biais), optimisée par perte
**BPR**. Il relève donc de la famille **SVD / factorisation latente** et
**satisfait l'alternative « ou SVD »** de l'exigence.

**Décision [R].** BPR-MF est conforme. Afin de renforcer la rigueur comparative
et couvrir explicitement l'option *Item-Based*, une **baseline Item-KNN légère**
(similarité cosinus item-item sur la matrice train, top-K voisins) est ajoutée à
l'étude d'ablation de la Phase 2. Il s'agit d'une **évaluation hors ligne**, sans
réentraînement lourd (calcul de similarité 3 003 × 3 003, creux).

---

## 7. Les quatre patrons d'hybridation (Ch. 3 & 4)

Définition et justification :

### 7.1 Weighted (pondération) — **RETENU**
Score final = α·score_pertinence + (1−α)·score_contenu (normalisation min-max
par rangée). Simple, interprétable, calibré par balayage d'α sur la validation.
C'est le patron du modèle de production **Hybrid MF + TF-IDF** (α = 0,5).

### 7.2 Switching (commutation)
Choix d'un moteur selon une condition (ex. cold-start → contenu ; warm → MF).
**Déjà présent en production** : un utilisateur sans embedding MF est servi par
TF-IDF thématique, sans injection dans les mappings historiques (cf. Phase 4).

### 7.3 Cascade (étagement)
Génération de candidats par un moteur rapide, puis re-classement par un second
moteur (ex. ANN → re-ranking MMR). Le MMR de production applique déjà un
re-classement sur un vivier élargi (`candidate_pool`), ce qui relève du patron
cascade en aval du scoring.

### 7.4 Feature Combination (combinaison de caractéristiques)
Concaténation des descripteurs (embeddings MF + vecteurs TF-IDF) dans un
modèle unique. C'est le patron du **Hybrid Two-Tower** — **abandonné** pour
effondrement d'embedding (NDCG@10 = 0.0071, similarité intra-embedding ≈ 0,9988).

**Justification du choix [R].** Le patron **Weighted** est retenu comme
cœur du système (meilleur NDCG@10 mesuré = 0.0832), complété par **Switching**
pour le cold-start et **Cascade** pour la diversification MMR. **Feature
Combination** est documenté comme piste explorée et écartée (résultat négatif
conservé, conformément à la consigne « ne pas supprimer les résultats négatifs »).

---

## 8. Tableau de décision de l'architecture

| Critère | Popularité | MF (BPR/SVD) | TF-IDF | Two-Tower | Hybrid Two-Tower | **Hybrid MF+TF-IDF** |
|---|---|---|---|---|---|---|
| NDCG@10 [M] | 0.0368 | 0.0528 | 0.0611 | 0.0366 | 0.0071 | **0.0832** |
| Personnalisation | non | oui (latent) | oui (contenu) | oui | oui | **oui (double)** |
| Cold-start | non | non | oui (thèmes) | partiel | partiel | **oui (switch)** |
| Diversification | non | non | non | non | non | **oui (MMR)** |
| Coût d'inférence | très faible | faible | moyen | moyen | moyen | **faible-moyen** |
| Robustesse (sparsité) | faible | moyenne | forte | faible | **nulle** | **forte** |
| Verdict | témoin | composant | composant | exploratoire | **écarté** | **production** |

---

## Synthèse Phase 1

| # | Point | Statut |
|---|---|---|
| 1 | NCF séparé (exploratoire) | ✅ Déjà conforme |
| 2 | 289 646 vs 373 320 expliqué | ✅ Résolu |
| 3 | Étapes de prétraitement tracées | ✅ Documenté |
| 4 | Sparsité sur couples uniques | ✅ Calculé |
| 5 | Hyperparamètres hors test | ✅ Vérifié |
| 6 | BPR-MF conforme « SVD » | ✅ Conforme + baseline Item-KNN ajoutée (Phase 2) |
| 7 | 4 patrons d'hybridation | ✅ Documenté |
| 8 | Tableau de décision | ✅ Produit |

**Problèmes restants / perspectives**
- Recherche d'hyperparamètres systématique sur validation (non bloquant).
- Baseline Item-KNN à intégrer à l'ablation (prévu Phase 2).
