module.exports = (args, params) => {
  const fs = require('fs');
  const Path = require('path');

  const templates = require('../lib/templates');
  // Supprime le slash initial s'il existe
  const arg = args[0].startsWith('/') ? args[0].slice(1) : args[0];
  const servicePath = Path.normalize(
    __dirname + '/../../../../frontend/app/services/' + arg + '.service.ts'
  );
  const page = arg.split('/');
  const name = page[page.length - 1];
  const nameUpper = name.charAt(0).toUpperCase() + name.slice(1);
  fs.writeFileSync(
    servicePath,
    templates.service({ name: name, nameUpperCase: nameUpper })
  );
};
