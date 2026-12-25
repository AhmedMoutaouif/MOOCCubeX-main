# Phase 8 — Éthique & sécurité (loi 09-08 / CNDP)

Date : 2026-12-21
Statut : implémenté et vérifié sur **base isolée** (copie de production).
Aucun réentraînement, aucune migration destructive de la base de production.

Preuves reproductibles :
- `analysis/phase8_ethics_security.py` → `analysis/phase8_ethics_security_results.json`
- `analysis/phase8_admin_rotation_check.py` → `analysis/phase8_admin_rotation_results.json`

Étiquetage : **[M]** mesuré, **[H]** hypothèse, **[R]** recommandation.

---

## 1. Problème

Deux exigences du cahier des charges devaient être traitées :

1. **Résoudre la contradiction entre les audits concernant `DELETE /history` et la
   conservation des `events`.** Un audit soutenait que `DELETE /history` purgeait
   uniquement `recommendations`/`feedback` en **conservant** `events` ; un autre
   affirmait le contraire. Il fallait trancher par la **mesure** et vérifier
   l'effectivité de l'effacement jusque dans le **Feature Store** et les **caches**.
2. **Changer ou désactiver les identifiants administrateur par défaut avant
   l'ouverture.** Le compte `admin` de la base de production utilisait encore un
   mot de passe par défaut faible.

---

## 2. Fichiers modifiés

| Fichier | Nature |
|---|---|
| `deployment/app/database/db.py` | **Ajout** de `LEGACY_WEAK_ADMIN_PASSWORDS` (liste d'anciens mots de passe faibles) ; **réécriture** du bloc de création/synchronisation admin (rotation automatique sur détection de mot de passe faible). |
| `analysis/phase8_ethics_security.py` | Script de vérification (base isolée) — créé. |
| `analysis/phase8_admin_rotation_check.py` | Script de vérification de la rotation admin (base isolée) — créé. |

`db.py` — logique ajoutée dans `init_db()` :

- Si `MOOCCUBEX_ADMIN_PASSWORD` est défini → **fait autorité** (INSERT ou UPDATE).
- Sinon, si le compte admin est absent **ou** si son mot de passe correspond à un
  ancien mot de passe faible (`verify_password(candidat, hash)` sur
  `LEGACY_WEAK_ADMIN_PASSWORDS`) → **rotation** : génération de
  `secrets.token_urlsafe(18)`, UPDATE du hash, écriture dans
  `deployment/.admin_password` (jamais dans les logs), message **sans le mot de passe**.

---

## 3. Corrections effectuées

### 3.1 Contradiction `DELETE /history` vs `events` — tranchée par la mesure [M]

Le contrôle sur base isolée (alimentée en données réelles simulées) démontre que
`DELETE /students/{user_id}/history` supprime **toutes** les données
d'interaction rattachées à la personne, y compris les `events` :

| Table | Avant | Après |
|---|---|---|
| `recommendations` | 1 | **0** |
| `feedback` | 1 | **0** |
| `events` | 3 | **0** |
| `feature_store` (entity = user) | 2 | **0** |

Et **conservation** stricte de l'identité non-interactionnelle :

| Élément | Avant | Après |
|---|---|---|
| Compte / consentement (`consent=1`) | présent | **conservé** |
| Cohort (`TN`) | présent | **conservé** |
| Affectation A/B (`group=B`, `model=popularity`) | présent | **conservée** |

Purge du cache : `cache.entries` passe de **1 → 0** (invalidation par utilisateur).

**Décision documentée.** L'effacement couvre les **données personnelles
d'interaction** (recommandations, évaluations, événements et dérivées
Feature Store) conformément à la loi 09-08 ; l'**affectation expérimentale A/B
est conservée de façon pseudonymisée** afin de préserver l'intégrité de
l'analyse (aucune donnée personnelle nominative n'y subsiste). La purge effective
dans le **Feature Store** et le **cache** est désormais **vérifiée par la mesure**,
ce qui lève l'ambiguïté des audits antérieurs.

### 3.2 Identifiants administrateur par défaut [M]

- **Découverte [M]** : le mot de passe du compte `admin` de production est
  `admin123` (mot de passe par défaut **faible**). Vérifié à deux reprises :
  - audit isolé `A_admin_credentials` → `weak_default_detected = [{"user_id":"admin","password":"admin123"}]` ;
  - contrôle lecture seule sur la base réelle → `matches_admin123 = True`.
- **Fichier `deployment/.admin_password` [M]** : existant (24 caractères,
  daté du 2026-12-20) mais **obsolète** — il ne correspond **pas** au hash admin
  courant (`file_password_matches_admin_hash = False`).
- **Correction** : le mécanisme de rotation automatique a été ajouté (cf. §2).
  À la prochaine initialisation avec le nouveau code et sans
  `MOOCCUBEX_ADMIN_PASSWORD`, l'ancien `admin123` est **révoqué** et remplacé par
  un mot de passe aléatoire.

### 3.3 Autres garanties vérifiées (déjà en place, re-confirmées par la mesure)

- **Consentement obligatoire** : inscription sans consentement → **400**.
- **Identifiants réservés** : inscription avec `U_...` → **400** (jamais attribué).
- **Pseudonymisation** : inscription libre → `STU_c8eef672e603` (format `STU_<hex>`,
  jamais au format dataset `U_<chiffres>`).
