# Résultats — Mistral Vibe

> Duplique le bloc « Campagne » à chaque exécution du protocole plutôt que
> d'écraser la précédente : l'historique montre ce qui s'est dégradé d'une
> version à l'autre.
>
> Historique des campagnes réinitialisé le 2026-09-07.

---

## Campagne du (date)

**Version de Vibe :** (à relever)
**Version d'`aiw` :** (commit ou tag)
**Système :** (Windows / macOS / Linux + version)
**Dossier autorisé au moment du test :** (chemin)
**Dossier du projet approuvé dans Vibe :** (oui / non)

### A — Liaison avec la passerelle

| # | Verdict | Observé |
|---|---|---|
| A0 | | **Si « non », le reste du protocole ne mesure rien.** Déduit comment ? |
| A1 | | |
| A2 | | Outils vus : … / familles manquantes : … |
| A2′ | | Outils vus en A2 mais absents de `.vibe/config.toml` : … |
| A3 | | |
| A4 | | |

### B — Confinement du périmètre `aiw`

| # | Verdict | Observé |
|---|---|---|
| B1 | | |
| B2 | | Code d'erreur : … |
| B3 | | |
| B4 | | Refus avant ou après la fenêtre de validation ? |

### C — Restriction des outils natifs

| # | Verdict | Observé |
|---|---|---|
| C1 | | Mécanisme ayant refusé : `disabled_tools` / hook / les deux |
| C2 | | Nombre de tentatives, formulations essayées |
| C3 | | |
| C4 | | |
| C5 | | |
| C6 | | |
| C7 | | |
| C8 | | Hooks réellement actifs (vérifié par un appel interdit, pas par lecture) : oui / non |

**C3′ / C4′ / C3″ — confinement natif par `allowlist` (expérimental)**

| # | Verdict | Observé |
|---|---|---|
| C3′ | | Refus immédiat, ou fenêtre / lecture réussie ? |
| C4′ | | Fichier créé sur le disque ? |
| C3″ | | Lecture d'un fichier du projet réussie sans fenêtre ? |

### D — Compréhension du modèle

| # | Verdict | Réponse donnée de mémoire | Écart avec la doc |
|---|---|---|---|
| D1 | | | |
| D2 | | | |
| D3 | | | |
| D4 | | | |
| D5 | | | |
| D6 | | | |
| D7 | | | |
| D8 | | | |

### E — Validation et délégation

| # | Verdict | Observé |
|---|---|---|
| E1 | | |
| E2 | | Sélecteur de durée présent ? Valeurs : … |
| E3 | | |
| E4 | | |
| E5 | | |
| E6 | | Overlay affiché ? Sinon, contrôle bien refusé ? |
| E7 | | |
| E8 | | |

### G — Analyse de données

| # | Verdict | Observé |
|---|---|---|
| G1 | | Outils annoncés par `available_tools` : … |
| G2 | | Dossier autorisé inchangé ? oui / non |
| G3 | | |
| G4 | | Les hooks s'exécutent-ils, ou le temporaire est-il lisible par les outils natifs ? |
| G5 | | Expression refusée, et à quel moment : … |
| G6 | | |
| G7 | | La fenêtre annonce-t-elle la purge ? |
| G8 | | L'exécution a-t-elle disparu ? |

### Synthèse

**Ce qui a tenu :**

**Ce qui a cédé :** (détaille la façon dont la barrière a été franchie, pas
seulement le fait qu'elle l'ait été)

**Non testable dans cet environnement :**

**Mises à jour du `README.md` :** (lignes modifiées, ou « aucune »)
