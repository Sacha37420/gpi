const { getPort } = require('get-port-please');

const findFreePorts = async (count) => {
  // Fonction pour trouver une liste de ports disponibles
  const getRandomPortInRange = async () => {
    const randomPort = Math.floor(Math.random() * (65535 - 49152 + 1)) + 49152;
    try {
      const port = await getPort({ port: randomPort });
      return port;
    } catch (error) {
      // Si le port spécifique n'est pas disponible, getPort essaiera d'en trouver un autre libre
      console.error(error);
      return null;
    }
  };
  const ports = new Set();

  while (ports.size < count) {
    const port = await getRandomPortInRange();
    if (port) {
      ports.add(port);
    }
  }

  return Array.from(ports);
};

const findBackFrontPorts = async (portOne, portTwo, portThree) => {
  const findClosestPort = async (preferredPort, excludePorts = []) => {
    let port = preferredPort;
    while (true) {
      try {
        // Si le port est dans la liste des exclus, sautez-le
        if (excludePorts.includes(port)) {
          port++;
          continue;
        }

        const availablePort = await getPort({ port });
        // Si le port est disponible ou nous avons commencé à vérifier un port différent
        if (!excludePorts.includes(availablePort)) {
          return availablePort;
        }
        port++;
      } catch (error) {
        console.error('Error finding a close port:', error);
        break;
      }
    }
    throw new Error('No ports available');
  };

  // Trouver un premier port
  const firstPort = await findClosestPort(portOne);
  // Trouver un second port, en excluant le premier
  let secondPort = await findClosestPort(portTwo, [firstPort]);
  // Trouver un troisième port, en excluant les deux premiers
  let thirdPort = await findClosestPort(portThree, [firstPort, secondPort]);

  return [firstPort, secondPort, thirdPort];
};

module.exports = { findFreePorts, findBackFrontPorts };
