/**
 * Exporte les données Django
 * Équivalent de: python manage.py dumpdata
 */
const path = require('path');
const { spawn } = require('child_process');
const fs = require('fs');
const chalk = require('chalk-v2');

module.exports = (args, params) => {
  const backendDir = path.join(params.dir.root, 'backend');

  const dumpArgs = ['manage.py', 'dumpdata', '--indent', '2'];

  // Si une app spécifique est passée en argument
  if (args[0]) {
    dumpArgs.push(args[0]);
  } else {
    // Par défaut, exporter l'app pyabcd
    dumpArgs.push('pyabcd');
  }

  // Nom du fichier de sortie
  const outputFile = args[1] || `${args[0] || 'pyabcd'}_dump.json`;
  const outputPath = path.join(backendDir, 'pyabcd', 'fixtures', outputFile);

  console.log(chalk.blue(`Exporting data to ${outputPath}...`));

  const dumpdata = spawn('python3', dumpArgs, {
    cwd: backendDir,
    env: {
      ...process.env,
      DJANGO_SETTINGS_MODULE: 'pyabcd.settings',
    },
  });

  let output = '';

  dumpdata.stdout.on('data', (data) => {
    output += data.toString();
  });

  dumpdata.stderr.on('data', (data) => {
    console.error(chalk.red(data.toString()));
  });

  dumpdata.on('close', (code) => {
    if (code === 0 && output) {
      fs.writeFileSync(outputPath, output);
      console.log(chalk.green(`Data exported to ${outputPath}`));
    } else {
      console.log(chalk.red(`dumpdata failed with code ${code}`));
      process.exit(code);
    }
  });
};
