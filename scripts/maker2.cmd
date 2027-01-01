@echo off
setlocal
pushd "%~dp0"
if not exist "maker\maker2\cli.py" cd ..
if not defined MAKER_PYTHON set "MAKER_PYTHON=%CD%\.venv\Scripts\python.exe"
if not exist "%MAKER_PYTHON%" (
  echo Set MAKER_PYTHON to the existing Maker2 virtual environment python.exe
  popd
  exit /b 2
)
set "PYTHONPATH=%CD%"
"%MAKER_PYTHON%" -c "from maker.maker2.cli import app; app()" %*
set "RESULT=%ERRORLEVEL%"
popd
exit /b %RESULT%
