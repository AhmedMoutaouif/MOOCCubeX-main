# Phase 2 — Étude d'ablation reproductible

Date : 2026-12-21 | Sans réentraînement lourd | Preuve : `analysis/phase2_ablation.py`

Toutes les valeurs ci-dessous sont **mesurées** [M] sur un protocole commun :
split temporel strict, 10 000 utilisateurs de validation (graine 42), catalogue
commun de 3 003 cours, exclusion des items vus dans le train, 1 cible pertinente
par utilisateur. Aucun thème n'est construit à partir d'interactions du test
(les thèmes sont dérivés de l'historique **train**).

Fichiers produits : `phase2_ablation_models.csv`, `phase2_alpha_sensitivity.csv`,
`phase2_lambda_sensitivity.csv`, 3 figures PNG, `phase2_ablation_meta.json`.

---

## 1. Table principale (tous les modèles et métriques)

| Modèle | P@5 | P@10 | P@20 | R@10 | NDCG@5 | NDCG@10 | NDCG@20 | HR@10 | MRR@10 | ILD@10 | Cov@10 | Nov@10 | ms/user |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Popularité | .0091 | .0066 | .0049 | .0657 | .0303 | .0368 | .0447 | .0657 | .0280 | .312 | .013 | 7.55 | 0.03 |
| MF (BPR/SVD) | .0121 | .0096 | .0073 | .0960 | .0415 | .0528 | .0656 | .0960 | .0398 | .166 | .067 | 8.05 | 0.03 |
| TF-IDF | .0144 | .0106 | .0076 | .1055 | .0503 | .0610 | .0727 | .1055 | .0474 | .771 | .835 | 12.14 | 0.03 |
| **Item-KNN** | **.0279** | **.0198** | **.0135** | **.1975** | **.0983** | **.1169** | **.1352** | **.1975** | **.0923** | .228 | .579 | 9.43 | 0.04 |
| Hybride MF+TF-IDF | .0200 | .0144 | .0102 | .1435 | .0692 | .0832 | .0985 | .1435 | .0648 | .347 | .459 | 9.41 | 0.03 |
| Hybride + theme_boost | .0186 | .0139 | .0101 | .1394 | .0636 | .0786 | .0945 | .1394 | .0602 | .362 | .455 | 9.56 | 0.04 |
| Hybride + MMR (λ=0.5) | .0175 | .0138 | .0100 | .1383 | .0612 | .0776 | .0933 | .1383 | .0595 | .522 | .488 | 9.70 | 5.33 |
| Hybride complet (boost+MMR) | .0163 | .0135 | .0099 | .1352 | .0566 | .0738 | .0895 | .1352 | .0556 | .544 | .489 | 9.87 | 5.70 |

> Note : avec une seule cible par utilisateur, **Recall@K = HR@K** (hit rate).
> Les deux sont affichés par exigence du cahier des charges.

**Contrôle de fidélité** : Popularité (0.03682), MF (0.05278) et Hybride
(0.08322) reproduisent exactement `comparison_validation_common.csv`. TF-IDF
obtient 0.06095 (vs 0.06106 dans le CSV) — écart < 0.2 % dû à l'ordre
d'échantillonnage. Protocole validé.

---

## 2. Constats majeurs [M]

1. **Le meilleur modèle est Item-KNN** (NDCG@10 = **0.1169**), soit **+40 %** par
   rapport à l'hybride MF+TF-IDF de production (0.0832). La baseline Item-Based
   exigée par le cahier des charges (Ch. 1-3) **dépasse** le modèle actuel.
2. **theme_boost dégrade légèrement la précision** en hors ligne
   (0.0832 → 0.0786). Explication [H] : seuls **447 / 3 003 cours** possèdent une
   discipline exploitable dans les métadonnées ; le boost est donc peu discriminant
   et déplace le classement. Il reste utile en production pour l'onboarding
   (signaux explicites absents du dataset historique), mais doit être calibré.
3. **MMR (λ<1) sacrifie de la précision pour la diversité** : à λ=0, ILD passe de
   0.347 à **0.667** mais NDCG@10 chute à 0.0548. **λ=0.8** offre le meilleur
   compromis (NDCG@10 = 0.0832 quasi inchangé, ILD = 0.401).
4. **Le coût du MMR est élevé** : 5,3 ms/utilisateur contre 0,03 ms sans MMR
   (~150×). À réserver aux requêtes où la diversité est demandée (λ pilotable).
5. **TF-IDF maximise la couverture** (Cov@10 = 0.835) mais au prix d'une
   pertinence faible ; les modèles collaboratifs couvrent moins le catalogue.

---

## 3. Sensibilité à α (fusion Weighted)

| α | NDCG@5 | NDCG@10 | NDCG@20 | ILD@10 | Cov@10 |
|---|---|---|---|---|---|
| 0.0 (TF-IDF pur) | .0503 | .0610 | .0727 | .771 | .835 |
| 0.3 | .0642 | .0775 | .0920 | .546 | .674 |
| 0.4 | .0680 | .0812 | .0965 | .450 | .569 |
| **0.5** | **.0692** | **.0832** | **.0985** | .347 | .459 |
| 0.6 | .0666 | .0797 | .0956 | .264 | .319 |
| 0.8 | .0550 | .0668 | .0817 | .187 | .132 |
| 1.0 (MF pur) | .0415 | .0528 | .0656 | .166 | .067 |

**α\* = 0.5** pour le NDCG@10 : la valeur de production est **optimalement
calibrée sur la validation**. Le tableau montre le **compromis précision /
diversité / couverture** : α=0.4 n'est inférieur que de 2 % en NDCG@10 tout en
augmentant la couverture (+24 %). [R] α=0.4 pourrait être préféré en cold-start
pour sa meilleure exploration.

---

## 4. Sensibilité à λ (MMR)

| λ | NDCG@10 | ILD@10 | Cov@10 | ms/user |
|---|---|---|---|---|
| 0.0 | .0548 | .667 | .546 | 5.10 |
| 0.2 | .0666 | .631 | .526 | 4.88 |
| 0.4 | .0746 | .561 | .500 | 4.88 |
| 0.6 | .0799 | .480 | .480 | 4.99 |
| **0.8** | **.0832** | **.401** | .469 | 4.91 |
| 1.0 (sans MMR) | .0832 | .347 | .459 | 0.03 |

**λ=0.8** : diversité +15 % (ILD 0.347 → 0.401) **à précision constante**. [R]
Configurer λ=0.8 par défaut et exposer λ ∈ [0,1] dans le dashboard (Phase 6).

---

## 5. Métriques par modèle : définitions et dénominateurs

| Métrique | Définition | Dénominateur | Période |
|---|---|---|---|
| Precision@K | hits / K | K·#users | offline (val.) |
| Recall@K = HR@K | utilisateurs avec ≥1 hit / #users | #users | offline |
| NDCG@K | DCG@K / IDCG@K (1 cible) | #users | offline |
| MRR@K | moyenne de 1/rang (0 si hors top-K) | #users | offline |
| ILD@K | 1 − similarité cosinus moyenne (embeddings MF) | paires intra-liste | offline |
| Coverage@K | items distincts recommandés / taille catalogue | 3003 | offline |
| Novelty@K | −log₂(popularité normalisée) | #users | offline |
| Temps d'inférence | temps total / #users | #users | machine locale |

Toutes ces métriques sont **offline (dataset)**. Les métriques **online
(terrain)** relèvent des Phases 5-7.

---

## 6. Conclusion de la Phase 2

- Le protocole d'évaluation est **reproductible** et les résultats sont
  **cohérents** avec les artefacts existants (contrôle de fidélité réussi).
- **Découverte honnête** : la baseline **Item-KNN surpasse le modèle de
  production** → recommandation forte d'étude d'une fusion à 3 composantes
  (MF + TF-IDF + Item-KNN) ou de l'adoption d'Item-KNN comme moteur de candidats.
- **α=0.5** (production) et **λ=0.8** sont les réglages recommandés.
- Aucun réentraînement n'a été nécessaire ; les résultats négatifs (Two-Tower,
  Hybrid Two-Tower) sont conservés.

### Recommandations [R]
1. Introduire **Item-KNN** dans le pipeline (nouvelle version expérimentale, sans
   toucher aux mappings MF historiques).
2. Fixer **λ=0.8** par défaut pour MMR ; garder α=0.5, tester α=0.4 en cold-start.
3. Documenter le **piège du clic** et le coût MMR dans le rapport.

### Problèmes restants
- Combler les disciplines manquantes (447/3003 cours) pour rendre theme_boost
  réellement discriminant (Phase 3).
- Évaluer la fusion à 3 composantes sur la validation (nouvelle version, à valider
  par l'utilisateur avant promotion en production).
