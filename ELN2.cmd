@echo off
rem ELN 2.0 launcher - double click
setlocal
set "ROOT=%~dp0"
set "PYW=C:\Users\super\miniconda3\pythonw.exe"
if not exist "%PYW%" set "PYW=pythonw.exe"
start "" "%PYW%" "%ROOT%backend\shell.py"
