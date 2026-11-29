@echo off
rem Installation de bout en bout sous Windows.
rem
rem     .ai_wrapper\scripts\install.bat
rem
rem Trouve un Python utilisable, cree l'environnement virtuel, installe le
rem paquet et Chromium, puis inscrit les chemins locaux dans les fichiers de
rem configuration. Reentrant : le relancer repare une installation partielle.
rem
rem Ce qu'il ne peut pas faire : choisir le dossier de travail a votre place.
rem Cette selection ouvre une fenetre et n'appartient qu'a vous.

setlocal enabledelayedexpansion
rem Deux crans, pas un : ce script vit dans `.ai_wrapper\scripts\`. On se place a
rem la racine du depot parce que c'est la que vivent les dossiers imposes par
rem les agents (`.claude\`, `.vscode\`, `.vibe\`), et que l'emplacement de
rem l'environnement virtuel s'y decide (voir plus bas).
pushd "%~dp0..\.."

rem ---------------------------------------------------------- l'interpreteur
rem
rem En deux temps, et c'est la seule facon d'y arriver sur une machine
rem d'entreprise : ce script cherche **un** Python, le premier venu, et delegue
rem a `.ai_wrapper\scripts\find_python.py` la recherche du bon. Ce dernier connait le PATH,
rem le lanceur py, le registre, conda, QGIS, OSGeo4W, Spyder, ArcGIS Pro,
rem WinPython, uv et pyenv, les interroge un par un et les classe.
rem
rem La liste ci-dessous n'a donc pas a etre exhaustive : elle sert a demarrer,
rem meme avec un interpreteur trop vieux pour le projet.

echo Recherche d'un interpreteur Python...

set "BOOT="
call :boot "%AIW_PYTHON%"
if not defined BOOT call :bootwhich py
if not defined BOOT call :bootwhich python
if not defined BOOT call :bootwhich python3
if not defined BOOT call :bootscan

if not defined BOOT (
    echo.
    echo [!!] Aucun interpreteur Python n'a ete trouve sur cette machine.
    echo      Cherche dans : %%AIW_PYTHON%%, le PATH, les emplacements habituels
    echo      de python.org, conda, QGIS, OSGeo4W, Spyder, ArcGIS Pro, pyenv et uv.
    echo.
    echo      Installation, sans droits administrateur :
    echo          winget install --id Python.Python.3.12 --source winget
    echo      Puis FERMEZ ET ROUVREZ ce terminal, et relancez ce script.
    echo.
    echo      Ou indiquez-en un vous-meme :
    echo          set AIW_PYTHON=C:\chemin\vers\python.exe
    echo          .ai_wrapper\scripts\install.bat
    goto :fail
)

rem La sortie standard de `find_python.py` ne porte que le chemin retenu ; le
rem tableau des candidats et les avertissements partent sur stderr et s'affichent
rem donc directement. Le passage par un fichier evite les pieges de guillemets
rem de `for /f` quand le chemin de l'amorce contient des espaces.
if not defined TEMP set "TEMP=%CD%"
set "REPONSE=%TEMP%\aiw_find_python.txt"
"%BOOT%" ".ai_wrapper\scripts\find_python.py" > "%REPONSE%"
if errorlevel 1 (
    del "%REPONSE%" >nul 2>&1
    goto :fail
)
set "PYTHON="
set /p PYTHON=<"%REPONSE%"
del "%REPONSE%" >nul 2>&1

if not defined PYTHON goto :fail
if not exist "%PYTHON%" (
    echo [!!] L'interpreteur retenu a disparu : %PYTHON%
    goto :fail
)

rem `call` en tete de commande : sans lui, `for /f` confie la ligne a `cmd /c`,
rem qui retire le premier et le dernier guillemet des qu'il y en a plus de deux
rem -- le chemin de l'interpreteur se retrouve coupe, et la commande introuvable.
for /f "usebackq delims=" %%v in (`call "%PYTHON%" -c "import platform;print(platform.python_version())"`) do set "PYVER=%%v"
echo [ok] %PYTHON% (!PYVER!)

rem ------------------------------------------------------------------ paquet
rem
rem Ou vit l'environnement depend de ce qu'est ce depot, et le marqueur
rem `.ai_wrapper\.installed` -- pose par `integrate.py` -- distingue les deux :
rem
rem * depot INVITE (marqueur present) : l'environnement descend sous
rem   `.ai_wrapper\.venv`. Un projet Python porte deja son `.venv` a la racine ;
rem   installer la passerelle dedans y verserait numpy, pandas, geopandas,
rem   rasterio, pytest et ruff, avec les conflits de versions que cela suppose.
rem * depot SOURCE (marqueur absent) : `.venv` a la racine, disposition
rem   historique, ou la passerelle *est* le projet.
rem
rem `configure.py` cherche dans le meme ordre, et le bloc `.gitignore` pose chez
rem l'hote ignore `.ai_wrapper/.venv/`.
if exist ".ai_wrapper\.installed" (
    set "VENV_DIR=.ai_wrapper\.venv"
) else (
    set "VENV_DIR=.venv"
)

rem Un environnement deja present n'est jamais recree : il porte l'installation
rem en cours, et l'effacer d'office ferait perdre plusieurs centaines de Mo pour
rem une execution qui ne devait rien changer. Mais s'il vient d'un autre
rem interpreteur que celui retenu, il faut le dire : sinon la recherche aurait
rem trouve le bon Python sans que rien ne s'en serve.
if exist "!VENV_DIR!\Scripts\python.exe" (
    set "VBASE="
    set "PBASE="
    for /f "usebackq delims=" %%b in (`call "!VENV_DIR!\Scripts\python.exe" -c "import sys;print(sys.base_prefix)" 2^>nul`) do set "VBASE=%%b"
    for /f "usebackq delims=" %%b in (`call "%PYTHON%" -c "import sys;print(sys.base_prefix)" 2^>nul`) do set "PBASE=%%b"
    if /i not "!VBASE!"=="!PBASE!" (
        echo [--] L'environnement !VENV_DIR! existant vient d'un autre interpreteur :
        echo          !VBASE!
        echo      Il est conserve tel quel. Pour repartir de celui retenu ci-dessus :
        echo          rmdir /s /q !VENV_DIR!
        echo      puis relancez ce script.
    )
)

if not exist "!VENV_DIR!\Scripts\python.exe" (
    echo Creation de l'environnement virtuel...
    "%PYTHON%" -m venv "!VENV_DIR!"
    if errorlevel 1 goto :fail
)
set "VENV=!VENV_DIR!\Scripts\python.exe"
echo [ok] environnement virtuel : %CD%\!VENV_DIR!

echo Installation du paquet et de ses dependances...
"%VENV%" -m pip install --quiet --upgrade pip
rem `.ai_wrapper[dev]` et non `.[dev]` : le `pyproject.toml` est descendu avec
rem les sources, pour qu'un depot invite garde le sien a la racine sans collision.
"%VENV%" -m pip install --quiet -e ".ai_wrapper[dev]"
if errorlevel 1 goto :fail
echo [ok] paquet installe

echo Installation de Chromium pour Playwright (peut prendre une minute)...
"%VENV%" -m playwright install chromium
if errorlevel 1 (
    echo [--] Chromium non installe. Les outils navigateur ne fonctionneront pas.
    echo      Reessayez plus tard : !VENV! -m playwright install chromium
) else (
    echo [ok] Chromium installe
)

rem ----------------------------------------------------------------- chemins

echo Inscription des chemins locaux...
"%VENV%" .ai_wrapper\scripts\configure.py
if errorlevel 1 goto :fail

rem --------------------------------------------------------------- controles

rem Sans tkinter, la selection du dossier autorise est IMPOSSIBLE sous Windows :
rem `_windows_folder` n'a pas d'equivalent natif et leve Unavailable. La
rem validation, elle, retombe sur une MessageBox oui/non, sans memorisation.
rem Le cas se presente avec les distributions portables et le zip embarquable de
rem python.org, qui n'embarquent pas tkinter. Le dire ici plutot qu'au premier
rem appel : une installation qui s'annonce reussie et ne selectionne aucun
rem dossier est la panne la plus couteuse a diagnostiquer.
"%VENV%" -c "import tkinter" >nul 2>&1
if errorlevel 1 (
    echo.
    echo [KO] tkinter est ABSENT de cet interpreteur.
    echo      La selection du dossier autorise sera impossible, donc la
    echo      passerelle restera inutilisable : aucun fichier lisible, aucune
    echo      commande executable.
    echo.
    echo      Prenez une distribution qui embarque tkinter :
    echo        - l'installateur python.org, option "pour moi uniquement"
    echo          ^(pas de droits administrateur necessaires^)
    echo        - WinPython, portable, en zip
    echo        - uv python install 3.12
    echo      puis : set AIW_PYTHON=chemin\vers\python.exe ^&^& .ai_wrapper\scripts\install.bat
    echo.
    echo      Pour revoir ce que la machine offre, avec la colonne tkinter :
    echo          "%PYTHON%" .ai_wrapper\scripts\find_python.py --list
    echo.
) else (
    echo [ok] tkinter present
)

echo.
"%VENV%" -m aiw.cli doctor

echo.
echo ------------------------------------------------------------------------
echo Il reste une etape, et elle vous appartient : choisir le dossier dans
echo lequel l'IA sera autorisee a travailler. Tant que ce choix n'est pas
echo fait, aucun fichier n'est lisible et aucune commande n'est executable.
echo.
echo     !VENV_DIR!\Scripts\aiw select-workspace    ^(ouvre une fenetre^)
echo     !VENV_DIR!\Scripts\aiw test-dialog         ^(verifie la validation^)
echo.
echo `test-dialog` est le test qui compte : si aucune fenetre n'apparait, le
echo serveur refusera toute action sensible, par construction.
echo ------------------------------------------------------------------------
popd
endlocal
exit /b 0

rem ---------------------------------------------------------------- routines

rem Retient un candidat d'amorce : il suffit qu'il reponde et qu'il soit en 3.6
rem ou plus, seule exigence de `find_python.py`. La version du projet, elle, est
rem verifiee par ce dernier -- l'amorce peut tres bien etre trop vieille.
rem
rem Le raccourci du Microsoft Store est ecarte : il ouvre la boutique au lieu de
rem lancer Python, et n'affiche donc rien d'exploitable ici.
:boot
if defined BOOT goto :eof
set "CAND=%~1"
if not defined CAND goto :eof
if not exist "!CAND!" goto :eof
echo !CAND! | findstr /i "WindowsApps" >nul
if not errorlevel 1 goto :eof
"!CAND!" -c "import sys; sys.exit(0 if sys.version_info >= (3, 6) else 1)" >nul 2>&1
if errorlevel 1 goto :eof
set "BOOT=!CAND!"
goto :eof

rem Resout un nom via le PATH puis le teste.
:bootwhich
for /f "usebackq delims=" %%p in (`where %~1 2^>nul`) do call :boot "%%p"
goto :eof

rem Emplacements ou un Python existe sans etre dans le PATH. Le cas courant sur
rem un poste d'entreprise : QGIS et Anaconda s'installent sans rien y ajouter.
:bootscan
for /d %%d in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :boot "%%d\python.exe"
for /d %%d in ("C:\Python3*") do call :boot "%%d\python.exe"
call :boot "%USERPROFILE%\anaconda3\python.exe"
call :boot "%USERPROFILE%\miniconda3\python.exe"
call :boot "%USERPROFILE%\miniforge3\python.exe"
call :boot "%USERPROFILE%\mambaforge\python.exe"
call :boot "%LOCALAPPDATA%\miniforge3\python.exe"
call :boot "%LOCALAPPDATA%\Continuum\anaconda3\python.exe"
call :boot "%ProgramData%\Anaconda3\python.exe"
call :boot "%ProgramData%\Miniconda3\python.exe"
for /d %%d in ("%ProgramFiles%\QGIS *") do call :boot "%%d\bin\python3.exe"
for /d %%d in ("%ProgramFiles%\QGIS *") do call :boot "%%d\bin\python.exe"
call :boot "C:\OSGeo4W\bin\python3.exe"
call :boot "C:\OSGeo4W\bin\python.exe"
call :boot "C:\OSGeo4W64\bin\python3.exe"
call :boot "C:\OSGeo4W64\bin\python.exe"
call :boot "%LOCALAPPDATA%\Programs\Spyder\Python\python.exe"
for /d %%d in ("%ProgramFiles%\ArcGIS\Pro\bin\Python\envs\*") do call :boot "%%d\python.exe"
for /d %%d in ("%USERPROFILE%\.pyenv\pyenv-win\versions\*") do call :boot "%%d\python.exe"
for /d %%d in ("%LOCALAPPDATA%\uv\python\*") do call :boot "%%d\python.exe"
goto :eof

:fail
echo.
echo [!!] Installation interrompue.
popd
endlocal
exit /b 1
