/**
 * Ouvre le shell Django
 * Équivalent de: python manage.py shell
 */
const path = require('path');
const { spawn } = require('child_process');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  console.log(chalk.blue('Opening Django shell...'));

  const shell = spawn('python3', ['manage.py', 'shell'], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  shell.on('close', (code) => {
    process.exit(code);
  });
};
