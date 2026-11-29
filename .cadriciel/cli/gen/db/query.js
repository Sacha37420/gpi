module.exports = (args, params) => {
  const highlight = require('cli-highlight').highlight;
  const s = require(params.path.cadriciel + '/lib/reverse_lib')(args);

  s.getSchema((describe, create, alter) => {
    require('dotenv').config();
    const fs = require('fs');
    const Path = require('path');
    const prompts = require('prompts');
    const ora = require('ora');
    const path = require('path');
    const Sequelize = require('sequelize');
    const os = require('os');
    const HomeDir = `${os.homedir}/.cadriciel/`;
    const Cadriciel = require('../../lib/cadriciel');
    try {
      var token = fs.readFileSync(HomeDir + '/account', 'utf-8');
    } catch (e) {
      console.log(e);
      console.log(
        chalk.bold('  [AUTH] ') +
          chalk.red(
            ' Vous devez être authentifié pour utiliser cette fonctionnalité.'
          )
      );
      return process.exit(1);
    }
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
    const dockerPath = path.resolve(
      __dirname,
      `../../../../../docker/${SETUP}`
    );
    require('dotenv').config({ path: dockerPath + '/.env' });

    const uri = `postgres://${process.env.POSTGRES_USER}:${process.env.POSTGRES_PASSWORD}@127.0.0.1:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;

    const cadriciel = new Cadriciel(token);

    const sanitizeSQL = (sqlScript) => {
      const lines = sqlScript.split('\n');
      const sanitizedScript = [];

      for (const line of lines) {
        // Check if the line contains an SQL verb (e.g., INSERT, SELECT, UPDATE, DELETE)
        if (/^\s*(INSERT|SELECT|UPDATE|DELETE)/i.test(line)) {
          sanitizedScript.push(line);
        }
      }

      return sanitizedScript.join('\n');
    };

    async function q() {
      const response = await prompts({
        type: 'text',
        name: 'content',
        message: 'Décrivez la requête que vous voulez générer',
      });

      let msg = `Given the following SQL tables, your job is to write queries given a user’s request ,
      ${create}
      ${alter}
      I want you to reply with a table of postgresql query insert in a single code block, one insert per row, and nothing else, Do not write explanations or comments ,
      Column names must be enclosed in double quotes ,
      generate id with DEFAULT ,
      colum name "user" must be enclosed in double quotes ,
      String values must be wrapped in single quotes (') ,
      If a value contains an apostrophe, ensure you double it for escaping ,
      if a string contains \' convert to '' ,
      Other data types (like numbers) don't need to be quoted,`;
      console.log(' ');
      const p = ora('🤖 Génération de votre requête SQL...').start();
      try {
        var completion = await cadriciel.post('/ai/ask', [
          {
            role: 'system',
            content: `${msg} ${response.content}`,
          },
        ]);
      } catch (e) {
        return res.status(500).json({ err: e.message });
      }

      let SQL = sanitizeSQL(completion.response);

      p.succeed('👍 Votre requête SQL a été générée.');

      console.log('\n Voici votre requête SQL : \n');
      console.log(highlight(SQL, { language: 'sql', ignoreIllegals: true }));

      const response2 = await prompts({
        type: 'confirm',
        name: 'confirm',
        message: "\nVoulez vous que je l'éxécute sur votre instance postgres ?",
      });
      if (response2.confirm) {
        const spinner = ora('Génération de votre requête SQL...').start();
        const sequelize = new Sequelize(uri, {
          logging: false,
        });
        sequelize
          .query(SQL)
          .then((res) => {
            spinner.succeed(
              '👍 Votre requête SQL a bien été éxécutée sur votre instance postgres.'
            );
            sequelize.close();
          })
          .catch((err) => {
            spinner.fail('KO');
            console.log('----');
            console.log(err.message);
            console.log('----');
          });
      }
    }
    q();
  });
};
