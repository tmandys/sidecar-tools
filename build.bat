@echo off
setlocal
rem Build from the project directory, even when invoked from another directory.
pushd "%~dp0" || exit /b 1

set "_BUILD_PYTHON_ARGS="
if defined PYTHON (
    set "_BUILD_PYTHON=%PYTHON%"
    goto python_ready
)
if defined VIRTUAL_ENV if exist "%VIRTUAL_ENV%\Scripts\python.exe" (
    set "_BUILD_PYTHON=%VIRTUAL_ENV%\Scripts\python.exe"
    goto python_ready
)
if exist ".venv\Scripts\python.exe" (
    set "_BUILD_PYTHON=%CD%\.venv\Scripts\python.exe"
    goto python_ready
)
where py >nul 2>nul
if not errorlevel 1 (
    set "_BUILD_PYTHON=py"
    set "_BUILD_PYTHON_ARGS=-3"
) else (
    set "_BUILD_PYTHON=python"
)

:python_ready
"%_BUILD_PYTHON%" %_BUILD_PYTHON_ARGS% -c "import build" >nul 2>nul
if errorlevel 1 (
    echo Python with the build package is required. Install it with: 1>&2
    echo "%_BUILD_PYTHON%" %_BUILD_PYTHON_ARGS% -m pip install build 1>&2
    popd
    exit /b 1
)
"%_BUILD_PYTHON%" %_BUILD_PYTHON_ARGS% -m build --outdir dist %*
set "_BUILD_EXIT=%ERRORLEVEL%"
popd
exit /b %_BUILD_EXIT%
