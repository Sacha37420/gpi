/**
 * front Processor Configuration
 *
 * This file configures the route/environment generation processor.
 */
// ci-trigger: 2026-06-25 — vérif propagation bucket (convert cadriciel-_frontend_tmp)

import type { frontConfig } from "@shared/interfaces/front.config.interface";

const config: frontConfig = {
    routing: {
        enabled: true,
        pagesDir: "src/app/pages",
        outputFile: "src/app/app.routes.gen.ts",
        defaultLayout: "cerema",
        layoutAliases: {
            "default": "cerema",
        }
    },
    environment: {
        enabled: true,
        outputFile: "src/environments/environment.ts",
        // Meme prefixe qu'en prod (generate-config.js de l'entrypoint nginx) :
        // les vars plateforme sont CADRICIEL_CLIENT_* (.env / .cadriciel/.store).
        prefix: "CADRICIEL_CLIENT_",
        dynamic: true
    },
    scaffolding: {
        enabled: true,
        watchDirs: [
            "src/app/services",
            "src/app/pipes",
            "src/app/directives",
            "src/app/guards",
            "src/app/interceptors",
            "src/app/interfaces",
            "src/app/models",
            "src/app/components",
            "src/shared"
        ]
    }
};

export default config;
