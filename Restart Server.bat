@echo off
title Xync-image-upscale: restart server
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0server.ps1" restart %*
if errorlevel 1 pause
