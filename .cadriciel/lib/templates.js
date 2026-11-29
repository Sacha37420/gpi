const hb = require('handlebars');
const fs = require('fs');
/** templates */
const route = hb.compile(
  fs.readFileSync(__dirname + '/../templates/routing.module.ts', 'utf-8')
);
const html = hb.compile(
  fs.readFileSync(__dirname + '/../templates/{{name}}.component.html', 'utf8')
);
const scss = hb.compile(
  fs.readFileSync(__dirname + '/../templates/{{name}}.component.scss', 'utf8')
);
const ts = hb.compile(
  fs.readFileSync(__dirname + '/../templates/{{name}}.component.ts', 'utf8')
);
const service = hb.compile(
  fs.readFileSync(__dirname + '/../templates/{{name}}.service.ts', 'utf8')
);

const cxHTML = hb.compile(
  fs.readFileSync(
    __dirname + '/../templates/components/{{name}}.component.html',
    'utf8'
  )
);
const cxCSS = hb.compile(
  fs.readFileSync(
    __dirname + '/../templates/components/{{name}}.component.scss',
    'utf8'
  )
);
const cxTS = hb.compile(
  fs.readFileSync(
    __dirname + '/../templates/components/{{name}}.component.ts',
    'utf8'
  )
);

module.exports = {
  route,
  html,
  scss,
  ts,
  service,
  cxTS,
  cxCSS,
  cxHTML,
};
