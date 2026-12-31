# Recommander des cours à partir de traces rares
## MOOCCubeX · Piste 2 · Recherche vectorielle et recommandation hybride
Université Moulay Ismail · École normale supérieure de Meknès
Master 2 Systèmes intelligents pour l’éducation · 2026–2027
Technologie Blockchain et Systèmes de Recommandation
Encadrement · Pr. Abdelaaziz Hessane

> Dans un catalogue de 3 003 cours classables, quelle place donner au contenu, aux voisins et à la diversité quand un étudiant vient de s’inscrire ?

Dossier scientifique de révision · 31 décembre 2026
Échéance initiale · 25 décembre 2026 à 23 h 59
Groupe, noms des deux étudiants et cohortes à renseigner par le binôme.
Dépôt · https://github.com/AhmedMoutaouif/MOOCCubeX-main
Démo existante · https://mooccubex-demo.onrender.com/
Version examinée · c632e4e et branche locale feature/finalisation-sie

---
# Résumé et plan de lecture
## Résumé
Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé. Les effets pédagogiques et les performances des nouveaux inscrits restent à évaluer. L’annexe présente le protocole et les résultats détaillés.
Mots-clés · recommandation éducative, hybridation, FAISS, diversité, consentement.
## Abstract
On 10,000 historical profiles, equally weighted matrix factorization and TF-IDF ranked first among seven models (test nDCG@10 of 0.0651). The retrained hybrid Two-Tower achieved 0.0486 and reached more of the catalogue. This offline experiment does not establish learning outcomes or performance for new users.
Keywords · recommender systems, education, retrieval, diversity, privacy.
## Sommaire
3 Problème et hybridation · 4 Données · 5 Méthodes · 6 Résultats · 7 Architecture · 8 Parcours · 9 Tableau de bord · 10 Performances · 11 A/B · 12 Carte du modèle · 13 Conclusion et références · 14 Test temporel

---
# 1 · De l’intérêt à la sélection
## 1.1 Un clic peut traduire une difficulté
Un étudiant de temps aménagé peut rouvrir plusieurs fois une ressource parce qu’elle est difficile à comprendre. Un système qui transforme ces clics en satisfaction risque de lui recommander davantage de contenus inadaptés. Nous distinguons intérêt, complétion déclarée, jugement explicite et réponse à un exercice.
Soient U les étudiants, I les cours et R une matrice partielle de taille |U| × |I|. Une note connue appartient à {1,…,5}. Une entrée inconnue n’est pas un zéro. Sur le corpus public, une inscription est un signal implicite binaire. Les résultats publics décrivent la capacité à retrouver ce choix et ne mesurent pas les connaissances acquises.
## 1.2 Quatre choix d’architecture
|Patron|Usage et arbitrage|
|---|---|
|Weighted|La moyenne des scores normalisés MF et TF-IDF équilibre similarité latente et proximité textuelle.|
|Switching|Sans interaction, les thèmes choisis guident la recherche. Si le contenu manque, la popularité fournit une liste de départ.|
|Cascade|Un premier ensemble de candidats est reclassé selon la pertinence et la redondance. Une exclusion précoce peut écarter une bonne réponse.|
|Feature Combination|La tour hybride fusionne identifiant et texte. Son coût et sa faiblesse observée motivent une comparaison séparée.|
L’arbitrage suit les critères des chapitres 3 et 4 : disponibilité des signaux, démarrage à froid, coût et explicabilité. Une ressource nouvelle nécessite encore un encodage et un index à jour. La traduction du titre aide à choisir, sans garantir que la ressource soit accessible en français, arabe ou anglais.
> Cas de départ · Trois à cinq thèmes orientent le premier écran. L’étudiant peut ensuite corriger le profil en donnant une note.

