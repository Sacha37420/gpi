module.exports = (args, params) => {
  const path = require('path');
  const fs = require('fs');
  const ora = require('ora');
  const xml2js = require('xml2js');
  const { exec } = require('child_process');

  let nom_release = 'new release';

  try {
    var SETUP = fs.readFileSync(
      `${params.dir.cadriciel}/.store/.uuid`,
      'utf-8'
    );
  } catch (e) {
    console.log(
      chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
  }

  if (args[0]) nom_release = args[0];

  const dir = params.dir.root + '/backend';
  const data_dir = fs.readdirSync(dir);
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];

  const root = path.normalize(params.dir.root + '/db/snapshots');
  const rootFlyway = path.normalize(
    params.dir.root +
      '/backend/' +
      schema +
      '-data/src/main/resources/db/migration'
  );
  const now = new Date();
  const datetime = now
    .toISOString()
    .replace(/[-T:\.Z]/g, '')
    .slice(0, 14);

  const makeFlyway = (date, nom_release) => {
    // Formatage de la date
    const year = date.getFullYear();
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    const hour = String(date.getHours()).padStart(2, '0');
    const minute = String(date.getMinutes()).padStart(2, '0');

    // Nettoyage du nom de la release
    const cleanNomRelease = nom_release
      .toLowerCase() // conversion en minuscules
      .trim() // suppression des espaces avant et après
      .replace(/\s+/g, '_'); // remplacement des espaces par des underscores

    // Construction du nom du fichier
    const filename = `V${year}.${month}.${day}.${hour}${minute}__${cleanNomRelease}.sql`;

    return filename;
  };

  const findLastJSON = () => {
    // Filtrer les fichiers JSON
    const files = fs.readdirSync(root);
    const jsonFiles = files.filter(
      (file) =>
        path.extname(file).toLowerCase() === '.json' && file !== 'temp.json'
    );

    // Si aucun fichier JSON, sortir
    if (jsonFiles.length === 0) {
      return false;
    } else {
      let lastModifiedFile = jsonFiles[0];
      let lastModifiedTime;

      // Obtenir le dernier fichier JSON modifié
      jsonFiles.forEach((file) => {
        const filePath = path.join(root, file);
        const stat = fs.statSync(filePath);
        if (!lastModifiedTime || stat.mtime > lastModifiedTime) {
          lastModifiedTime = stat.mtime;
          lastModifiedFile = file;
        }
      });

      return lastModifiedFile;
    }
  };

  try {
    fs.mkdirSync(root, { recursive: true });
  } catch (e) {}

  const snapshotFile = root + '/' + datetime + '-snapshot.hcl';
  const lastSnapshotFile = findLastJSON();
  const flyway_schema_history = makeFlyway(now, nom_release);

  require('dotenv').config({
    path: `${params.dir.root}/docker/${SETUP}/.env`,
  });

  const uri = `jdbc:postgresql://host.docker.internal:${process.env.POSTGRES_DEV_PORT}/${process.env.POSTGRES_DB}`;

  const cmd = `docker run --rm -t -v ${root}:/output liquibase/liquibase --snapshot-format=json --url="${uri}" --username=postgres --password=${process.env.POSTGRES_PASSWORD} snapshot --outputFile=/output/${datetime}-snapshot.json`;
  const cmd_diff = `docker run --rm -t -v ${root}:/output -v ${root}/${lastSnapshotFile}:/liquibase/${lastSnapshotFile} liquibase/liquibase diff-changelog --reference-url="${uri}" --referenceUsername=postgres --referencePassword=${process.env.POSTGRES_PASSWORD} --url="offline:postgres?snapshot=${lastSnapshotFile}" --changelog-file=/output/changelog.xml`;
  const cmd_sql = `docker run --rm -t -v ${root}/changelog.xml:/liquibase/changelog.xml liquibase/liquibase --url="${uri}" --username=postgres --password=${process.env.POSTGRES_PASSWORD} --changeLogFile=changelog.xml updateSQL`;
  let spinner = ora('Generating snapshot... ').start();
  try {
    fs.unlinkSync(root + '/changelog.xml');
  } catch (e) {}
  exec(cmd_diff, (err, stdout, stderr) => {
    if (err) return spinner.fail('Taking snapshot... failed.');

    const xml = fs.readFileSync(root + '/changelog.xml');
    return xml2js.parseString(xml, (err, result) => {
      if (err) return spinner.fail('Taking snapshot... failed.');
      if (!result.databaseChangeLog.changeSet)
        return spinner.succeed('No changes detected.');
      if (result.databaseChangeLog.changeSet.length == 0)
        return spinner.succeed('No changes detected.');
      spinner.succeed('Taking snapshot... done.');
      spinner = ora('Generating Flyway migration... ').start();
      exec(cmd_sql, (err, stdout, stderr) => {
        const sqlRegex = /^(SET|CREATE|DELETE|INSERT|UPDATE|ALTER).*/gm;
        const matches = stdout.match(sqlRegex);
        const cleanedSQL = matches.join('\n');
        fs.writeFileSync(rootFlyway + '/' + flyway_schema_history, cleanedSQL);
        spinner.succeed('Generating Flyway migration... done.');
        spinner = ora('Creating snapshot...').start();
        exec(cmd, (err, stdout, stderr) => {
          if (err) return spinner.fail('Creating snapshot... failed.');
          spinner.succeed('Creating snapshot... done.');
        });
      });
    });
  });
};
