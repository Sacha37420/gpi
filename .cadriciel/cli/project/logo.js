module.exports = async (args, params) => {
  const Jimp = require('jimp');
  const fs = require('fs');
  const path = require('path');
  const ora = require('ora');

  const capitalizeFirstLetter = (str) => {
    if (!str || typeof str !== 'string') {
      return '';
    }
    return str.charAt(0).toUpperCase() + str.slice(1);
  };

  const dir = __dirname + '/../../../../backend';
  const data_dir = fs.readdirSync(dir);
  let data = data_dir.find((item) => item.includes('-data'));
  const schema = data.split('-data')[0];
  const logoPath = path.resolve(__dirname, '../../../../logo.png');
  const bannerPath = path.resolve(__dirname, '../../../../banner.png');

  fs.copyFileSync(
    logoPath,
    __dirname + '/../../../../frontend/assets/images/logo.png'
  );

  async function createBanner(imagePath, titleText, cb) {
    const spinner = ora('Génération de la bannière & logo...').start();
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
        spinner.succeed('Bannière et logo générés avec succès !');
        cb();
      }
    );
  }

  try {
    fs.copyFileSync(
      bannerPath,
      __dirname + '/../../../../frontend/assets/images/logo_title.png'
    );
  } catch (e) {
    await createBanner(
      __dirname + '/../../../../logo.png',
      capitalizeFirstLetter(schema),
      () => {}
    );
  }
};

console.log('👍 Le logo et la bannière ont été mis à jour avec succès !');