---
# 2 · Trois sources, trois usages
## 2.1 Du corpus au protocole temporel
Le corpus MOOCCubeX [1] contient des inscriptions, des cours et des métadonnées. La fusion historique compte 11 807 090 lignes. Le nettoyage et le filtrage du noyau conservent au moins dix cours par étudiant et cinq étudiants par cours. Les deux dernières inscriptions de chaque profil servent à la validation et au test. La sparsité vaut 1 − nombre de couples observés / (|U| × |I|).
## Tableau 1 · Populations et signaux
|Source|Étudiants|Cours|Observations|
|---|---:|---:|---|
|Corpus filtré|373 320|3 004|7 470 021 inscriptions|
|Entraînement|373 320|3 003|6 723 381 · sparsité ≈ 99,40 %|
|Validation|373 320|2 894|373 320 inscriptions|
|Test|373 320|2 895|373 320 inscriptions|
|Simulation historique|40|235 éligibles|1 364 actions simulées, base distincte|
|Terrain TN|ND|ND|Effectif actuel non vérifié|
|Terrain TA|ND|ND|Effectif actuel non vérifié|
## 2.2 Portée des simulations
Les comptes scénarisés servent à éprouver les vues et le démarrage à froid. Ils ne fournissent pas une preuve d’engagement. Un scénario répétitif réduit le bruit humain et amplifie artificiellement certains thèmes. Aucun agent génératif n’est utilisé comme juge des résultats du système.
## 2.3 Recrutement et limites
L’objectif du cours est de 20 à 30 participants TN/TA et 150 à 250 actions authentiques. L’état du 23 décembre décrit deux comptes de test TN sans interaction métier. Les journaux postérieurs au dépôt ne permettent pas de reconstituer les notes des anciennes sessions SQLite. Une requête de recommandation n’équivaut pas à un clic étudiant. Les données manquantes restent indéterminées.

---
# 3 · Comparer à exposition identique
## 3.1 Modèles et protocole
Les contrôles sont la popularité du train, la similarité cosinus entre cours (50 voisins, ex æquo inclus), la factorisation à 32 dimensions et les profils TF-IDF à 5 000 colonnes. La sonde NCF [2] apprend six passes sur les seuls historiques des profils échantillonnés, par comparaison d’un positif à un négatif uniforme non observé dans le train. Elle ne reproduit pas le notebook 08, dont le découpage est aléatoire.
Les deux tours à 64 dimensions projettent séparément les identifiants avec une couche intermédiaire de 128 unités. La variante hybride concatène les signaux texte et identifiant avant projection. En ligne, les nouveaux inscrits n’ont pas de vecteur individuel préentraîné.
> Profil historique → Tour utilisateur → Produit scalaire ← Tour cours ← Identifiant et texte
Sur 373 320 profils, 371 334 ont une dernière date de train strictement antérieure à la validation, elle-même antérieure au test. Le tirage reproductible (graine 42) retient 512 profils avec cible connue. Les cours de train et validation sont masqués. Cette chronologie par personne ne garantit pas un découpage calendaire mondial. Les checkpoints préexistants ne permettent pas de certifier à eux seuls l’absence de fuite en amont.
## 3.2 Lire les métriques
Avec une cible binaire par personne, Hit Ratio et rappel coïncident. Precision@K vaut HR@K/K. MRR attribue 1/r au rang r, et nDCG attribue 1/log₂(r+1), zéro si la cible est absente. Plus généralement, DCG additionne (2^rel − 1)/log₂(r+1) et se normalise par le classement idéal.
ILD mesure la moyenne des distances cosinus TF-IDF entre paires. La couverture rapporte le nombre de cours distincts exposés au catalogue de 3 003 cours. La nouveauté moyenne utilise −log₂ de la fréquence relative du cours dans le train.
> La diversité calculée dans un espace lexical ne mesure pas directement la variété des compétences acquises.

