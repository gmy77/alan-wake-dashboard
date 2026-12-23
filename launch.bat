@echo off
setlocal EnableExtensions
cd /d "%~dp0"

rem Alan Wake Control Panel - avvio con permessi di amministratore.
rem I salvataggi di Alan Wake stanno in OneDrive (Documenti\Remedy): senza admin
rem la scrittura dei file fallisce. Questo script chiede l'elevazione (UAC).

rem Controllo dell'integrita alta (S-1-16-12288): funziona anche se il servizio Server e spento.
whoami /groups | findstr /C:"S-1-16-12288" >nul 2>&1
if errorlevel 1 (
    echo Richiesta dei permessi di amministratore...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

where python >nul 2>&1
if errorlevel 1 (
    echo.
    echo Python non trovato nel PATH. Installa Python 3 oppure avvia server.py a mano.
    echo.
    pause
    exit /b 1
)

title Alan Wake Control Panel - server (chiudi questa finestra per fermare)
echo.
echo  Alan Wake Control Panel
echo  ---------------------------------------------
python "%~dp0server.py" --open
if errorlevel 1 pause