- **Hachage** : PBKDF2-HMAC-SHA256, 100 000 itérations, salt aléatoire
  (format `salt$hash`) ; vérification correcte / rejet du mauvais mot de passe.
- **Sessions** : `/auth/me` 200, `/auth/logout` 200, `/auth/me` après déconnexion **401**.
- **Contrôle d'accès** : `/admin/models` par un étudiant → **403**.

---

## 4. Résultats mesurés [M]

### 4.1 Rotation du mot de passe administrateur (base isolée)

| Contrôle | Résultat |
|---|---|
| Mot de passe faible présent avant `init_db()` | **true** |
| Variable d'environnement définie | **false** |
| Mot de passe faible accepté après rotation | **false** |
| Fichier mot de passe écrit | **true** |
| Nouveau mot de passe vérifie le hash | **true** |
| Nouveau mot de passe ≠ mot de passe faible | **true** |
| Hash modifié | **true** |

Idempotence — une 2ᵉ initialisation ne régénère **pas** un nouveau mot de passe :

| Contrôle | Résultat |
|---|---|
| Fichier mot de passe recréé | **false** |
| Mot de passe issu de la rotation toujours valide | **true** |

Autorité de la variable d'environnement :

| Contrôle | Résultat |
|---|---|
| `MOOCCUBEX_ADMIN_PASSWORD` vérifie le hash | **true** |
| Ancien mot de passe (généré) rejeté | **true** |

### 4.2 Droit à l'effacement et contrôles de sécurité (base isolée)

| Contrôle | Résultat |
|---|---|
| Consentement obligatoire | **400** — « Le consentement est obligatoire. » |
| Identifiant réservé rejeté | **400** |
| Pseudonymisation | **200** — `STU_c8eef672e603` (format STU ✔, format dataset ✘) |
| Session (me / logout / me après) | **200 / 200 / 401** |
| Droit à l'effacement | **200** — reco/feedback/events/features : 1/1/3/2 → 0/0/0/0 ; compte + A/B conservés ; cache 1 → 0 |
| Accès admin refusé (étudiant) | **403** |
| Hachage (format / salt / vérif correcte / rejet) | **true / true / true / false** |

---

## 5. Tests exécutés

| Test | Résultat |
|---|---|
| `py_compile` (db.py, phase8_*.py) | ✅ EXIT=0 |
| Audit éthique/sécurité (base isolée) | ✅ `analysis/phase8_ethics_security_results.json` |
| Rotation admin — détection → rotation → nouvelle valeur | ✅ |
| Rotation admin — idempotence | ✅ |
| Rotation admin — autorité `MOOCCUBEX_ADMIN_PASSWORD` | ✅ |
| Contrôle lecture seule du hash admin de production | ✅ `matches_admin123 = True` |

---

## 6. Problèmes restants / décisions

1. **[M] La base de production contient encore `admin123`.** Avec le nouveau code,
   elle sera réinitialisée lors de **la prochaine initialisation** de l'application.
   ⚠️ **Impact démonstration** : si la démo utilise le couple `admin` / `admin123`,
   cette connexion cessera de fonctionner après la rotation. Deux options :
   - définir `MOOCCUBEX_ADMIN_PASSWORD` **avant** le lancement (mot de passe maîtrisé) ; ou
   - lire le mot de passe généré dans `deployment/.admin_password` après démarrage.
2. **[M] `deployment/.admin_password` est obsolète** (il ne correspond pas au hash
   admin courant). Il sera automatiquement réécrit lors de la rotation.
3. **[R]** Ajouter `.admin_password` et `*.db` à un `.gitignore` si un dépôt est
   initialisé (aucun dépôt n'existe actuellement).
4. **[R]** Journaliser (sans le secret) chaque rotation dans un registre d'audit
   persistant, et prévoir un test automatisé de non-régression sur `init_db()`.

---

## 7. Preuves reproductibles

```bash
python analysis/phase8_ethics_security.py
python analysis/phase8_admin_rotation_check.py
```

- Les deux scripts s'exécutent sur une **copie isolée** de la base
  (aucune écriture en production) et redirigent le fichier mot de passe vers
  `analysis/`.
- Sorties : `phase8_ethics_security_results.json`,
  `phase8_admin_rotation_results.json`.

---

## 8. Synthèse Phase 8

| Exigence | Statut |
|---|---|
| Contradiction `DELETE /history` vs `events` résolue | ✅ par la mesure (events supprimés) |
| Effacement vérifié dans le Feature Store | ✅ (2 → 0) |
| Effacement vérifié dans les caches | ✅ (1 → 0) |
| Compte / consentement / affectation A/B conservés | ✅ |
| Changer/désactiver les identifiants admin par défaut | ✅ mécanisme de rotation (à appliquer au prochain démarrage) |
| Mot de passe admin jamais journalisé | ✅ |
| Consentement obligatoire | ✅ |
| Pseudonymisation `STU_<hex>` (jamais `U_<chiffres>`) | ✅ |
| Hachage PBKDF2 + salt | ✅ |
| Sessions (expiration, déconnexion) | ✅ |
| Contrôle d'accès admin (403) | ✅ |
