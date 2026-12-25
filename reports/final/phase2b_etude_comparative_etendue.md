# P3 — Étude comparative étendue des modèles (hors ligne)

> Objectif : mesurer, sur un protocole commun, 8 variantes de recommandation
> afin de justifier scientifiquement toute évolution du moteur — **sans
> remplacer le modèle de production**.

- Script : `analysis/phase2b_extended_comparison.py`
- Sorties : `reports/final/phase2b_*.csv`, `phase2b_extended_meta.json`, `phase2b_extended_log.txt`
- Conventions de lecture : **[M]** = mesure, **[H]** = hypothèse, **[R]** = recommandation.

---

## 1. Protocole (identique à `phase2_ablation.py`)

| Élément | Valeur |
|---|---|
| Split | temporel strict (`train.csv` / `validation.csv`) |
| Graine | 42 |
| Utilisateurs évalués | 10 000 (échantillon fixe) |
| Catalogue commun | 3 003 cours |
| Cible | 1 cours pertinent / utilisateur (le « next » de validation) |
| Exclusion | items déjà vus dans le train |
| Modèles | Popularité, MF (BPR/SVD), TF-IDF, Item-KNN, MF+TF-IDF, Item-KNN+TF-IDF, Item-KNN+MF+TF-IDF, meilleur hybride + MMR |
| Métriques | Precision/Recall/NDCG @5,10,20, HR@K, MRR@K, Coverage@10, Novelty@10, ILD@10, DivDisc@10, latence ms/user |

**Toutes les variantes partagent les mêmes utilisateurs, candidats et cible** — la comparabilité est donc garantie (contrairement à un mélange split aléatoire / temporel).

---

## 2. Résultats — table principale (10 000 utilisateurs) **[M]**

| # | Modèle | NDCG@10 | HR@10 | MRR@10 | Precision@10 | Coverage@10 | Novelty@10 | ILD@10 | Latence (ms/user) |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Popularité (baseline) | 0.036824 | 0.0657 | 0.028031 | 0.00657 | 0.012987 | 7.552 | 0.312 | 0.040 |
| 2 | MF (BPR/SVD) | 0.052784 | 0.0960 | 0.039778 | 0.00960 | 0.066933 | 8.055 | 0.166 | 0.036 |
| 3 | TF-IDF | 0.060954 | 0.1055 | 0.047434 | 0.01055 | 0.835165 | 12.138 | 0.771 | 0.034 |
| 4 | Item-KNN | 0.116918 | 0.1975 | 0.092325 | 0.01975 | 0.579421 | 9.435 | 0.228 | 0.033 |
| 5 | MF + TF-IDF | 0.083222 | 0.1435 | 0.064798 | 0.01435 | 0.458541 | 9.408 | 0.347 | 0.044 |
| 6 | Item-KNN + TF-IDF | 0.120514 | 0.2063 | 0.094445 | 0.02063 | 0.647020 | 9.639 | 0.275 | 0.035 |
| 7 | **Item-KNN + MF + TF-IDF** | **0.121112** | 0.2091 | 0.094456 | 0.02091 | 0.597070 | 9.432 | 0.260 | 0.042 |
| 8 | **#7 + MMR (λ=0.7)** | **0.122215** | 0.2102 | 0.095461 | 0.02102 | 0.619048 | 9.442 | 0.311 | 5.215 |

Poids retenus (optimisés sur la validation) : **#5** α_MF=0.5 ; **#6** w_ItemKNN=0.8 / w_TFIDF=0.2 ; **#7** w_ItemKNN=0.7 / w_MF=0.1 / w_TFIDF=0.2.

### Balayage du poids de fusion (extraits — `phase2b_weight_optimization.csv`)
- MF+TF-IDF : optimum à 0.5/0.5 → **0.083222**
- Item-KNN+TF-IDF : optimum à 0.8/0.2 → **0.120514**
- Item-KNN+MF+TF-IDF : optimum à 0.7/0.1/0.2 → **0.121112**

### Balayage MMR (extraits — `phase2b_lambda_best.csv`)
λ = 0.0 → 0.0840 ; λ = 0.5 → 0.1189 ; **λ = 0.7 → 0.122215** ; λ = 1.0 → 0.121112.

---

## 3. Séparation warm-start / cold-start **[M] + [H]**

| | Nombre | Résultat |
|---|---|---|
| Warm-start (historique train non vide) | **10 000** | Toutes les métriques ci-dessus concernent les warm-start. |
| Cold-start (aucun historique) | **0** | **Données insuffisantes** — aucun utilisateur cold-start dans l'échantillon. |

**[M]** L'échantillon de validation du dataset MOOCCubeX ne contient **aucun** utilisateur sans historique : les performances ci-dessus décrivent donc exclusivement des profils warm-start.

