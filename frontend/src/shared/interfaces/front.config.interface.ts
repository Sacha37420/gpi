export interface frontConfig {
    /**
     * File-based routing configuration
     */
    routing: {
        /**
         * Enable/disable filesystem-based routing.
         * When disabled, app.routes.gen.ts will export an empty array.
         * @default true
         */
        enabled: boolean;

        /**
         * Root directory for page files (relative to front/)
         * @default "src/app/pages"
         */
        pagesDir: string;

        /**
         * Output file for generated routes (relative to front/)
         * @default "src/app/app.routes.gen.ts"
         */
        outputFile: string;

        /**
         * Default layout to use when no layout group is specified
         * @default "cerema"
         */
        defaultLayout: string;

        /**
         * Layout aliases (e.g., { "default": "cerema" })
         */
        layoutAliases: Record<string, string>;
    };

    /**
     * Environment generation configuration
     */
    environment: {
        /**
         * Enable/disable environment file generation from .env
         * @default true
         */
        enabled: boolean;

        /**
         * Output file for generated environment (relative to front/)
         * @default "src/environments/environment.ts"
         */
        outputFile: string;

        /**
         * Prefix for client-side environment variables
         * @default "CLIENT_"
         */
        prefix: string;

        /**
         * Enable/disable dynamic runtime configuration (config.json)
         * @default false
         */
        dynamic?: boolean;
    };

    /**
     * Auto-scaffolding configuration
     */
    scaffolding: {
        /**
         * Enable/disable auto-scaffolding for Angular files
         * @default true
         */
        enabled: boolean;

        /**
         * Directories to watch for empty files (relative to front/)
         * Supported file types:
         * - *.service.ts  -> Injectable service
         * - *.pipe.ts     -> Pipe
         * - *.directive.ts -> Directive
         * - *.guard.ts    -> Functional guard (CanActivateFn)
         * - *.interceptor.ts -> Functional interceptor (HttpInterceptorFn)
         * - *.interface.ts -> Interface with DTOs
         * - *.model.ts    -> Model class
         * - *.component.ts -> Standalone component
         * - *.resolver.ts -> Functional resolver (ResolveFn)
         * - *.validator.ts -> Custom form validator
         */
        watchDirs: string[];
    };
}