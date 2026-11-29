import * as fs from 'fs';
import * as path from 'path';

// --- Types ---
interface frontConfig {
    routing: {
        enabled: boolean;
        pagesDir: string;
        outputFile: string;
        defaultLayout: string;
        layoutAliases: Record<string, string>;
    };
    environment: {
        enabled: boolean;
        outputFile: string;
        prefix: string;
        dynamic: boolean;
    };
    scaffolding: {
        enabled: boolean;
        watchDirs: string[];
    };
}

interface RouteNode {
    path: string;
    isDirectory: boolean;
    children: RouteNode[];
    componentPath?: string;
    metaPath?: string;
    layoutKey?: string;
    isLayoutWrapper?: boolean;
    isSecured?: boolean;
    roles?: string[];
}

// --- Load Configuration ---
const CONFIG = await loadConfig();

// --- CLI Arguments (can override config) ---
const ARGS = parseArgs();

// Resolve paths from config or CLI args
const PAGES_DIR = path.resolve(process.cwd(), ARGS.root || CONFIG.routing.pagesDir);
const OUT_FILE = path.resolve(process.cwd(), ARGS.out || CONFIG.routing.outputFile);
const ENV_OUT_FILE = path.resolve(process.cwd(), ARGS.envOut || CONFIG.environment.outputFile);
const WATCH_MODE = ARGS.watch;

// Feature flags from config (can be overridden by CLI)
const ROUTING_ENABLED = ARGS.disableRouting ? false : CONFIG.routing.enabled;
const ENV_ENABLED = ARGS.disableEnv ? false : CONFIG.environment.enabled;

// --- Layouts Registration ---
let LAYOUTS: Record<string, { className: string, importPath: string }> = {};
const LAYOUT_ALIASES: Record<string, string> = CONFIG.routing.layoutAliases;

// Feature flags
const SCAFFOLDING_ENABLED = CONFIG.scaffolding?.enabled !== false;

// --- Main Execution ---
console.log('[Processor] Configuration:');
console.log(`  Routing: ${ROUTING_ENABLED ? 'enabled' : 'DISABLED'}`);
console.log(`  Environment: ${ENV_ENABLED ? 'enabled' : 'DISABLED'}`);
console.log(`  Scaffolding: ${SCAFFOLDING_ENABLED ? 'enabled' : 'DISABLED'}`);

if (ROUTING_ENABLED) {
    console.log(`  Pages Dir: ${PAGES_DIR}`);
    console.log(`  Routes Output: ${OUT_FILE}`);
}

if (ENV_ENABLED) {
    console.log(`  Env Output: ${ENV_OUT_FILE}`);
}

// Validate pages directory only if routing is enabled
if (ROUTING_ENABLED && !fs.existsSync(PAGES_DIR)) {
    console.error(`[Processor] Error: Pages directory not found at ${PAGES_DIR}`);
    process.exit(1);
}

runProcessor();

if (WATCH_MODE) {
    console.log('[Processor] Watch mode enabled...');
    let debounceTimer: any;

    // Watch Pages (only if routing enabled)
    if (ROUTING_ENABLED && fs.existsSync(PAGES_DIR)) {
        fs.watch(PAGES_DIR, { recursive: true }, (eventType, filename) => {
            if (!filename) return;

            // --- Auto-Scaffolding Logic ---

            // Directory-based scaffolding (multi-file structure)
            if (filename.endsWith('.page') || filename.endsWith('.component')) {
                const fullPath = path.join(PAGES_DIR, filename);
                if (fs.existsSync(fullPath)) {
                    try {
                        const stats = fs.statSync(fullPath);
                        if (stats.isDirectory()) {
                            const files = fs.readdirSync(fullPath);
                            if (files.length === 0) {
                                console.log(`[Processor] Detected new empty directory: ${filename}. Scaffolding structure...`);
                                scaffoldDirectoryStructure(fullPath, filename);
                            }
                        }
                    } catch (err) {
                        // ignore race conditions
                    }
                }
            }

            // Single-file scaffolding
            if (filename.endsWith('.page.ts')) {
                const fullPath = path.join(PAGES_DIR, filename);
                if (fs.existsSync(fullPath)) {
                    try {
                        const stats = fs.statSync(fullPath);
                        if (stats.size === 0) {
                            console.log(`[Processor] Detected new empty page: ${filename}. Scaffolding...`);
                            scaffoldPage(fullPath, filename);
                        }
                    } catch (err) {
                        // ignore race conditions
                    }
                }
            }

            if (filename.endsWith('.route.ts')) {
                const fullPath = path.join(PAGES_DIR, filename);
                if (fs.existsSync(fullPath)) {
                    try {
                        const stats = fs.statSync(fullPath);
                        if (stats.size === 0) {
                            console.log(`[Processor] Detected new empty route meta: ${filename}. Scaffolding...`);
                            scaffoldRouteMeta(fullPath);
                        }
                    } catch (err) {
                        // ignore
                    }
                }
            }

            if (filename && (filename.endsWith('.ts') || eventType === 'rename')) {
                clearTimeout(debounceTimer);
                debounceTimer = setTimeout(() => {
                    console.log(`[Processor] Change detected (${filename}), regenerating routes...`);
                    generateRoutes();
                }, 100);
            }
        });
    }

    // Watch .env files (only if env enabled)
    if (ENV_ENABLED) {
        const cwd = process.cwd();
        const envFile = path.join(cwd, '.env');
        const parentEnvFile = path.resolve(cwd, '../.env');

        const watchEnv = (file: string) => {
            if (fs.existsSync(file)) {
                fs.watch(file, () => {
                    console.log(`[Processor] Env change detected (${file}), regenerating env...`);
                    generateEnvironment();
                });
            }
        };

        watchEnv(envFile);
        watchEnv(parentEnvFile);
    }

    // Watch scaffolding directories
    if (SCAFFOLDING_ENABLED && CONFIG.scaffolding?.watchDirs) {
        const cwd = process.cwd();
        for (const watchDir of CONFIG.scaffolding.watchDirs) {
            const fullDir = path.resolve(cwd, watchDir);
            if (!fs.existsSync(fullDir)) {
                fs.mkdirSync(fullDir, { recursive: true });
            }

            fs.watch(fullDir, { recursive: true }, (eventType, filename) => {
                if (!filename || eventType !== 'rename') return;

                const fullPath = path.join(fullDir, filename);
                if (!fs.existsSync(fullPath)) return;

                try {
                    const stats = fs.statSync(fullPath);

                    // Directory-based scaffolding (multi-file structure)
                    if (stats.isDirectory() && (filename.endsWith('.component') || filename.endsWith('.page'))) {
                        const files = fs.readdirSync(fullPath);
                        if (files.length === 0) {
                            console.log(`[Processor] Detected new empty directory: ${filename}. Scaffolding structure...`);
                            scaffoldDirectoryStructure(fullPath, filename);
                        }
                    }
                    // Single-file scaffolding
                    else if (stats.size === 0) {
                        scaffoldAngularFile(fullPath, filename);
                    }
                } catch (err) {
                    // ignore race conditions
                }
            });
        }
        console.log(`[Processor] Watching ${CONFIG.scaffolding.watchDirs.length} directories for scaffolding`);
    }

    // Watch config file
    const configFile = path.join(process.cwd(), 'front.config.ts');
    if (fs.existsSync(configFile)) {
        fs.watch(configFile, () => {
            console.log('[Processor] Config changed. Please restart the processor to apply changes.');
        });
    }
}

