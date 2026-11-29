export const htmlTemplate = `<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Formulaire offline — {{groupName}}</title>
    <style>/* CSS will be inserted here */</style>
</head>
<body>
<div class="container">

    <div class="page-header">
        <h1>📋 Formulaire de saisie bâtiment</h1>
        <p class="subtitle">Groupe : <strong>{{groupName}}</strong></p>
    </div>

    <!-- Option : inclure le bâtiment potentiel -->
    <div class="toggle-pot-box">
        <label class="toggle-pot-label">
            <input type="checkbox" id="includePot" onchange="togglePotential()">
            <span>Inclure les données pour le <strong>bâtiment potentiel</strong></span>
        </label>
        <p class="toggle-pot-hint">
            Cochez pour saisir également les données prévisionnelles.
            Les identifiants du potentiel seront dérivés automatiquement (ID&nbsp;+&nbsp;"_POT") et non modifiables.
        </p>
    </div>

    <!-- ═══ SECTION PRINCIPALE ═══ -->
    <div class="building-section main-section">
        <div class="section-header">
            <h2>🏢 Bâtiment actuel</h2>
        </div>

        {{idFieldsSection}}

        <div class="form-fields">
            {{mainFormFields}}
        </div>
    </div>

    <!-- ═══ SECTION POTENTIELLE ═══ -->
    <div class="building-section pot-section" id="potSection" style="display:none">
        <div class="section-header pot">
            <h2>🔧 Bâtiment potentiel</h2>
        </div>

        <div class="id-fields-row locked">
            <div class="id-field">
                <label>ID Site <span class="lock-icon" title="Calculé automatiquement">🔒</span></label>
                <div class="id-locked-display" id="potSiteDisplay">—</div>
                <input type="hidden" name="pot_Id Site" id="potSiteHidden">
            </div>
            <div class="id-field">
                <label>ID Bâtiment <span class="lock-icon">🔒</span></label>
                <div class="id-locked-display" id="potBatDisplay">—</div>
                <input type="hidden" name="pot_Id Batiment" id="potBatHidden">
            </div>
            <div class="id-field">
                <label>ID Section <span class="lock-icon">🔒</span></label>
                <div class="id-locked-display" id="potSectDisplay">—</div>
                <input type="hidden" name="pot_Id Section" id="potSectHidden">
            </div>
        </div>
        <p class="locked-notice">🔒 Les identifiants du bâtiment potentiel sont calculés automatiquement depuis les identifiants principaux (suffixe _POT).</p>

        <div class="form-fields">
            {{potFormFields}}
        </div>
    </div>

    <div class="actions-bar">
        <button class="btn-export" onclick="exportJsonOffline()">📥 Télécharger le JSON</button>
    </div>

</div>
<script>
// JS will be inserted here
</script>
</body>
</html>`;

