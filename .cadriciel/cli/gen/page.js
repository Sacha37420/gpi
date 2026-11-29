const fs = require("fs");
const path = require("path");
const https = require("https");
const { spawn } = require("child_process");

const defaultURL =
    "https://raw.githubusercontent.com/CEREMA/cadriciel/main/pages/";
const pagesRoot = path.join(process.cwd(), "frontend", "app", "pages");
const routingFilePath = path.join(
    process.cwd(),
    "frontend",
    "app",
    "routes.ts"
);
const appModulePath = path.join(
    process.cwd(),
    "frontend",
    "app",
    "app.module.ts"
);
const vendorJsonPath = path.join(process.cwd(), "vendor.json");
const angularJsonPath = path.join(process.cwd(), "frontend", "angular.json");
const packageJsonPath = path.join(process.cwd(), "frontend", "package.json");
const assetsDir = path.join(process.cwd(), "frontend/assets/vendor/");

try {
    fs.mkdirSync(assetsDir, { recursive: true });
} catch (e) {}

function changeRouteSecure(routePath, secure, filePath = routingFilePath) {
    // Lire le contenu du fichier
    let content = fs.readFileSync(filePath, "utf8");

    // Regex pour trouver la définition de la route spécifique
    const routeRegex = new RegExp(
        `\\{\\s*path:\\s*'${routePath}'[\\s\\S]*?\\}`,
        "g"
    );
    const routeMatch = content.match(routeRegex);

    if (!routeMatch) {
        console.error(`Route '${routePath}' non trouvée dans ${filePath}`);
        return;
    }

    let routeDefinition = routeMatch[0];

    // Vérifier si canActivate est déjà présent
    const hasCanActivate = routeDefinition.includes("canActivate: [AuthGuard]");

    if (secure && !hasCanActivate) {
        // Ajouter canActivate
        routeDefinition = routeDefinition.replace(
            /component:\s*\w+(Component)/,
            `$&,\n    canActivate: [AuthGuard]`
        );
    } else if (!secure && hasCanActivate) {
        // Supprimer canActivate
        routeDefinition = routeDefinition.replace(
            /,\s*canActivate:\s*\[AuthGuard\]/,
            ""
        );
    } else {
        console.log(`Aucune modification nécessaire pour '${routePath}'`);
        return;
    }

    // Remplacer l'ancienne définition par la nouvelle
    content = content.replace(routeRegex, routeDefinition);

    // Écrire le fichier modifié
    fs.writeFileSync(filePath, content, "utf8");
    console.log(`Route '${routePath}' mise à jour : secure = ${secure}`);
}

function normalizePath(inputPath) {
    return inputPath.replace(/\/+/g, "/");
}

function toPascalCase(str) {
    return str
        .replace(/[^a-zA-Z0-9]+(.)/g, (match, chr) => chr.toUpperCase())
        .replace(/^([a-z])/, (match) => match.toUpperCase());
}