---
# 3.3 · Étude initiale sur 512 profils
## Tableau 2 · Relecture du test après le dépôt, K = 10
|Méthode|P|R = HR|MRR|nDCG|ILD|Couverture|
|---|---:|---:|---:|---:|---:|---:|
|Popularité|0,0053|0,0527|0,0231|0,0300|0,9433|0,0063|
|Item-KNN|0,0135|0,1348|0,0531|0,0720|0,9380|0,2458|
|MF|0,0078|0,0781|0,0297|0,0408|0,9541|0,0396|
|TF-IDF|0,0078|0,0781|0,0456|0,0532|0,7100|0,3730|
|NCF sonde|0,0025|0,0254|0,0105|0,0140|0,9611|0,0223|
|Two-Tower|0,0059|0,0586|0,0240|0,0318|0,9428|0,0103|
|Two-Tower hybride|0,0012|0,0117|0,0032|0,0052|0,9702|0,0586|
|MF + contenu|0,0098|0,0977|0,0480|0,0593|0,7550|0,1925|
|KNN + contenu|0,0148|0,1484|0,0554|0,0771|0,9051|0,2677|
|Fusion|0,0146|0,1465|0,0523|0,0742|0,9175|0,2471|
|Fusion + MMR|0,0131|0,1309|0,0498|0,0687|0,9486|0,2444|
|MF + contenu + MMR|0,0105|0,1055|0,0490|0,0618|0,7901|0,1931|
La meilleure valeur de nDCG@10 du tableau revient à Item-KNN + contenu. Les poids du mélange triple (0,7 / 0,1 / 0,2) et son λ de 0,7 sont issus de la recherche historique sur validation. Le mélange simple MF + contenu utilise α = 0,5 et λ = 0,8. Les listes MMR partent de 50 candidats. La combinaison KNN + contenu utilise ici 0,7 / 0,3.
## Un compromis qui varie selon le modèle
> Fusion triple · ILD 0,917 → 0,949 avec MMR. nDCG 0,0742 → 0,0687.
La fusion triple perd en précision de classement après diversification, tandis que le mélange MF + contenu progresse légèrement. MMR maximise λ fois la pertinence, diminuée de (1−λ) fois la similarité maximale aux éléments déjà choisis [5]. Les ablations antérieures figurent dans les CSV phase2 et phase2b. Leurs échantillons et distances diffèrent de ce test.
La similarité cosinus moyenne entre vecteurs de cours vaut 0,241 pour la tour ID et 0,266 pour la variante hybride. Ces valeurs ne démontrent pas un effondrement global. Il reste à isoler l’influence du taux d’apprentissage, de la régularisation, des négatifs et de l’alignement du texte. Les résultats ne sont pas extrapolables aux utilisateurs sans historique.

---
# 4 · Architecture de service
## 4.1 Chemin de la requête
> Navigateur → Streamlit → FastAPI privée → Supabase PostgreSQL
Render héberge le frontend et le serveur HTTP interne. Les sessions et les événements sont conservés dans le schéma mooccubex. SQLite reste le mode local. Le secret de connexion est transmis par variable d’environnement. La branche de révision n’a pas été déployée.
> Thèmes ou actions → Candidats HNSW → Scores MF et texte → MMR → Top 10 et explications
Pour le groupe hybride, les interactions positives permettent de calculer un barycentre pondéré des vecteurs de cours. La branche construit un graphe FAISS HNSW [3,4] sur les cours éligibles. Pour un vivier de 50, elle recherche jusqu’à 100 candidats après exclusion. Le classement retient les meilleurs scores, applique les thèmes puis le contrôle de diversité. Si le vivier manque ou si l’index est désactivé, la voie exacte reste disponible.
Les calculs de scores couvrent encore le catalogue. La restriction des candidats ne garantit donc pas un gain de bout en bout. La tour utilisateur apprise sert au test historique. Le barycentre en ligne permet d’éviter de diffuser les vecteurs privés d’étudiants.
## Traces et renouvellement
> Événements → ETL contrôlé → Features versionnées → Candidat MF → Revue humaine
Le Feature Store maintient agrégats, résultats de quiz et séquences récentes. L’ETL conserve les identifiants sources pour éviter les doublons. Le candidat est évalué hors du service web. Les poids exportables restent privés. L’activation d’un catalogue nécessite une décision, une sauvegarde de la version précédente puis un redémarrage contrôlé.
> Le modèle de référence reste disponible. L’essai de réentraînement local ne constitue pas un entraînement sur les participants de Supabase.

