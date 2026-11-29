const fs = require('fs').promises;
const path = require('path');
const { spawn } = require('child_process');
let VERSION=1;

module.exports = async (args, params) => {
    let pointer;
    try {
      pointer=require(path.join(params.dir.root, '.cadriciel', '.store', '.rls.json'));
    } catch (error) {
      pointer={ version:0 }
    }


    try {
        const info = require(path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'));
        let sql = await fs.readFile(path.join(params.dir.root, '.cadriciel', 'sql', 'create_admin.sql'), 'utf-8');

        // Remplace les variables dans le script SQL
        sql = sql.replace(/{{user}}/g, 'api_user_'+info.git.project.name);
        sql = sql.replace(/{{password}}/g, info.postgres.password);
        sql = sql.replace(/{{database}}/g, info.postgres.database);

        // Sauvegarde le script SQL temporaire
        const sqlFilePath = path.join(params.dir.root, '.cadriciel', '.store', 'create_admin_temp.sql');
        await fs.writeFile(sqlFilePath, sql, 'utf-8');

        // Préparation des paramètres PostgreSQL
        const { user, database, port } = info.postgres;
        const host = info.url.postgres; // URL du serveur PostgreSQL
        const password = info.postgres.password; // Mot de passe PostgreSQL

        // Exécution de la commande psql
        const psqlProcess = spawn('psql', [
            '-h', host,
            '-p', port,
            '-U', 'postgres',
            '-d', database,
            '-f', sqlFilePath
        ], {
            env: { ...process.env, PGPASSWORD: password }, 
            stdio: 'inherit' 
        });

        // Gérer la sortie du processus
        psqlProcess.on('exit', async(code) => {
            await fs.unlink(sqlFilePath);
            if (code === 0) {
                //console.log('✅ Script SQL exécuté avec succès !');
            } else {
                //console.error(`❌ Erreur lors de l'exécution de psql (code de sortie : ${code})`);
            }
        });

        // Gérer les erreurs éventuelles
        psqlProcess.on('error', (err) => {
            //console.error('❌ Erreur lors du lancement de psql :', err);
        });

    } catch (error) {
        //console.error('❌ Erreur dans le script :', error);
    }
    await fs.writeFile(path.join(params.dir.root, '.cadriciel', '.store', '.rls.json'),JSON.stringify({version:VERSION}));
    
    if (args[0] === 'rls') {
        const info = require(path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'));
        info.postgres.user = 'api_user_'+info.git.project.name;
   
        // Sauvegarde les modifications dans .workspace.json
        await fs.writeFile(
            path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'),
            JSON.stringify(info, null, 2)
        );
    }
    if (args[0]==='system') {
        const info = require(path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'));
        info.postgres.user = 'postgres';
   
        // Sauvegarde les modifications dans .workspace.json
        await fs.writeFile(
            path.join(params.dir.root, '.cadriciel', '.store', '.workspace.json'),
            JSON.stringify(info, null, 2)
        );
    }
    console.log(' ✅ Configuration de la base de données terminée');
};