function createRouteParser(filePath) {
    const parser = {
        filePath,
        imports: [],
        routes: [],

        readFile() {
            try {
                return fs.readFileSync(this.filePath, "utf8");
            } catch (err) {
                console.error("Erreur de lecture du fichier:", err);
                throw err;
            }
        },

        parseImports(content) {
            const importRegex = /import\s*{([^}]+)}\s*from\s*['"]([^'"]+)['"]/g;
            let match;
            while ((match = importRegex.exec(content)) !== null) {
                const importNames = match[1]
                    .split(",")
                    .map((name) => name.trim());
                const importPath = match[2];
                importNames.forEach((name) => {
                    this.imports.push({ name, path: importPath });
                });
            }
        },

        parseRoutes(content) {
            const routesRegex =
                /export\s+const\s+\w+\s*:\s*Routes\s*=\s*\[([\s\S]*?)\];/;
            const match = content.match(routesRegex);
            if (match) {
                const routesBlock = match[1];
                return this.parseRouteObjects(routesBlock);
            }
            return [];
        },

        parseRouteObjects(routesBlock) {
            const routes = [];
            let currentObject = "";
            let braceCount = 0;
            for (let i = 0; i < routesBlock.length; i++) {
                const char = routesBlock[i];
                if (char === "{") {
                    braceCount++;
                    if (braceCount === 1) {
                        currentObject = "{";
                        continue;
                    }
                }
                if (braceCount > 0) {
                    currentObject += char;
                }
                if (char === "}") {
                    braceCount--;
                    if (braceCount === 0) {
                        const route = this.parseRouteObject(currentObject);
                        if (route) routes.push(route);
                        currentObject = "";
                    }
                }
            }
            return routes;
        },

        parseRouteObject(routeStr) {
            const route = { path: "" };
            const pathMatch =
                routeStr.match(/path\s*:\s*['"]([^'"]*)['"]/) ||
                routeStr.match(/path\s*:\s*['"]['"]/);
            if (pathMatch) {
                route.path = pathMatch[1] || "";
            }
            const componentMatch = routeStr.match(/component\s*:\s*(\w+)/);
            if (componentMatch) {
                route.component = componentMatch[1];
            }
            const guardMatch = routeStr.match(
                /canActivate\s*:\s*\[([\s\S]*?)\]/
            );
            if (guardMatch) {
                route.canActivate = guardMatch[1]
                    .split(",")
                    .map((g) => g.trim());
            }
            const redirectMatch = routeStr.match(
                /redirectTo\s*:\s*['"]([^'"]+)['"]/
            );
            if (redirectMatch) {
                route.redirectTo = redirectMatch[1];
            }
            const pathMatchMatch = routeStr.match(
                /pathMatch\s*:\s*['"]([^'"]+)['"]/
            );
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
            const fltr = this.routes.filter((row) => row.path === route.path);
            if (fltr.length > 0) return;

            const pathSegments = route.path
                .split("/")
                .filter((segment) => segment.length > 0);
            const filename = pathSegments[pathSegments.length - 1];
            const name = toPascalCase(filename) + "Component";

            const newRoute = { path: "", ...route };
            this.routes.push(newRoute);

            const importPath = normalizePath(
                `./pages/${route.path}/${filename}.component`
            );
            this.imports.push({ name, path: importPath });
            this.save();
        },

        removeRoute(path) {
            this.routes = this.routes.filter((r) => r.path !== path);
            this.save();
        },

        updateRoute(path, newData) {
            const index = this.routes.findIndex((r) => r.path === path);
            if (index !== -1) {
                this.routes[index] = {
                    ...this.routes[index],
                    ...newData,
                    path:
                        newData.path !== undefined
                            ? newData.path
                            : this.routes[index].path,
                };
                this.save();
            }
        },

        generateContent() {
            const importsText = this.imports
                .map((imp) => `import { ${imp.name} } from '${imp.path}';`)
                .join("\n");
            const routesText = this.routes
                .map((route) => {
                    const props = [];
                    props.push(`path: '${route.path}'`);
                    if (route.component)
                        props.push(`component: ${route.component}`);
                    if (route.canActivate)
                        props.push(
                            `canActivate: [${route.canActivate.join(", ")}]`
                        );
                    if (route.redirectTo)
                        props.push(`redirectTo: '${route.redirectTo}'`);
                    if (route.pathMatch)
                        props.push(`pathMatch: '${route.pathMatch}'`);
                    return `  {\n    ${props.join(",\n    ")}\n  }`;
                })
                .join(",\n");
            return `${importsText}\n\nexport const AppRoutes: Routes = [\n${routesText}\n];`;
        },

        save() {
            try {
                const content = this.generateContent();
                fs.writeFileSync(this.filePath, content, "utf8");
                console.log("Routes mises à jour avec succès !");
            } catch (err) {
                console.error("Erreur lors de la sauvegarde:", err);
                throw err;
            }
        },
    };
    return parser.init();
}

function downloadFile(url, dest) {
    return new Promise((resolve, reject) => {
        console.log(`📥 Téléchargement de ${url}`);
        https
            .get(url, (res) => {
                if (res.statusCode !== 200) {
                    reject(
                        new Error(
                            `❌ Impossible de télécharger ${url}. Code HTTP: ${res.statusCode}`
                        )
                    );
                    return;
                }
                const file = fs.createWriteStream(dest);
                res.pipe(file);
                file.on("finish", () => {
                    file.close();
                    console.log(`✅ Téléchargé : ${dest}`);
                    resolve();
                });
            })
            .on("error", (err) => {
                reject(
                    new Error(
                        `❌ Erreur lors du téléchargement : ${err.message}`
                    )
                );
            });
    });
}

function updatePackageJson(imports) {
    if (!fs.existsSync(packageJsonPath)) {
        console.error("[ERREUR] package.json introuvable");
        return;
    }
    let pkg = JSON.parse(fs.readFileSync(packageJsonPath, "utf8"));
    let modified = false;
    pkg.dependencies = pkg.dependencies || {};
    imports.forEach((dep) => {
        if (!pkg.dependencies[dep]) {
            pkg.dependencies[dep] = "";
            modified = true;
        }
    });
    if (modified) {
        fs.writeFileSync(packageJsonPath, JSON.stringify(pkg, null, 4), "utf8");
        console.log(
            "📦 package.json mis à jour avec les nouvelles dépendances."
        );
        spawn("bun", ["install"], { stdio: "inherit", shell: true });
    } else {
        console.log("✅ Aucune nouvelle dépendance à ajouter.");
    }
}

function updateAngularJson(styles, assets) {
    if (!fs.existsSync(angularJsonPath)) {
        console.error("[ERREUR] angular.json introuvable");
        return;
    }
    let angularJson = JSON.parse(fs.readFileSync(angularJsonPath, "utf8"));
    let modified = false;
    let stylesArray =
        angularJson.projects?.[Object.keys(angularJson.projects)[0]]?.architect
            ?.build?.options?.styles;
    let assetsArray =
        angularJson.projects?.[Object.keys(angularJson.projects)[0]]?.architect
            ?.build?.options?.assets;

    if (!stylesArray || !assetsArray) {
        console.error(
            "[ERREUR] Problème avec angular.json (styles ou assets non trouvés)"
        );
        return;
    }
    styles.forEach((style) => {
        if (!stylesArray.includes(style)) {
            stylesArray.push(style);
            modified = true;
        }
    });
    assets.forEach((asset) => {
        const assetDest = path.join(assetsDir, path.basename(asset));
        if (!assetsArray.includes("frontend/assets/vendor/")) {
            assetsArray.push("frontend/assets/vendor/");
        }
        if (!fs.existsSync(assetDest)) {
            fs.copyFileSync(asset, assetDest);
            console.log(`📁 Copié : ${asset} → ${assetDest}`);
        }
    });
    if (modified) {
        fs.writeFileSync(
            angularJsonPath,
            JSON.stringify(angularJson, null, 4),
            "utf8"
        );
        console.log(
            "🎨 angular.json mis à jour avec les nouveaux styles et assets."
        );
    }
}

module.exports = async (args, params) => {
    if (!args || !args[0]) {
        console.error(
            "ERREUR: il faut préciser un chemin, par ex: demospring/toto/titi"
        );
        return;
    }

    const rawArg = args[0];

    if (rawArg == "switch") {
        console.log(args[1]);
        if (args[2] == "--secure=true") {
            changeRouteSecure(args[1], true);
        } else changeRouteSecure(args[1], false);
        return;
    }

    let templateName = args[1] || "blank";
    if (templateName.indexOf("--") > -1) {
        templateName = args[2];
    }
    if (!templateName) templateName = "blank";
    const segments = rawArg.split("/");
    const componentName = segments[segments.length - 1];
    const folderPath = segments.slice(0, -1).join("/");
    const fullFolderPath = path.join(pagesRoot, folderPath, componentName);
    const pascalName = toPascalCase(componentName);

    fs.mkdirSync(fullFolderPath, { recursive: true });

    async function updateRoutes() {
        if (!fs.existsSync(routingFilePath)) {
            console.error("[ERREUR] routes.ts introuvable");
            return;
        }
        const router = createRouteParser(routingFilePath);
        const name = rawArg.substring(rawArg.lastIndexOf("/") + 1);
        const routeConfig = {
            path: rawArg,
            component: toPascalCase(name) + "Component",
        };
        if (args.includes("--secure")) {
            routeConfig.canActivate = ["AuthGuard"];
        }
        router.addRoute(routeConfig);
        router.save();

        // Forcer la recompilation en touchant app.module.ts
        if (fs.existsSync(appModulePath)) {
            fs.utimesSync(appModulePath, new Date(), new Date());
            console.log("> Recompilation forcée via app.module.ts");
        }
    }

    function updateMenu() {
        const menuFile = path.join(
            params.dir.root,
            "frontend",
            "app",
            "menu.json"
        );
        const mnu = require(menuFile);
        const ndx = mnu.findIndex((row) => row.label == "Pages");
        let name = rawArg.substring(rawArg.lastIndexOf("/") + 1);
        const vfx = mnu[ndx].items.filter((row) => row.label == name);
        if (vfx.length > 0) return;
        if (name.startsWith("/")) name = name.substring(1);
        mnu[ndx].items.push({
            label: name,
            icon: "pi pi-bookmark",
            routerLink: ["/" + rawArg],
        });
        fs.writeFileSync(menuFile, JSON.stringify(mnu, null, 4));
    }

    if (templateName) {
        const templateBaseUrl = `${defaultURL}${templateName}/`;
        const filesToDownload = [
            "machina.component.ts",
            "machina.component.html",
            "machina.component.scss",
        ];

        // Télécharger tous les fichiers en parallèle
        await Promise.all(
            filesToDownload.map((file) => {
                const srcUrl = `${templateBaseUrl}${file}`;
                const destFile = path.join(
                    fullFolderPath,
                    file.replace("machina", componentName)
                );
                return downloadFile(srcUrl, destFile).then(() => {
                    let content = fs.readFileSync(destFile, "utf8");
                    content = content
                        .replace(/MachinaComponent/g, `${pascalName}Component`)
                        .replace(/machina/g, `${componentName}`);
                    fs.writeFileSync(destFile, content, "utf8");
                });
            })
        );

        const templateJsonUrl = `${defaultURL}${templateName}.json`;
        const templateJsonPath = path.join(
            fullFolderPath,
            `${templateName}.json`
        );
        await downloadFile(templateJsonUrl, templateJsonPath).then(() => {
            let tpl;
            try {
                tpl = JSON.parse(fs.readFileSync(templateJsonPath, "utf8"));
            } catch (e) {
                tpl = { imports: [], styles: [], assets: [] };
            }
            updatePackageJson(tpl.imports);
            updateAngularJson(tpl.styles, tpl.assets);
            fs.unlinkSync(templateJsonPath);
        });
    }

    await updateRoutes();
    updateMenu();
    console.log("✅ Page créée avec succès !");
};