// --- Configuration Loader ---
async function loadConfig(): Promise<frontConfig> {
    const configPath = path.join(process.cwd(), 'front.config.ts');

    // Default configuration
    const defaultConfig: frontConfig = {
        routing: {
            enabled: true,
            pagesDir: 'src/app/pages',
            outputFile: 'src/app/app.routes.gen.ts',
            defaultLayout: 'cerema',
            layoutAliases: { 'default': 'cerema' }
        },
        environment: {
            enabled: true,
            outputFile: 'src/environments/environment.ts',
            prefix: 'CLIENT_',
            dynamic: false
        },
        scaffolding: {
            enabled: true,
            watchDirs: [
                'src/app/services',
                'src/app/pipes',
                'src/app/directives',
                'src/app/guards',
                'src/app/interceptors',
                'src/app/interfaces',
                'src/app/models',
                'src/app/policies',
                'src/shared'
            ]
        }
    };

    if (!fs.existsSync(configPath)) {
        console.log('[Processor] No front.config.ts found, using defaults');
        return defaultConfig;
    }

    try {
        // Dynamic import of the config file
        const configModule = await import(configPath);
        const userConfig = configModule.default || configModule;

        // Deep merge with defaults
        return {
            routing: { ...defaultConfig.routing, ...userConfig.routing },
            environment: { ...defaultConfig.environment, ...userConfig.environment },
            scaffolding: { ...defaultConfig.scaffolding, ...userConfig.scaffolding }
        };
    } catch (e) {
        console.warn('[Processor] Failed to load front.config.ts, using defaults:', e);
        return defaultConfig;
    }
}

// --- Main Logic ---
function runProcessor() {
    if (ROUTING_ENABLED) {
        scanLayouts();
        generateRoutes();
    } else {
        generateEmptyRoutes();
    }

    if (ENV_ENABLED) {
        generateEnvironment();
    }
}

function scanLayouts() {
    LAYOUTS = {};
    const searchDirs = [
        path.join(process.cwd(), 'src/shared/layouts')
    ];

    const findLayouts = (dir: string) => {
        if (!fs.existsSync(dir)) return;
        const items = fs.readdirSync(dir, { withFileTypes: true });
        for (const item of items) {
            const fullPath = path.join(dir, item.name);
            if (item.isDirectory()) {
                findLayouts(fullPath);
            } else if (item.isFile() && item.name.endsWith('.layout.ts')) {
                const content = fs.readFileSync(fullPath, 'utf-8');
                const classMatch = content.match(/export\s+class\s+(\w+)/);
                if (classMatch) {
                    const className = classMatch[1];
                    const key = item.name.replace('.layout.ts', '');

                    const sharedDir = path.join(process.cwd(), 'src/shared');
                    let relativePath = path.relative(sharedDir, fullPath);
                    relativePath = '@shared/' + relativePath.replace(/\\/g, '/').replace(/\.ts$/, '');

                    LAYOUTS[key] = { className, importPath: relativePath };
                    console.log(`[Processor] Registered layout: ${key} -> ${className}`);
                }
            }
        }
    };

    searchDirs.forEach(d => findLayouts(d));

    // Apply aliases
    for (const [alias, target] of Object.entries(LAYOUT_ALIASES)) {
        if (LAYOUTS[target]) {
            LAYOUTS[alias] = LAYOUTS[target];
        } else {
            console.warn(`[Processor] Warning: Alias '${alias}' targets missing layout '${target}'`);
        }
    }
}

