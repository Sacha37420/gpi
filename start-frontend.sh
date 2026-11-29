#!/bin/bash
set -e

# Script de démarrage automatisé pour le frontend standalone
# Vérifie la présence de node_modules dans frontend/, installe si nécessaire, et lance le frontend

BUN="/home/workspace/.bun/bin/bun"

echo "Vérification de node_modules dans frontend/..."

if [ ! -d "frontend/node_modules" ]; then
    echo "node_modules manquant. Installation des dépendances avec bun..."
    cd frontend && $BUN install && cd ..
else
    echo "node_modules est déjà présent."
fi

echo "Démarrage du frontend via $BUN..."
$BUN run .cadriciel/bin/run/frontend.js
