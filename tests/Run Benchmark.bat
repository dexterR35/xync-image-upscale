@echo off
title Xync-image-upscale benchmark
if not defined UPSCALE_COMFY_DIR set "UPSCALE_COMFY_DIR=%~dp0..\..\ComfyUI_windows_portable_nvidia\ComfyUI_windows_portable"
"%UPSCALE_COMFY_DIR%\python_embeded\python.exe" -s "%~dp0benchmark.py" %*
pause
