# Déclaration CNDP — étapes et checklist (loi 09-08)

Révision du 27 décembre. Recenser séparément les flux du corpus public et les transferts de données personnelles via Render et Supabase. Consigner régions de stockage, sauvegardes, accès de support, sous-traitants, finalités des quiz et durées. Vérifier la nécessité des champs nom, prénom et courriel, les modalités de retrait et le traitement des sauvegardes. Faire vérifier les formalités par l’établissement auprès de la [CNDP](https://www.cndp.ma/).

Document opérationnel d'aide à la mise en conformité pour l'expérimentation
**MOOCCubeX — cohortes TN / TA**.

> Statut : **démarche administrative à réaliser par l'établissement** avant
> toute collecte de données de participants réels. Aucun récépissé CNDP n'est
> encore disponible dans le projet ; ce document liste les étapes nécessaires
> et ne remplace pas les formulaires officiels de la CNDP.

## 1. Désigner le responsable du traitement

- Identifier l'établissement / l'enseignant responsable de l'expérimentation.
- Désigner un contact « protection des données » (nom, fonction, email).
- Reporter ces informations dans `docs/POLITIQUE_CONFIDENTIALITE.md`
  (sections 1 et 9).

## 2. Tenir un registre des traitements

Décrire le traitement dans un registre interne :

- **Finalité** : recherche sur la recommandation éducative et comparaison A/B
  (Popularité vs Hybride MF + TF-IDF), analyse TN / TA.
- **Base légale** : consentement explicite et obligatoire.
- **Catégories de données** : compte / identité de contact, consentement,
  cohorte, thèmes, interactions (expositions, clics, temps de visionnage,
  complétions, évaluations), affectation A/B, journaux techniques.
- **Personnes concernées** : étudiants participants (comptes réels activés).
- **Destinataires** : équipe habilitée et prestataires documentés.
- **Transferts** : dataset MOOCCubeX d'origine chinoise ; vérifier et déclarer
  le cas échéant tout transfert hors Maroc.
- **Durées de conservation** : voir la section 6 de
  `docs/POLITIQUE_CONFIDENTIALITE.md` (campagne + 12 mois maximum, logs 90
  jours, sessions 24 h).
- **Mesures de sécurité** : hachage PBKDF2, sessions expirantes, rôles isolés,
  CORS/CSRF, sauvegardes, accès réseau local, effacement effectif.

## 3. Vérifier les transferts internationaux

- Les données en ligne sont conservées sur Supabase. SQLite concerne le poste local.
- Le dataset MOOCCubeX provient de Chine : documenter l'origine, la base
  juridique du transfert et les garanties prévues par la CNDP.

## 4. Déposer la déclaration préalable / demande d'autorisation

- Utiliser le service de déclaration en ligne ou le formulaire officiel de la
  **CNDP** adapté au traitement (traitement de données à caractère personnel à
  des fins de recherche/éducation).
- Joindre la politique de confidentialité, le modèle de consentement, la
  description des mesures de sécurité et le registre.
- Conserver l'accusé de dépôt, le **récépissé** et le **numéro de
  déclaration/autorisation**.
- Reporter le numéro de récépissé dans `docs/POLITIQUE_CONFIDENTIALITE.md` et
  dans le formulaire de consentement des étudiants.

## 5. Informer les personnes et recueillir le consentement

- Publier la politique de confidentialité à jour.
- Afficher le numéro de récépissé CNDP sur l'écran de consentement.
- Recueillir un consentement libre, éclairé, spécifique et univoque
  (case non précochée) — implémenté dans l'API (`consent` obligatoire).
- Permettre le retrait du consentement et l'exercice des droits (accès,
  rectification, effacement) selon la section 7 de la politique.

## 6. Organiser les droits et les incidents

- Procédure de réponse aux demandes d'accès / rectification / effacement
  (endpoint `DELETE /students/{user_id}/history` pour l'historique).
- Procédure interne en cas de violation de données : constater, contenir,
  documenter et informer la CNDP / les personnes concernées selon les
  modalités requises.
- Limiter les accès administrateur, conserver les sauvegardes, revoir les
  journaux.

## 7. Checklist avant lancement réel

- [ ] Responsable du traitement et contact renseignés dans la politique.
- [ ] Registre des traitements constitué.
- [ ] Transfert international du dataset documenté.
- [ ] Déclaration déposée à la CNDP et récépissé obtenu.
- [ ] Numéro de récépissé publié avec la politique et le consentement.
- [ ] Politique de confidentialité et durées de conservation validées.
- [ ] Procédure d'exercice des droits et de violation de données testée.
- [ ] Accès réseau local / sauvegardes / comptes administrateur vérifiés.
