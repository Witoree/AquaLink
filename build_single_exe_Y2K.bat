@echo off
rem Compatibilidade com o nome antigo. O novo build evita o onefile do PyInstaller.
call "%~dp0build_portable.bat" %*
exit /b %errorlevel%
