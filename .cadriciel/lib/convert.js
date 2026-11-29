const fs = require('fs');
const Handlebars = require('handlebars');
const prettier = require('prettier');

const emptyModule = {
  imports: [
    [['NgModule'], '@angular/core'],
    [['CommonModule'], '@angular/common'],
    [['TranslateModule'], '@ngx-translate/core'],
  ],
  module: {
    exports: [],
    providers: ['MessageService'],
    declarations: [],
    imports: [],
  },
};

const toJSON = (path) => {
  const code = fs.readFileSync(path, 'utf8');

  let jsonOutput = {
    imports: [],
    module: {
      exports: [],
      providers: [],
      declarations: [],
      imports: [],
    },
  };

  // Handle imports
  const importRegex = /import {(.+?)} from ['"](.+?)['"]/g;
  let match;
  while ((match = importRegex.exec(code)) !== null) {
    const itemsList = match[1]
      .split(',')
      .map((item) => item.trim())
      .filter(Boolean);
    const path = match[2];
    jsonOutput.imports.push([itemsList, path]);
  }

  // Handle NgModule properties
  ['providers', 'declarations', 'imports'].forEach((prop) => {
    const propRegex = new RegExp(`${prop}: \\[([\\s\\S]*?)\\],`);
    const match = propRegex.exec(code);
    if (match) {
      jsonOutput.module[prop] = match[1]
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean);
    }
  });
  return jsonOutput;
};

const toModule = async (path) => {
  try {
    const json = JSON.parse(fs.readFileSync(path, 'utf8'));
  } catch (e) {
    const json = emptyModule;
  }

  const importTemplate = "import { {{this.[0].[0]}} } from '{{this.[1]}}';\n";
  const compiledImportTemplate = Handlebars.compile(importTemplate);
  let importStatements = json.imports.map(compiledImportTemplate).join('');

  const moduleTemplate = `
@NgModule({
  exports: [{{module.exports}}],
  providers: [{{module.providers}}],
  declarations: [{{module.declarations}}],
  imports: [{{module.imports}}],
})
export class MyModule {}
`;

  let compiledModuleTemplate = Handlebars.compile(moduleTemplate);
  let moduleStatement = compiledModuleTemplate(json);

  let result = importStatements + moduleStatement;

  let moduleFileContent = await prettier.format(result, {
    parser: 'typescript',
  });

  return moduleFileContent;
};

module.exports = {
  toJSON,
  toModule,
};
