module.exports = async (args, params) => {

    const fs = require("fs").promises;
    const path = require("path");
    let route;
    const root = params.dir.root;
    const pages = path.join(root, "frontend", "app", "pages");
    const workspace = require(path.join(
        root,
        ".cadriciel",
        ".store",
        ".workspace.json"
    ));

    // Fonction pour générer un identifiant unique
    let keyCounter = 0;
    const generateKey = (parentKey) => `${parentKey}-${keyCounter++}`;

    // Fonction récursive pour parser le répertoire
    async function parseDirectory(dirPath, parentKey = "0", basePath = "") {
        try {
            const entries = await fs.readdir(dirPath, { withFileTypes: true });
            let p = path.join(basePath, path.basename(dirPath));
            const item = route.filter((x) => x.path == p.split("pages/")[1]);
            let isSecure = false;
            let node;
            if (item.length > 0) {
                if (item[0].canActivate) isSecure = true;
                p = p.substring(p.indexOf("pages") + 5, p.length);
                node = {
                    key: parentKey,
                    label: path.basename(dirPath),
                    data: {
                        name: path.basename(dirPath),
                        path: p,
                        secure: isSecure,
                        url: "https://" + workspace.url.app + "/#" + p,
                    },
                    icon: "pi pi-fw pi-folder",
                    children: [],
                };
            } else
                node = {
                    key: parentKey,
                    label: path.basename(dirPath),
                    data: { name: path.basename(dirPath) },
                    icon: "pi pi-fw pi-folder",
                    children: [],
                };

            const subDirs = entries.filter((entry) => entry.isDirectory());

            for (const dir of subDirs) {
                const fullPath = path.join(dirPath, dir.name);
                const childNode = await parseDirectory(
                    fullPath,
                    generateKey(parentKey),
                    path.join(basePath, path.basename(dirPath))
                );
                node.children.push(childNode);
            }

            // Supprimer children si vide
            if (node.children.length === 0) {
                delete node.children;
            }

            return node;
        } catch (error) {
            console.error(`Erreur lors du parsing de ${dirPath}:`, error);
            return null;
        }
    }

    function parseRoutesToValidJson(routesString) {
        try {
            // Étape 1 : Transformer la chaîne pour ajouter des guillemets autour des composants et guards
            let modifiedString = routesString
                .replace(/\s+/g, " ") // Normaliser les espaces
                .trim()
                // Ajouter des guillemets autour des noms de composants (ex. HomeComponent -> 'HomeComponent')
                .replace(/component: (\w+)/g, 'component: "$1"')
                // Transformer canActivate: [AuthGuard] en canActivate: ['AuthGuard']
                .replace(/canActivate: \[(\w+)\]/g, 'canActivate: ["$1"]');

            // Étape 2 : Évaluer la chaîne modifiée en objet JavaScript
            const routesArray = eval(`(${modifiedString})`);

            // Étape 3 : Retourner le JSON formaté
            return JSON.stringify(routesArray, null, 2);
        } catch (error) {
            console.error("Erreur lors du parsing des routes:", error);
            return null;
        }
    }

    // Fonction principale pour générer le JSON
    async function generateDirectoryTree(rootPath) {
        keyCounter = 0; // Réinitialiser le compteur
        const tree = await parseDirectory(rootPath);
        return JSON.stringify(tree, null, 2);
    }

    route = await fs.readFile(path.join(pages, "..", "routes.ts"), "utf-8");
    route = JSON.parse(
        parseRoutesToValidJson(
            route.substring(route.indexOf("["), route.lastIndexOf("]") + 1)
        )
    );
    const response = await generateDirectoryTree(pages);
    console.log(response);
};