// --- Empty Routes Generation (when disabled) ---
function generateEmptyRoutes() {
    const dir = path.dirname(OUT_FILE);
    if (!fs.existsSync(dir)) {
        fs.mkdirSync(dir, { recursive: true });
    }

    const content = `import { Routes } from '@angular/router';

/**
 * AUTO-GENERATED FILE
 *
 * Filesystem-based routing is DISABLED in front.config.ts
 * To enable it, set routing.enabled = true
 *
 * When disabled, define your routes manually in app.routes.ts
 */
export const AUTO_ROUTES: Routes = [];
`;

    fs.writeFileSync(OUT_FILE, content);
    console.log(`[Processor] Generated empty routes (routing disabled): ${OUT_FILE}`);
}

// --- Routes Generation ---
function generateRoutes() {
    try {
        const routeTree = buildRouteTree(PAGES_DIR);
        const code = generateCode(routeTree);
        fs.writeFileSync(OUT_FILE, code);
        console.log(`[Processor] Generated Routes: ${OUT_FILE}`);
    } catch (e) {
        console.error('[Processor] Route Generation failed:', e);
    }
}

function buildRouteTree(dir: string, parentPath = '', ignoredFiles = new Set<string>()): RouteNode[] {
    const nodes: RouteNode[] = [];
    if (!fs.existsSync(dir)) return [];

    const items = fs.readdirSync(dir, { withFileTypes: true });

    for (const item of items) {
        const fullPath = path.join(dir, item.name);

        if (item.name.startsWith('.') || ignoredFiles.has(item.name)) continue;

        if (item.isDirectory()) {
            const layoutMatch = item.name.match(/^\((.+)\)$/);
            if (layoutMatch) {
                const layoutKey = layoutMatch[1];
                const cleanChildren = buildRouteTree(fullPath, parentPath);

                nodes.push({
                    path: '',
                    isDirectory: true,
                    isLayoutWrapper: true,
                    layoutKey: layoutKey,
                    children: cleanChildren
                });
                continue;
            }

            let componentPath: string | undefined;
            const subIgnored = new Set<string>();

            // Handle .page directory convention (e.g., dashboard.page/ or !dashboard.page/ or dashboard@admin.page/)
            const isPageDirectory = item.name.endsWith('.page');
            let dirName = item.name;

            // For .page directories, strip the suffix before parsing prefixes
            if (isPageDirectory) {
                dirName = dirName.replace(/\.page$/, '');
            }

            // Parse prefixes (! for secured, @roles for role-based)
            const parsed = parseNamePrefixes(dirName);
            let routePath = parsed.cleanName;

            // Restore baseName for file lookup (cleanName + .page for page directories)
            let baseName = isPageDirectory ? parsed.cleanName + '.page' : item.name;

            const selfFile = `${baseName}.ts`;
            const selfFilePath = path.join(fullPath, selfFile);
            const legacySelfFile = `${baseName}.page.ts`;
            const legacySelfFilePath = path.join(fullPath, legacySelfFile);
            const indexFile = `index.page.ts`;
            const indexFilePath = path.join(fullPath, indexFile);

            if (isPageDirectory && fs.existsSync(selfFilePath)) {
                // New convention: dashboard.page/dashboard.page.ts
                componentPath = selfFilePath;
                subIgnored.add(selfFile);
            } else if (fs.existsSync(legacySelfFilePath)) {
                // Legacy convention: dashboard/dashboard.page.ts
                componentPath = legacySelfFilePath;
                subIgnored.add(legacySelfFile);
            } else if (fs.existsSync(indexFilePath)) {
                componentPath = indexFilePath;
                subIgnored.add(indexFile);
            }

            if (routePath.startsWith('[') && routePath.endsWith(']')) {
                routePath = ':' + routePath.slice(1, -1);
            } else if (routePath.startsWith('_')) {
                routePath = ':' + routePath.slice(1);
            }

            let metaPath: string | undefined;
            if (componentPath) {
                // For .page directories, look for baseName.route.ts (e.g., dashboard.page.route.ts)
                const metaFile = isPageDirectory ? `${baseName}.route.ts` : `${baseName}.page.route.ts`;
                const metaFilePath = path.join(fullPath, metaFile);
                const legacyMetaFile = `${item.name}.route.ts`;
                const legacyMetaFilePath = path.join(fullPath, legacyMetaFile);
                const indexMetaFile = `index.route.ts`;
                const indexMetaFilePath = path.join(fullPath, indexMetaFile);

                if (fs.existsSync(metaFilePath)) {
                    metaPath = metaFilePath;
                    subIgnored.add(metaFile);
                } else if (fs.existsSync(legacyMetaFilePath)) {
                    metaPath = legacyMetaFilePath;
                    subIgnored.add(legacyMetaFile);
                } else if (fs.existsSync(indexMetaFilePath)) {
                    metaPath = indexMetaFilePath;
                    subIgnored.add(indexMetaFile);
                }
            }

            const children = buildRouteTree(fullPath, routePath, subIgnored);

            if (children.length > 0 || componentPath) {
                nodes.push({
                    path: routePath,
                    isDirectory: true,
                    children: children,
                    componentPath: componentPath,
                    metaPath: metaPath,
                    isSecured: parsed.isSecured,
                    roles: parsed.roles.length > 0 ? parsed.roles : undefined
                });
            }

        } else if (item.isFile() && item.name.endsWith('.page.ts')) {
            const rawName = item.name.replace('.page.ts', '');
            const parsed = parseNamePrefixes(rawName);

            let routePath = parsed.cleanName;

            if (routePath === 'index') {
                routePath = '';
            }

            if (routePath.startsWith('[') && routePath.endsWith(']')) {
                routePath = ':' + routePath.slice(1, -1);
            } else if (routePath.startsWith('_')) {
                routePath = ':' + routePath.slice(1);
            }

            const metaFile = item.name.replace('.page.ts', '.route.ts');
            const metaFilePath = path.join(fullPath.substring(0, fullPath.lastIndexOf(path.sep)), metaFile);
            let metaPath: string | undefined;
            if (fs.existsSync(metaFilePath)) {
                metaPath = metaFilePath;
            }

            nodes.push({
                path: routePath,
                isDirectory: false,
                children: [],
                componentPath: fullPath,
                metaPath: metaPath,
                isSecured: parsed.isSecured,
                roles: parsed.roles.length > 0 ? parsed.roles : undefined
            });
        }
    }
    return nodes;
}

