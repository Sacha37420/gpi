module.exports = (args, params) => {
  const fs = require('fs');
  const Path = require('path');

  const templates = require('../lib/templates');

  const mkdir = (path) => {
    if (!fs.existsSync(path)) fs.mkdirSync(path, { recursive: true });
  };

  // Supprime le slash initial s'il existe
  let arg = args[0].startsWith('/') ? args[0].slice(1) : args[0];
  arg = arg.split('/')[0];

  const pagePath = Path.normalize(
    __dirname + '/../../../../frontend/app/components/' + arg
  );
  const page = arg.split('/');
  const name = page[page.length - 1];
  const nameUpper = name.charAt(0).toUpperCase() + name.slice(1);

  mkdir(pagePath);

  fs.writeFileSync(
    pagePath + '/' + name + '.component.html',
    templates.cxHTML({ name: name, nameUpperCase: nameUpper })
  );
  fs.writeFileSync(
    pagePath + '/' + name + '.component.ts',
    templates.cxTS({ name: name, nameUpperCase: nameUpper })
  );
  fs.writeFileSync(
    pagePath + '/' + name + '.component.scss',
    templates.cxCSS({ name: name, nameUpperCase: nameUpper })
  );
};
