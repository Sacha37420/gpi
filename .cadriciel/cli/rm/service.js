module.exports = (args, params) => {
  const fs = require('fs');
  const Path = require('path');
  const templates = require('../../lib/templates');
  const utils = require('../../lib/utils');

  // Supprime le slash initial s'il existe
  const arg = args[0].startsWith('/') ? args[0].slice(1) : args[0];
  const servicePath = Path.normalize(
    __dirname + '/../../../../frontend/app/services/' + arg + '.service.ts'
  );
  try {
    fs.unlinkSync(servicePath);
  } catch (e) {
    console.log("\nERREUR:\nLe service n'existe pas\n\n");
  }
};
