module.exports = async (args, params) => {
  const fs = require('fs').promises;
  const path = require('path');
  const ora = require('ora');
  require('dotenv').config({
    path: path.join(params.dir.cadriciel, '.store', '.env'),
  });
  const { Pool } = require('pg');

  let MODELS_CACHE = [];
  const MODELS_CACHE_FILE = path.join(params.dir.cadriciel, '.store', 'shared', 'models.cache');
  const TYPESCRIPT_DIR = path.join(params.dir.cadriciel, '.store', 'typescript');

  // create shared directory if not present
  const MODELS_CACHE_DIR = path.join(
    params.dir.root,
    '.cadriciel',
    '.store',
    'shared'
  );


  async function cleanModelsCache() {
    const fs = require('fs').promises;
    const spinner = ora('Nettoyage des fichiers générés...').start();
    try {
      if (!require('fs').existsSync(MODELS_CACHE_FILE)) {
        spinner.warn('Aucun fichier models_cache trouvé, rien à supprimer.');
        return;
      }

      const cacheContent = await fs.readFile(MODELS_CACHE_FILE, 'utf-8');

      const modelsCache = JSON.parse(cacheContent);
      const dir = path.dirname(modelsCache[0].path);

      const txt = [
        'from django.urls import path',
        ' ',
        'urlpatterns = [',
        ']'
      ];


      if (!Array.isArray(modelsCache) || modelsCache.length === 0) {
        spinner.warn('MODELS_CACHE est vide, rien à supprimer.');
        return;
      }

      for (const item of modelsCache) {
        try {
          await fs.unlink(item.path);
          spinner.info(`Supprimé : ${item.path}`);
        } catch (e) {
          spinner.warn(`Erreur lors de la suppression de ${item.path} : ${e.message}`);
        }
      }

      await fs.unlink(MODELS_CACHE_FILE);
      await fs.writeFile(path.join(dir, '..', '__init__.py'), txt.join('\n'));
      spinner.succeed('Nettoyage terminé avec succès !');
    } catch (e) {
      spinner.fail(`Erreur lors du nettoyage : ${e.message}`);
      throw e;
    }
  }

  async function main() {
    await cleanModelsCache();
  }

  main().catch((err) => {
    console.error(`❌ Erreur inattendue : ${err.message}`);
    process.exit(1);
  });
};