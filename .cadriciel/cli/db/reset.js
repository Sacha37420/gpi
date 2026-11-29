/**
 * Réinitialise la base de données Django
 * Équivalent de: python manage.py flush + migrate
 */
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const chalk = require('chalk-v2');
const prompts = require('prompts');

module.exports = async (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  const response = await prompts({
    type: 'confirm',
    name: 'confirm',
    message: 'This will DELETE all data in the database. Are you sure?',
    initial: false,
  });

  if (!response.confirm) {
    console.log(chalk.yellow('Operation cancelled.'));
    return;
  }

  console.log(chalk.blue('Flushing database...'));

  // Flush the database
  const flush = spawnSync('python3', ['manage.py', 'flush', '--noinput'], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  if (flush.status !== 0) {
    console.log(chalk.red('Flush failed.'));
    process.exit(1);
  }

  console.log(chalk.blue('Applying migrations...'));

  // Re-apply migrations
  const migrate = spawnSync('python3', ['manage.py', 'migrate', '--noinput'], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  if (migrate.status !== 0) {
    console.log(chalk.red('Migration failed.'));
    process.exit(1);
  }

  console.log(chalk.blue('Loading initial fixtures...'));

  // Load fixtures
  const loaddata = spawnSync('python3', ['manage.py', 'loaddata', 'initial_roles'], {
    cwd: backendDir,
    stdio: 'inherit',
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  if (loaddata.status === 0) {
    console.log(chalk.green('Database reset complete.'));
  } else {
    console.log(chalk.yellow('Database reset complete (fixtures not loaded).'));
  }
};
