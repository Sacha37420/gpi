module.exports = (args, params) => {
  const fs = require('fs');
  const chalk = require('chalk-v2');
  const path = require('path');
  const ora = require('ora');
  const { exec } = require('child_process');

  try {
    var SETUP = fs
      .readFileSync(`${params.dir.cadriciel}/.store/.uuid`, 'utf-8')
      .split('\n')[0];
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }

  const spinner = ora(
    'Suppression de votre environnement de développement...'
  ).start();

  try {
    // docker stuff
    const d = fs.readFileSync(
      `${params.dir.cadriciel}/.store/.docker.json`,
      'utf-8'
    );
    const dockerPath = path.resolve(`${params.dir.root}/docker/${SETUP}`);

    exec(
      `cd ${dockerPath} && docker-compose down --volumes`,
      (error, stdout, stderr) => {
        spinner.stop();
        if (error) {
          console.error(chalk.red(`error: ${error}`));
          return;
        }
        fs.renameSync(
          path.resolve(`${params.dir.root}/docker/${SETUP}`),
          path.resolve(`${params.dir.root}/docker/setup`)
        );
        fs.unlinkSync(path.resolve(`${params.dir.root}/docker/setup/.env`));
        fs.unlinkSync(`${params.dir.cadriciel}/.store/.uuid`);
        fs.unlinkSync(`${params.dir.cadriciel}/.store/.docker.json`);
        fs.unlinkSync(`${params.dir.cadriciel}/.store/.env`);
        console.log(
          '👍 Votre environnement de développement a bien été supprimé.\n'
        );
      }
    );
  } catch (e) {
    // workspace stuff
    (async () => {
      const workspacePath = path.resolve(
        `${params.dir.cadriciel}/.store/.workspace.json`
      );
      const workspace = JSON.parse(fs.readFileSync(workspacePath, 'utf-8'));
      const Cadriciel = require(params.dir.cadriciel + '/lib/cadriciel');
      const cadriciel = new Cadriciel();
      const dir = params.dir.root + '/backend';
      const data_dir = fs.readdirSync(dir);
      let data = data_dir.find((item) => item.includes('-data'));
      const schema = data.split('-data')[0];
      try {
        // get project ID
        const prj = await cadriciel.get('project?project=' + schema);

        var response = await cadriciel.post('studio/cloudrun', {
          project: prj.id,
          action: 'stop',
        });

        fs.unlinkSync(workspacePath);
        fs.unlinkSync(`${params.dir.cadriciel}/.store/.uuid`);
        fs.unlinkSync(`${params.dir.cadriciel}/.store/.env`);
        spinner.stop();
        console.log(
          '👍 Votre environnement de développement a bien été supprimé.\n'
        );
      } catch (e) {
        spinner.stop();
        try {
          fs.unlinkSync(workspacePath);
          fs.unlinkSync(`${params.dir.cadriciel}/.store/.uuid`);
          fs.unlinkSync(`${params.dir.cadriciel}/.store/.env`);
        } catch (e) {}

        console.error(chalk.red(`   L'environnement n'a pas été trouvé.`));
        process.exit(1);
      }
    })();
  }
};
