/**
 * Ouvre le shell PostgreSQL via Django
 * Équivalent de: python manage.py dbshell
 */
const path = require('path');
const { spawn } = require('child_process');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  console.log(chalk.blue('Opening PostgreSQL shell...'));

  const dbshell = spawn('python3', ['manage.py', 'dbshell'], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  dbshell.on('close', (code) => {
    process.exit(code);
  });
};
