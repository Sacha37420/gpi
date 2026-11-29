module.exports = (args, params) => {
  const prompts = require('prompts');
  const fs = require('fs');

  const questions = [
    {
      type: 'select',
      name: 'type',
      message: 'Choisissez votre environnement de travail',
      choices: [
        { title: 'Docker', value: 'docker' },
        { title: 'Workspace', value: 'workspace' },
      ],
    },
  ];

  const main = async () => {
    if (args[0] === 'docker')
      return require(`${__dirname}/start/docker`)(args, params);
    if (args[0] === 'workspace')
      return require(`${__dirname}/start/workspace`)(args, params);
    await prompts(questions).then(async (response) => {
      require(`${__dirname}/start/${response.type}`)(args, params);
    });
  };

  fs.stat(`${params.dir.cadriciel}/.store/.workspace.json`, (err, stats) => {
    if (stats) return require(`${__dirname}/start/workspace`)(args, params);
    fs.stat(`${params.dir.cadriciel}/.store/.docker.json`, (err, stats) => {
      if (stats) return require(`${__dirname}/start/docker`)(args, params);
      main();
    });
  });
};
