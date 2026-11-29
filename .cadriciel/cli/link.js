module.exports = (args, params) => {
  const ora = require('ora');
  const fs = require('fs');
  const chalk = require('chalk-v2');
  const prompts = require('prompts');
  const { exec } = require('child_process');
  const userHome = params.dir.home;
  const Cadriciel = require(`${params.dir.cadriciel}/lib/cadriciel`);
  var pkg = require(`${params.dir.root}/package.json`);

  try {
    var token = fs.readFileSync(userHome + '/.cadriciel/account', 'utf-8');
  } catch (e) {
    console.log(
      chalk.bold('  [AUTH] ') +
        chalk.red(
          ' Vous devez être authentifié pour utiliser cette fonctionnalité.'
        )
    );
    process.exit(1);
  }

  const sshtemplate = `
# cadriciel -- 87c7dfbf-172a-4084-a862-4a23f35a5b79  --
Host cadriciel
    HostName gitlab.cerema.fr
    User git
    IdentityFile ~/.cadriciel/id_rsa
    IdentitiesOnly yes
`;

  const Link = async (name) => {
    const spinner = ora('Liaison du projet en cours...').start();
    const cadriciel = new Cadriciel(token);
    const pk = await cadriciel.get('/privatekey');
    const pkey = Buffer.from(pk.private_key, 'base64').toString();
    fs.writeFileSync(userHome + '/.cadriciel/id_rsa', pkey);
    fs.chmodSync(userHome + '/.cadriciel/id_rsa', 0o600);
    try {
      fs.mkdirSync(userHome + '/.ssh');
    } catch (e) {}
    var ssh = fs.readFileSync(userHome + '/.ssh/config', 'utf-8');
    if (!ssh.includes('87c7dfbf-172a-4084-a862-4a23f35a5b79 ')) {
      ssh += '\n\n' + sshtemplate;
      fs.writeFileSync(userHome + '/.ssh/config', ssh, { flag: 'a' });
      fs.chmodSync(userHome + '/.ssh/config', 0o600);
    }
    try {
      var response = await cadriciel.post('/link', { name: name });
      spinner.succeed(
        chalk.green(' Le projet ' + chalk.bold(name) + ' a été lié.')
      );
      console.log(' ');
      const link = {
        name: name,
        GITLAB_URI: response.GITLAB_URI,
        GITLAB_URL: response.PROJECT_URL,
        PROJECT_URL: response.PROJECT_URL,
      };
      const gitlab = {
        POSTGRES_USER: response.POSTGRES_USER,
        POSTGRES_PASSWORD: response.POSTGRES_PASSWORD,
        PGADMIN_URL: response.PGADMIN_URL,
        PGADMIN_USER: response.PGADMIN_USER,
        PGADMIN_PASSWORD: response.PGADMIN_PASSWORD,
      };

      response.GITLAB_URI = response.GITLAB_URI.replace(
        'gitlab.cerema.fr',
        'cadriciel'
      );

      const gitCmd = `git remote add origin ${response.GITLAB_URI}`;

      const spin = ora('Déploiement de votre application en cours...').start();
      exec(gitCmd, async (error, stdout, stderr) => {
        exec('git push origin dev', (error, stdout, stderr) => {
          spin.succeed('Votre projet est maintenant lié à votre dépôt GitLab.');
          console.log(' ');
          const link_gitlab =
            '\u001b[36m\u001b]8;;' +
            response.GITLAB_URL +
            '\u0007' +
            response.GITLAB_URL +
            '\u001b]8;;\u0007\u001b[0m\n';

          const link_app =
            '\u001b[36m\u001b]8;;' +
            response.PROJECT_URL +
            '\u0007' +
            response.PROJECT_URL +
            '\u001b]8;;\u0007\u001b[0m\n';

          const link_pgadmin =
            '\u001b[36m\u001b]8;;' +
            response.PGADMIN_URL +
            '\u0007' +
            response.PGADMIN_URL +
            '\u001b]8;;\u0007\u001b[0m\n';

          console.log(
            '🖥️  Dépôt Gitlab ........................ ' +
              chalk.bold(response.GITLAB_URI)
          );
          console.log(' ');
          console.log(
            '🕸️  Site du projet ...................... ' + link_gitlab
          );
          console.log(' ');
          console.log('  😀 Votre projet est maintenant publié sur gitlab');
        });
      });
    } catch (e) {
      const error = e.response.data.error;
      if (error === 'PROJECT_NOT_AVAILABLE') {
        spinner.fail(
          chalk.red(' Le projet ' + chalk.bold(name) + " n'est pas disponible.")
        );
        console.log(' ');
        const response = await prompts({
          type: 'text',
          name: 'name',
          message: 'Veuillez choisir un nom pour votre projet :',
        });
        Link(response.name);
      }
    }
  };

  try {
    fs.readFileSync(params.dir.cadriciel + '/.link', 'utf-8');
    console.log(
      chalk.green.bold('\n  [LINK] ') +
        chalk.green(' Votre projet est déjà lié.\n')
    );
    return process.exit(1);
  } catch (e) {
    Link(pkg.name);
  }
};
