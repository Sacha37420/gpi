module.exports = (args, params) => {
  const fs = require('fs');
  const chalk = require('chalk-v2');

  fs.stat(`${params.dir.cadriciel}/.store/.workspace.json`, (err, stats) => {
    if (stats) return require(`${__dirname}/stop/workspace`)(args, params);
    fs.stat(`${params.dir.cadriciel}/.store/.docker.json`, (err, stats) => {
      if (stats) return require(`${__dirname}/stop/docker`)(args, params);
      console.log(chalk.red(`Erreur: l'environnement n'est pas démarré.`));
    });
  });
};
