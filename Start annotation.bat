@echo off
rem RootAnnotator: double-click to start drawing. The page opens in your browser by itself.
rem Keep this black window open while you work; close it when you have finished.
setlocal
title RootAnnotator
cd /d "%~dp0"

set "PY=%LOCALAPPDATA%\Python\pythoncore-3.14-64\python.exe"
if exist "%PY%" goto run_exe

where py >nul 2>nul
if errorlevel 1 goto try_path
py -3 -c "import sys" >nul 2>nul
if errorlevel 1 goto try_path
set "PY=py -3"
goto run_cmd

:try_path
where python >nul 2>nul
if errorlevel 1 goto no_python
python -c "import sys" >nul 2>nul
if errorlevel 1 goto no_python
set "PY=python"
goto run_cmd

:no_python
echo Python 3 was not found on this computer.
echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH" during the installation.
echo Then double-click "Start annotation.bat" again.
goto end

:run_exe
"%PY%" "%~dp0app\annotate_server.py" %*
goto end

:run_cmd
%PY% "%~dp0app\annotate_server.py" %*

:end
echo.
echo RootAnnotator has stopped. If it stopped with a message, the message is above.
pause
endlocal
