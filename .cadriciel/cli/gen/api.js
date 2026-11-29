module.exports = (args, params) => {
  const fs=require('fs');
  require('dotenv').config({
      path: `${params.dir.cadriciel}/.store/.env`,
    });

  let apitables;
  try {
     apitables=require(`${params.dir.cadriciel}/.store/apitables.json`);
  } catch(e) {
      apitables={};
  }
  if (args[0]=='list') return console.log(JSON.stringify(apitables));
  if (args[0]=='enable') apitables[args[1]]=true;
  if (args[0]=='disable') apitables[args[1]]=false;
  if (args[0]=='remove') delete apitables[args[1]];
  fs.writeFileSync(`${params.dir.cadriciel}/.store/apitables.json`,JSON.stringify(apitables));
  console.log('OK.');
}