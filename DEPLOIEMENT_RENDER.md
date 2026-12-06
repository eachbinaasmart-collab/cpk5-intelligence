# Déploiement cloud sur Render

## Préparation
1. Créer un compte Render.
2. Créer un dépôt GitHub privé nommé `cpk5-intelligence`.
3. Décompresser le ZIP du projet et envoyer tous les fichiers à la racine du dépôt.
4. Dans Render : New > Blueprint, connecter le dépôt GitHub et appliquer `render.yaml`.
   Alternative : New > Web Service, puis utiliser :
   - Build command : `pip install -r requirements.txt`
   - Start command : `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Health check path : `/api/health`

## Vérification
Après le déploiement, ouvrir :
- `https://VOTRE-SERVICE.onrender.com/` : interface web
- `https://VOTRE-SERVICE.onrender.com/api/health` : doit retourner `{"status":"ok", ...}`

## Limites de cette étape
- Le plan gratuit Render peut mettre le service en veille après une période sans trafic; le premier accès peut être retardé.
- Cette V1 ne dispose pas encore d'une base PostgreSQL : les analyses ne sont pas conservées durablement.
- Le collecteur SOREC/PMU n'est pas activé : les sources, autorisations, formats et fréquences doivent être validés avant automatisation.
- Ne pas saisir de mots de passe, clés privées ou données sensibles dans le dépôt Git.
- Pour un usage permanent, prévoir une base PostgreSQL sauvegardée et un service de tâches planifiées/worker, avec budget adapté.
