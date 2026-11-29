module.exports = (args, params) => {
  const fs = require('fs');
  const Path = require('path');
  const templates = require('../../lib/templates');
  const utils = require('../../lib/utils');
  // Supprime le slash initial s'il existe
  const arg = args[0].startsWith('/') ? args[0].slice(1) : args[0];

  try {
    var routes = require(__dirname + '/../../../../shared/routes/root.json');
  } catch (e) {
    var routes = ['root'];
    mkdir(__dirname + '/../../../../shared/routes');
  }

  if (routes.indexOf(arg) == -1)
    return console.log("\nERREUR:\nLa page n'existe pas\n\n");

  const ndx = routes.indexOf(arg);
  const pagePath = Path.normalize(
    __dirname + '/../../../../frontend/app/pages/' + routes[ndx]
  );
  // supprimer le répertoire

  fs.rmSync(pagePath, { recursive: true });

  const routePath = Path.normalize(
    __dirname + '/../../../../frontend/app/pages/pages-routing.module.ts'
  );

  routes.splice(ndx, 1);

  var path = utils.pathsToJson(routes);
  utils.modifyRoutes(path.routes);

  const ts = templates.route({ imports: path.imports, routes: path.routes });

  fs.writeFileSync(
    __dirname + '/../../../../shared/routes/root.json',
    JSON.stringify(routes)
  );

  fs.writeFileSync(routePath, ts);
  // menu
  const menuPath = Path.normalize(
    __dirname + '/../../../../frontend/app/menu.json'
  );
  var menu = require(menuPath);
  var pos = -1;
  for (let i = 0; i < menu.length; i++) {
    var mnu = menu[i].items;
    for (let j = 0; j < mnu.length; j++) {
      if (mnu[j].routerLink[0].indexOf('/pages/' + arg) > -1) {
        mnu.splice(j, 1);
        break;
      }
    }
    menu[i].items = mnu;
  }
  fs.writeFileSync(menuPath, JSON.stringify(menu, null, 4));
};