export const cssContent = `
*, *::before, *::after { box-sizing: border-box; }

body {
    font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
    background: #f0f2f5;
    margin: 0;
    padding: 20px;
    color: #333;
    font-size: 15px;
    line-height: 1.5;
}

.container {
    max-width: 1100px;
    margin: 0 auto;
}

.page-header {
    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
    color: white;
    border-radius: 10px;
    padding: 22px 28px;
    margin-bottom: 20px;
}
.page-header h1 { margin: 0 0 4px; font-size: 1.6em; font-weight: 700; }
.page-header .subtitle { margin: 0; opacity: 0.9; font-size: 0.95em; }

/* Toggle potentiel */
.toggle-pot-box {
    background: white;
    border: 2px solid #667eea;
    border-radius: 8px;
    padding: 16px 20px;
    margin-bottom: 20px;
}
.toggle-pot-label {
    display: flex;
    align-items: center;
    gap: 10px;
    cursor: pointer;
    font-size: 1em;
    font-weight: 600;
}
.toggle-pot-label input[type=checkbox] { width: 18px; height: 18px; cursor: pointer; }
.toggle-pot-hint { margin: 8px 0 0 28px; font-size: 0.85em; color: #666; }

/* Sections */
.building-section {
    background: white;
    border-radius: 10px;
    box-shadow: 0 2px 12px rgba(0,0,0,0.07);
    margin-bottom: 24px;
    overflow: hidden;
}
.section-header {
    padding: 16px 24px;
    background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
}
.section-header.pot { background: linear-gradient(135deg, #c17d42 0%, #a0622d 100%); }
.section-header h2 { margin: 0; color: white; font-size: 1.15em; font-weight: 700; }

/* Champs d'identification */
.id-fields-row {
    display: flex;
    gap: 16px;
    flex-wrap: wrap;
    padding: 18px 24px;
    background: rgba(102, 126, 234, 0.05);
    border-bottom: 1px solid #e8eaf0;
}
.id-fields-row.locked     { background: rgba(193, 125, 66, 0.05); border-color: #f0e4d4; }
.id-fields-row.free       { background: rgba(25, 118, 210, 0.04); border-color: #bbdefb; }
.id-fields-row.constrained{ background: rgba(102, 126, 234, 0.04); border-color: #dde0f5; }

.id-locked-display--main {
    background: #f0f0f5;
    border-color: #c0c4dd;
    color: #333;
    font-weight: 700;
    font-size: 1em;
}

.site-info-static {
    font-size: 0.8em;
    color: #667eea;
    font-style: italic;
}
.mode-badge {
    display: inline-block;
    font-size: 0.75em;
    font-weight: 700;
    padding: 2px 8px;
    border-radius: 4px;
    vertical-align: middle;
    margin-left: 8px;
}
.mode-badge--constrained { background: #e8f5e9; color: #2e7d32; }
.mode-badge--free        { background: #e3f2fd; color: #1565c0; }

.id-field {
    flex: 1 1 220px;
    display: flex;
    flex-direction: column;
    gap: 4px;
}
.id-field label {
    font-size: 0.82em;
    font-weight: 700;
    color: #555;
    text-transform: uppercase;
    letter-spacing: 0.04em;
}
.id-field select, .id-field input[type=text] {
    padding: 8px 10px;
    border: 1.5px solid #bbc;
    border-radius: 6px;
    font-size: 0.95em;
    background: white;
    transition: border-color 0.2s;
}
.id-field select:focus, .id-field input[type=text]:focus {
    border-color: #667eea;
    outline: none;
    box-shadow: 0 0 0 3px rgba(102,126,234,0.15);
}

.site-info {
    font-size: 0.8em;
    color: #667eea;
    font-style: italic;
    min-height: 1.2em;
}
.required { color: #e53935; margin-left: 2px; }
.lock-icon { font-size: 0.85em; }

.id-locked-display {
    padding: 8px 10px;
    background: #f5f3ec;
    border: 1.5px solid #e0cba8;
    border-radius: 6px;
    color: #7a5c30;
    font-family: monospace;
    font-size: 0.9em;
}
.locked-notice {
    margin: 0 24px 12px;
    font-size: 0.82em;
    color: #8a6030;
    font-style: italic;
}

/* Champs du formulaire */
.form-fields { padding: 20px 24px; }

.form-group-section { margin-bottom: 24px; }
.form-group-section h3 {
    font-size: 0.95em;
    font-weight: 700;
    color: #667eea;
    border-bottom: 2px solid #e8eaf0;
    padding-bottom: 6px;
    margin-bottom: 14px;
    text-transform: uppercase;
    letter-spacing: 0.03em;
}
.pot-section .form-group-section h3 { color: #c17d42; }

.form-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
    gap: 14px;
}

.form-field {
    padding: 12px 14px;
    border: 1px solid #e4e7ec;
    border-radius: 7px;
    background: #fafbff;
    transition: box-shadow 0.2s;
}
.form-field:focus-within {
    box-shadow: 0 2px 10px rgba(102,126,234,0.12);
    border-color: #c5cff0;
}
.pot-section .form-field { background: #fffaf5; border-color: #f0e4d4; }
.pot-section .form-field:focus-within { border-color: #e0c090; }

.field-header { margin-bottom: 7px; }
.field-header label {
    display: block;
    font-weight: 600;
    font-size: 0.88em;
    color: #333;
    margin-bottom: 4px;
}
/* Mêmes valeurs que le formulaire en ligne (site_form.component.scss) : une
   aide doit se lire à l'identique à l'écran et sur le formulaire emporté. */
.field-help {
    font-size: 0.75em;
    color: #1976D2;
    background: #e8f4fd;
    border-left: 4px solid #2196F3;
    padding: 8px 12px;
    border-radius: 4px;
    line-height: 1.4;
}
/* L'encadré porte la question elle-même ; le reste de l'aide n'est que son
   chemin dans l'arbre des cotations. On réduit donc le contenant pour rendre
   l'encadré dominant. */
.field-help:has(.encadre) { font-size: 0.65em; }
/* Pas de font-size ici : « 1em » vaudrait la taille héritée (donc rien), tout en
   entrant en concurrence avec la compensation appliquée plus bas à l'encadré
   des sous-listes. */
.encadre {
    border: 1px solid #ddd;
    padding: 6px 10px;
    background-color: #f9f9f9;
    border-radius: 4px;
    margin-top: 5px;
    font-style: italic;
    color: #666;
}
/* Une aide « à encadré » est un fil d'Ariane : son texte hors encadré ne sert
   qu'à situer la question dans l'arbre des cotations du kind. Les règles qui
   suivent réduisent l'emprise de ce contexte au profit de l'encadré, qui porte
   la question. Les aides sans aucun encadré ne sont pas touchées : là, tout le
   texte porte de l'information. */

/* Une sous-liste qui ne mène à aucun encadré est une branche morte : elle
   énumère les autres cotations. Les listes de premier niveau sont épargnées.
   Une liste de suffixes factorisés (cf. help-prefix.ts) ne fait pas exception :
   sans encadré, elle n'est qu'une branche morte de plus. */
.field-help:has(.encadre) ul ul:not(:has(.encadre)) {
    display: none;
}
/* Le contexte des sous-listes passe en petit… */
.field-help:has(.encadre) ul ul {
    font-size: 0.8em;
}
/* …une seule fois : pas de réduction cumulée sur les niveaux plus profonds. */
.field-help:has(.encadre) ul ul ul {
    font-size: 1em;
}
/* …et l'encadré garde sa taille : 1/0.8 annule exactement la réduction. */
.field-help:has(.encadre) ul ul .encadre {
    font-size: 1.25em;
}
/* Les li qui ne portent pas l'encadré — avant comme après lui — situent la
   question sans avoir à être lus en entier : deux lignes, puis on défile.
   Celui qui porte une liste de suffixes n'a pas besoin d'exception : si cette
   liste mène à l'encadré, :has(.encadre) l'exempte déjà ; sinon elle est
   masquée, et il ne reste que son libellé à borner. */
.field-help:has(.encadre) ul ul li:not(:has(.encadre)) {
    line-height: 1.4;
    max-height: 2.8em; /* deux lignes à cette hauteur de ligne */
    overflow-y: auto;
    scrollbar-width: thin;
}

.field-input input[type=text],
.field-input input[type=number],
.field-input select,
.field-input textarea {
    width: 100%;
    padding: 8px 10px;
    border: 1.5px solid #ccc;
    border-radius: 5px;
    font-size: 0.93em;
    font-family: inherit;
    background: white;
    transition: border-color 0.2s;
}
.field-input input:focus,
.field-input select:focus,
.field-input textarea:focus {
    border-color: #667eea;
    outline: none;
    box-shadow: 0 0 0 3px rgba(102,126,234,0.12);
}
.pot-section .field-input input:focus,
.pot-section .field-input select:focus {
    border-color: #c17d42;
    box-shadow: 0 0 0 3px rgba(193,125,66,0.12);
}

/* Cotations */
.cotation-group {
    grid-column: 1 / -1;
    background: #f8f6ff;
    border-color: #d4c9f5;
}
.cotation-label {
    font-size: 0.78em;
    font-weight: 800;
    color: #5e3fbe;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 10px;
    padding: 3px 8px;
    background: #ede8ff;
    border-radius: 3px;
    display: inline-block;
}

/* Bouton export */
.actions-bar {
    text-align: center;
    padding: 20px 0 30px;
}
.btn-export {
    padding: 13px 36px;
    background: linear-gradient(135deg, #28a745, #1a8032);
    color: white;
    border: none;
    border-radius: 8px;
    font-size: 1.05em;
    font-weight: 700;
    cursor: pointer;
    box-shadow: 0 4px 14px rgba(40,167,69,0.3);
    transition: transform 0.15s, box-shadow 0.15s;
}
.btn-export:hover { transform: translateY(-2px); box-shadow: 0 6px 18px rgba(40,167,69,0.4); }
`;

