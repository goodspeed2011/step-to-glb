@echo off
rem step-to-glb launcher (Windows): runs step2glb.py with a working Python 3.
rem Tries py, python, python3 on PATH (the Microsoft Store stubs fail the test and are skipped),
rem then the Python that ships inside FreeCAD - so FreeCAD is the only real requirement.
setlocal
set "S2G=%~dp0step2glb.py"
set "PY="
for %%P in (py python python3) do if not defined PY (
  %%P -c "import sys; sys.exit(sys.version_info[0] != 3)" >nul 2>nul && set "PY=%%P"
)
if not defined PY for /d %%D in ("%LOCALAPPDATA%\Programs\FreeCAD*" "%ProgramFiles%\FreeCAD*") do (
  if exist "%%~D\bin\python.exe" set "PY=%%~D\bin\python.exe"
)
if not defined PY (
  echo step2glb: no Python 3 and no FreeCAD found. FreeCAD brings its own Python - install it with:
  echo   winget install --id FreeCAD.FreeCAD -e --accept-package-agreements --accept-source-agreements
  exit /b 9
)
"%PY%" "%S2G%" %*
exit /b %errorlevel%