---
# 4.2 · Du clic à la note
## Un cours reste accessible après sa sortie du Top 10
![Capture de test](fiche_test.png)
Figure 1 · Fiche ouverte dans Chrome sur une base isolée. La durée et les cours affichés appartiennent au scénario technique.
Le clic ouvre la fiche interne. Le cours sort des prochaines recommandations et reste accessible dans l’historique. Une note peut être ajoutée après la complétion puis modifiée. Une même note suivie du même commentaire ne crée pas une nouvelle évaluation. Aucun nombre d’étoiles n’est choisi à la place de l’étudiant.
Le chronomètre démarre sur demande, suspend le comptage si l’onglet est masqué, perd le focus ou reste inactif pendant une minute. Un arrêt explicite transmet la durée. Fermer la page avant l’arrêt peut perdre cet intervalle. Aucune durée externe n’est déduite d’un clic.
Le mini-quiz de mathématiques couvre probabilités et moyenne. Trois corrections expliquées donnent un score sur 100. La progression compare le premier au dernier essai. Répéter les mêmes questions introduit un effet de mémorisation.

---
# 4.2 · Piloter les observations
## Tableau de bord administrateur
![Capture de test](admin_test.png)
Figure 2 · Capture de la branche locale avec un compte fictif, sans accès à la base réelle. Les valeurs visibles ne doivent pas entrer dans le bilan de la campagne.
Les compteurs de la vue terrain suivent les utilisateurs et les actions. Le contrôle de rafraîchissement permet une lecture manuelle ou un intervalle de 15, 30 ou 60 secondes. Une fréquence élevée augmente le nombre de requêtes SQL. Les onglets séparent les tests A/B, le monitoring, les comparaisons hors ligne, les simulations et l’aperçu MMR.
L’aperçu λ permet de comparer pertinence et redondance sans traiter la prévisualisation comme une décision d’un étudiant. Le suivi technique regroupe cache, latences, statut ETL, état des caractéristiques et indicateurs de dérive. Les changements de distribution d’entrées, de relation avec la satisfaction et de caractéristiques ont des interprétations différentes. Une alerte déclenche une investigation avant toute mise à jour.

---
# 4.2 · Le temps de réponse
## Tableau 3 · Chronométrages locaux du 27 décembre
|Mesure|Moyenne|P50|P95|P99|
|---|---:|---:|---:|---:|
|PostgreSQL · cache vidé|53,30|46,29|75,10|153,70|
|PostgreSQL · cache chaud|42,78|39,01|67,22|68,23|
|SQLite · cache vidé|87,92|95,05|104,01|110,70|
|SQLite · cache chaud|101,81|98,55|121,84|197,56|
|FAISS HNSW seul|ND|0,064|0,085|ND|
Les valeurs sont en millisecondes. Pour chaque série API, 25 appels TestClient suivent le démarrage, avec authentification et profil de test. Les 100 appels chronométrés ont renvoyé HTTP 200, soit 0 % de 5xx. La cible P50 < 50 et P95 < 100 est respectée sur ces séries PostgreSQL. La dispersion sur SQLite invite à répéter sur une machine stabilisée. Le P99 sur 25 points reste fragile. Lors du second passage, les P95 sans puis avec cache ont atteint 81,12 et 76,39 ms sur PostgreSQL, 83,45 et 83,01 ms sur SQLite.
## Ce que mesure la recherche
Sur les 512 requêtes vectorielles des profils du test, le rappel des dix voisins HNSW face à Flat vaut 1,000 (3 003 cours, M = 24, efSearch = 80, un thread). Cela mesure l’approximation de la recherche exacte et ne garantit pas la pertinence de ces voisins pour un étudiant.
## Coût du cycle
Un passage ETL sur PostgreSQL jetable a inséré 515 lignes en environ 0,149 s hors écriture finale du compte rendu. Le second passage a ajouté zéro ligne. Les expositions de test sont incluses. Le réentraînement de contrôle sur 4 096 positifs publics et une époque a pris 16,46 s jusqu’à la validation, puis 23,45 s avec exclusion des négatifs connus de l’échantillon. Le nDCG@10 de contrôle reste à 0,04890 avant et après. Ce test ne justifie aucune promotion.
> Les délais réseau, le réveil de Render, le rendu du navigateur et le temps SQL distant ne sont pas inclus dans le chronométrage TestClient.

