module.exports = async (args, params) => {
    const path = require("path");
    const fs = require("fs").promises;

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
    const dataDir = path.normalize(path.join(migrationDir, "..", args[0]));
    await fs.rm(dataDir, { recursive: true });
};
