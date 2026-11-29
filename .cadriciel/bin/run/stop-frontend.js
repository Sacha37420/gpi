require('dotenv').config({ path: __dirname + '/.env' });
const { spawn } = require('child_process');
const fs = require('fs');
const chokidar = require('chokidar');
const chalk = require('chalk-v2');

var TYPE = '';

try {
  var SETUP = fs.readFileSync(`${__dirname}/../../.store/.uuid`, 'utf-8');
} catch (e) {
  console.log(
    chalk.bold('  [ENV] ') +
      chalk.red(" Votre environnement n'est pas démarré.")
  );
  return process.exit(1);
}

try {
  const p = fs.readFileSync(
    __dirname + '/../../.store/.workspace.json',
    'utf8'
  );
  TYPE = 'workspace';
} catch (e) {
  try {
    const p = fs.readFileSync(__dirname + '/../../.store/.docker.json', 'utf8');
    TYPE = 'docker';
  } catch (e) {
    console.log(chalk.red("L'environnement n'est pas démarré."));
    process.exit(1);
  }
}

if (TYPE == 'workspace') return;

const runCommand = (command, args, options = {}) => {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, {
      stdio: 'inherit',
      ...options,
    });

    child.on('close', (code) => {
      if (code === 0) {
        resolve();
      } else {
        reject(`La commande a échoué avec le code de sortie ${code}`);
      }
    });
  });
};

const dockerArgs = ['rm', '-f', `${SETUP}_frontend`];

spawn('docker', dockerArgs, {
  cwd: __dirname + '/../../../',
});