---
# 4.3 · Mesurer l’effet en ligne
## Protocole expérimental
Les groupes persistent après affectation. Le système choisit le groupe le moins représenté de la cohorte et départage les égalités. Un tel équilibrage ne garantit pas toutes les propriétés d’une randomisation indépendante. La version de l’expérience et la date de changement d’algorithme doivent accompagner l’analyse.
> Participants consentants → Cohortes TN et TA → A popularité ou B hybride → Moyenne par étudiant
|Indicateur terrain|A · popularité|B · hybride|
|---|---|---|
|Évaluateurs indépendants|ND|ND|
|Satisfaction / 5|ND|ND|
|Complétion déclarée|ND|ND|
|Réussite au quiz|ND|ND|
|Différence, IC 95 %, t, p, d|Non estimés|Données indisponibles|
L’unité indépendante est l’étudiant. Les notes sont moyennées par personne. Le code utilise Welch et une différence A − B, dont le signe s’inverse si le tableau est présenté en B − A. Le dénominateur de t est √(s²A/nA + s²B/nB). Le d de Cohen divise l’écart des moyennes par l’écart-type groupé. Il faut publier l’intervalle de confiance et les effectifs, même en présence d’une petite p-value.
## Équité et interprétation
La différence de parité mesure P(au moins une complétion | TN) − P(au moins une complétion | TA). L’écart de satisfaction compare les moyennes par étudiant évaluateur. Le tableau présente les parts d’exposition par langue estimée et par premier domaine identifié. L’égalité des chances nécessiterait une pertinence positive indépendante observable dans les deux cohortes. Sans ces labels, elle reste indéterminée.
Les profils qui terminent un cours et ceux qui ne le terminent pas peuvent différer au départ. Comparer leurs scores ne permet pas de conclure à un effet causal.

---
# 5 · Carte du modèle et éthique
## Tableau 4 · Carte du modèle en langage courant
|Champ|Description|
|---|---|
|Nom et version|MOOCCubeX, référence c632e4e et révision locale SIE du 27 décembre 2026.|
|Usage prévu|Aider les étudiants M2 SIE à explorer des ressources selon leurs intérêts.|
|Usages exclus|Évaluer les capacités, certifier un acquis, orienter ou noter automatiquement.|
|Sources et périodes|Inscriptions historiques MOOCCubeX, ordre par étudiant. Dates calendaires exactes à documenter. Les actions de terrain alimentent le profil dynamique.|
|Architecture|MF + TF-IDF, thèmes à froid, diversification MMR. HNSW en révision pour les profils hybrides adaptés.|
|Performances|MF + contenu + MMR hors ligne à 0,0618 nDCG@10. P95 local PostgreSQL sans cache à 75,1 ms. Impact pédagogique inconnu.|
|Limites|Supports surtout chinois, métadonnées lacunaires, signaux implicites ambigus, échantillon chaud, population TN/TA non vérifiée.|
|Atténuation|Filtres, explications, contrôle de diversité, correction des notes, effacement des traces, revue des candidats.|
## 5.2 Biais et gouvernance
La popularité touche seulement 0,63 % du catalogue sur notre test. TF-IDF atteint 37,30 %. La couverture n’indique pas à elle seule la part d’exposition de la longue traîne. Le filtrage linguistique et le manque de disciplines peuvent renforcer des écarts de visibilité. La langue déduite du titre reste approximative.
Le système conserve des coordonnées et des identifiants internes. Une pseudonymisation reste réversible. Restreindre les accès, limiter les exports et distinguer suppression de l’historique, suppression du compte et retrait des sauvegardes. Les finalités, la minimisation, les durées, les sous-traitants et les transferts doivent être examinés avec l’établissement au regard de la loi 09-08 [6]. Aucune certification juridique n’est revendiquée.

