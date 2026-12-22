# Déploiement sur Render

1. Importer les fichiers de cette archive à la racine du dépôt GitHub `cpk5-intelligence`.
2. Dans Render : **New > Blueprint**.
3. Connecter GitHub, sélectionner `cpk5-intelligence`, puis appliquer `render.yaml`.
4. Après déploiement, tester :
   - `/` : interface web
   - `/api/health` : doit répondre `status: ok`
   - `/docs` : documentation interactive FastAPI

Le Blueprint de départ utilise le plan gratuit et SQLite dans `/tmp` : l’historique est éphémère et peut disparaître lors d’un redémarrage ou redéploiement. Pour conserver les analyses durablement, il faudra connecter PostgreSQL ou un disque persistant sur un plan compatible.

Les variables et secrets ne doivent jamais être placés dans GitHub. Les ajouter dans le tableau de bord Render.
