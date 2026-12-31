# Recommander des cours à partir de traces rares
## MOOCCubeX · Piste 2 · Recherche vectorielle et recommandation hybride
Université Moulay Ismail · École normale supérieure de Meknès
Master 2 Systèmes intelligents pour l’éducation · 2026–2027
Technologie Blockchain et Systèmes de Recommandation
Encadrement · Pr. Abdelaaziz Hessane

> Dans un catalogue de 3 003 cours classables, quelle place donner au contenu, aux voisins et à la diversité quand un étudiant vient de s’inscrire ?

Rapport de mini-projet · 31 décembre 2026
Corpus · MOOCCubeX · Modèles MF, TF-IDF et Two-Tower
Dépôt · https://github.com/AhmedMoutaouif/MOOCCubeX-main
[Ouvrir MOOCCubeX sur Render](https://mooccubex-demo.onrender.com/) · Accueil public vérifié le 31 décembre 2026
Version publique · voir p. 15 pour le parcours d’accès et le périmètre vérifié

---
# Résumé et plan de lecture
## Résumé
Comment recommander dix cours à un étudiant dont on connaît peu les intérêts ? Nous étudions cette question pour le Master SIE de Meknès à partir de 7 470 021 inscriptions historiques de MOOCCubeX. La factorisation matricielle exploite les choix communs entre apprenants. Elle est associée au contenu textuel des cours pour retrouver aussi des ressources proches des intérêts déclarés. Sur 10 000 profils du test temporel, la fusion à poids égaux obtient le meilleur nDCG@10 des sept méthodes comparées (0,0651). Elle couvre 44,72 % du catalogue avec une diversité intra-liste de 0,7623. Le Two-Tower hybride réentraîné couvre davantage de cours (66,67 %), avec un nDCG@10 inférieur (0,0486). Ces mesures portent sur des inscriptions passées. Sur Render, 20 participants ont consenti, 18 sont actifs et 14 ont noté des cours. Les 139 interactions restent sous le seuil de 150. La satisfaction ne diffère pas significativement entre les groupes (p = 0,949). La latence P95 de 75,1 ms provient d’un essai local sans cache. Le rapport examine enfin les limites des signaux implicites, la confidentialité des traces et les droits des étudiants au regard de la loi 09-08.

**Mots-clés** · recommandation éducative, hybridation, FAISS, diversité, évaluation temporelle.
## Abstract
How can a learning platform recommend ten courses when little is known about a student’s preferences? We study this question using 7.47 million historical MOOCCubeX enrolments. Matrix factorization captures shared choices, while TF-IDF represents course descriptions. On a temporal test sample of 10,000 profiles, their equally weighted combination ranks first among seven methods, with an nDCG@10 of 0.0651 and catalogue coverage of 44.72%. The retrained hybrid Two-Tower model reaches more courses (66.67% coverage) at a lower ranking score (0.0486). The local uncached latency at the 95th percentile was 75.1 ms. The live dashboard reported 20 consenting participants, 18 active users and 14 raters. The 139 recorded interactions fell short of the initial target of 150. Student satisfaction did not differ significantly between groups (Welch’s p = 0.949). We also discuss privacy safeguards and the limitations of using enrolments as a proxy for educational relevance.

**Keywords** · educational recommendation, hybrid ranking, vector search, temporal evaluation.

## Sommaire
3 Problème et hybridation · 4 Données · 5 Méthodes · 6 Résultats · 7 Architecture · 8 Parcours · 9 Tableau de bord · 10 Performances · 11 A/B · 12 Carte du modèle · 13 Conclusion et références · 14 Test temporel · 15 Démo Render · 16–17 Justificatifs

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
Le corpus MOOCCubeX [1] contient des inscriptions, des cours et des métadonnées. La fusion historique compte 11 807 090 lignes. Le nettoyage et le filtrage du noyau conservent au moins cinq cours par étudiant et dix étudiants par cours. Les deux dernières inscriptions de chaque profil servent à la validation et au test. La sparsité vaut 1 − nombre de couples observés / (|U| × |I|).
## Tableau 1 · Populations et signaux
|Source|Étudiants|Cours|Observations|
|---|---:|---:|---|
|Corpus filtré|373 320|3 004|7 470 021 inscriptions|
|Entraînement|373 320|3 003|6 723 381 · sparsité ≈ 99,40 %|
|Validation|373 320|2 894|373 320 inscriptions|
|Test|373 320|2 895|373 320 inscriptions|
|Simulation historique|40|235 éligibles|1 364 actions simulées, base distincte|
|Terrain TN|17|Catalogue commun|10 en A, 7 en B|
|Terrain TA|3|Catalogue commun|1 en A, 2 en B|
## 2.2 Portée des simulations
Les comptes scénarisés servent à éprouver les vues et le démarrage à froid. Ils ne fournissent pas une preuve d’engagement. Un scénario répétitif réduit le bruit humain et amplifie artificiellement certains thèmes. Aucun agent génératif n’est utilisé comme juge des résultats du système.
## 2.3 Recrutement et limites
Le 31 décembre, la campagne atteint le seuil de 20 participants visé (objectif de 20 à 30). Il manque 11 interactions pour atteindre le minimum de 150. Les expositions et les actions simulées sont exclues de ce calcul.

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
## 4.1 Architecture décrite par le dépôt
> Navigateur → Streamlit → FastAPI privée → Supabase PostgreSQL
Render héberge le frontend et le serveur HTTP interne. Les sessions et les événements sont conservés dans le schéma mooccubex. SQLite reste le mode local. Le secret de connexion est transmis par variable d’environnement. Le fichier render.yaml cible la branche main. La version exacte exécutée ne figure pas sur la page publique.
> Thèmes ou actions → Candidats HNSW → Scores MF et texte → MMR → Top 10 et explications
Pour le groupe hybride, les interactions positives permettent de calculer un barycentre pondéré des vecteurs de cours. Le code local construit un graphe FAISS HNSW [3,4] sur les cours éligibles. Pour un vivier de 50, elle recherche jusqu’à 100 candidats après exclusion. Le classement retient les meilleurs scores, applique les thèmes puis le contrôle de diversité. Si le vivier manque ou si l’index est désactivé, la voie exacte reste disponible.
Les calculs de scores couvrent encore le catalogue. La restriction des candidats ne garantit donc pas un gain de bout en bout. La tour utilisateur apprise sert au test historique. Le barycentre en ligne permet d’éviter de diffuser les vecteurs privés d’étudiants.
## Traces et renouvellement
> Événements → ETL contrôlé → Features versionnées → Candidat MF → Revue humaine
Le Feature Store maintient agrégats, résultats de quiz et séquences récentes. L’ETL conserve les identifiants sources pour éviter les doublons. Le candidat est évalué hors du service web. Les poids exportables restent privés. L’activation d’un catalogue nécessite une décision, une sauvegarde de la version précédente puis un redémarrage contrôlé.
> Le modèle de référence reste disponible. L’essai de réentraînement local ne constitue pas un entraînement sur les participants de Supabase.

---
# 4.2 · Le parcours étudiant sur Render
## Choisir un cours et donner son avis
![Fiche de cours sur Render](cours_render.png)
Figure 1 · Fiche « Technologie et applications du Big Data » ouverte le 31 décembre 2026. Le nom du compte a été masqué.
La liste contient dix propositions pour le profil observé. Chaque carte présente la discipline, la langue, un résumé et une raison de la recommandation. Le titre français facilite l’exploration, mais le contenu signalé comme chinois peut rester difficile à suivre.
## Distinguer accès, progression et appréciation
Le bouton « Ouvrir le cours » affiche la fiche au-dessus de la liste. « Consulter ce cours » et « Je l’ai terminé » sont deux actions distinctes. La fiche propose cinq étoiles sans présélection et un commentaire facultatif. Le menu latéral donne accès aux intérêts, à l’historique et au profil.
> La fenêtre observée indique qu’aucun lien externe n’est vérifié. Une consultation de la fiche ne démontre donc ni le visionnage du contenu ni l’acquisition d’une compétence.
La visite s’est limitée à l’ouverture de la fiche. Les essais d’enregistrement et de modification d’une note ont été réalisés sur une base locale isolée.

---
# 4.2 · Piloter les observations
## Tableau de bord administrateur
![Tableau de bord en ligne](admin_render.png)
Figure 2 · Tableau de bord Render du 31 décembre 2026. Les compteurs portent sur la campagne exp_campaign_v1. L’identifiant administrateur est masqué.
## De la recommandation à l’évaluation
Les 20 participants ont reçu des recommandations. Parmi eux, 18 sont actifs (90 %) et 14 ont évalué au moins un cours (70 %). Les six personnes sans note ne contribuent pas à la satisfaction moyenne. Leur absence peut introduire un biais si leur expérience diffère de celle des répondants.
Le tableau recense 1 050 expositions. Un cours présenté à plusieurs reprises compte plusieurs fois. Les 139 interactions mesurent des actions distinctes de ces affichages. Les vingt affectations correspondent au modèle prévu pour leur groupe.

|Actions enregistrées|Volume|Part|
|---|---:|---:|
|Clics|47|33,8 %|
|Évaluations|46|33,1 %|
|Complétions déclarées|43|30,9 %|
|Durées de consultation|3|2,2 %|
|Total|139|100 %|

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
|---|---:|---:|
|Participants affectés|11|9|
|Étudiants ayant noté|8|6|
|Taux de réponse|72,7 %|66,7 %|
|Satisfaction moyenne sur 5|4,185|4,214|

## Une différence de 0,03 point sur cinq
Chaque étudiant contribue par la moyenne de ses notes. Cela évite de compter les 46 évaluations comme autant d’observations indépendantes. Les six non-répondants sont exclus du calcul de satisfaction.
> Test de Welch bilatéral · A − B ≈ −0,03 point · t = −0,0654 · p = 0,949 · d de Cohen = −0,033.
L’intervalle de confiance à 95 % s’étend de −1,015 à +0,956 point. Il contient zéro et reste compatible avec un avantage de presque un point dans les deux sens. Les données ne démontrent donc ni la supériorité d’une stratégie ni leur équivalence. Seuls huit étudiants en A et six en B ont évalué un cours.
## Équité et accès linguistique
Avec seulement trois participants TA contre dix-sept TN, une seule réponse modifie fortement les proportions de la plus petite cohorte. Une comparaison d’équité exige davantage de participants TA. Les 1 050 expositions sont classées en chinois d’après le titre original. La traduction du résumé ne garantit pas la compréhension du cours.
Source · Tableau de bord Render, onglet A/B réel, campagne exp_campaign_v1, 31 décembre 2026.

---
# 5 · Carte du modèle et éthique
## Tableau 4 · Carte du modèle en langage courant
|Champ|Description|
|---|---|
|Nom et version|MOOCCubeX sur Render (p. 15). Évaluation hors ligne du 31 décembre 2026 (p. 14).|
|Usage prévu|Aider les étudiants M2 SIE à explorer des ressources selon leurs intérêts.|
|Usages exclus|Évaluer les capacités, certifier un acquis, orienter ou noter automatiquement.|
|Sources et périodes|Inscriptions historiques MOOCCubeX, ordre par étudiant. Dates calendaires exactes à documenter. Les actions de terrain alimentent le profil dynamique.|
|Architecture|MF + TF-IDF, thèmes à froid, diversification MMR. HNSW en révision pour les profils hybrides adaptés.|
|Performances|MF + TF-IDF à 0,0651 nDCG@10 sur 10 000 profils. P95 local PostgreSQL sans cache à 75,1 ms. Impact pédagogique inconnu.|
|Limites|Supports surtout chinois, métadonnées lacunaires, signaux implicites ambigus, échantillon chaud, population TN/TA non vérifiée.|
|Atténuation|Filtres, explications, contrôle de diversité, correction des notes, effacement des traces, revue des candidats.|
## 5.2 Biais et gouvernance
La popularité touche seulement 0,63 % du catalogue sur notre test. TF-IDF atteint 37,30 %. La couverture n’indique pas à elle seule la part d’exposition de la longue traîne. Le filtrage linguistique et le manque de disciplines peuvent renforcer des écarts de visibilité. La langue déduite du titre reste approximative.
Le système conserve des coordonnées et des identifiants internes. Une pseudonymisation reste réversible. Restreindre les accès, limiter les exports et distinguer suppression de l’historique, suppression du compte et retrait des sauvegardes. Les finalités, la minimisation, les durées, les sous-traitants et les transferts doivent être examinés avec l’établissement au regard de la loi 09-08 [6]. Aucune certification juridique n’est revendiquée.

---
# 6 · Conclusion et perspectives
## Décision proposée
La fusion MF + TF-IDF obtient le meilleur classement du test à 10 000 profils (p. 14). Le voisinage associé au contenu domine l’étude distincte à 512 profils. L’index vectoriel retrouve les voisins attendus rapidement, mais cette fidélité technique ne garantit pas la qualité du classement. L’intérêt du système pour le master dépend aussi de la disponibilité des ressources et de leur langue.
Sur le terrain, le groupe hybride obtient 4,214/5 contre 4,185/5 pour la popularité (p = 0,949). Les 14 évaluateurs ne permettent pas de départager les stratégies. Pour l’ENT de l’ENS, la priorité est de relier les fiches à des ressources vérifiées, puis de tester le comportement de nouveaux inscrits. Avant une nouvelle campagne, figer les modèles, consigner les versions et définir le critère principal. Mesurer ensuite les latences à chaud et au réveil sur le service autorisé.
## Reproductibilité et chronologie
Les résultats anciens sont conservés dans RAPPORT_ARCHIVE_AVANT_SUPABASE.md et les tableaux phase2*. Les essais locaux du 27 décembre sont documentés par analysis/sie_test.py. Le 31 décembre, les résultats de analysis/retrain_offline.py ont été distingués des observations sur Render (campagne exp_campaign_v1). Le relevé du 31 décembre est postérieur au dépôt initial du 25 décembre.
## Références
[1] THU-KEG. MOOCCubeX, dépôt et documentation du corpus. https://github.com/THU-KEG/MOOCCubeX
[2] He X. et al. Neural Collaborative Filtering. WWW, 2017. https://arxiv.org/abs/1708.05031
[3] Malkov Y., Yashunin D. Efficient and robust approximate nearest neighbor search using Hierarchical Navigable Small World graphs. https://arxiv.org/abs/1603.09320
[4] Johnson J., Douze M., Jégou H. Billion-scale similarity search with GPUs. https://arxiv.org/abs/1702.08734
[5] Carbonell J., Goldstein J. The use of MMR, diversity-based reranking for reordering documents and producing summaries. SIGIR, 1998. https://doi.org/10.1145/290941.291025
[6] Royaume du Maroc. Loi n° 09-08 relative à la protection des personnes physiques à l’égard du traitement des données à caractère personnel. CNDP · https://www.cndp.ma/
[7] A. Hessane. Énoncé et gabarit du mini-projet de systèmes de recommandation pour l’éducation, ENS Meknès, année 2026–2027.

---
# Test sur 10 000 profils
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

---
# Accéder à la plateforme
[Ouvrir la démonstration sur Render](https://mooccubex-demo.onrender.com/)

L’accueil propose « Se connecter » et « Créer un compte ». Après connexion, la page « Accueil et recommandations » présente la sélection de cours. Les autres rubriques sont accessibles dans la barre latérale.
![Sélection de cours affichée sur Render](etudiant_render.png)
Figure 3 · Extrait de la liste de recommandations sur Render le 31 décembre 2026. Le nom du compte est masqué.
## Exemple de lecture
La carte « Big data et urbanisme » associe la discipline informatique à un contenu en chinois. Elle précise que le résumé est traduit automatiquement et explique la suggestion par la popularité du cours. Cette justification ne suffit pas à déterminer le groupe expérimental du compte.
## Périmètre de la vérification
La page publique a répondu avec le statut HTTP 200. Les effectifs sont issus des vues agrégées, sans export des données individuelles. La navigation étudiante, l’ouverture de la fiche et les indicateurs agrégés du tableau de bord administrateur ont été vérifiés sur le service hébergé. Les informations sur les composants internes proviennent des fichiers render.yaml et start-demo.sh.
Les mesures de latence de la page 10 proviennent d’essais locaux. Le classement de la page 14 porte sur le corpus historique. La page publique ne permet pas d’identifier les poids actifs ni de mesurer la pertinence auprès des inscrits.

---
# Annexe A · Effectifs et actions
## Campagne exp_campaign_v1
![Cohortes et interactions](cohortes_render.png)
Figure A · Vue terrain sur Render, 31 décembre 2026. La matrice de gauche répartit les comptes réels par cohorte et par groupe. Celle de droite présente les comptes préparés.
## Contrôle des totaux
Les 10 étudiants TN et le participant TA du groupe A donnent 11 comptes. Les 7 étudiants TN et les 2 participants TA du groupe B donnent 9 comptes. Aucun compte préparé ne s’ajoute à ces effectifs.
Les 47 clics, 3 durées, 43 complétions et 46 évaluations totalisent 139 actions. Un étudiant peut en produire plusieurs. Ce total ne mesure donc ni le nombre d’apprenants ni le nombre de cours distincts terminés.

---
# Annexe B · Satisfaction
## Résultat affiché par le tableau de bord
![Résultat du test A/B sur Render](stats_render.png)
Figure B · Vue A/B réelle sur Render, 31 décembre 2026. La comparaison porte sur les moyennes individuelles des étudiants ayant donné au moins une note.
## Pourquoi les deux comparaisons diffèrent
Le test historique évalue la position d’un cours choisi ultérieurement parmi dix suggestions. Le test en ligne mesure l’appréciation déclarée par les répondants. Ces deux critères peuvent évoluer différemment.
Le groupe B reçoit la stratégie hybride MF et contenu de la plateforme. L’essai ne compare pas directement les trois réseaux neuronaux réentraînés. La moyenne de 4,214/5 ne peut donc pas être attribuée au nouveau Two-Tower hybride.
