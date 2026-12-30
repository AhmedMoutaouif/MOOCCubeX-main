# Politique de confidentialité — MOOCCubeX (campagne TN / TA)

La révision traite également les scores et dates des mini-quiz, les statuts de complétion et les séquences d’activité. L’effacement de l’historique couvre ces éléments et les traces nettoyées dans la base active. Les sauvegardes, modèles déjà entraînés et demandes de suppression du compte nécessitent un traitement distinct par l’équipe habilitée. Les durées ci-dessous sont des objectifs de gestion à valider et à appliquer par l’établissement.

Révision du 27 décembre 2026

Cette politique décrit le traitement des données à caractère personnel dans le
cadre de la plateforme de recommandation pédagogique **MOOCCubeX**, utilisée
pour l'expérimentation A/B menée auprès des cohortes **TN** et **TA**.

---

## 1. Responsable du traitement

Le responsable du traitement est l'établissement / l'enseignant responsable de
l'expérimentation. Coordonnées de contact : **[à compléter par l'établissement
avant le lancement terrain]**.

Cadre juridique : **loi marocaine n° 09-08** relative à la protection des
personnes physiques à l'égard du traitement des données à caractère personnel
et à la libre circulation de ces données (autorité de contrôle : **CNDP**).

La déclaration préalable auprès de la CNDP est une démarche administrative
portée par le responsable du traitement (voir `docs/CNDP_DECLARATION.md`).

---

## 2. Données traitées

| Catégorie | Exemples | Table |
|---|---|---|
| Identifiants | identifiant de connexion, identifiant interne pseudonymisé `STU_…`, identifiant dataset `U_…` (le cas échéant) | `users` |
| Authentification | empreinte **hachée** du mot de passe (PBKDF2-HMAC-SHA256), jamais en clair | `users` |
| Consentement / cohorte | case de consentement, cohorte `TN` / `TA` / non renseignée | `students` |
| Identité de contact | prénom, nom, email (servent à la connexion et au suivi pédagogique) | `students` |
| Profil pédagogique | 3 à 5 thèmes choisis à l'onboarding | `student_themes` |
| Interactions | expositions, clics, durée sur la fiche, complétions, évaluations, latence | `events`, `recommendations`, `feedback` |
| Données dérivées | features précalculées par utilisateur (profil, préférences) | `feature_store` |
| Affectation A/B | groupe (`A`/`B`), modèle servi, version d'expérience | `ab_assignments` |
| Journaux techniques | requêtes API (méthode, statut, latence, endpoint) — **sans mot de passe ni jeton** | `events` (`api_request`, `user_id` vide) |
| Sessions | jeton opaque de session, rôle, date d'expiration | `sessions` |

Aucune donnée sensible (santé, origine ethnique, opinions politiques ou
religieuses, etc.) n'est collectée.

---

## 3. Finalités et base légale

- **Finalité** : recherche sur la recommandation éducative (comparaison
  Hybride MF + TF-IDF vs Popularité), analyse par cohorte TN / TA et suivi de
  l'avancement de la campagne.
- **Base légale** : **consentement** explicite, libre, éclairé et univoque de
  l'étudiant, recueilli à l'inscription ou à l'activation du compte (loi 09-08).
- **Minimisation** : seules les données nécessaires au fonctionnement et à
  l'analyse de l'expérimentation sont collectées.

---

## 4. Identifiants et pseudonymisation

- Les identifiants du dataset d'origine (`U_…`) sont **réservés** et ne sont
  pas délivrés aux nouveaux inscrits.
- Les nouveaux étudiants reçoivent un identifiant **interne pseudonymisé**
  `STU_<12 hex>`, distinct des identifiants du dataset.
- Les comptes de **démonstration** (`is_demo=1`), historiques (`U_…`) et
  préparés non activés sont exclus des statistiques scientifiques réelles.

---

## 5. Destinataires et transfert

La version en ligne est accessible sur Internet. Render héberge le service web. Supabase conserve les données applicatives dans PostgreSQL. SQLite est réservé aux installations locales. L’équipe habilitée doit vérifier les régions effectives de traitement, les sous-traitants, la conservation des journaux et les formalités de transfert avec l’établissement avant une collecte. Les URL techniques peuvent contenir des pseudonymes. Éviter de diffuser les journaux bruts.

---

## 6. Durée de conservation (rétention)

