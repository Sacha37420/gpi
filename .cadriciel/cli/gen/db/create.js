module.exports = async (args, params) => {
  const highlight = require('cli-highlight').highlight;
  const s = require(params.path.cadriciel + '/lib/reverse_lib')(args);
  require('dotenv').config();
  const chalk = require('chalk-v2');
  const fs = require('fs');
  const Path = require('path');
  const prompts = require('prompts');
  const ora = require('ora');
  const path = require('path');
  const Sequelize = require('sequelize');
  const Cadriciel = require(`${params.dir.cadriciel}/lib/cadriciel`);
  try {
    var token = fs.readFileSync(params.dir.home + '/account', 'utf-8');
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
  const cadriciel = new Cadriciel(token);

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

  const dockerPath = path.resolve(__dirname, `../../../../../docker/${SETUP}`);
  require('dotenv').config({ path: dockerPath + '/.env' });

  const uri = `postgres://${process.env.POSTGRES_USER}:${process.env.POSTGRES_PASSWORD}@127.0.0.1:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;

  function extractSQLQueries(text) {
    const regex = /CREATE TABLE .*?;/gs;
    return text.match(regex) || [];
  }

  const replacePrimaryKeys = (sql) => {
    // Remplacer PRIMARY KEY
    sql = sql.replace(/(\w+)_id SERIAL PRIMARY KEY/g, 'id SERIAL PRIMARY KEY');

    // Remplacer les références
    const referenceRegex = /REFERENCES (\w+) \((\w+)_id\)/g;
    sql = sql.replace(referenceRegex, 'REFERENCES $1 (id)');

    // Remplacer les autres occurrences de _id
    sql = sql.replace(/(\w+)_id/g, '$1');

    return sql;
  };

  s.getSchema(async (describe, create, alter) => {
    async function q() {
      const response = await prompts({
        type: 'text',
        name: 'content',
        message: 'Décrivez la structure de votre base de données',
      });

      const p = ora('🤖 Génération de votre requête SQL...').start();

      try {
        const content = await cadriciel.post('/ai/ask', [
          {
            role: 'system',
            content: `
            Given the following SQL tables as a starting point, your job is to write create table with field name escaped and automatically add field id as serial primary key ,
            I want you to reply with CREATE TABLE in a single code block, and nothing else, Do not write explanations or comments,
            ${create}
            ${alter}
            ${response.content}
            `,
          },
        ]);
      } catch (e) {
        return res.status(500).json({ err: e.message });
      }

      p.succeed('👍 Votre requête SQL a été générée.');

      let SQL = extractSQLQueries(content.response).join('\n');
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
    await q();
  });
};
