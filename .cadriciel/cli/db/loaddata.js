/**
 * Charge les fixtures Django
 * Équivalent de: python manage.py loaddata <fixture>
 */
const path = require('path');
const { spawn } = require('child_process');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  if (!args[0]) {
    console.log(chalk.red('Usage: cad db loaddata <fixture_name>'));
    console.log(chalk.yellow('Example: cad db loaddata initial_roles'));
    process.exit(1);
  }

  console.log(chalk.blue(`Loading fixture: ${args[0]}...`));

  const loaddata = spawn('python3', ['manage.py', 'loaddata', ...args], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  loaddata.on('close', (code) => {
    if (code === 0) {
      console.log(chalk.green('Fixtures loaded successfully.'));
    } else {
      console.log(chalk.red(`loaddata failed with code ${code}`));
      process.exit(code);
    }
  });
};
