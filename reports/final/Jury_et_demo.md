# Démonstration · 5 minutes

## Test temporel du 31 décembre 2026

Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé.

L’étude antérieure sur 512 profils inclut aussi KNN et MMR. Ses scores ne se comparent pas directement à ceux du nouveau test. Les deux études portent sur des profils historiques avec des inscriptions connues.

## Étude initiale du 27 décembre
Utiliser exclusivement une base jetable. Présenter la branche locale. Afficher le badge de test et garder les secrets, journaux et contacts hors écran.

|Temps|Responsable|Action|
|---|---|---|
|0:00–0:40|Membre 1|Inscription d’essai, consentement et trois thèmes. Présenter la variété du Top 10.|
|0:40–1:35|Membre 1|Lire une explication, consulter, démarrer puis arrêter le chronomètre et terminer le cours.|
|1:35–2:30|Membre 1|Noter, corriger la note depuis l’historique et répondre au quiz de mathématiques.|
|2:30–3:10|Membre 2|Dans une fenêtre admin distincte, actualiser, identifier les expositions et la progression du quiz.|
|3:10–4:05|Membre 2|Comparer λ = 1 et λ = 0,5 pour le même profil. Signaler le compromis et le faible effectif.|
|4:05–5:00|Membre 2|Sur base locale de test, exécuter le cycle ETL, vérifier les rejets et relancer pour contrôler l’idempotence. Montrer le dernier candidat sans l’activer.|

En cas de coupure, utiliser le catalogue et l’API SQLite locaux. Si le navigateur échoue, ouvrir Rapport_SIE.pdf pages 7 à 11, les captures et sie_test.csv. Ne pas redémarrer le service public pendant la démonstration. Prévoir cinq minutes supplémentaires de questions.

# 30 questions du jury
1. **Pourquoi MOOCCubeX ?** Les inscriptions datées et le catalogue permettent de comparer classement et recherche vectorielle.
2. **Qu’est-ce qu’une observation ?** Une inscription pour le corpus public. En ligne, on distingue clic, durée, note, complétion et exposition.
3. **Comment mesurez-vous la sparsité ?** Un moins le rapport entre couples observés et produit des nombres de profils et de cours.
4. **Pourquoi un filtrage du noyau ?** Réduire les historiques trop courts. Cela favorise les profils actifs.
5. **Pourquoi respecter le temps ?** Le modèle ne doit pas apprendre la prochaine inscription de l’utilisateur avant de la prédire.
6. **Que faites-vous des égalités de dates ?** Elles sont exclues aux frontières de notre échantillon de test strict.
7. **Pourquoi un témoin populaire ?** Il est simple, peu coûteux et disponible sans profil.
8. **Pourquoi comparer au voisinage ?** Une co-inscription récurrente peut refléter un parcours mieux qu’une représentation profonde.
9. **À quoi sert TF-IDF ?** Il valorise les termes discriminants pour retrouver des contenus proches.
10. **Pourquoi deux tours ?** Les cours sont encodés hors ligne et peuvent être indexés avant de connaître la requête.
11. **Comment servir un nouvel étudiant ?** Ses thèmes initialisent le classement. Des interactions positives permettent ensuite un profil vectoriel.
12. **Pourquoi HNSW ?** Le graphe accélère la recherche approximative. Avec peu de cours, il faut vérifier que ce surcoût est utile.
13. **Que signifie un rappel ANN égal à 1 ?** Les voisins des requêtes mesurées correspondent à Flat. Cela ne garantit ni une note élevée ni une généralisation.
14. **Pourquoi le Two-Tower hybride échoue-t-il ?** Les mesures établissent un classement faible. Une cause précise exigerait des ablations supplémentaires.
15. **Pourquoi isoler NCF ?** Le notebook initial mélangeait chronologiquement des exemples. La sonde utilise le train seul, avec un budget différent.
16. **Pourquoi Recall et HR coïncident-ils ?** Le test a une cible unique par profil.
17. **Que récompense nDCG ?** La présence des items pertinents à des rangs élevés.
18. **Quand la diversité devient-elle excessive ?** Si la pénalité de redondance évince trop de cours pertinents. Comparer ILD et nDCG ensemble.
19. **Comment interpréter λ ?** À 1 la pertinence domine. Réduire λ augmente le poids de la diversité.
20. **Pourquoi retirer les cours vus ?** Pour renouveler les recommandations tout en conservant la possibilité de noter dans l’historique.
21. **Une durée prouve-t-elle une lecture ?** Non. L’onglet actif fournit une approximation de l’attention sur la fiche.
22. **Le quiz mesure-t-il un gain causal ?** Non. L’entraînement aux questions répétées et la sélection des répondants limitent cette interprétation.
23. **Pourquoi PostgreSQL ?** Il dissocie les enregistrements du système de fichiers temporaire du service web.
24. **Pourquoi conserver SQLite ?** Pour les essais locaux et le secours hors réseau.
25. **Comment éviter les doublons ETL ?** L’identifiant de chaque événement source est unique dans la table analytique.
26. **Quand promouvoir un modèle ?** Après contrôle des métriques, des biais, des profils nouveaux et de la latence, puis décision explicite.
27. **Pourquoi Welch ?** Il autorise des variances différentes. L’unité statistique reste la moyenne d’un participant.
28. **Que signifie une grande p-value ?** L’évidence est insuffisante pour rejeter l’hypothèse nulle. Elle ne prouve pas l’équivalence.
29. **Pourquoi ne pas publier Equal Opportunity ?** Il manque une pertinence positive indépendante commune aux deux cohortes.
30. **La pseudonymisation suffit-elle ?** Une table peut relier profil et identité. Les droits d’accès, les durées, les transferts et l’effacement restent à maîtriser.
