const path = require('path');
const { execSync } = require('child_process');
const { spawn } = require('child_process');
const fs = require('fs');
const chokidar = require('chokidar');
const chalk = require('chalk-v2');

let childProcess;

execSync('node ' + path.join(__dirname, '..', '..', 'cli', 'start', 'update'), { encoding: 'utf-8' });

require('dotenv').config({ path: path.join(__dirname, '..', '..', '.store', '.env') });

var TYPE = '';
try {
    var RUN = fs.readFileSync(path.join(__dirname, '..', '..', '.store', '.run'), 'utf-8');
} catch (e) {
    var RUN = '-';
}

try {
    var SETUP = fs.readFileSync(path.join(__dirname, '..', '..', '.store', '.uuid'), 'utf-8');
} catch (e) {
    console.log(
        chalk.bold('  [ENV] ') +
        chalk.red(" Votre environnement n'est pas démarré.")
    );
    return process.exit(1);
}

try {
    var p = fs.readFileSync(path.join(__dirname, '..', '..', '.store', '.workspace.json'), 'utf8');
    TYPE = 'workspace';
} catch (e) {
    try {
        var p = fs.readFileSync(path.join(__dirname, '..', '..', '.store', '.docker.json'), 'utf8');
        TYPE = 'docker';
    } catch (e) {
        console.log(chalk.red("L'environnement n'est pas démarré."));
        process.exit(1);
    }
}

const params = JSON.parse(p);
if (!params.app?.port) params.app = { port: 4200 };

const runCommand = (command, args, options = {}) => {
    if (process.platform === "win32") {
        command += '.cmd';
    }

    return new Promise((resolve, reject) => {
        childProcess = spawn(command, args, {
            stdio: 'inherit',
            shell: process.platform === "win32",
            ...options,
        });

        childProcess.on('close', (code) => {
            if (code === 0) {
                resolve();
            } else {
                reject(`La commande a échoué avec le code de sortie ${code}`);
            }
        });
    });
};

try {
    // Frontend standalone dans le dossier frontend/
    const cwdPath = path.join(__dirname, '..', '..', '..', 'frontend');
    console.log('Frontend path:', cwdPath);

    // Vérifier que le dossier frontend existe
    if (!fs.existsSync(cwdPath)) {
        console.log(chalk.red(`Le dossier frontend n'existe pas: ${cwdPath}`));
        console.log(chalk.yellow('Assurez-vous que le template frontend a été correctement installé.'));
        process.exit(1);
    }

    // Lancer le script start (qui inclut le processor + ng serve)
    // Note: le script start dans package.json inclut déjà --host=0.0.0.0
    const ngServeArgs = [
        'run',
        'start',
    ];

    runCommand(
        '/home/workspace/.bun/bin/bun',
        ngServeArgs,
        { cwd: cwdPath }
    );
} catch (e) {
    console.error("Erreur lors de l'exécution de la commande :", e);
}

// Quand le parent reçoit un signal d'arrêt, on tue l'enfant
const cleanUp = () => {
    console.log('cleanup')
    if (childProcess) {
        childProcess.kill();
    }
};

process.on('SIGINT', cleanUp);
process.on('SIGTERM', cleanUp);
process.on('exit', cleanUp);
