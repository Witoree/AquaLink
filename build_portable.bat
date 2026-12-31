@echo off
setlocal
if defined AQUALINK_PYTHON (
    "%AQUALINK_PYTHON%" "%~dp0build_portable.py" %*
) else (
    py -3.12 "%~dp0build_portable.py" %*
)
exit /b %errorlevel%
