module.exports = (args, params) => {
  const Sequelize = require('sequelize');
  const chalk = require('chalk-v2');
  const fs = require('fs');
  const path = require('path');
  const prompts = require('prompts');
  try {
    var SETUP = fs.readFileSync(
      `${__dirname}/../../../../.store/.uuid`,
      'utf-8'
    );
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }

  const showExt = async () => {
    const dockerPath = path.resolve(
      __dirname,
      `../../../../../docker/${SETUP}`
    );
    require('dotenv').config({ path: dockerPath + '/.env' });
    const uri = `postgres://postgres:${process.env.POSTGRES_PASSWORD}@127.0.0.1:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;
    const sequelize = new Sequelize(uri, {
      logging: false,
      dialect: 'postgres',
    });
    const response = await sequelize.query(
      'SELECT distinct * FROM pg_extension;'
    );
    const installed_extensions = response[0];
    var exts = [];
    for (let i = 0; i < installed_extensions.length; i++)
      exts.push({ title: installed_extensions[i].extname });

    console.log(' ');

    const question = [
      {
        type: 'select',
        name: 'value',
        message: 'Sélectionnez une extension à supprimer :',
        choices: exts,
      },
    ];
    const { value } = await prompts(question);
    if (!value) return process.exit(0);

    const sql = `DROP EXTENSION ${exts[value].title};`;
    try {
      var answer = await sequelize.query(sql);
    } catch (e) {
      console.log(chalk.red('  [ERREUR] ') + chalk.bold.red(e.message));
      process.exit(1);
    }

    console.log(
      chalk.green.bold('  [OK] extension ') +
        chalk.bold(exts[value].title) +
        chalk.green(' supprimée !')
    );
    sequelize.close();
  };
  showExt();
};
