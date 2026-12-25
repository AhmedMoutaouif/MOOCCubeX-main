# Phase 7 — Terrain TN/TA (20 + 20), affectation A/B équilibrée et suivi réel

Date : 2026-12-21
Statut : implémenté et vérifié sur **base isolée** (`init_db`, base neuve).
Aucune écriture dans la base de production, aucun réentraînement, aucune
interaction artificielle injectée.

Preuves reproductibles : `analysis/phase7_field_launch_check.py` →
`analysis/phase7_field_launch_results.json`.

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Objectif

Préparer le **lancement expérimental terrain** (objectif : 20 étudiants **TN**
+ 20 étudiants **TA**, 150–250 interactions authentiques) en garantissant :

1. une affectation **A/B équilibrée et stratifiée par cohorte** (convention
   officielle : **Groupe A = Hybride MF+TF-IDF**, **Groupe B = Popularité**) ;
2. la **non-régression** de l'historique (`legacy_v1`) ;
3. l'**exclusion des comptes de démonstration** du calcul d'équilibre et des
   statistiques réelles ;
4. un **suivi réel** de l'avancement (participants, consentements, équilibre,
   interactions) exposé à l'administrateur.

Avant cette phase, l'affectation reposait sur un tirage **aléatoire naïf**
50/50 (`random.choice`), sans contrôle de l'équilibre par cohorte : un
déséquilibre A/B pouvait apparaître, faussant la comparaison.

---

## 2. Fichiers modifiés

| Fichier | Nature |
|---|---|
| `deployment/app/services/experiment.py` | **Modifié** : `assign_group()` réécrit (affectation équilibrée/stratifiée) ; ajout du helper `_least_represented_group()` ; suppression de `random`, ajout de `hashlib`. |
| `analysis/phase7_field_launch_check.py` | Script de vérification (base isolée) — créé. |
| `analysis/phase7_field_launch_results.json` | Résultats de la vérification — créé. |

Aucune modification du schéma SQLite, des identifiants, des mappings
d'entraînement ni du modèle de production.

---

## 3. Corrections effectuées

### 3.1 Affectation équilibrée et stratifiée (`_least_represented_group`)

Nouveau helper `_least_represented_group(user_id, cohort)` :

- compte, pour la version d'expérience courante (`exp_tn_ta`), les
  participants **réels** (`is_demo = 0`) déjà affectés à chaque groupe
  **au sein de la même cohorte** (`TN` / `TA` / non renseignée) ;
- retourne le groupe **le moins représenté** ;
- en cas d'égalité, départage **déterministe** par `SHA-256(user_id)` — le
  résultat est **reproductible** et évite tout biais systématique vers A.

### 3.2 `assign_group` réécrit

- **Idempotence conservée** : si l'étudiant possède déjà une affectation,
  elle est retournée telle quelle (aucune écriture).
- Cohorte récupérée via `get_student_cohort()` (valeur volontaire, `TN` /
  `TA` / `None`).
- Persistance via `save_assignment(...)` (`INSERT OR IGNORE`, version
  `exp_tn_ta`).
- Les affectations **`legacy_v1`** ne sont **jamais** comptées ni modifiées.

### 3.3 Équilibre théorique garanti

L'algorithme attribue alternativement au groupe minoritaire : à chaque pas où
les compteurs sont égaux, le hash décide de l'**ordre**, mais chaque **paire**
d'affectations incrémente **les deux** groupes d'une unité. Conséquence [M] :
pour un effectif **pair**, la répartition est **exactement 50/50**, quel que
soit l'identifiant.

---

## 4. Résultats mesurés [M] (base isolée)

### 4.1 Équilibre par cohorte (participants réels)

| Cohorte | Étudiants affectés | Groupe A | Groupe B | Équilibré |
|---|---|---|---|---|
| TN | 40 | 20 | 20 | ✅ |
| TA | 40 | 20 | 20 | ✅ |

### 4.2 Exclusion des comptes de démonstration

Protocole : 10 comptes **démo** TA forcés en groupe A, + participants réels TA ;
puis 10 **nouveaux** réels TA affectés par la logique.

| Mesure | Valeur |
|---|---|
| Comptes démo TA forcés en A | 10 |
| Réels TA cumulés (égalité vraie) | **60** (30 A / 30 B) |
| Répartition réelle | ✅ **équilibrée** |
| Contrefactuel sans exclusion | 25 A / 35 B (**déséquilibré**) |

