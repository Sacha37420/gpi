-- Phase 2 (to_do_calculate.md) — bibliothèque de fonctions SQL "runtime" pour le
-- compilateur AST JSON -> SQL. Chaque fonction reproduit fidèlement la sémantique
-- de la méthode Python correspondante dans ExcelCalculator.py (backend/pyabcd/api/v1/Excel/ExcelCalculator.py).
--
-- Convention : toutes les fonctions opèrent sur du `text` en entrée (les valeurs
-- passent par les colonnes {tablename}inputs/{tablename}default, elles-mêmes de
-- type dynamique — cf. BDD_set._promote_column_if_needed — donc castées en text
-- au moment de l'appel par le compilateur) et sont marquées IMMUTABLE (résultat
-- déterministe pour des entrées données, permet à Postgres de les traiter comme
-- de simples expressions dans une requête set-based).
--
-- IMPORTANT (divergence assumée vis-à-vis de Python, cf. échange Phase 2 du
-- 2026-08-04) : côté Python, une opérande invalide sur <,>,<=,>=,INT,POWER lève
-- une exception qui exclut CETTE cellule pour CE bâtiment (`not_calculated`),
-- sans affecter les autres bâtiments. Une requête SQL unique par kind ne peut pas
-- reproduire cette isolation ligne par ligne sans y perdre l'essentiel du gain de
-- perf (option rejetée : boucle PL/pgSQL par bâtiment). Toutes les fonctions
-- ci-dessous renvoient donc NULL plutôt que de lever une exception qui
-- avorterait le batch entier. Ce NULL doit être traité comme l'équivalent SQL
-- d'un `not_calculated` Python — à comparer explicitement (pas juste "égal ou
-- pas") lors de la validation de parité en Phase 3.
--
-- CONVENTION NULL vs '' (IMPORTANT, distincte de la note ci-dessus) : NULL est
-- réservé EXCLUSIVEMENT au signal "échec propagé" (équivalent d'une exception
-- Python qui remonterait jusqu'à la cellule englobante). Une valeur d'entrée
-- manquante en base (colonne NULL dans {tablename}inputs/default) DOIT être
-- convertie en chaîne vide '' par le compilateur AU POINT DE RÉFÉRENCE (avant
-- d'atteindre ces fonctions), pour reproduire __interprete_value(None) -> ""
-- côté Python. Ainsi excel_to_float(NULL) ne peut se produire QUE par
-- propagation d'un échec imbriqué (ex. VLOOKUP sans correspondance, comparaison
-- sur une valeur non numérique) et DOIT rester NULL (pas de repli à 0), sans
-- quoi un échec serait silencieusement absorbé en 0 par un SUM/MAX englobant —
-- exactement le genre de divergence silencieuse que ce projet doit éviter.

CREATE SCHEMA IF NOT EXISTS pyabcd;

-- ── Conversion numérique "arithmétique" (contexte SUM/MAX/MIN/DIFF/MULT/DIV/NEG) ──
-- Reproduit ExcelCalculator.__to_float : chaîne vide -> 0 (valeur légitime,
-- jamais un échec ici), suppression des zéros de tête, virgule -> point
-- décimal. NULL en entrée = échec propagé (cf. convention ci-dessus) -> NULL en
-- sortie, PAS 0 (divergence avec __to_float(None)==0.0 assumée : ce chemin
-- Python n'est en pratique jamais atteint une fois le graphe correctement
-- ordonné — cf. commentaire détaillé dans le rapport Phase 2).
CREATE OR REPLACE FUNCTION pyabcd.excel_to_float(val text) RETURNS double precision AS $$
DECLARE
    s text;
BEGIN
    IF val IS NULL THEN RETURN NULL; END IF;
    IF val = '' THEN RETURN 0.0; END IF;
    s := val;
    WHILE length(s) > 1 AND left(s, 1) = '0' AND substr(s, 2, 1) NOT IN ('.', ',') LOOP
        s := substr(s, 2);
    END LOOP;
    RETURN replace(s, ',', '.')::double precision;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;  -- cf. note de divergence en tête de fichier : NULL au lieu de raise
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── Tentative de parsing "stricte" (contexte = et INT) ──
-- Reproduit le try/except float(x.replace(',','.')) inline de excel_egual
-- (PAS __to_float : ici une chaîne vide NE VAUT PAS 0, elle échoue au
-- parsing, comme float("") lève ValueError côté Python). C'est ce qui permet
-- à "=" de distinguer '' de '0' et de retomber sur la comparaison texte.
--
-- Les comparateurs d'ordre (<, <=, >, >=) n'utilisent PLUS cette fonction
-- depuis le 2026-11-17 : ils passent par excel_compare_operand, où une valeur
-- absente vaut 0. "=" est délibérément resté en dehors de ce changement (cf.
-- note au-dessus de excel_compare_operand).
CREATE OR REPLACE FUNCTION pyabcd.excel_try_parse_float_strict(val text) RETURNS double precision AS $$
BEGIN
    IF val IS NULL OR val = '' THEN RETURN NULL; END IF;
    RETURN replace(val, ',', '.')::double precision;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── excel_egual (opérateur "=") ──
-- Truth table exacte (cf. analyse Phase 2) :
--   - a et b tous deux NULL/'' -> TRUE
--   - un seul des deux NULL (l'autre non vide)                -> FALSE
--   - les deux parsent comme nombre (virgule ou point)         -> égalité numérique
--   - les deux ne parsent PAS comme nombre                     -> égalité texte insensible à la casse
--   - un seul des deux parse comme nombre (l'autre texte pur)  -> FALSE (comparaison de types différents en Python)
CREATE OR REPLACE FUNCTION pyabcd.excel_equal(a text, b text) RETURNS boolean AS $$
DECLARE
    fa double precision;
    fb double precision;
BEGIN
    IF (a IS NULL OR a = '') AND (b IS NULL OR b = '') THEN RETURN TRUE; END IF;
    IF a IS NULL OR b IS NULL THEN RETURN FALSE; END IF;
    fa := pyabcd.excel_try_parse_float_strict(a);
    fb := pyabcd.excel_try_parse_float_strict(b);
    IF fa IS NOT NULL AND fb IS NOT NULL THEN
        RETURN fa = fb;
    ELSIF fa IS NULL AND fb IS NULL THEN
        RETURN lower(a) = lower(b);
    ELSE
        RETURN FALSE;
    END IF;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── Opérande d'une comparaison d'ordre (<, <=, >, >=) ──
-- Pendant SQL de ExcelCalculator.__to_float_comparaison (2026-11-17).
--
-- Une valeur ABSENTE vaut 0, comme dans excel_to_float (contexte
-- arithmétique). '' est ce que le compilateur produit pour une colonne vide en
-- base (COALESCE au point de référence, cf. convention en tête de fichier) :
-- jusqu'ici une seule donnée manquante dans la condition d'un IF rendait NULL,
-- donc toute la cellule, là où la même donnée dans une somme valait zéro. Deux
-- règles pour un même vide, dans un même classeur.
--
-- NULL reste NULL, et c'est la SEULE asymétrie assumée avec le moteur Python
-- (où None vaut 0 ici). Par la convention de ce fichier, NULL n'est jamais une
-- valeur absente — celles-ci arrivent en '' — mais exclusivement un échec
-- propagé : VLOOKUP sans correspondance, cellule amont non calculée, texte non
-- numérique en aval. Le ramener à 0 ferait d'un calcul raté un « 0 »
-- affirmatif, indiscernable d'un vrai zéro, et le IF englobant choisirait une
-- branche en toute confiance sur un résultat inventé. Côté Python l'asymétrie
-- est sans portée : None n'est pas atteignable à cette place, __calculated()
-- diffère la cellule tant qu'une de ses références rend None.
--
-- Un texte non numérique ('abc') reste un échec : il n'a pas de place sur un
-- axe ordonné.
CREATE OR REPLACE FUNCTION pyabcd.excel_compare_operand(val text) RETURNS double precision AS $$
BEGIN
    IF val IS NULL THEN RETURN NULL; END IF;
    IF val = '' THEN RETURN 0.0; END IF;
    RETURN replace(val, ',', '.')::double precision;
EXCEPTION WHEN OTHERS THEN
    RETURN NULL;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── Comparateurs <, >, <=, >= ──
-- Python : les deux opérandes doivent être numériques OU absentes (cf.
-- excel_compare_operand), sinon exception -> not_calculated. Ici : NULL
-- (cf. note de divergence en tête de fichier).
CREATE OR REPLACE FUNCTION pyabcd.excel_less_eq(a text, b text) RETURNS boolean AS $$  -- "<="
DECLARE fa double precision; fb double precision;
BEGIN
    fa := pyabcd.excel_compare_operand(a);
    fb := pyabcd.excel_compare_operand(b);
    IF fa IS NULL OR fb IS NULL THEN RETURN NULL; END IF;
    RETURN fa <= fb;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION pyabcd.excel_less(a text, b text) RETURNS boolean AS $$  -- "<"
DECLARE fa double precision; fb double precision;
BEGIN
    fa := pyabcd.excel_compare_operand(a);
    fb := pyabcd.excel_compare_operand(b);
    IF fa IS NULL OR fb IS NULL THEN RETURN NULL; END IF;
    RETURN fa < fb;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION pyabcd.excel_more_eq(a text, b text) RETURNS boolean AS $$  -- ">="
DECLARE fa double precision; fb double precision;
BEGIN
    fa := pyabcd.excel_compare_operand(a);
    fb := pyabcd.excel_compare_operand(b);
    IF fa IS NULL OR fb IS NULL THEN RETURN NULL; END IF;
    RETURN fa >= fb;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE OR REPLACE FUNCTION pyabcd.excel_more(a text, b text) RETURNS boolean AS $$  -- ">"
DECLARE fa double precision; fb double precision;
BEGIN
    fa := pyabcd.excel_compare_operand(a);
    fb := pyabcd.excel_compare_operand(b);
    IF fa IS NULL OR fb IS NULL THEN RETURN NULL; END IF;
    RETURN fa > fb;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── INT (troncature vers zéro) ──
-- DIVERGENCE INTENTIONNELLE ET DOCUMENTÉE (cf. tests Phase 2, 2026-08-04) :
-- côté Python, excel_int fait `int(values[0])` — si l'argument résolu est déjà
-- un float (résultat d'un sous-calcul, ex. +/-/*//), Python tronque
-- normalement (int(5.9) == 5) ; mais si l'argument résolu est une STRING
-- décimale (ex. valeur brute d'un input non convertie, "5.9"), `int("5.9")`
-- lève ValueError côté Python (int() n'accepte pas de string décimale) ->
-- cellule not_calculated. Sur les 164 appels INT réels, 140 référencent
-- directement une cellule (dépend du type au moment de la résolution, ambigu
-- sans rejouer tout le graphe), 24 un "+" (résultat toujours float, jamais de
-- divergence dans ce cas). Cette fonction SQL tronque TOUJOURS via parsing
-- numérique, qu'il s'agisse d'un entier ou d'un décimal — plus robuste que
-- l'original mais potentiellement divergente si une vraie valeur de production
-- est une string décimale directement passée à INT. À surveiller
-- explicitement en Phase 3 (comparer les cellules INT une par une).
CREATE OR REPLACE FUNCTION pyabcd.excel_int(val text) RETURNS bigint AS $$
DECLARE f double precision;
BEGIN
    f := pyabcd.excel_try_parse_float_strict(val);
    IF f IS NULL THEN RETURN NULL; END IF;
    RETURN trunc(f)::bigint;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── Normalisation pour VLOOKUP flou (reproduit _normalize_for_lookup) ──
CREATE OR REPLACE FUNCTION pyabcd.excel_normalize_for_lookup(val text) RETURNS text AS $$
DECLARE
    s text;
    parts text[];
    i int;
BEGIN
    IF val IS NULL THEN RETURN NULL; END IF;
    s := val;
    s := replace(s, chr(8217), '''');  -- U+2019 apostrophe typographique
    s := replace(s, chr(8216), '''');  -- U+2018
    s := replace(s, chr(160), ' ');    -- U+00A0 espace insécable
    s := replace(s, chr(13), ' ');     -- \r
    s := replace(s, chr(10), ' ');     -- \n
    parts := string_to_array(s, ';');
    FOR i IN 1..COALESCE(array_length(parts, 1), 0) LOOP
        parts[i] := btrim(parts[i]);
    END LOOP;
    s := array_to_string(parts, ';');
    s := btrim(regexp_replace(s, '\s+', ' ', 'g'));
    RETURN s;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- ── VLOOKUP (reproduit excel_vlookup, avec un repli flou par similarité) ──
-- table_rows : tableau JSONB de lignes, chaque ligne un tableau JSONB de valeurs
-- texte (ex: [["Ecole","1"],["Bureau","2"]]) — construit par le compilateur au
-- moment de la génération SQL (la table est toujours une plage de cellules
-- littérales constantes, résolue une fois par kind, jamais par bâtiment — cf.
-- vérification empirique Phase 2 : 877/877 cellules des 29 plages VLOOKUP
-- réelles sont des littéraux, aucune formule).
-- col_index : 1-based, peut être une expression calculée (45/138 appels réels).
-- range_lookup n'est jamais utilisé dans le corps de excel_vlookup côté Python
-- (argument mort) : volontairement absent ici.
--
-- Tentatives 1/2/2.5 : identiques à excel_vlookup côté Python (égalité stricte,
-- égalité normalisée, retraitement des espaces). Tentative 3 (dernier repli) :
-- DIVERGENCE ASSUMÉE ET DEMANDÉE EXPLICITEMENT PAR L'UTILISATEUR (2026-08-04).
-- Python tronque à 20 caractères et compare en préfixe ; remplacé ici par un
-- vrai calcul de similarité de trigrammes (pg_trgm.similarity(), extension
-- CREATE EXTENSION pg_trgm activée sur cette base) sur les valeurs normalisées,
-- jugé plus robuste/propre qu'un match de préfixe. Seuil 0.3 = seuil par
-- défaut de pg_trgm (pg_trgm.similarity_threshold). Aucune correspondance sous
-- ce seuil -> NULL, comme pour toute autre tentative infructueuse. Aucune
-- divergence observée sur les 138 appels VLOOKUP réels des 9 kinds (validés à
-- 0 divergence avant ce changement, revalidés après) : aucun n'atteint ce
-- repli en pratique, les tentatives 1/2/2.5 suffisent toujours sur les
-- données actuelles — ce chemin reste néanmoins présent, à surveiller
-- explicitement en Phase 3 s'il venait à être exercé par de nouvelles données.
CREATE OR REPLACE FUNCTION pyabcd.excel_vlookup(lookup_value text, table_rows jsonb, col_index int) RETURNS text AS $$
DECLARE
    row jsonb;
    cell text;
    lookup_norm text;
    cell_norm text;
    lookup_retry text;
    best_target text;
    best_sim real;
BEGIN
    IF table_rows IS NULL OR jsonb_array_length(table_rows) = 0 OR col_index IS NULL THEN
        RETURN NULL;
    END IF;

    -- Tentative 1 : égalité stricte (excel_egual), sans normalisation
    FOR row IN SELECT * FROM jsonb_array_elements(table_rows) LOOP
        IF jsonb_array_length(row) >= col_index THEN
            cell := row->>0;
            IF pyabcd.excel_equal(cell, lookup_value) THEN
                RETURN row->>(col_index - 1);
            END IF;
        END IF;
    END LOOP;

    -- Tentative 2 : égalité après normalisation des deux côtés
    lookup_norm := pyabcd.excel_normalize_for_lookup(lookup_value);
    FOR row IN SELECT * FROM jsonb_array_elements(table_rows) LOOP
        IF jsonb_array_length(row) >= col_index THEN
            cell := row->>0;
            cell_norm := pyabcd.excel_normalize_for_lookup(cell);
            IF pyabcd.excel_equal(cell_norm, lookup_norm) THEN
                RETURN row->>(col_index - 1);
            END IF;
        END IF;
    END LOOP;

    -- Tentative 2.5 : retraitement spécifique des espaces doubles / espaces
    -- autour des ';' sur lookup_value SEULEMENT, puis nouvel essai des
    -- tentatives 1+2 (reproduit l'appel récursif de excel_vlookup côté Python)
    IF lookup_value LIKE '%  %' OR lookup_value LIKE '% ;%' OR lookup_value LIKE '%; %' THEN
        lookup_retry := replace(replace(replace(lookup_value, '  ', ' '), ' ;', ';'), '; ', ';');
        FOR row IN SELECT * FROM jsonb_array_elements(table_rows) LOOP
            IF jsonb_array_length(row) >= col_index THEN
                cell := row->>0;
                IF pyabcd.excel_equal(cell, lookup_retry) THEN
                    RETURN row->>(col_index - 1);
                END IF;
                cell_norm := pyabcd.excel_normalize_for_lookup(cell);
                IF pyabcd.excel_equal(cell_norm, pyabcd.excel_normalize_for_lookup(lookup_retry)) THEN
                    RETURN row->>(col_index - 1);
                END IF;
            END IF;
        END LOOP;
    END IF;

    -- Tentative 3 : repli flou par similarité de trigrammes (cf. note de
    -- divergence assumée en tête de fonction) — meilleure ligne selon
    -- similarity() sur les valeurs normalisées, acceptée seulement au-delà du
    -- seuil pg_trgm par défaut (0.3).
    SELECT r.target, r.sim INTO best_target, best_sim
    FROM (
        SELECT
            elem->>(col_index - 1) AS target,
            similarity(pyabcd.excel_normalize_for_lookup(elem->>0), lookup_norm) AS sim
        FROM jsonb_array_elements(table_rows) AS elem
        WHERE jsonb_array_length(elem) >= col_index
    ) r
    ORDER BY r.sim DESC
    LIMIT 1;

    IF best_sim IS NOT NULL AND best_sim >= 0.3 THEN
        RETURN best_target;
    END IF;

    -- Aucune correspondance : Python lève ValueError (-> not_calculated pour ce
    -- bâtiment). Ici : NULL (cf. note de divergence en tête de fichier).
    RETURN NULL;
END;
$$ LANGUAGE plpgsql IMMUTABLE;