function generateCode(nodes: RouteNode[]): string {
    const imports = new Set<string>();
    let hasSecuredRoutes = false;
    let hasRoleRoutes = false;

    function processNodes(nodes: RouteNode[], indent = 2): string {
        const spaces = ' '.repeat(indent);
        return nodes.map(node => {
            let props = `path: '${node.path}'`;

            // Handle authentication and roles
            if (node.roles && node.roles.length > 0) {
                hasSecuredRoutes = true;
                hasRoleRoutes = true;
                props += `,\n${spaces}canActivate: [AuthGuard, RoleGuard]`;
                props += `,\n${spaces}data: { roles: [${node.roles.map(r => `'${r}'`).join(', ')}] }`;
            } else if (node.isSecured) {
                hasSecuredRoutes = true;
                props += `,\n${spaces}canActivate: [AuthGuard]`;
            }

            if (node.metaPath) {
                const outDir = path.dirname(OUT_FILE);
                let relativePath = path.relative(outDir, node.metaPath);
                if (!relativePath.startsWith('.')) relativePath = './' + relativePath;
                relativePath = relativePath.replace(/\.ts$/, '');

                const filename = path.basename(node.metaPath, '.route.ts');
                const metaImportName = toPascalCase(filename) + 'RouteMeta';

                imports.add(`import { RouteMeta as ${metaImportName} } from '${relativePath}';`);
                props += `,\n${spaces}...${metaImportName}`;
            }

            if (node.isLayoutWrapper && node.layoutKey) {
                const layout = LAYOUTS[node.layoutKey] || LAYOUTS['default'];
                if (layout) {
                    imports.add(`import { ${layout.className} } from '${layout.importPath}';`);
                    props = `path: '',\n${spaces}component: ${layout.className}`;
                }
            }

            if (node.componentPath) {
                const outDir = path.dirname(OUT_FILE);
                let relativePath = path.relative(outDir, node.componentPath);
                if (!relativePath.startsWith('.')) relativePath = './' + relativePath;
                relativePath = relativePath.replace(/\.ts$/, '');

                let filename = path.basename(node.componentPath, '.page.ts');
                // Strip .page suffix if present (for .page directories)
                if (filename.endsWith('.page')) {
                    filename = filename.replace(/\.page$/, '');
                }
                // Parse prefixes to get clean name for class
                const parsedFilename = parseNamePrefixes(filename);
                const className = toPascalCase(parsedFilename.cleanName) + 'Page';
                props += `,\n${spaces}loadComponent: () => import('${relativePath}').then(m => m.${className})`;
            }

            if (node.children.length > 0) {
                props += `,\n${spaces}children: [\n${processNodes(node.children, indent + 2)}\n${spaces}]`;
            }

            return `${spaces}{\n${spaces}  ${props}\n${spaces}}`;
        }).join(',\n');
    }

    const routesArray = processNodes(nodes);

    let fileContent = `import { Routes } from '@angular/router';\n`;
    if (hasSecuredRoutes) {
        fileContent += `import { AuthGuard } from '@shared/auth/auth.guard';\n`;
    }
    if (hasRoleRoutes) {
        fileContent += `import { RoleGuard } from '@shared/auth/role.guard';\n`;
    }
    imports.forEach(i => fileContent += i + '\n');
    fileContent += `\n// AUTO-GENERATED ROUTES - Do not edit manually\n`;
    fileContent += `// Generated from: ${CONFIG.routing.pagesDir}\n`;
    fileContent += `// To disable filesystem routing, set routing.enabled = false in front.config.ts\n`;
    fileContent += `export const AUTO_ROUTES: Routes = [\n${routesArray}\n];\n`;

    return fileContent;
}

