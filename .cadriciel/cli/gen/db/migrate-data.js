module.exports = async (args, params) => {
    const path = require("path");
    const fs = require("fs").promises;
    async function copyRecursive(src, dest) {
        await fs.mkdir(dest, { recursive: true }); // Crée le dossier destination s'il n'existe pas
        const entries = await fs.readdir(src, { withFileTypes: true });

        await Promise.all(
            entries.map(async (entry) => {
                const srcPath = path.join(src, entry.name);
                const destPath = path.join(dest, entry.name);

                if (entry.isDirectory()) {
                    await copyRecursive(srcPath, destPath); // Copie récursive pour les dossiers
                } else {
                    await fs.copyFile(srcPath, destPath); // Copie simple pour les fichiers
                }
            })
        );
    }

    const findMigrationDir = async (startPath) => {
        try {
            const files = await fs.readdir(startPath, { withFileTypes: true });
            for (const file of files) {
                const fullPath = path.join(startPath, file.name);
                if (file.isDirectory()) {
                    if (file.name === "migration") {
                        return fullPath;
                    }
                    const found = await findMigrationDir(fullPath);
                    if (found) return found;
                }
            }
            return null;
        } catch (err) {
            console.error(
                "Erreur lors de la recherche du répertoire migration:",
                err
            );
            return null;
        }
    };
    const root = path.join(params.dir.root, "backend");
    const migrationDir = await findMigrationDir(root);
    const persoDir = path.normalize(path.join(migrationDir, "..", args[1]));
    const dataDir = path.normalize(path.join(migrationDir, "..", args[0]));
    copyRecursive(persoDir, dataDir);
};
