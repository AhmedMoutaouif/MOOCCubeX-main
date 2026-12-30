# Inscription, sessions et recommandations

Les validations d'inscription sont partagées entre le formulaire et l'API.
Nom, prénom, email, mot de passe de 8 à 128 caractères et consentement sont
obligatoires. La cohorte et l'identifiant personnalisé restent facultatifs.
Les noms ne sont pas uniques : deux personnes peuvent porter le même nom.

Une inscription écrit le compte, le profil et les thèmes dans une transaction.
L'email normalisé est unique. Le navigateur conserve un UUID de demande dans
le stockage de l'onglet : une nouvelle tentative avec les mêmes informations
retrouve le compte créé, même après une réponse perdue ou un redémarrage de
l'API. Le serveur vérifie aussi le mot de passe avant d'autoriser cette reprise.
Le formulaire désactive son bouton pendant l'envoi et affiche la progression.
Les mots de passe ne sont pas enregistrés dans le stockage du navigateur ni
dans les métadonnées de reprise.

Le jeton opaque de session est conservé dans `sessionStorage`, jamais dans
l'URL ni dans `localStorage`. Une actualisation relit `/auth/me` avant de
restaurer l'identité et le parcours d'accueil. Les autres onglets ouverts
indépendamment restent isolés ; la duplication d'un onglet peut copier son
stockage selon le navigateur. La déconnexion révoque le jeton côté serveur
et efface la copie de l'onglet. Une panne réseau temporaire conserve le jeton
et propose de réessayer. Si le navigateur interdit son stockage, la connexion
fonctionne mais sa restauration après actualisation n'est pas disponible.

Les recommandations utilisent un cache de cinq minutes, propre à l'utilisateur,
au modèle, aux paramètres, aux thèmes et à la dernière interaction enregistrée.
Cette révision en base détecte aussi les changements provenant d'un autre
processus API. Un résultat en cache évite la reconstruction du profil et le
calcul de diversité. Des verrous répartis regroupent les calculs simultanés.
Les recommandations et leurs expositions sont enregistrées ensemble, par lots,
sans supprimer la traçabilité des affichages. La validation des sessions fait
une jointure avec le compte et vérifie toujours les révocations et les rôles.

Au prochain démarrage de l'API, `init_db()` ajoute la table
`registration_requests` et les index de lecture. Ces ajouts ne modifient ni
les comptes existants ni leur historique. Aucun déploiement n'est effectué
par ces modifications locales. La latence du réseau et le démarrage à froid
de l'hébergeur restent à mesurer sur la version en ligne.

Tests sur bases temporaires, depuis la racine avec `PYTHONPATH=deployment` :

```text
python deployment/tests/registration_validation.py
python deployment/tests/storage_smoke.py
python deployment/tests/browser_resilience.py
```

Le test navigateur nécessite Playwright et Chrome. Les tests API nécessitent
le client HTTP demandé par la version de Starlette installée. Ils n'utilisent
jamais la base Supabase de production.
