/**
 * CLI pour projet Django/Python
 * Adapté du cadriciel Node.js pour Python
 *
 * @label [BETA]
 * @label [EXPERIMENTAL]
 * @label [DOCKER]
 * @label [AI]
 */
try {
  if (require.main && require.main.filename) {
    const path = require('path');
    const Module = require('module');
    const cliRoot = path.dirname(require.main.filename);
    const cliNodeModules = path.join(cliRoot, 'node_modules');
    if (Module.globalPaths && !Module.globalPaths.includes(cliNodeModules)) {
      Module.globalPaths.push(cliNodeModules);
    }
  }
} catch (err) {
  // Silently ignore
}

module.exports = {
  doctor: "Vérifie les pré-requis (Python, pip, Docker)",
  info: "Affiche les services et leurs états (ports, env)",
  status: "Vérification du statut de l'environnement",

  // === Démarrage/Arrêt ===
  start: "Démarrage de l'environnement (Docker + services)",
  stop: "Arrête l'environnement",
  restart: "Redémarrage d'un service particulier",
  destroy: "Arrêt et destruction des services Docker (avec volumes)",
  reset: "Arrête l'environnement et supprime les données",
  logs: "Affichage des logs des services",
  upgrade: "Mise à jour du runtime du cadriciel",

  // === Base de données Django ===
  db: {
    description: "Gestion de la base de données Django",
    migrate: "Applique les migrations Django (manage.py migrate)",
    makemigrations: "Crée les migrations Django (manage.py makemigrations)",
    reset: "Réinitialise la base de données (flush + migrate)",
    shell: "Ouvre le shell Django (manage.py shell)",
    dbshell: "Ouvre le shell PostgreSQL (manage.py dbshell)",
    loaddata: "Charge les fixtures (manage.py loaddata)",
    dumpdata: "Exporte les données (manage.py dumpdata)",
    setup: "Setup initial de la base de données",
    schema: "Changer le schéma par défaut",
    ext: "Gestion des extensions Postgres",
    import: "Importation de données",
    models: "Génération des modèles Client/Serveur",
    query: "[AI] Aide à la génération de requêtes",
    create: "[AI] Aide à la création de tables",
    snapshot: "[BETA] Crée un snapshot de la base de données",
  },

  // === Génération ===
  gen: {
    description: "Génération automatique des éléments",
    app: "Crée une nouvelle app Django (startapp)",
    model: "Génère un modèle Django",
    serializer: "Génère un serializer DRF",
    view: "Génère une vue/viewset DRF",
    api: "Génération des API",
    component: "Génération de composant Angular (frontend)",
    page: {
      description: "Page layout",
      layout: "affichage du layout",
      list: "liste les pages",
    },
    service: "Génération de services Angular (frontend)",
    db: {
      description: "Utilitaires base de données",
      "migrate-data": "Migration data",
      models: "Génération des modèles Client/Serveur",
      sql: "[EXPERIMENTAL] Création de repository à partir de SQL",
    },
  },

  // === Suppression ===
  rm: {
    description: "Suppression automatique des éléments",
    api: "Suppression d'une API",
    component: "Suppression de composant Angular",
    db: {
      description: "Suppression de base de données",
      "migrate-data": "Migration data",
      ext: "Suppression des extensions Postgres",
      models: "Suppression des modèles Client/Serveur",
    },
    page: "Suppression de pages Angular",
    project: "Suppression de projet",
    service: "Suppression de services Angular",
  },

  // === Gestion de projet Django ===
  project: {
    description: "Gestion du projet Django",
    check: "Vérifie la configuration (manage.py check)",
    collectstatic: "Collecte les fichiers statiques",
    createsuperuser: "Crée un superutilisateur Django",
    test: "Lance les tests (manage.py test ou pytest)",
    api: "Génération des API",
  },

  // === Jobs/Workers ===
  jobs: {
    description: "Gestion des jobs",
    test: "Test d'un job",
  },

  // === Pages/UI ===
  page: {
    description: "Page layout",
    layout: "affichage du layout",
    list: "liste les pages",
  },

  // === Infrastructure & Deployment ===
  infra: {
    description: "Gestion de l'infrastructure",
    list: "Liste les environnements disponibles",
    up: "Déploie l'infrastructure",
    down: "Détruit l'infrastructure",
    status: "Affiche le statut de l'infrastructure",
  },

  k8s: {
    description: "Gestion Kubernetes",
    apply: "Applique les manifests Kubernetes",
    delete: "Supprime les ressources Kubernetes",
    build: "Build les manifests sans appliquer",
    diff: "Affiche le diff avant application",
    status: "Affiche le statut du déploiement",
    logs: "Affiche les logs d'un composant",
  },

  deploy: {
    description: "Déploiement complet",
    up: "Déploie tout (infra + build + deploy)",
    down: "Arrête l'application (garde l'infra)",
  },
};
