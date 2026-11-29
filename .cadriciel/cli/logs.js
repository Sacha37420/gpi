module.exports = (args, params) => {
  const { spawn } = require('child_process');
  const fs = require('fs');
  const path = require('path');
  const chalk = require('chalk-v2');
  if (args.length == 0) {
    console.log(chalk.bold('Usage: cad logs ') + chalk.cyan('<service>'));
    console.log(chalk.green('ex: cad logs api'));
    return process.exit(1);
  }
  const serviceName = process.argv[process.argv.length - 1];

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
  const streamDockerComposeLogs = (serviceName) => {
    const dockerComposeDir = path.resolve(
      path.join(`${params.dir.root}/docker`, SETUP)
    );

    const dockerComposeLogs = spawn(
      'docker-compose',
      ['logs', '-f', serviceName],
      {
        cwd: dockerComposeDir,
      }
    );

    dockerComposeLogs.stdout.on('data', (data) => {
      const removeBeforeFirstPipe = (str) =>
        str
          .split('\n')
          .map((line) =>
            line.includes('|') ? line.substring(line.indexOf('|') + 1) : line
          )
          .join('\n');
      console.log(`${removeBeforeFirstPipe(data.toString())}`);
    });

    dockerComposeLogs.stderr.on('data', (data) => {
      console.error(`${data}`);
    });

    dockerComposeLogs.on('close', (code) => {
      console.log(`exited.`);
    });
  };

  streamDockerComposeLogs(serviceName);
};