// --- Environment Generation ---
function generateEnvironment() {
    try {
        const cwd = process.cwd();
        const envs: Record<string, string> = {};
        const prefix = CONFIG.environment.prefix;
        const isDynamic = CONFIG.environment.dynamic;

        // 1. Read ../.env (Base)
        const parentEnvFile = path.resolve(cwd, '../.env');
        if (fs.existsSync(parentEnvFile)) {
            const content = fs.readFileSync(parentEnvFile, 'utf-8');
            Object.assign(envs, parseEnv(content));
        }

        // 2. Read .env (Override)
        const envFile = path.join(cwd, '.env');
        if (fs.existsSync(envFile)) {
            const content = fs.readFileSync(envFile, 'utf-8');
            Object.assign(envs, parseEnv(content));
        }

        // 3. Process CLIENT_* (or custom prefix) variables
        const config: any = {};

        for (const [key, value] of Object.entries(envs)) {
            if (key.startsWith(prefix)) {
                const rawKey = key.substring(prefix.length);
                const parts = rawKey.split('__');

                let current = config;
                for (let i = 0; i < parts.length; i++) {
                    const part = toCamelCase(parts[i]);

                    if (i === parts.length - 1) {
                        current[part] = parseValue(value);
                    } else {
                        current[part] = current[part] || {};
                        current = current[part];
                    }
                }
            }
        }

        // Inject runtime flag
        if (isDynamic) {
            config['runtime'] = true;
        }

        // Write to file
        const dir = path.dirname(ENV_OUT_FILE);
        if (!fs.existsSync(dir)) {
            fs.mkdirSync(dir, { recursive: true });
        }

        if (ENV_OUT_FILE.endsWith('.ts')) {
            const interfaceCode = generateTypeInterface(config, 'Environment');
            const tsContent = `// AUTO-GENERATED from .env files
// Prefix: ${prefix}
// Do not edit manually - changes will be overwritten

${interfaceCode}

export const environment: Environment = ${JSON.stringify(config, null, 4)};
`;
            fs.writeFileSync(ENV_OUT_FILE, tsContent);
        } else {
            fs.writeFileSync(ENV_OUT_FILE, JSON.stringify(config, null, 2));
        }

        // Generate runtime config.json in assets ONLY if dynamic is enabled
        if (isDynamic) {
            const assetsDir = path.join(process.cwd(), 'src/assets');
            const configFile = path.join(assetsDir, 'config.json');

            if (!fs.existsSync(assetsDir)) {
                fs.mkdirSync(assetsDir, { recursive: true });
            }

            fs.writeFileSync(configFile, JSON.stringify(config, null, 2));
            console.log(`[Processor] Generated Runtime Config: ${configFile}`);
        } else {
            // If dynamic is disabled, we might want to clean up existing config.json to avoid confusion,
            // but for now, we just don't generate/overwrite it.
        }

        console.log(`[Processor] Generated Environment: ${ENV_OUT_FILE}`);

    } catch (e) {
        console.error('[Processor] Env Generation failed:', e);
    }
}

// --- Scaffolding ---

// Directory-based scaffolding (multi-file structure)
function scaffoldDirectoryStructure(dirPath: string, dirname: string) {
    const isPage = dirname.endsWith('.page');
    const isComponent = dirname.endsWith('.component');

    if (!isPage && !isComponent) return;

    const suffix = isPage ? '.page' : '.component';
    const rawBasename = path.basename(dirname, suffix);

    // Parse prefixes (!, @roles)
    const parsed = parseNamePrefixes(rawBasename);
    const basename = parsed.cleanName;

    const className = toPascalCase(basename) + (isPage ? 'Page' : 'Component');
    const selector = 'app-' + basename.toLowerCase().replace(/_/g, '-');
    const fileBase = basename + suffix;

    // Generate .ts file
    const tsContent = `import { Component } from '@angular/core';

@Component({
    selector: '${selector}',
    standalone: true,
    imports: [],
    templateUrl: './${fileBase}.html',
    styleUrl: './${fileBase}.scss'
})
export class ${className} {

}
`;

    // Generate .html file
    const htmlContent = `<div class="${basename}">
    <p>${basename} works!</p>
</div>
`;

    // Generate .scss file
    const scssContent = `.${basename} {
    // Styles here
}
`;

    fs.writeFileSync(path.join(dirPath, `${fileBase}.ts`), tsContent);
    fs.writeFileSync(path.join(dirPath, `${fileBase}.html`), htmlContent);
    fs.writeFileSync(path.join(dirPath, `${fileBase}.scss`), scssContent);

    console.log(`[Processor] Scaffolded ${isPage ? 'page' : 'component'} structure: ${dirname}/`);
    console.log(`  - ${fileBase}.ts`);
    console.log(`  - ${fileBase}.html`);
    console.log(`  - ${fileBase}.scss`);
}

