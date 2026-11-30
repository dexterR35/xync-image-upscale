@echo off
title Xync-image-upscale: stop server
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0server.ps1" stop %*
if errorlevel 1 pause
