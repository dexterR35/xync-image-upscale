@echo off
title Xync-image-upscale: start server
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0server.ps1" start %*
if errorlevel 1 pause
