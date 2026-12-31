# Bilan de conformité · 27 décembre 2026

## Test temporel du 31 décembre 2026

Sur 10 000 profils historiques, MF + TF-IDF à poids égaux arrive en tête des sept modèles avec un nDCG@10 de 0,0651 et un rappel@10 de 11,76 %. Le Two-Tower hybride réentraîné atteint 0,0486 et couvre 66,67 % du catalogue, contre 44,72 % pour MF + TF-IDF. Le moteur en service reste inchangé.

L’étude antérieure sur 512 profils inclut aussi KNN et MMR. Ses scores ne se comparent pas directement à ceux du nouveau test. Les deux études portent sur des profils historiques avec des inscriptions connues.

## Étude initiale du 27 décembre

Base Git c632e4e, branche locale feature/finalisation-sie. Aucune fusion, publication ou connexion à Supabase. Aucune sauvegarde distante effectuée. Les essais ont utilisé des bases jetables et les fichiers d’apprentissage publics présents localement. Les documents PDF de référence sont inchangés.

## Résultats des contrôles

|Périmètre|Contrôle et résultat|Reste à établir|
|---|---|---|
|Parcours|Chrome et API · inscription fictive avec trois thèmes, connexion, recommandation, fiche, complétion, durée, notation, quiz et dashboard. Modification de note et purge contrôlées par API.|Liens de cours externes non disponibles. Fermeture avant arrêt du chronomètre non comptée.|
|Stockage|PostgreSQL 17 et SQLite testés. Nouvelle initialisation conserve note, essais et session. Doubles soumissions de quiz, de complétion et accès à un profil tiers testés.|Reconnexion après redémarrage Render et sauvegarde réelle à vérifier avant bascule.|
|Quiz|Trois questions mathématiques et correction. Essais, meilleure note, progression et scores par cohorte, groupe, statut de complétion.|Aucun score causal ni certification par cours.|
|Piste 2|Embeddings de cours Two-Tower exportés dans tower.npz, index HNSW, contrôle de dix résultats sans le cours vu. Les utilisateurs nouveaux ont un profil pondéré dans cet espace.|Pas de tour apprise pour les nouveaux inscrits. La pertinence du chemin de service complet doit être comparée avant activation.|
|Évaluation|Douze variantes, K 5/10/20, diversité, couverture, nouveauté, 512 profils publics. Les 18 notebooks ont des compteurs d’exécution sur le code non vide. La cellule textuelle EDA est corrigée.|Pas de réexécution exhaustive de tous les notebooks. Pas de test causal à froid. NCF est une sonde. Effets de la régularisation et du sampling non isolés.|
|ETL et modèle|Deux chargements idempotents, séquences et quiz versionnés, candidat MF et retour de version sur registre temporaire. Validation inchangée sur corpus public.|Réentraînement et mise en service réels non effectués. Transfert privé du catalogue et revue manuelle requis.|
|Équité|Parité de complétion, satisfaction, expositions TN/TA. Welch et IC dans l’expérience existante.|Opportunité égale non estimable sans labels indépendants. Aucun effectif actuel vérifiable.|
|Latence|Deux séries de 25 appels par condition et par base. Pages 6 et 10 du rapport. Contrôle de charge public exclu.|Latence réseau, SQL distant, réveil Render, durée de rendu et coût à grande échelle non mesurés.|
|Éthique|Effacement des traces de parcours dans la base active, consignes de sauvegarde et de rotation. Aucun secret dans les livrables.|Suppression du compte, sauvegardes et retrait d’un modèle nécessitent une procédure distincte. Contact, minimisation, régions et formalités institutionnelles à valider.|
|Soutenance|13 pages PDF, sources, 14 diapositives et notes, 30 questions, scénario de secours.|Noms, cohortes et groupe manquants. Remise effective à la date prévue non établie.|

## Fichiers
- Application modifiée : deployment/app/main.py, database/db.py, services/{feature_store,final_dashboard,recommender}.py, frontend/streamlit_app.py, requirements*.txt et start-demo.sh. Ajouts : app/learning.py et tower.npz.
- Expériences : ajout de analysis/sie_test.py, correction de notebooks/01_EDA.ipynb et modification de pipelines/{etl_interactions,retrain}.py.
- Tests : extension de deployment/tests/storage_smoke.py et ajout de browser_sie.py et train_sie.py.
- Documentation : README, .gitignore, les deux guides, la politique, la checklist CNDP et docs/EXPLOITATION_SIE.md. Audit initial, ancien rapport archivé, sources et résultats dans reports/final.
- Avertissements du navigateur de test : Streamlit a converti automatiquement une colonne mixte en texte. L’environnement local signale aussi un risque de compatibilité WebSocket derrière certains proxies. Les connexions locales ont fonctionné. Tester le proxy de recette.

## Appréciation indicative, non officielle
|Barème|Estimation|Réserve|
|---|---:|---|
|Rigueur scientifique|4/5|Évaluation commune disponible, cascade complète à comparer.|
|Terrain et données|1/3|Volume authentique inconnu, simulations exclues.|
|Déploiement et dashboard|3,5/5|Révision locale validée, latence hébergée inconnue.|
|Éthique et diversité|2/3|Gouvernance à compléter.|
|Livrables|3/4|Dossier préparé, identité et oral à finaliser.|

Total indicatif de 13,5/20 sur pièces. Cette appréciation ne préjuge ni du jury ni d’une éventuelle pénalité de retard.

## Avant une collecte
Changer le secret de base déjà communiqué, vérifier la sauvegarde et sa restauration sur copie, contrôler les droits et les formalités. Obtenir l’autorisation du binôme avant la fusion et le déploiement. Vérifier les effectifs agrégés par cohorte, la stabilité du protocole A/B et les accès sur la recette. Ne jamais importer les logs Render comme s’il s’agissait d’évaluations complètes.
