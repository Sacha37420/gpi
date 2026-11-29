/**
 * Arrêt et destruction des services Docker avec volumes
 */
module.exports = async (args, params) => {
  const fs = require('fs');
  const path = require('path');
  const chalk = require('chalk-v2');
  const ora = require('ora');
  const prompts = require('prompts');
  const { exec } = require('child_process');

  const dockerDir = path.join(params.dir.root, 'docker');
  const storeDir = path.join(params.dir.cadriciel, '.store');

  // Confirmation
  const response = await prompts({
    type: 'confirm',
    name: 'confirm',
    message: 'Cette action va SUPPRIMER toutes les données (volumes Docker). Continuer ?',
    initial: false,
  });

  if (!response.confirm) {
    console.log(chalk.yellow('Opération annulée.'));
    return;
  }

  const spinner = ora('Arrêt et suppression des services Docker...').start();

  exec(`cd ${dockerDir} && docker-compose down -v --remove-orphans`, (error, stdout, stderr) => {
    if (error) {
      spinner.fail('Erreur lors de la suppression');
      console.error(chalk.red(stderr));
      return;
    }

    spinner.succeed('Services Docker arrêtés et volumes supprimés.');

    // Nettoyer les fichiers de configuration
    const filesToRemove = ['.uuid', '.docker.json', '.env', '.workspace.json'];
    filesToRemove.forEach((file) => {
      const filePath = path.join(storeDir, file);
      if (fs.existsSync(filePath)) {
        fs.unlinkSync(filePath);
      }
    });

    console.log(chalk.green('Environnement nettoyé.'));
    console.log(chalk.yellow('Lancez `cad start` pour recréer l\'environnement.'));
  });
};