// Single-file scaffolding
function scaffoldPage(filePath: string, filename: string) {
    const rawBasename = path.basename(filename, '.page.ts');
    const parsed = parseNamePrefixes(rawBasename);
    const basename = parsed.cleanName;

    const className = toPascalCase(basename) + 'Page';
    const selector = 'app-' + basename.toLowerCase().replace(/_/g, '-');

    const template = `import { Component } from '@angular/core';

@Component({
    selector: '${selector}',
    standalone: true,
    imports: [],
    template: \`
        <p>${basename} works!</p>
    \`,
    styles: \`\`
})
export class ${className} {

}
`;
    fs.writeFileSync(filePath, template);
}

function scaffoldRouteMeta(filePath: string) {
    const template = `import { AuthGuard } from '@shared/auth/auth.guard';
import { RoleGuard } from '@shared/auth/role.guard';

export const RouteMeta = {
    // Uncomment to require authentication:
    // canActivate: [AuthGuard],

    // Uncomment to require specific roles (implies authentication):
    // canActivate: [AuthGuard, RoleGuard],
    // data: { roles: ['admin', 'manager'] },

    data: {}
};
`;
    fs.writeFileSync(filePath, template);
}

// --- Angular File Scaffolding ---
function scaffoldAngularFile(filePath: string, filename: string) {
    const ext = path.extname(filename);
    if (ext !== '.ts') return;

    // Determine file type by naming convention
    if (filename.endsWith('.service.ts')) {
        scaffoldService(filePath, filename);
    } else if (filename.endsWith('.pipe.ts')) {
        scaffoldPipe(filePath, filename);
    } else if (filename.endsWith('.directive.ts')) {
        scaffoldDirective(filePath, filename);
    } else if (filename.endsWith('.guard.ts')) {
        scaffoldGuard(filePath, filename);
    } else if (filename.endsWith('.interceptor.ts')) {
        scaffoldInterceptor(filePath, filename);
    } else if (filename.endsWith('.interface.ts')) {
        scaffoldInterface(filePath, filename);
    } else if (filename.endsWith('.model.ts')) {
        scaffoldModel(filePath, filename);
    } else if (filename.endsWith('.component.ts')) {
        scaffoldComponent(filePath, filename);
    } else if (filename.endsWith('.resolver.ts')) {
        scaffoldResolver(filePath, filename);
    } else if (filename.endsWith('.validator.ts')) {
        scaffoldValidator(filePath, filename);
    } else if (filename.endsWith('.policy.ts')) {
        scaffoldPolicy(filePath, filename);
    }
}

function scaffoldService(filePath: string, filename: string) {
    const basename = path.basename(filename, '.service.ts');
    const className = toPascalCase(basename) + 'Service';

    const template = `import { Injectable, inject } from '@angular/core';
import { CadricielService } from '@cadriciel/core';

@Injectable({
    providedIn: 'root'
})
export class ${className} {
    private cadriciel = inject(CadricielService);

    constructor() {}

    // Example method
    // getData() {
    //     return this.cadriciel.ws('v1/endpoint').get<any[]>();
    // }
}
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded service: ${filename}`);
}

function scaffoldPipe(filePath: string, filename: string) {
    const basename = path.basename(filename, '.pipe.ts');
    const className = toPascalCase(basename) + 'Pipe';
    const pipeName = toCamelCase(basename);

    const template = `import { Pipe, PipeTransform } from '@angular/core';

@Pipe({
    name: '${pipeName}',
    standalone: true
})
export class ${className} implements PipeTransform {
    transform(value: unknown, ...args: unknown[]): unknown {
        // Implement transformation logic here
        return value;
    }
}
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded pipe: ${filename}`);
}

function scaffoldDirective(filePath: string, filename: string) {
    const basename = path.basename(filename, '.directive.ts');
    const className = toPascalCase(basename) + 'Directive';
    const selector = '[app' + toPascalCase(basename) + ']';

    const template = `import { Directive, ElementRef, inject, Input, OnInit } from '@angular/core';

@Directive({
    selector: '${selector}',
    standalone: true
})
export class ${className} implements OnInit {
    private el = inject(ElementRef);

    // @Input() someInput: string = '';

    ngOnInit(): void {
        // Implement directive logic here
    }
}
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded directive: ${filename}`);
}

function scaffoldGuard(filePath: string, filename: string) {
    const basename = path.basename(filename, '.guard.ts');
    const className = toPascalCase(basename) + 'Guard';
    const fnName = toCamelCase(basename) + 'Guard';

    const template = `import { inject } from '@angular/core';
import { CanActivateFn, Router } from '@angular/router';
import { AuthService } from '@shared/auth/auth.service';

/**
 * ${className}
 *
 * Functional guard pattern (Angular 15+)
 */
export const ${fnName}: CanActivateFn = (route, state) => {
    const authService = inject(AuthService);
    const router = inject(Router);

    if (authService.isAuthenticated()) {
        return true;
    }

    // Redirect to login
    authService.login(state.url);
    return false;
};
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded guard: ${filename}`);
}

