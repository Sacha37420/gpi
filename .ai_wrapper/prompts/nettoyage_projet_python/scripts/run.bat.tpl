@echo off
rem Lance {{NOM_PROGRAMME}} ({{CHEMIN_RELATIF_AFFICHE}}) dans l'environnement
rem du projet. Si l'environnement n'existe pas encore, installe-le d'abord.
rem
rem Ce script n'est pas execute par la passerelle aiw : c'est un livrable, a
rem lancer soi-meme (scripts\{{NOM_SCRIPT}} [arguments...]).
setlocal
cd /d "%~dp0"

if not exist "..\.venv" (
  echo Environnement absent -- installation...
  call install.bat
  if errorlevel 1 exit /b 1
)

call "..\.venv\Scripts\activate.bat"
python "{{CHEMIN_RELATIF_DEPUIS_SCRIPTS}}" %*
