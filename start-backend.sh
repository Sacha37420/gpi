#!/bin/bash
set -e

# Script de démarrage automatisé pour le backend
# Vérifie la présence de node_modules, installe si nécessaire, et lance le backend

BUN="/home/workspace/.bun/bin/bun"

echo "🔍 Vérification de node_modules..."

if [ ! -d "node_modules" ]; then
    echo "📦 node_modules manquant. Installation des dépendances avec bun..."
    $BUN install
else
    echo "✅ node_modules est déjà présent."
fi

echo "🚀 Démarrage du backend via $BUN..."
$BUN run .cadriciel/bin/run/backend.js