---
# 6 · Conclusion et perspectives
## Décision proposée
La fusion MF + TF-IDF obtient le meilleur classement du test à 10 000 profils (annexe). Le voisinage associé au contenu domine l’étude distincte à 512 profils. L’index vectoriel retrouve les voisins attendus rapidement, mais cette fidélité technique ne garantit pas la qualité du classement. L’intérêt du système pour le master dépend aussi de la disponibilité des ressources et de leur langue.
Pour l’ENT de l’ENS, la priorité est de relier les fiches à des ressources vérifiées, puis de tester le comportement de nouveaux inscrits. Avant une nouvelle campagne, figer les modèles, consigner les versions et définir le critère principal. Mesurer ensuite les latences à chaud et au réveil sur le service autorisé.
## Reproductibilité et chronologie
Les résultats anciens sont conservés dans RAPPORT_ARCHIVE_AVANT_SUPABASE.md et les tableaux phase2*. La relecture temporelle et les essais techniques de cette révision datent du 27 décembre, après l’échéance initiale. Les nouvelles données proviennent de analysis/sie_test.py et des tests locaux dans deployment/tests. Une nouvelle collecte ne doit jamais être antidatée.
## Références
[1] THU-KEG. MOOCCubeX, dépôt et documentation du corpus. https://github.com/THU-KEG/MOOCCubeX
[2] He X. et al. Neural Collaborative Filtering. WWW, 2017. https://arxiv.org/abs/1708.05031
[3] Malkov Y., Yashunin D. Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs. https://arxiv.org/abs/1603.09320
[4] Johnson J., Douze M., Jégou H. Billion-scale similarity search with GPUs. https://arxiv.org/abs/1702.08734
[5] Carbonell J., Goldstein J. The use of MMR, diversity-based reranking for reordering documents and producing summaries. SIGIR, 1998. https://doi.org/10.1145/290941.291025
[6] Royaume du Maroc. Loi n° 09-08 relative à la protection des personnes physiques à l’égard du traitement des données à caractère personnel. CNDP · https://www.cndp.ma/
[7] A. Hessane. Énoncé et gabarit du mini-projet de systèmes de recommandation pour l’éducation, ENS Meknès, année 2026–2027.

---
# Annexe · Test sur 10 000 profils
## Sept modèles sur le même catalogue
Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé.

|Modèle|nDCG validation|nDCG test|Rappel test|Couverture test|
|---|---:|---:|---:|---:|
|MF + TF-IDF (50/50)|0,0832|0,0651|11,76%|44,72%|
|Two-Tower hybride|0,0616|0,0486|9,16%|66,67%|
|MF|0,0528|0,0478|8,61%|6,83%|
|TF-IDF|0,0610|0,0461|8,41%|82,02%|
|Two-Tower ID|0,0497|0,0409|7,81%|69,03%|
|NCF temporel|0,0396|0,0360|6,67%|3,13%|
|Popularité|0,0368|0,0336|6,06%|1,07%|

## Comment lire le classement
Une inscription cible par profil, dix suggestions et 3 003 cours candidats. Le rappel indique la part de profils pour lesquels la cible figure dans la liste. La couverture mesure la part des cours proposés au moins une fois.
## Entraînement et sélection
Les trois modèles neuronaux utilisent uniquement les 6 723 381 inscriptions du train. NCF abandonne le découpage aléatoire. Les tours utilisent des connexions résiduelles et quatre négatifs par exemple. La variante hybride projette le texte TF-IDF réduit à 128 dimensions.
La sélection sur 2 000 profils de validation retient la quatrième époque pour chaque candidat. Le tableau présente 10 000 profils par partition. Au test, on exclut les cours du train et de la validation. Les profils restent figés sur le train. Vingt cibles hors catalogue sont exclues avant le tirage du test.
## Décision et limites
L’écart de nDCG@10 entre Two-Tower hybride et MF + TF-IDF est de −0,0165 (intervalle à 95 % par bootstrap apparié de −0,0208 à −0,0123). Le filtrage précède le découpage temporel par utilisateur, qui accepte les égalités de dates. Les performances des nouveaux inscrits restent à établir.
Source · analysis/retrain_offline.py et comparison_temporal.csv. L’étude sur 512 profils en page 6 reste distincte.