function scaffoldInterceptor(filePath: string, filename: string) {
    const basename = path.basename(filename, '.interceptor.ts');
    const fnName = toCamelCase(basename) + 'Interceptor';

    const template = `import { HttpInterceptorFn } from '@angular/common/http';

/**
 * ${toPascalCase(basename)} Interceptor
 *
 * Functional interceptor pattern (Angular 15+)
 */
export const ${fnName}: HttpInterceptorFn = (req, next) => {
    // Clone and modify request if needed
    // const modifiedReq = req.clone({
    //     setHeaders: { 'X-Custom-Header': 'value' }
    // });

    return next(req);
};
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded interceptor: ${filename}`);
}

function scaffoldInterface(filePath: string, filename: string) {
    const basename = path.basename(filename, '.interface.ts');
    const interfaceName = toPascalCase(basename);

    const template = `/**
 * ${interfaceName} Interface
 */
export interface ${interfaceName} {
    id: number;
    // Add properties here
}

/**
 * ${interfaceName} creation DTO (without id)
 */
export type Create${interfaceName}Dto = Omit<${interfaceName}, 'id'>;

/**
 * ${interfaceName} update DTO (all optional)
 */
export type Update${interfaceName}Dto = Partial<${interfaceName}>;
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded interface: ${filename}`);
}

function scaffoldModel(filePath: string, filename: string) {
    const basename = path.basename(filename, '.model.ts');
    const className = toPascalCase(basename);

    const template = `/**
 * ${className} Model
 */
export class ${className} {
    id: number;
    // Add properties here

    constructor(data?: Partial<${className}>) {
        this.id = data?.id ?? 0;
        // Initialize other properties
    }

    /**
     * Create from API response
     */
    static fromApi(data: any): ${className} {
        return new ${className}({
            id: data.id,
            // Map other fields
        });
    }

    /**
     * Convert to API payload
     */
    toApi(): Record<string, any> {
        return {
            id: this.id,
            // Map other fields
        };
    }
}
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded model: ${filename}`);
}

function scaffoldComponent(filePath: string, filename: string) {
    const basename = path.basename(filename, '.component.ts');
    const className = toPascalCase(basename) + 'Component';
    const selector = 'app-' + basename.toLowerCase().replace(/_/g, '-');

    const template = `import { Component, inject, signal } from '@angular/core';
import { CommonModule } from '@angular/common';

@Component({
    selector: '${selector}',
    standalone: true,
    imports: [CommonModule],
    template: \`
        <div>
            <p>${basename} works!</p>
        </div>
    \`,
    styles: \`
        :host {
            display: block;
        }
    \`
})
export class ${className} {
    // Signals for reactive state
    // loading = signal(false);
    // data = signal<any[]>([]);
}
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded component: ${filename}`);
}

function scaffoldResolver(filePath: string, filename: string) {
    const basename = path.basename(filename, '.resolver.ts');
    const fnName = toCamelCase(basename) + 'Resolver';

    const template = `import { inject } from '@angular/core';
import { ResolveFn } from '@angular/router';
import { CadricielService } from '@cadriciel/core';
import { firstValueFrom } from 'rxjs';

/**
 * ${toPascalCase(basename)} Resolver
 *
 * Functional resolver pattern (Angular 15+)
 */
export const ${fnName}: ResolveFn<any> = async (route, state) => {
    const cadriciel = inject(CadricielService);

    // Example: fetch data before route activation
    // const id = route.paramMap.get('id');
    // return firstValueFrom(cadriciel.ws(\`v1/items/\${id}\`).get());

    return null;
};
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded resolver: ${filename}`);
}

function scaffoldValidator(filePath: string, filename: string) {
    const basename = path.basename(filename, '.validator.ts');
    const fnName = toCamelCase(basename) + 'Validator';

    const template = `import { AbstractControl, ValidationErrors, ValidatorFn } from '@angular/forms';

/**
 * ${toPascalCase(basename)} Validator
 *
 * Custom form validator
 */
export function ${fnName}(): ValidatorFn {
    return (control: AbstractControl): ValidationErrors | null => {
        const value = control.value;

        // Implement validation logic
        // if (!isValid(value)) {
        //     return { ${toCamelCase(basename)}: { value } };
        // }

        return null;
    };
}

/**
 * Async version (for server-side validation)
 */
// export function ${fnName}Async(): AsyncValidatorFn {
//     return async (control: AbstractControl): Promise<ValidationErrors | null> => {
//         const value = control.value;
//         // const isValid = await checkOnServer(value);
//         // return isValid ? null : { ${toCamelCase(basename)}: { value } };
//         return null;
//     };
// }
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded validator: ${filename}`);
}

function scaffoldPolicy(filePath: string, filename: string) {
    const basename = path.basename(filename, '.policy.ts');
    const policyName = toCamelCase(basename) + 'Policy';

    const template = `import { Policy } from '@shared/auth/policy';

/**
 * ${toPascalCase(basename)} Policy
 *
 * Usage in templates:
 * <app-component *policy="${policyName}"></app-component>
 *
 * Or with hasRoles directive:
 * <app-component *hasRoles="['admin', 'manager']"></app-component>
 */

// Simple role-based policy
export const ${policyName} = new Policy({
    roles: ['admin'],
    operator: 'OR'  // 'OR' = any role, 'AND' = all roles required
});

// Custom policy with complex logic
// export const ${policyName} = new Policy({
//     check: (user) => {
//         if (!user) return false;
//         return user.roles?.includes('admin') || user.department === 'IT';
//     }
// });

// Combine multiple policies
// import { otherPolicy } from './other.policy';
// export const combinedPolicy = Policy.all([${policyName}, otherPolicy]);
// export const anyPolicy = Policy.any([${policyName}, otherPolicy]);
`;
    fs.writeFileSync(filePath, template);
    console.log(`[Processor] Scaffolded policy: ${filename}`);
}

