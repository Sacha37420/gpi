module.exports = (args, params) => {
  require('dotenv').config();
  //  --configuration prod
  const fs = require('fs');
  const path = require('path');
  const { spawn } = require('child_process');

  const replaceEnvVars = (content) => {
    const regex = /\${([^}]+)}/g;
    return content.replace(regex, (match, p1) => {
      return process.env[p1] || match;
    });
  };

  const envsubst = (filePath) => {
    const data = fs.readFileSync(filePath, 'utf8');
    const updatedContent = replaceEnvVars(data);
    return updatedContent;
  };

  function executeNgBuild(directory) {
    const ngPath = path.join(directory, 'node_modules', '.bin', 'ng');

    const ngBuild = spawn(ngPath, ['build', '--configuration=ci'], {
      cwd: directory,
      stdio: 'inherit',
    });

    ngBuild.on('error', (error) => {
      console.error(`Error: ${error.message}`);
    });

    ngBuild.on('exit', (code) => {
      if (code !== 0) {
        console.error(`ng build exited with code ${code}`);
      } else {
        console.log('ng build completed successfully');
      }
    });
  }

  function removeDevDashboard() {
    // copy main.module.ts to frontend
    const tplMainmodulePath = path.join(
      params.dir.cadriciel,
      'templates',
      'angular-prod',
      'main.module.ts'
    );
    const destMainModulePath = path.join(
      params.dir.root,
      'frontend/layout/main.module.ts'
    );
    fs.copyFileSync(tplMainmodulePath, destMainModulePath);
    // copy shared module to frontend
    const tplSharedModulePath = path.join(
      params.dir.cadriciel,
      'templates',
      'angular-prod',
      'shared.module.ts'
    );
    const destSharedModulePath = path.join(
      params.dir.root,
      'frontend/layout/shared/shared.module.ts'
    );
    fs.copyFileSync(tplSharedModulePath, destSharedModulePath);
    // delete dev routes from app/menu.json
    const menuPath = path.join(params.dir.root, 'frontend/app/menu.json');
    const menu = JSON.parse(fs.readFileSync(menuPath, 'utf8'));
    const filteredArray = menu.filter((item) => item.label !== 'DEV');
    fs.writeFileSync(menuPath, JSON.stringify(filteredArray));
    fs.writeFileSync(__dirname + '/../../frontend/layout/api/dev.json', '{}');
  }

  if (!process.env.CI_ORION_URL) throw 'CI_ORION_URL is not set';
  if (!process.env.CI_DATABASE_NAME) throw 'CI_DATABASE_NAME is not set';
  if (!process.env.CI_DATABASE_PASSWORD)
    throw 'CI_DATABASE_PASSWORD is not set';
  if (!process.env.CI_DATABASE_USER) throw 'CI_DATABASE_USER is not set';
  if (!process.env.CI_DOMAIN) throw 'CI_DOMAIN is not set';
  if (!process.env.CI_ORION_REALM) throw 'CI_ORION_REALM is not set';
  if (!process.env.CI_ORION_URL) throw 'CI_ORION_URL is not set';
  if (!process.env.CI_PGADMIN_LOGIN) throw 'CI_PGADMIN_LOGIN is not set';
  if (!process.env.CI_PGADMIN_PASSWORD) throw 'CI_PGADMIN_PASSWORD is not set';

  const envFile = path.join(
    params.dir.root,
    'frontend',
    'environments',
    'environment.prod.ts'
  );

  const envCi = path.join(
    params.dir.root,
    'frontend',
    'environments',
    'environment.ci.ts'
  );

  const envFileContent = envsubst(envFile);
  fs.writeFileSync(envCi, envFileContent);
  console.log(envFileContent);

  removeDevDashboard();
  executeNgBuild(path.join(params.dir.root));
};
