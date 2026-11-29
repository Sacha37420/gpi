/**
 * Crée les migrations Django
 * Équivalent de: python manage.py makemigrations
 */
const path = require('path');
const { spawn } = require('child_process');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  console.log(chalk.blue('Creating Django migrations...'));

  const migrateArgs = ['manage.py', 'makemigrations'];

  // Si une app spécifique est passée en argument
  if (args[0]) {
    migrateArgs.push(args[0]);
  }

  const makemigrations = spawn('python3', migrateArgs, {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  makemigrations.on('close', (code) => {
    if (code === 0) {
      console.log(chalk.green('Migrations created successfully.'));
      console.log(chalk.yellow('Run `cad db migrate` to apply them.'));
    } else {
      console.log(chalk.red(`makemigrations failed with code ${code}`));
      process.exit(code);
    }
  });
};
