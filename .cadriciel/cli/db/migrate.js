/**
 * Applique les migrations Django
 * Équivalent de: python manage.py migrate
 */
const path = require('path');
const { spawn } = require('child_process');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  console.log(chalk.blue('Applying Django migrations...'));

  const migrateArgs = ['manage.py', 'migrate', '--noinput'];

  // Si une app spécifique est passée en argument
  if (args[0]) {
    migrateArgs.push(args[0]);
  }

  const migrate = spawn('python3', migrateArgs, {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  migrate.on('close', (code) => {
    if (code === 0) {
      console.log(chalk.green('Migrations applied successfully.'));
    } else {
      console.log(chalk.red(`Migration failed with code ${code}`));
      process.exit(code);
    }
  });
};
