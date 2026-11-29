/**
 * Arrêt des services Docker
 */
module.exports = (args, params) => {
  const { exec } = require('child_process');
  const path = require('path');
  const chalk = require('chalk-v2');
  const fs = require('fs');
  const ora = require('ora');

  // Vérifier que l'environnement est démarré
  const uuidFile = path.join(params.dir.cadriciel, '.store', '.uuid');
  if (!fs.existsSync(uuidFile)) {
    console.log(chalk.red("L'environnement n'est pas démarré."));
    return process.exit(1);
  }

  const dockerDir = path.join(params.dir.root, 'docker');
  const spinner = ora('Arrêt des services Docker...').start();

  exec(`cd ${dockerDir} && docker-compose down`, (error, stdout, stderr) => {
    spinner.stop();
    if (error) {
      console.error(chalk.red(`Erreur: ${error.message}`));
      return;
    }
    console.log(chalk.green('Services Docker arrêtés.'));
    console.log(chalk.yellow('Lancez `cad start` pour redémarrer.'));
  });
};
