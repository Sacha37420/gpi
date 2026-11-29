@echo off
rem Installe la passerelle dans un depot tiers, de bout en bout.
rem
rem     .ai_wrapper\scripts\integrate.bat                 (ouvre un selecteur)
rem     .ai_wrapper\scripts\integrate.bat C:\chemin\depot (sans fenetre)
rem
rem Trois etapes, dans cet ordre :
rem   1. choisir le depot cible ;
rem   2. `integrate.py` y copie la charge utile et fusionne les fichiers
rem      partages -- en mise a jour si la passerelle y est deja ;
rem   3. l'installeur de la CIBLE y cree son environnement et inscrit ses
rem      chemins locaux.
rem
rem Ce qu'il ne fait PAS : desinstaller avant de reinstaller. Voir l'etape 2.
rem
rem Ce qu'il ne peut pas faire : choisir le dossier de travail de l'IA. Cette
rem selection-la se fait dans la cible, apres coup, et n'appartient qu'a vous.

setlocal enabledelayedexpansion
rem Deux crans : ce script vit dans `.ai_wrapper\scripts\`. On se place a la
rem racine du depot SOURCE, celui qui porte la passerelle a installer.
pushd "%~dp0..\.."

rem ---------------------------------------------------------- l'interpreteur
rem
rem Bien plus court que dans `install.bat`, et c'est justifie : on integre
rem depuis un depot ou la passerelle est **deja installee**, donc son `.venv`
rem existe. Les deux replis couvrent le cas ou l'on integre depuis un clone
rem frais -- `integrate.py` ne depend que de la bibliotheque standard, n'importe
rem quel Python recent fait l'affaire.

set "PY="
if exist ".ai_wrapper\.venv\Scripts\python.exe" set "PY=.ai_wrapper\.venv\Scripts\python.exe"
if not defined PY if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if not defined PY call :which py
if not defined PY call :which python

if not defined PY (
    echo [!!] Aucun interpreteur Python trouve.
    echo      Installez d'abord la passerelle ici : .ai_wrapper\scripts\install.bat
    goto :fail
)

rem ------------------------------------------------------------------ la cible

set "CIBLE=%~1"
if not defined CIBLE (
    echo Choisissez le depot dans lequel installer la passerelle...
    if not defined TEMP set "TEMP=%CD%"
    set "REPONSE=%TEMP%\aiw_integrate_cible.txt"
    "%PY%" ".ai_wrapper\scripts\select_folder.py" "Depot dans lequel installer la passerelle aiw" ".ai_wrapper\scripts\integrate.bat <chemin-du-depot>" > "!REPONSE!"
    set "CODE=!errorlevel!"
    set /p CIBLE=<"!REPONSE!"
    del "!REPONSE!" >nul 2>&1
    if not "!CODE!"=="0" goto :fail
)

if not defined CIBLE goto :fail
if not exist "%CIBLE%\" (
    echo [!!] Dossier introuvable : %CIBLE%
    goto :fail
)
echo [ok] cible : %CIBLE%

rem ------------------------------------------------- installation ou mise a jour
rem
rem Le manifeste `.ai_wrapper.json` vit a la racine de l'hote et signe une
rem installation existante. Sa presence decide du mode, et `integrate.py` refuse
rem de toute facon d'ecraser sans `--update` : on lui evite seulement un
rem aller-retour.
rem
rem On ne desinstalle JAMAIS d'abord. `--update` remplace toute la charge
rem utile et retire les fichiers obsoletes, retouches comprises ; un
rem `--uninstall` prealable ne ferait que perdre le manifeste qui dit lesquels.

set "MODE="
if exist "%CIBLE%\.ai_wrapper.json" (
    set "MODE=--update"
    echo [--] Installation existante detectee : mise a jour.
)

echo.
echo Copie de la charge utile...
"%PY%" ".ai_wrapper\scripts\integrate.py" "%CIBLE%" %MODE%
if errorlevel 1 goto :fail

rem ------------------------------------------------- environnement de la cible
rem
rem C'est l'installeur de la CIBLE qui finit le travail, pas une reimplementation
rem ici : il cree l'environnement virtuel, installe le paquet et Chromium, puis
rem lance `configure.py` -- qui inscrit les chemins de cette machine et complete
rem la liste d'outils de `.vibe/config.toml`. Le refaire a la main ferait deux
rem installeurs a maintenir, et c'est le second qui prendrait du retard.

if not exist "%CIBLE%\.ai_wrapper\scripts\install.bat" (
    echo.
    echo [!!] L'installeur de la cible est absent apres la copie :
    echo          %CIBLE%\.ai_wrapper\scripts\install.bat
    goto :fail
)

echo.
echo Installation dans la cible...
pushd "%CIBLE%"
call ".ai_wrapper\scripts\install.bat"
set "CODE=%errorlevel%"
popd
if not "%CODE%"=="0" goto :fail

echo.
echo ------------------------------------------------------------------------
echo Passerelle installee dans :
echo     %CIBLE%
echo.
echo Il reste une etape, et elle appartient a l'utilisateur de ce depot-la :
echo choisir le dossier dans lequel l'IA sera autorisee a travailler.
echo ------------------------------------------------------------------------
popd
endlocal
exit /b 0

rem ---------------------------------------------------------------- routines

:which
if defined PY goto :eof
for /f "usebackq delims=" %%p in (`where %~1 2^>nul`) do (
    if not defined PY (
        rem Le raccourci du Microsoft Store ouvre la boutique au lieu de lancer
        rem Python : il repond, mais ne calcule rien.
        echo %%p | findstr /i "WindowsApps" >nul
        if errorlevel 1 set "PY=%%p"
    )
)
goto :eof

:fail
echo.
echo [!!] Integration interrompue.
popd
endlocal
exit /b 1