// --- Utilities ---

interface ParsedName {
    cleanName: string;
    isSecured: boolean;
    roles: string[];
}

/**
 * Parse filename conventions:
 * - ! prefix = secured (requires authentication)
 * - @role suffix = requires a specific role (single role only)
 *
 * Examples:
 * - "dashboard" → { cleanName: "dashboard", isSecured: false, roles: [] }
 * - "!dashboard" → { cleanName: "dashboard", isSecured: true, roles: [] }
 * - "dashboard@admin" → { cleanName: "dashboard", isSecured: true, roles: ["admin"] }
 * - "!dashboard@admin" → { cleanName: "dashboard", isSecured: true, roles: ["admin"] }
 *
 * For multiple roles, use a .route.ts file instead:
 * export const RouteMeta = { data: { roles: ['admin', 'manager'] } };
 */
function parseNamePrefixes(name: string): ParsedName {
    let cleanName = name;
    let isSecured = false;
    let roles: string[] = [];

    // Check for ! prefix (secured)
    if (cleanName.startsWith('!')) {
        isSecured = true;
        cleanName = cleanName.substring(1);
    }

    // Check for @role suffix (e.g., dashboard@admin) - single role only
    const atIndex = cleanName.indexOf('@');
    if (atIndex > 0) {
        isSecured = true; // Roles imply authentication
        const role = cleanName.substring(atIndex + 1);
        if (role && !role.includes(',')) {
            roles = [role];
        } else if (role.includes(',')) {
            console.warn(`[Processor] Warning: Multiple roles in filename not supported. Use .route.ts for: ${name}`);
            roles = [role.split(',')[0]]; // Take first role only
        }
        cleanName = cleanName.substring(0, atIndex);
    }

    return { cleanName, isSecured, roles };
}

function generateTypeInterface(obj: any, name: string, indent = 0): string {
    const spaces = '    '.repeat(indent);
    const innerSpaces = '    '.repeat(indent + 1);
    const nestedInterfaces: string[] = [];
    const properties: string[] = [];

    for (const [key, value] of Object.entries(obj)) {
        if (value === null) {
            properties.push(`${innerSpaces}${key}: null;`);
        } else if (typeof value === 'object' && !Array.isArray(value)) {
            const nestedName = name + toPascalCase(key);
            nestedInterfaces.push(generateTypeInterface(value, nestedName, indent));
            properties.push(`${innerSpaces}${key}: ${nestedName};`);
        } else if (Array.isArray(value)) {
            if (value.length === 0) {
                properties.push(`${innerSpaces}${key}: unknown[];`);
            } else if (typeof value[0] === 'object') {
                const nestedName = name + toPascalCase(key) + 'Item';
                nestedInterfaces.push(generateTypeInterface(value[0], nestedName, indent));
                properties.push(`${innerSpaces}${key}: ${nestedName}[];`);
            } else {
                properties.push(`${innerSpaces}${key}: ${typeof value[0]}[];`);
            }
        } else {
            properties.push(`${innerSpaces}${key}: ${typeof value};`);
        }
    }

    const interfaceCode = `${spaces}export interface ${name} {\n${properties.join('\n')}\n${spaces}}`;

    if (nestedInterfaces.length > 0) {
        return nestedInterfaces.join('\n\n') + '\n\n' + interfaceCode;
    }
    return interfaceCode;
}

function parseEnv(content: string): Record<string, string> {
    const res: Record<string, string> = {};
    content.split('\n').forEach(line => {
        const trimmed = line.trim();
        if (!trimmed || trimmed.startsWith('#')) return;

        const eqIdx = trimmed.indexOf('=');
        if (eqIdx > 0) {
            const key = trimmed.substring(0, eqIdx).trim();
            let val = trimmed.substring(eqIdx + 1).trim();

            if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) {
                val = val.slice(1, -1);
            }
            res[key] = val;
        }
    });
    return res;
}

function parseValue(val: string): any {
    if (val === 'true') return true;
    if (val === 'false') return false;
    if (val === 'null') return null;
    if (!isNaN(Number(val)) && val.trim() !== '') return Number(val);
    return val;
}

function toCamelCase(str: string) {
    return str.toLowerCase().replace(/_([a-z])/g, (g) => g[1].toUpperCase());
}

function toPascalCase(str: string) {
    return str.replace(/(^\w|-\w)/g, (text) => text.replace(/-/, '').toUpperCase());
}

function parseArgs() {
    const args: Record<string, any> = {};
    for (let i = 2; i < process.argv.length; i++) {
        if (process.argv[i].startsWith('--')) {
            const key = process.argv[i].substring(2);
            const value = process.argv[i + 1] && !process.argv[i + 1].startsWith('--')
                ? process.argv[i + 1]
                : true;
            args[key] = value;
        }
    }
    return args;
}
