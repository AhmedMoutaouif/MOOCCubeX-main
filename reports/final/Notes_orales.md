# Soutenance · 20 minutes

Intervenant 1 · diapositives 1 à 7. Intervenant 2 · diapositives 8 à 14.

## 1. Choisir un cours avec peu de traces

Membre 1 · 30 secondes. Partons du cas d’un étudiant qui vient de rejoindre le master. Il choisit trois thèmes et veut comprendre pourquoi un cours lui est proposé. Nous examinons comment retrouver des cours utiles, diversifier puis recueillir une appréciation.

## 2. Un clic est un signal ambigu

Membre 1 · 40 secondes. Un retour fréquent peut refléter une difficulté. Présenter le problème du choix, les langues des supports et les contraintes des deux cohortes. Distinguer la prédiction d’une inscription de la satisfaction et de l’acquisition de connaissances.

## 3. Un catalogue dense en cours, peu de traces par profil

Membre 1 · 45 secondes. Le noyau filtré retient les utilisateurs ayant au moins cinq cours. Une case vide peut simplement indiquer qu’un cours n’a pas été proposé. L’échantillon favorise donc les étudiants actifs. Les données du master restent séparées.

## 4. Comparer les modèles sur le même choix

Membre 1 · 45 secondes. NCF et les deux tours ont été réentraînés uniquement sur les inscriptions du train. La quatrième époque est retenue sur validation. Le filtrage initial favorise les profils actifs. Des dates égales sont possibles.

## 5. Deux tours, un espace de recherche

Membre 1 · 50 secondes. Les tours encodent les utilisateurs connus et les cours séparément. Expliquer le produit scalaire normalisé et l’index HNSW. Le rappel des voisins compare deux algorithmes de recherche. Il ne mesure pas le classement pédagogique. En service, un nouvel inscrit utilise ses thèmes puis un barycentre des cours appréciés.

## 6. Du profil à une liste diversifiée

Membre 1 · 45 secondes. Décrire les quatre patrons : Switching pour les thèmes, Weighted pour le score, Cascade pour le reclassement, Feature Combination dans la tour expérimentale. La recherche ANN limite les candidats après retour positif. Un mode exact permet la comparaison.

## 7. MF + TF-IDF arrive en tête

Membre 1 · 45 secondes. Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé. L’écart de nDCG du modèle hybride à deux tours est de −0,0165, avec un intervalle apparié à 95 % de −0,0208 à −0,0123.

## 8. La diversité a un coût mesurable

Membre 2 · 45 secondes. Montrer comment la pénalité de similarité modifie l’ordre de la liste. À λ égal à un, la pertinence domine. Comparer au modèle MF plus contenu pour lequel l’indicateur de classement progresse légèrement. Un réglage unique ne garantit pas le meilleur compromis.

## 9. Le parcours continue après le clic

Membre 2 · 40 secondes. Sur la capture locale, le cours quitte le Top 10 puis reste dans l’historique. Le chronomètre s’interrompt en cas d’inactivité. L’étudiant peut terminer puis noter et modifier son commentaire. Le quiz autonome n’évalue pas la compréhension d’une ressource externe.

## 10. Séparer service et entraînement

Membre 2 · 45 secondes. Présenter le schéma mooccubex et le mode local SQLite. La base hébergée survit au cycle de vie du service. L’ETL est relançable. Le contrôle à 4 096 positifs n’a pas amélioré le score. Simuler un retour arrière sans changer le service public.

## 11. Du suivi technique au suivi pédagogique

Membre 2 · 45 secondes. Capture de scénario isolé. Expliquer la distinction entre exposition et interaction, le filtre TN/TA, les onglets de dérive et le choix de fréquence. Le P95 PostgreSQL local est de 75,1 ms sans cache sur 25 appels. SQLite dépasse la cible sur cette série.

## 12. La campagne reste à mesurer

Membre 2 · 45 secondes. Présenter la répartition équilibrée par cohorte, la moyenne par personne, Welch, la p-value, le d de Cohen et l’intervalle à 95 %. Les traces historiques incomplètes ne permettent pas de reconstruire le terrain. Aucun gain en ligne n’est annoncé.

## 13. Documenter les biais et les droits

Membre 2 · 40 secondes. Les effectifs et labels conditionnent les conclusions sur l’équité. Les titres traduits ne changent pas la langue du contenu. Expliquer les limites des pseudonymes, les formalités institutionnelles et les transferts. Montrer la carte du modèle.

## 14. Quelles preuves avant généralisation ?

Membre 2 · 40 secondes. Retenir la compétitivité du voisinage et la rapidité de recherche locale. Annoncer les limites de la révision. Passer à cinq minutes de démonstration puis cinq minutes de questions. Ne déclencher aucune opération de production.