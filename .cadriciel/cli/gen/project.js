module.exports = (args, params) => {
  if (args[0] == 'update') {
    const hb = require('handlebars');
    const fs = require('fs');
    const xml2js = require('xml2js');
    const path = require('path');
    const ora = require('ora');
    const prompts = require('prompts');
    const dir = __dirname + '/../../../../backend';
    const data_dir = fs.readdirSync(dir);
    const Jimp = require('jimp');
    const commondir = 'main/java/fr/cerema/dsi';
    const commondot = commondir.replace(/\//g, '.').split('main.java.')[1];
    const capitalizeFirstLetter = (str) => {
      if (!str || typeof str !== 'string') {
        return '';
      }
      return str.charAt(0).toUpperCase() + str.slice(1);
    };
    let data = data_dir.find((item) => item.includes('-data'));
    const schema = data.split('-data')[0];
    const presentation_dir = path.resolve(
      `${__dirname}/../../../../backend/${schema}-presentation/src/${commondir}/${schema}/`
    );
    const configSwagger = fs.readFileSync(
      __dirname + '/../../templates/java/config.java',
      'utf-8'
    );

    const restartIt = async () => {
      const response = await prompts({
        type: 'confirm',
        name: 'value',
        message: 'Redémarrage du service Backend ?',
      });

      if (response.value) {
        console.log(' ');
        const spinner = ora('Redémarrage du service Backend').start();
        const { exec } = require('child_process');
        exec(
          'node ' + __dirname + '/../../restart api',
          (err, stdout, stderr) => {
            if (err) {
              console.error(err);
              return;
            }
            spinner.succeed('Service Backend redémarré !');
          }
        );
      }
    };

    const updateRoles = (cb) => {
      const spinner = ora('Mise à jour des rôles').start();
      const roles = require('../../../policies/ui.policy.json');
      const springroles = fs.readFileSync(
        `${__dirname}/../../../../backend/${schema}-transverse/src/${commondir}/${schema}/enums/Role.java`,
        'utf-8'
      );
      let springrolesConfig = [
        `package ${commondot}.${schema}.enums;
/**
 * Les rôles possibles de l'application
 */
public enum Role {`,
      ];

      const rolesPath = path.resolve(
        `${__dirname}/../../../../policies/roles.json`
      );
      const rolesData = fs.readFileSync(rolesPath, 'utf-8');
      const rolesDataJson = JSON.parse(rolesData);
      for (let j = 0; j < rolesDataJson.length; j++) {
        springrolesConfig.push('  ' + rolesDataJson[j] + ',');
      }
      springrolesConfig.push(`};`);
      fs.writeFileSync(
        `${__dirname}/../../../../backend/${schema}-transverse/src/${commondir}/${schema}/enums/Role.java`,
        springrolesConfig.join('\n')
      );
      const newRoles = rolesDataJson;
      fs.writeFileSync(rolesPath, JSON.stringify(newRoles, null, 2));
      spinner.succeed('Rôles mis à jour !');
      cb();
    };

    async function createBanner(imagePath, titleText, cb) {
      fs.copyFileSync(
        imagePath,
        __dirname + '/../../../../frontend/assets/images/logo.png'
      );
      const spinner = ora('Création de la bannière').start();
      const [image, fontWhite, fontBlack] = await Promise.all([
        Jimp.read(imagePath),
        Jimp.loadFont(Jimp.FONT_SANS_128_WHITE), // Police blanche de taille 128
        Jimp.loadFont(Jimp.FONT_SANS_128_BLACK), // Police noire de taille 128
      ]);

      const bannerWidth = 1000;
      const bannerHeight = 192;

      image.resize(Jimp.AUTO, bannerHeight);
      const banner = new Jimp(bannerWidth, bannerHeight, 0x00000000); // 0x00000000 est transparent
      banner.composite(image, 0, 0);
      const textWidth = bannerWidth - image.bitmap.width;
      const spacing = 30;
      banner.print(
        fontBlack,
        image.bitmap.width + spacing + 2,
        bannerHeight / 2 -
          Jimp.measureTextHeight(fontBlack, titleText, textWidth) / 2 +
          2,
        {
          text: titleText,
          alignmentX: Jimp.HORIZONTAL_ALIGN_LEFT,
          alignmentY: Jimp.VERTICAL_ALIGN_MIDDLE,
          width: textWidth - spacing,
        }
      );
      banner.print(
        fontBlack,
        image.bitmap.width + spacing + 2,
        bannerHeight / 2 -
          Jimp.measureTextHeight(fontBlack, titleText, textWidth) / 2 +
          3,
        {
          text: titleText,
          alignmentX: Jimp.HORIZONTAL_ALIGN_LEFT,
          alignmentY: Jimp.VERTICAL_ALIGN_MIDDLE,
          width: textWidth - spacing,
        }
      );

      banner.print(
        fontWhite,
        image.bitmap.width + spacing,
        bannerHeight / 2 -
          Jimp.measureTextHeight(fontWhite, titleText, textWidth) / 2,
        {
          text: titleText,
          alignmentX: Jimp.HORIZONTAL_ALIGN_LEFT,
          alignmentY: Jimp.VERTICAL_ALIGN_MIDDLE,
          width: textWidth - spacing,
        }
      );
      fs.copyFileSync(
        __dirname + '/../../../../logo.png',
        __dirname + '/../../../../frontend/assets/images/logo_title.png'
      );
      banner.write(
        __dirname + '/../../../../frontend/assets/images/logo_title.png',
        (err) => {
          if (err) throw err;
          spinner.succeed('Bannière créée !');
          cb();
        }
      );
    }
    const config_swagger_filename =
      presentation_dir + '/config/WebConfiguration.java';
    const ConfigSwagger = hb.compile(configSwagger);
    const pkg = require('../../../package.json');
    const namespace = commondot + '.' + schema;
    const packageName = pkg.name;
    const packageDescription = pkg.description;
    const packageVersion = pkg.version;
    createBanner(
      __dirname + '/../../../../logo.png',
      capitalizeFirstLetter(schema),
      () => {
        const spinner = ora(
          'Création du fichier de configuration Swagger'
        ).start();
        fs.writeFileSync(
          config_swagger_filename,
          ConfigSwagger({
            namespace,
            packageName,
            packageDescription,
            packageVersion,
          })
        );
        spinner.succeed('Fichier de configuration Swagger créé !');
        const spin = ora('Synchronisation du pom.xml').start();
        fs.readFile(
          __dirname + '/../../../../backend/pom.xml',
          'utf8',
          (err, xmlData) => {
            if (err) throw err;

            xml2js.parseString(xmlData, async (err, result) => {
              if (err) throw err;

              result.project.artifactId[0] = packageName;
              result.project.version[0] = packageVersion;
              if (!result.project.description) {
                result.project.description = [];
              }
              result.project.description[0] = packageDescription;

              const builder = new xml2js.Builder();
              const updatedXml = builder.buildObject(result);

              fs.writeFileSync(
                __dirname + '/../../../../backend/pom.xml',
                updatedXml
              );
              spin.succeed('pom.xml synchronisé !');
              updateRoles(async () => {
                console.log(' ');
                await restartIt();
              });
            });
          }
        );
      }
    );
  }
};