**[H]** Pour un nouvel étudiant (cas réel de la campagne), sans historique, aucune de ces métriques n'est mesurable hors ligne : le seul signal disponible est le contenu (TF-IDF) + les thèmes d'onboarding. Le cold-start ne pourra être évalué qu'avec de **vraies** interactions terrain.

**[R]** Stratégie progressive recommandée (à implémenter en production **après accord**) :
1. Connexion initiale → **TF-IDF + thèmes choisis** (onboarding).
2. Après les premières interactions → activer **Item-KNN** (le plus fort signal, cf. §4).
3. Puis **fold-in MF** (intégration progressive de l'utilisateur dans le modèle latent) + préférences de contenu.

---

## 4. Interprétation scientifique **[M] + [H]**

**[M]** Le classement (NDCG@10) est net et monotone :
`Popularité (0.037) < MF (0.053) < TF-IDF (0.061) < MF+TF-IDF (0.083) < Item-KNN (0.117) < Item-KNN+TF-IDF (0.121) ≈ Item-KNN+MF+TF-IDF (0.121) < +MMR (0.122)`.

**[M]** Deltas relatifs (NDCG@10) :
- **Item-KNN vs Hybride MF+TF-IDF (production) : +40,49 %** (0.116918 vs 0.083222).
- Meilleur hybride étendu (#8) vs Hybride MF+TF-IDF : **+46,85 %**.
- Meilleur hybride étendu (#8) vs Item-KNN seul : **+4,53 %**.

**[H]** Explication : avec une densité très faible, le signal **item-item collaboratif** (Item-KNN) capte mieux la co-occurrence d'usage que la factorisation latente MF, qui s'effondre sur des utilisateurs/items à faible support. Le **contenu (TF-IDF) complète** Item-KNN (petit gain), tandis que le **MF apporte un gain marginal** (0.1211 vs 0.1205). La **MMR (λ=0.7)** ajoute de la diversité (ILD 0.228 → 0.311) **sans** dégrader la pertinence (léger gain), au prix d'une latence plus élevée (~5,2 ms/user vs ~0,03 ms/user).

**[M]** Compromis à noter :
- **TF-IDF** maximise Coverage (0.835) et Novelty (12.14) mais a le plus faible HR@10 → forte couverture mais peu pertinent.
- **Popularité** maximise ILD@10 (0.312, artificiellement) mais pertinence la plus faible.
- **#8 (MMR)** offre le meilleur couple pertinence/diversité.

---

## 5. Limites méthodologiques (honnêteté scientifique) **[H]**

1. **Optimisation sur la validation uniquement** : les poids (0.7/0.1/0.2) et λ (0.7) sont choisis sur le seul split disponible. Il n'existe **pas** de jeu test tenu à part → **risque de sur-ajustement** non mesuré. Toute conclusion de supériorité reste donc **prudente**.
2. **Cold-start non mesurable hors ligne** (0 utilisateur) : ne pas extrapoler ces scores aux nouveaux étudiants.
3. **DivDisc@10** est limitée par la métadonnée : seulement 447/3 003 cours possèdent un champ discipline exploitable.
4. Ces résultats sont **hors ligne** et ne préjugent pas des métriques **online** (satisfaction, engagement) qui seront mesurées sur les participants réels.

---

## 6. Conclusion et recommandation **[R]**

- **[M]** Le modèle hybride de production (MF+TF-IDF) est **le plus faible hybride** du comparatif ; **Item-KNN** (éventuellement enrichi de TF-IDF/MF puis MMR) est nettement meilleur sur ce protocole.
- **[R] Ne pas modifier le modèle de production maintenant.** Le comparatif et la justification ci-dessus sont fournis pour décision ; la substitution éventuelle du modèle du **groupe B** doit être validée explicitement (et rester compatible avec la convention A/B : A = popularité, B = personnalisé).
- **[R]** La stratégie progressive cold→warm (TF-IDF+thèmes → Item-KNN → fold-in MF) prépare l'implémentation future (voir P5), sans réentraînement lourd ni modification du mapping historique.
- **[M] Aucune donnée artificielle** n'a été produite : tous les chiffres proviennent d'artefacts existants recalculés.

---

### Fichiers générés
- `phase2b_extended_models.csv` — table des 8 variantes
- `phase2b_warm_cold.csv` — séparation warm/cold
- `phase2b_weight_optimization.csv` — balayage des poids
- `phase2b_lambda_best.csv` — balayage MMR (λ)
- `phase2b_extended_meta.json` — métadonnées et mises en garde
- `phase2b_extended_log.txt` — journal d'exécution
