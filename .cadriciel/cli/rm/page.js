const fs = require('fs');
const path = require('path');

/**
 * Convertit une chaîne en PascalCase
 * Ex: "hello-world" => "HelloWorld"
 * @param {string} str - Chaîne à convertir
 * @returns {string} - Chaîne en PascalCase
 */
function toPascalCase(str) {
  return str
    .replace(/[^a-zA-Z0-9]+(.)/g, (match, chr) => chr.toUpperCase())
    .replace(/^([a-z])/, (match) => match.toUpperCase());
}

/**
 * Supprime récursivement un dossier et son contenu
 * @param {string} folderPath - Chemin du dossier à supprimer
 */
function deleteFolderRecursive(folderPath) {
  if (fs.existsSync(folderPath)) {
    fs.readdirSync(folderPath).forEach((file) => {
      const fullPath = path.join(folderPath, file);
      if (fs.lstatSync(fullPath).isDirectory()) {
        deleteFolderRecursive(fullPath);
      } else {
        fs.unlinkSync(fullPath);
      }
    });
    fs.rmdirSync(folderPath);
  }
}

function createRouteParser(filePath) {
  const parser = {
      filePath,
      imports: [],
      routes: [],

      readFile() {
          try {
              return fs.readFileSync(this.filePath, 'utf8');
          } catch (err) {
              console.error('Erreur de lecture du fichier:', err);
              throw err;
          }
      },

      parseImports(content) {
          const importRegex = /import\s*{([^}]+)}\s*from\s*['"]([^'"]+)['"]/g;
          let match;

          while ((match = importRegex.exec(content)) !== null) {
              const importNames = match[1].split(',').map(name => name.trim());
              const importPath = match[2];

              importNames.forEach(name => {
                  this.imports.push({
                      name,
                      path: importPath
                  });
              });
          }
      },

      parseRoutes(content) {
          const routesRegex = /export\s+const\s+\w+\s*:\s*Routes\s*=\s*\[([\s\S]*?)\];/;
          const match = content.match(routesRegex);

          if (match) {
              const routesBlock = match[1];
              return this.parseRouteObjects(routesBlock);
          }
          return [];
      },

      parseRouteObjects(routesBlock) {
          const routes = [];
          let currentObject = '';
          let braceCount = 0;

          for (let i = 0; i < routesBlock.length; i++) {
              const char = routesBlock[i];

              if (char === '{') {
                  braceCount++;
                  if (braceCount === 1) {
                      currentObject = '{';
                      continue;
                  }
              }

              if (braceCount > 0) {
                  currentObject += char;
              }

              if (char === '}') {
                  braceCount--;
                  if (braceCount === 0) {
                      const route = this.parseRouteObject(currentObject);
                      if (route) routes.push(route);
                      currentObject = '';
                  }
              }
          }

          return routes;
      },

      parseRouteObject(routeStr) {
          const route = { path: '' }; // Initialize with empty path by default

          // Parse path - maintenant gère explicitement le cas path: ''
          const pathMatch = routeStr.match(/path\s*:\s*['"]([^'"]*)['"]/) || routeStr.match(/path\s*:\s*['"]['"]/) ;
          if (pathMatch) {
              route.path = pathMatch[1] || ''; // Si path[1] est undefined, utilise une chaîne vide
          }

          // Parse component
          const componentMatch = routeStr.match(/component\s*:\s*(\w+)/);
          if (componentMatch) {
              route.component = componentMatch[1];
          }

          // Parse canActivate
          const guardMatch = routeStr.match(/canActivate\s*:\s*\[([\s\S]*?)\]/);
          if (guardMatch) {
              route.canActivate = guardMatch[1].split(',').map(g => g.trim());
          }

          // Parse redirectTo
          const redirectMatch = routeStr.match(/redirectTo\s*:\s*['"]([^'"]+)['"]/);
          if (redirectMatch) {
              route.redirectTo = redirectMatch[1];
          }

          // Parse pathMatch
          const pathMatchMatch = routeStr.match(/pathMatch\s*:\s*['"]([^'"]+)['"]/);
          if (pathMatchMatch) {
              route.pathMatch = pathMatchMatch[1];
          }

          return route;
      },

      init() {
          const content = this.readFile();
          this.parseImports(content);
          this.routes = this.parseRoutes(content);
          return this;
      },

      addRoute(route) {
          // S'assurer que path existe, même s'il est vide
          const newRoute = {
              path: '',
              ...route
          };
          this.routes.push(newRoute);
          this.save();
      },

      removeRoute(path) {
          this.routes = this.routes.filter(r => r.path !== path);
          this.save();
      },

      updateRoute(path, newData) {
          const index = this.routes.findIndex(r => r.path === path);
          if (index !== -1) {
              // Conserver le path existant si non spécifié dans newData
              this.routes[index] = {
                  ...this.routes[index],
                  ...newData,
                  path: newData.path !== undefined ? newData.path : this.routes[index].path
              };
              this.save();
          }
      },

      generateContent() {
          // Generate imports
          const importsText = this.imports
              .map(imp => `import { ${imp.name} } from '${imp.path}';`)
              .join('\n');

          // Generate routes
          const routesText = this.routes.map(route => {
              const props = [];
              // Toujours inclure le path, même s'il est vide
              props.push(`path: '${route.path}'`);
              if (route.component) props.push(`component: ${route.component}`);
              if (route.canActivate) props.push(`canActivate: [${route.canActivate.join(', ')}]`);
              if (route.redirectTo) props.push(`redirectTo: '${route.redirectTo}'`);
              if (route.pathMatch) props.push(`pathMatch: '${route.pathMatch}'`);

              return `  {\n    ${props.join(',\n    ')}\n  }`;
          }).join(',\n');

          return `${importsText}\n\nexport const AppRoutes: Routes = [\n${routesText}\n];`;
      },

      save() {
          try {
              const content = this.generateContent();
              fs.writeFileSync(this.filePath, content, 'utf8');
              console.log('Routes mises à jour avec succès !');
          } catch (err) {
              console.error('Erreur lors de la sauvegarde:', err);
              throw err;
          }
      }
  };

  return parser.init();
}

/**
 * Liste récursivement tous les fichiers "*.component.ts" à partir d'un répertoire donné.
 * @param {string} startDir - Chemin du répertoire de départ
 * @returns {string[]} - Tableau des chemins complets vers chaque fichier ".component.ts"
 */
function listAllComponentTsFiles(startDir) {
  const results = [];

  function exploreDirectory(dir) {
    const entries = fs.readdirSync(dir);
    entries.forEach((entry) => {
      const fullPath = path.join(dir, entry);
      const stats = fs.statSync(fullPath);

      if (stats.isDirectory()) {
        exploreDirectory(fullPath);
      } else if (stats.isFile() && entry.endsWith('.component.ts')) {
        results.push(fullPath);
      }
    });
  }

  exploreDirectory(startDir);
  return results;
}

module.exports = (args, params) => {
  if (!args || !args[0]) {
    console.error('ERREUR: il faut préciser un chemin, par ex: demo/toto/titi');
    return;
  }

  // Récupération des arguments
  const rawArg = args[0];
  const segments = rawArg.split('/');
  const componentName = segments[segments.length - 1];
  const folderPath = segments.slice(0, -1).join('/');
  const pagesRoot = path.join(params.dir.root, 'frontend', 'app', 'pages');
  const fullFolderPath = path.join(pagesRoot, folderPath, componentName);

  console.log('--- Suppression du composant Angular ---');
  console.log('> Chemin relatif :', rawArg);
  console.log('> Chemin complet :', fullFolderPath);



  // 1) Suppression du dossier contenant le composant
  if (fs.existsSync(fullFolderPath)) {
    deleteFolderRecursive(fullFolderPath);
    console.log('> Dossier supprimé :', fullFolderPath);
  } else {
    console.log('> Le dossier n’existe pas, rien à supprimer.');
  }

  // 2) Mise à jour du fichier de routing

  const routingFilePath = path.join(params.dir.root, 'frontend', 'app', 'routes.ts');
if (!fs.existsSync(routingFilePath)) {
  console.error('[ERREUR] Fichier route introuvable :', routingFilePath);
  return;
}

const router = createRouteParser(routingFilePath);
const component = toPascalCase(componentName) + 'Component';
const routePath = rawArg;

// Suppression de l'import
const importIndex = router.imports.findIndex((row) => row.name === component);
if (importIndex !== -1) {
  router.imports.splice(importIndex, 1);
  console.log(`> Import supprimé : ${component}`);
}

// Approche plus robuste pour la suppression de route
// Recherche de la route par composant et/ou par chemin
let routeFound = false;

// Option 1: Recherche par chemin exact
const routeIndexByPath = router.routes.findIndex(r => r.path === routePath);
if (routeIndexByPath !== -1) {
  router.routes.splice(routeIndexByPath, 1);
  routeFound = true;
  console.log(`> Route supprimée par chemin : ${routePath}`);
}
// Option 2: Recherche par composant
else {
  const routeIndexByComponent = router.routes.findIndex(r => r.component === component);
  if (routeIndexByComponent !== -1) {
    const routeInfo = router.routes[routeIndexByComponent];
    router.routes.splice(routeIndexByComponent, 1);
    routeFound = true;
    console.log(`> Route supprimée par composant : ${routeInfo.path} (${component})`);
  }
}

if (!routeFound) {
  console.log(`> Aucune route trouvée pour le chemin '${routePath}' ou le composant '${component}'`);
  console.log('> Routes existantes :', router.routes.map(r => ({ path: r.path, component: r.component })));
}

// Sauvegarde des modifications
router.save();

  // 4) Suppression du menu
  const menuPath = path.join(params.dir.root, 'frontend', 'app', 'menu.json');

  if (fs.existsSync(menuPath)) {
    let menu = require(menuPath);
    let modified = false;

    for (let i = 0; i < menu.length; i++) {
      if (menu[i].label === 'Pages') {
        // Filtrer les éléments en enlevant l'entrée qui correspond au composant
        const initialLength = menu[i].items.length;
        menu[i].items = menu[i].items.filter(item => item.label !== componentName);
        if (menu[i].items.length !== initialLength) {
          modified = true;
        }
      }
    }

    if (modified) {
      fs.writeFileSync(menuPath, JSON.stringify(menu, null, 4), 'utf8');
      console.log('> Entrée supprimée du menu.json.');
    } else {
      console.log('> Aucune entrée correspondante trouvée dans menu.json.');
    }
  } else {
    console.error('[ERREUR] Fichier menu.json introuvable :', menuPath);
  }

  console.log('--- Composant supprimé avec succès ! ---');
};
