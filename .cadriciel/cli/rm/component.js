module.exports = (args, params) => {
  const fs = require('fs');
  const Path = require('path');

  // Supprime le slash initial s'il existe
  const arg = args[0].startsWith('/') ? args[0].slice(1) : args[0];
  const servicePath = Path.normalize(
    __dirname + '/../../../../frontend/app/components/' + arg
  );
  try {
    fs.rmSync(servicePath, { recursive: true });
  } catch (e) {
    console.log(e);
    console.log("\nERREUR:\nLe composant n'existe pas\n\n");
  }
};