export const jsContent = `
const SITES_DATA = {{sitesJson}};

window.addEventListener('DOMContentLoaded', function() {
    // Synchroniser les IDs potentiels dès le chargement
    onMainIdChange();
});

function togglePotential() {
    var show = document.getElementById('includePot').checked;
    document.getElementById('potSection').style.display = show ? 'block' : 'none';
    if (show) syncPotIds();
}

function onMainIdChange() {
    syncPotIds();
    // Afficher info établissement sous le select site
    var siteId = document.getElementById('mainSite').value;
    var site = SITES_DATA.find(function(s) { return s.id === siteId; });
    var infoEl = document.getElementById('siteInfo');
    if (infoEl) {
        var parts = [];
        if (site && site.establishment) parts.push(site.establishment);
        if (site && site.city) parts.push(site.city);
        infoEl.textContent = parts.join(' — ');
    }
}

function syncPotIds() {
    var site = document.getElementById('mainSite').value;
    var bat  = document.getElementById('mainBat').value;
    var sect = document.getElementById('mainSect').value;
    var potSite = site ? site + '_POT' : '—';
    var potBat  = bat  ? bat  + '_POT' : '—';
    var potSect = sect ? sect + '_POT' : '—';
    document.getElementById('potSiteDisplay').textContent = potSite;
    document.getElementById('potBatDisplay').textContent  = potBat;
    document.getElementById('potSectDisplay').textContent = potSect;
    document.getElementById('potSiteHidden').value = site ? potSite : '';
    document.getElementById('potBatHidden').value  = bat  ? potBat  : '';
    document.getElementById('potSectHidden').value = sect ? potSect : '';
}

function exportJsonOffline() {
    var includePot = document.getElementById('includePot').checked;
    var main = {};
    var potential = null;

    document.querySelectorAll('[name^="main_"]').forEach(function(el) {
        var key = el.name.replace(/^main_/, '');
        main[key] = el.value;
    });

    if (includePot) {
        potential = {};
        document.querySelectorAll('[name^="pot_"]').forEach(function(el) {
            var key = el.name.replace(/^pot_/, '');
            potential[key] = el.value;
        });
    }

    var exportObj = { main_form: main };
    if (potential) exportObj.potential_form = potential;

    var dataStr = 'data:text/json;charset=utf-8,' + encodeURIComponent(JSON.stringify(exportObj, null, 2));
    var link = document.createElement('a');
    link.setAttribute('href', dataStr);
    var site = main['Id Site'] || 'site';
    var bat  = main['Id Batiment'] || 'bat';
    link.setAttribute('download', site + '_' + bat + '_offline.json');
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
}
`;
