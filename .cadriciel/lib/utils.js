const modifyRoutes = (routes) => {
  routes.forEach((route) => {
    if (route.children) {
      // Move the component into children with empty path
      route.children.unshift({
        path: '',
        component: route.component,
      });
      delete route.component;

      // Recursively modify the child routes
      modifyRoutes(route.children);
    }
  });
};

const pathsToJson = (paths) => {
  const routes = [];
  const imports = [];

  paths.forEach((path) => {
    const parts = path.split('/').filter(Boolean); // removes empty strings
    let currentRoute = routes;

    parts.forEach((part, index) => {
      // Check if the part is 'root'
      let componentPathPart = part;
      if (part === 'root') {
        part = ''; // Change 'root' to empty string
      }

      let existingRoute = currentRoute.find((route) => route.path === part);

      if (!existingRoute) {
        existingRoute = { path: part };
        currentRoute.push(existingRoute);
      }

      if (index === parts.length - 1) {
        existingRoute.component =
          componentPathPart.charAt(0).toUpperCase() +
          componentPathPart.slice(1) +
          'Component';
        const componentName = existingRoute.component;

        if (!imports.find((imp) => imp.name === componentName)) {
          // Generate the correct import path
          const importPath =
            './' +
            (path + '/' + componentPathPart + '.component').replace(/^\//, '');
          imports.push({
            name: componentName,
            path: importPath,
          });
        }
      }

      if (index !== parts.length - 1) {
        if (!existingRoute.children) {
          existingRoute.children = [];
        }
        currentRoute = existingRoute.children;
      }
    });
  });

  return {
    imports: imports,
    routes: routes,
  };
};

const testServices = async (services) => {
  const Listr = require('listr');
  const net = require('net');
  const http = require('http');
  const https = require('https');
  const tasks = new Listr(
    services.map((service) => {
      return {
        title: `Démarrage de ${service.name}`,
        task: (ctx, task) =>
          new Promise((resolve, reject) => {
            const retryInterval = 1000; // Temps d'attente avant de réessayer en ms
            let attempts = 0;
            const maxAttempts = 120; // Nombre maximal de tentatives

            const onSuccess = () => {
              task.title = `${service.name} en ligne`;
              resolve();
            };

            const onFailure = (error) => {
              task.title = `${service.name} échec de démarrage`;
              reject(error);
            };

            const testPort = (server = '127.0.0.1', port) => {
              if (++attempts > maxAttempts) {
                return onFailure(
                  new Error(`Échec après ${maxAttempts} tentatives`)
                );
              }

              const client = new net.Socket();
              client.setTimeout(1000);

              client.on('error', () => {
                client.destroy();
                setTimeout(() => testPort(server, port), retryInterval);
              });
              client.on('timeout', () => {
                client.destroy();
                setTimeout(() => testPort(server, port), retryInterval);
              });

              client.on('connect', () => {
                client.destroy();
                onSuccess();
              });

              client.connect(port, server);
            };

            const testUrl = (url) => {
              if (++attempts > maxAttempts) {
                return onFailure(
                  new Error(`Échec après ${maxAttempts} tentatives`)
                );
              }

              url = url.replace('localhost', '127.0.0.1');
              const protocol = url.startsWith('https://') ? https : http;

              const req = protocol.get(url, (res) => {
                if (res.statusCode >= 200 && res.statusCode < 400) {
                  onSuccess();
                } else {
                  setTimeout(() => testUrl(url), retryInterval);
                }
              });

              req.on('error', () => {
                req.abort();
                setTimeout(() => testUrl(url), retryInterval);
              });
            };

            if (service.type === 'port') {
              var [server, port] = service.value.split(':');
              if (server == 'localhost') server = '127.0.0.1';
              testPort(server, port);
            } else if (service.type === 'url') {
              testUrl(service.value);
            } else {
              onFailure(
                new Error(`Type inconnu pour le service ${service.name}`)
              );
            }
          }),
      };
    }),
    { concurrent: true, exitOnError: false }
  );

  return tasks.run();
};

const checkServices = async (services) => {
  const Listr = require('listr');
  const net = require('net');
  const http = require('http');
  const https = require('https');
  const tasks = new Listr(
    services.map((service) => {
      return {
        title: `Check de ${service.name}`,
        task: (ctx, task) =>
          new Promise((resolve, reject) => {
            const retryInterval = 1000; // Temps d'attente avant de réessayer en ms
            let attempts = 0;
            const maxAttempts = 4; // Nombre maximal de tentatives

            const onSuccess = () => {
              task.title = `${service.name} en ligne`;
              resolve();
            };

            const onFailure = (error) => {
              task.title = `${service.name} offline`;
              reject(error);
            };

            const testPort = (server = '127.0.0.1', port) => {
              if (++attempts > maxAttempts) {
                return onFailure(
                  new Error(`Échec après ${maxAttempts} tentatives`)
                );
              }

              const client = new net.Socket();
              client.setTimeout(1000);

              client.on('error', () => {
                client.destroy();
                setTimeout(() => testPort(server, port), retryInterval);
              });
              client.on('timeout', () => {
                client.destroy();
                setTimeout(() => testPort(server, port), retryInterval);
              });

              client.on('connect', () => {
                client.destroy();
                onSuccess();
              });

              client.connect(port, server);
            };

            const testUrl = (url) => {
              if (++attempts > maxAttempts) {
                return onFailure(
                  new Error(`Échec après ${maxAttempts} tentatives`)
                );
              }

              url = url.replace('localhost', '127.0.0.1');
              const protocol = url.startsWith('https://') ? https : http;

              const req = protocol.get(url, (res) => {
                if (res.statusCode >= 200 && res.statusCode < 400) {
                  onSuccess();
                } else {
                  setTimeout(() => testUrl(url), retryInterval);
                }
              });

              req.on('error', () => {
                req.abort();
                setTimeout(() => testUrl(url), retryInterval);
              });
            };

            if (service.type === 'port') {
              var [server, port] = service.value.split(':');
              if (server == 'localhost') server = '127.0.0.1';
              testPort(server, port);
            } else if (service.type === 'url') {
              testUrl(service.value);
            } else {
              onFailure(
                new Error(`Type inconnu pour le service ${service.name}`)
              );
            }
          }),
      };
    }),
    { concurrent: true, exitOnError: false }
  );

  return tasks.run();
};

const releaseServices = (servicesToCheck, ndx, cb, counter) => {
  const ora = require('ora');
  const net = require('net');
  const http = require('http');
  const https = require('https');

  const checkPort = (name, server, port, callback) => {
    const client = new net.Socket();

    client.setTimeout(1000);

    client.on('error', (error) => {
      callback(`${name} hors ligne`, true);
      client.destroy();
    });

    client.on('timeout', () => {
      callback(`${name} hors ligne (timeout)`, true);
      client.destroy();
    });

    client.on('connect', () => {
      callback(`${name} en ligne`, false);
      counter++;
      client.end();
    });

    client.connect(port, server);
  };

  const checkHttpService = (name, url, callback) => {
    const protocol = url.startsWith('https://') ? https : http;

    const req = protocol.get(url, (res) => {
      if (res.statusCode >= 200 && res.statusCode < 400) {
        counter++;
        callback(`${name} en ligne`, false);
      } else {
        callback(`${name} hors ligne`, true);
      }
    });

    req.on('error', (err) => {
      callback(`${name} hors ligne`, true);
    });
  };

  if (!cb) {
    cb = ndx;
    ndx = 0;
    counter = 0;
  }
  if (!servicesToCheck[ndx]) return cb(counter);

  const service = servicesToCheck[ndx];
  const { name, type, value } = service;
  const spinner = ora(`Arrêt de ${name} en cours...`).start();

  if (type === 'port') {
    try {
      var [server, port] = value.split(':');
    } catch (err) {
      var [server, port] = value.toString().split(':');
    }
    if (!port) {
      port = server;
      server = 'localhost';
    }
    checkPort(name, server || 'localhost', port, (display, result) => {
      if (result === false) {
        return setTimeout(() => {
          spinner.stop();
          releaseServices(servicesToCheck, ndx, cb, counter);
        }, 1000);
      }
      spinner.succeed(display);
      releaseServices(servicesToCheck, ndx + 1, cb, counter);
    });
  } else if (type === 'url') {
    checkHttpService(name, value, (display, result) => {
      if (result === false)
        return setTimeout(() => {
          spinner.stop();
          testServices(servicesToCheck, ndx, cb, counter);
        }, 1000);
      spinner.succeed(display);
      releaseServices(servicesToCheck, ndx + 1, cb, counter);
    });
  } else {
    spinner.fail(`Paramètre erroné pour ${name}`);
    releaseServices(servicesToCheck, ndx + 1, cb, counter);
  }
};

module.exports = {
  modifyRoutes,
  pathsToJson,
  testServices,
  checkServices,
  releaseServices,
};
