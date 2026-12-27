# Audit initial · c632e4e
Énoncé E, gabarit G, pages physiques. P1 avant collecte, P2 avant comparaison, P3 avant soutenance.

|Pages|Exigence et état à l'entrée|Fichier|Action et vérification|Priorité|
|---|---|---|---|---|
|E4 G4|3–5 thèmes, consentement, historique présents mais note inaccessible après clic|frontend/streamlit_app.py|ouvrir une fiche puis terminer et modifier sa note|P1|
|E4–5 G6|Temps et quiz absents de la collecte web|app/main.py|chronométrer la fiche et comparer deux essais|P1|
|E4 G5|Seuil terrain non établi|services/experiment.py|compter participants consentants et actions TN/TA hors démo|P1|
|E2 G4–5|Piste 2 expérimentale, production MF|services/recommender.py|mesurer ANN contre exact et contrôler exclusions|P2|
|E2–3 G5–6|Baselines et ablation sur validation|notebooks/04–17|geler paramètres et tester séparément|P2|
|E4–5 G5|API, cache, features présents, ETL local|pipelines|exécuter sur copie puis versionner avant activation|P2|
|E5 G6|A/B, dérives, MMR présents, équité partielle|services/final_dashboard.py|contrôler dénominateurs et rafraîchissement|P2|
|E5 G6|P95 local seulement|phase5_latency_summary.csv|séparer serveur, client, recherche et réseau|P2|
|E4 G7|Pseudonymes, effacement, transfert à documenter|docs|tester isolation et purge, vérifier procédures|P1|
|E1,6–7 G1–8|Rapport ancien, binôme inconnu, support absent|reports/final|mettre à jour les quatre tableaux, vérifier pagination et durée|P3|