| Catégorie de données | Durée de conservation | Sort au terme |
|---|---|---|
| Compte, consentement, cohorte, thèmes, identité de contact | Durée de la campagne, puis **12 mois maximum** après la fin de la campagne | Suppression ou anonymisation |
| Interactions (`events`, `recommendations`, `feedback`) | Durée de la campagne, puis **12 mois maximum** après la fin de la campagne | Suppression ou anonymisation sous forme agrégée |
| Données dérivées (`feature_store`) | Alignée sur les interactions ; purgées immédiatement en cas d'effacement | Suppression |
| Affectation A/B pseudonymisée | Durée de la campagne + **12 mois maximum** | Suppression ou anonymisation |
| Journaux techniques `api_request` (sans identifiant utilisateur) | **90 jours** glissants | Suppression |
| Sessions (`sessions`) | **24 heures** (durée de vie du jeton) | Suppression à l'expiration / déconnexion |

Au-delà de ces durées, les données sont supprimées ou anonymisées. Un contrôle
de rétention doit être effectué à la fin de chaque campagne.

---

## 7. Droits des étudiants

Conformément à la loi 09-08, chaque étudiant dispose des droits suivants :

- **Droit d'accès** : consulter ses données (`GET /auth/me`,
  `GET /feedback/{user_id}`) ;
- **Droit de rectification** : corriger ses évaluations ou son profil ;
- **Droit d'effacement** : demander la suppression de son historique ;
- **Droit de retrait du consentement** : à tout moment, en contactant le
  responsable du traitement ;
- **Droit d'opposition** et droit de saisir la **CNDP** en cas de difficulté.

### Exercice du droit d'effacement (procédure technique)

L'effacement de l'historique est disponible via l'endpoint :

```
DELETE /students/{user_id}/history
```

Il supprime, pour l'étudiant concerné :

- ses **recommandations** (`recommendations`) ;
- ses **évaluations** (`feedback`) ;
- ses **événements d'interaction** (`events` : expositions, clics, temps de
  visionnage, complétions, feedback) ;
- ses **données dérivées** dans le Feature Store (`feature_store`) ;
- son **cache de recommandations** en mémoire.

Sont conservés de façon pseudonymisée : le **compte** (`users`), le
**consentement / la cohorte** (`students`), les **thèmes**
(`student_themes`) et l'**affectation A/B** (`ab_assignments`), afin de
préserver l'intégrité de l'analyse sans conserver de données d'interaction.
Un étudiant ne peut effacer que son propre historique ; l'administrateur peut
effacer celui de n'importe quel étudiant sur demande.

---

## 8. Sécurité

- Mots de passe **hachés** (PBKDF2-HMAC-SHA256, 100 000 itérations, sel
  aléatoire), jamais stockés ni journalisés en clair.
- Jetons de session **Bearer** opaques, expiration **24 h**, invalidation à la
  déconnexion et révocation des autres sessions lors d'un changement de mot de
  passe.
- **Aucun jeton dans les URL** : un jeton opaque est conservé dans le
  `sessionStorage` de l'onglet pour restaurer la connexion après actualisation.
  Aucun mot de passe n'y est enregistré. L'API vérifie la session et le rôle
  avant de restaurer le profil ; la déconnexion révoque le jeton et efface
  ce stockage. La session reste limitée à 24 heures.
- **Isolation des rôles** : les routes `/admin/*` sont réservées aux
  administrateurs (403 pour un étudiant) ; un étudiant n'accède qu'à ses
  propres données ; le rôle est revérifié à chaque requête.
- **CORS restrictif et protection CSRF/XSRF** : origines autorisées explicites
  (`MOOCCUBEX_CORS_ORIGINS`, par défaut `localhost:8501` / `127.0.0.1:8501`),
  requêtes mutantes d'une origine non autorisée refusées (403), aucun cookie
  d'authentification.
- Mot de passe administrateur **sans valeur par défaut faible** : fourni par
  `MOOCCUBEX_ADMIN_PASSWORD` ou généré aléatoirement au démarrage et déposé
  dans `deployment/.admin_password` (jamais affiché dans les logs).
- Accès aux données conditionné par le rôle et la session. Vérifier les droits sur le schéma PostgreSQL.
- Sauvegardes de la base avant toute opération sensible.

---

## 9. Contact

Pour toute question ou pour exercer vos droits : contacter l'enseignant
responsable de l'expérimentation. *Coordonnées à compléter par l'établissement
avant le lancement terrain.*
