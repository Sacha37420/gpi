module.exports = async (args, params) => {
  const Sequelize = require('sequelize');
  const chalk = require('chalk-v2');
  const fs = require('fs');
  const path = require('path');
  const prompts = require('prompts');
  try {
    var SETUP = fs.readFileSync(
      `${params.dir.cadriciel}/.store/.uuid`,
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
    const dockerPath = path.join(params.dir.root, `docker/${SETUP}`);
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
    const allexts = await sequelize.query(
      'SELECT distinct * FROM pg_available_extension_versions;'
    );
    console.log(chalk.cyan.bold('Extensions installées :'));
    for (let i = 0; i < installed_extensions.length; i++) {
      console.log(
        '  - ' +
          chalk.bold(installed_extensions[i].extname) +
          chalk.green(`  (version ${installed_extensions[i].extversion})`)
      );
    }
    let installedNames = new Set(
      installed_extensions.map((ext) => ext.extname)
    );

    var exts = [];
    for (let i = 0; i < allexts[0].length; i++) {
      let extensionName = allexts[0][i].name;
      let extensionEntry = {
        title: extensionName + ' (' + allexts[0][i].comment + ')',
        value: extensionName,
      };

      // Check if the extension is not installed and not already in the exts array
      let isInstalled = installedNames.has(extensionName);
      let isAlreadyListed = exts.some((ext) => ext.value === extensionName);

      if (!isInstalled && !isAlreadyListed) {
        exts.push(extensionEntry);
      }
    }

    console.log(' ');
    const question = [
      {
        type: 'autocomplete',
        name: 'value',
        message: 'Sélectionnez une extension à installer :',
        choices: exts,
      },
    ];
    const { value } = await prompts(question);
    if (!value) return;
    const sql = `CREATE EXTENSION ${value};`;
    try {
      var answer = await sequelize.query(sql);
    } catch (e) {
      console.log(chalk.red('  [ERREUR] ') + chalk.bold.red(e.message));
      process.exit(1);
    }

    console.log(
      chalk.green.bold('  [OK] extension ') +
        chalk.bold(value) +
        chalk.green(' installée !')
    );
    sequelize.close();
  };
  showExt();
};
