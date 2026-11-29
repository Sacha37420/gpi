@echo off
setlocal enabledelayedexpansion
rem Installe l'environnement du projet : trouve un interpreteur Python, cree
rem .venv a la racine du projet, y installe les dependances, et s'assure que
rem .venv ne partira jamais dans un commit.
rem
rem Ce script n'est pas execute par la passerelle aiw : c'est un livrable, a
rem lancer soi-meme (scripts\install.bat depuis l'explorateur ou un terminal).
rem
rem Pour imposer un interpreteur precis plutot que la recherche automatique :
rem   set PYTHON_BIN=C:\chemin\vers\python.exe
rem   scripts\install.bat

cd /d "%~dp0.."

if defined PYTHON_BIN (
  echo Python impose par PYTHON_BIN : %PYTHON_BIN%
  goto :python_trouve
)

rem 1) le python du PATH
where python >nul 2>nul
if not errorlevel 1 (
  for /f "delims=" %%P in ('where python') do (
    set "PYTHON_BIN=%%P"
    goto :python_trouve
  )
)
where python3 >nul 2>nul
if not errorlevel 1 (
  for /f "delims=" %%P in ('where python3') do (
    set "PYTHON_BIN=%%P"
    goto :python_trouve
  )
)

rem 2) un python conda (variable d'environnement, puis emplacements usuels --
rem    ajoute les tiens ici si ton installation differe)
if defined CONDA_PREFIX if exist "%CONDA_PREFIX%\python.exe" (
  set "PYTHON_BIN=%CONDA_PREFIX%\python.exe"
  goto :python_trouve
)
if exist "%USERPROFILE%\miniconda3\python.exe" (
  set "PYTHON_BIN=%USERPROFILE%\miniconda3\python.exe"
  goto :python_trouve
)
if exist "%USERPROFILE%\anaconda3\python.exe" (
  set "PYTHON_BIN=%USERPROFILE%\anaconda3\python.exe"
  goto :python_trouve
)

rem 3) le python embarque par un logiciel tiers (Spyder, puis QGIS) --
rem    recherche par motif car le numero de version change d'une installation
rem    a l'autre ; complete si l'utilisateur en cite d'autres
if exist "%LOCALAPPDATA%\spyder-ide\envs\spyder-runtime\python.exe" (
  set "PYTHON_BIN=%LOCALAPPDATA%\spyder-ide\envs\spyder-runtime\python.exe"
  goto :python_trouve
)
for /d %%Q in ("C:\Program Files\QGIS*") do (
  for /d %%P in ("%%~Q\apps\Python*") do (
    if exist "%%~P\python.exe" (
      set "PYTHON_BIN=%%~P\python.exe"
      goto :python_trouve
    )
  )
)

echo [!!] Aucun interpreteur Python trouve ^(PATH, conda, Spyder, QGIS^).
echo Installe Python, ou relance avec :
echo   set PYTHON_BIN=C:\chemin\vers\python.exe ^&^& scripts\install.bat
exit /b 1

:python_trouve
echo Python retenu : %PYTHON_BIN%
"%PYTHON_BIN%" --version

if not exist ".venv" (
  "%PYTHON_BIN%" -m venv .venv
  if errorlevel 1 exit /b 1
)

call ".venv\Scripts\activate.bat"

python -m pip install --upgrade pip
{{COMMANDE_INSTALL_DEPENDANCES}}

findstr /x /c:".venv/" .gitignore >nul 2>nul
if errorlevel 1 (
  echo .venv/>>.gitignore
)

echo Environnement pret. Pour l'activer manuellement : .venv\Scripts\activate.bat
