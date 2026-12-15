# Bilans de parrainage TV

Application web interne de la régie : elle compare les GRP vendus (proposition commerciale) aux performances réalisées (bilan Médiamétrie/Kantar), projette la fin de campagne, explique les écarts et produit un PDF client.

## Lancer en local

```bash
pip install -r requirements.txt
REGIE_NOM="Ma Régie" uvicorn app.main:app --reload
```

Ouvrir http://localhost:8000. Tests : `pytest -q`.

## Utilisation

1. Créer une campagne et importer la proposition commerciale (.xlsx).
2. Importer chaque bilan intermédiaire (.xlsx). À la première campagne, l'outil demande la correspondance des cibles (« FRDA <50 » = « Femmes RDA 15-49 »). Elle est ensuite mémorisée.
3. Renseigner les univers Médiamétrie dans « Cibles et univers » pour obtenir les contacts.
4. Ajouter un commentaire, puis « Exporter le PDF client ».

## Règles de calcul

- **Semaines** : semaines ISO. Celles de la proposition prennent l'année de la campagne, ou l'année suivante si leur numéro est inférieur à celui de la première semaine du bilan.
- **Projection** : réalisé + GRP vendus restants × taux de livraison des 8 dernières semaines consolidées. Le taux est calculé sur les seules diffusions au plan. La fourchette est donnée par les quartiles des taux hebdomadaires.
- **Semaines provisoires** : semaines qui se terminent après la date « Audiences consolidées jusqu'au ». Elles sont affichées, mais exclues du taux.
- **Diagnostic** (interne) : l'écart hebdomadaire est découpé en trois effets.
  - Volume : (diffusions au plan − nombre habituel) ÷ nombre habituel × vendu.
  - Audience : le reste de l'écart sur les diffusions au plan.
  - Hors plan : GRP des programmes absents de la proposition.
- **Couverture projetée** : courbe C = Cmax·(1 − e^(−GRP/g0)) ajustée sur la couverture cumulée.
- **Contacts** : GRP × univers ÷ 100, en milliers.
- **Import du bilan** : les colonnes sont repérées par leur en-tête. Un décalage de colonne est donc absorbé, et l'import est bloqué avec un message clair si un en-tête manque.

## Mise en ligne rapide (Render)

1. Sur https://render.com, choisir « New » puis « Blueprint » et sélectionner ce dépôt GitHub. Le fichier `render.yaml` configure tout : conteneur Docker, disque persistant pour la base, mot de passe généré.
2. Le mot de passe se trouve dans « Environment », variable `APP_MOT_DE_PASSE`. L'identifiant est `regie`.
3. Chaque push sur `main` redéploie automatiquement l'application.

Toute autre plateforme qui accepte un `Dockerfile` convient aussi. Monter un volume sur `/data` pour conserver la base.

## Déploiement (Azure App Service, France Centre)

- Python 3.12, commande de démarrage : `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
- Activer l'authentification intégrée Microsoft Entra ID (« Easy Auth ») et définir `AUTH_OBLIGATOIRE=1`. L'utilisateur connecté est lu dans l'en-tête `X-MS-CLIENT-PRINCIPAL-NAME`.
- `BILAN_DB` : chemin de la base SQLite sur un stockage persistant (`/home/data/bilans.db`).
- `REGIE_NOM` : nom affiché. Logo de la régie : `app/static/logo-regie.png` (ou .svg).
- WeasyPrint a besoin de Pango sur le serveur : `apt-get install -y libpango-1.0-0 libpangoft2-1.0-0`.