→ La répartition **réelle** reste parfaitement équilibrée bien que 10 comptes
démo soient concentrés en A : **les comptes `is_demo=1` sont bien ignorés** du
calcul d'équilibre.

### 4.3 Non-régression et déterminisme

| Test | Résultat [M] |
|---|---|
| Idempotence (double appel) | ✅ même groupe (`B`) |
| `legacy_v1` préservé | ✅ 1 ligne avant = 1 ligne après, version inchangée |
| Départage déterministe (hash) | ✅ groupe affecté = groupe attendu par hash |
| Cohérence groupe/modèle | ✅ A → `hybrid`, B → `popularity` |

### 4.4 Suivi réel — endpoint `/admin/experiment-progress`

Appel authentifié → **HTTP 200**. Contenu exposé :

| Champ | Valeur [M] |
|---|---|
| `by_group` | {A: 51, B: 50} |
| `by_cohort` | {TN: 40, TA: 60, non_renseigné: 1} |
| `students_total` | 101 |

→ La somme des cohortes (40 + 60 + 1 = 101) **exclut les 10 comptes démo TA**
(qui porteraient TA à 70) : confirmation de l'absence de fuite de démo dans le
suivi réel. Le léger écart A/B (51/50) provient de l'unique participant sans
cohorte (exclu de toute stratification).

L'endpoint expose également : objectifs de recrutement (20–30 étudiants,
150–250 interactions), étudiants actifs, consentements, cohérence
groupe/modèle, interactions par type et liste des participants.

---

## 5. Tests exécutés

| Test | Résultat |
|---|---|
| `python analysis/phase7_field_launch_check.py` | ✅ EXIT=0 |
| Équilibre TN (40 → 20/20) | ✅ |
| Équilibre TA (40 → 20/20) | ✅ |
| Idempotence | ✅ |
| Exclusion démo (60 réels TA équilibrés malgré 10 démos en A) | ✅ |
| Non-régression `legacy_v1` | ✅ |
| Départage déterministe (hash) | ✅ |
| Cohérence groupe/modèle | ✅ |
| `/admin/experiment-progress` (authentifié) | ✅ 200 |

---

## 6. Problèmes restants / limites

1. [M] **Participants sans cohorte** : un étudiant `non renseigné` n'entre dans
   aucune stratification ; il est affecté par le tirage déterministe global.
   Impact négligeable, mais à surveiller si le nombre augmente.
2. [H] **Course (concurrence)** : entre la lecture des compteurs et l'écriture,
   deux inscriptions simultanées pourraient viser le même groupe. `INSERT OR
   IGNORE` protège l'idempotence ; l'effet reste borné (≤ 1 unité) et
   négligeable à l'échelle de 40 participants. Une transaction unique serait un
   durcissement possible.
3. [R] **Suivi terrain réel** : la base de démonstration doit être purgée avant
   l'ouverture aux 40 étudiants TN/TA afin que les statistiques reflètent
   uniquement les participants authentiques.
4. [M] Aucune interaction artificielle n'a été générée pour le terrain ; les
   seules données présentes en base de démo restent à rebasculer avant
   l'ouverture officielle (cf. Phase 8, effacement).

---

## 7. Preuves reproductibles

```bash
python analysis/phase7_field_launch_check.py
```

- S'exécute sur une base **neuve** (`_phase7_isolated.db`), indépendante de la
  production.
- Redirige le fichier mot de passe admin vers un chemin temporaire
  (`analysis/`), sans toucher `deployment/.admin_password`.
- Sortie : `analysis/phase7_field_launch_results.json`.

---

## 8. Synthèse Phase 7

| Exigence | Statut |
|---|---|
| Terrain TN/TA (20 + 20) | ✅ (protocole prêt, base isolée) |
| Affectation A/B équilibrée | ✅ (50/50 exact par cohorte) |
| Stratification par cohorte | ✅ |
| Idempotence | ✅ |
| Non-régression `legacy_v1` | ✅ |
| Exclusion des comptes de démonstration | ✅ |
| Départage déterministe / reproductible | ✅ |
| Cohérence groupe / modèle (A = hybride, B = popularité) | ✅ |
| Suivi réel (`/admin/experiment-progress`) | ✅ |
| Aucune écriture en production / aucun réentraînement | ✅ |
