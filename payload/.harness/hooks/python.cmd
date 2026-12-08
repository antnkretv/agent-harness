:; d="$(dirname "$0")"; [ ! -r "$d/../kit/lib/python.sh" ] || exec bash -c '. "$1/../kit/lib/python.sh"; shift; harness_python --exec "$@"' bash "$d" "$@"; export PYTHONUTF8=1 PYTHONIOENCODING=utf-8; case "${OS:-}" in Windows_NT) command -v py >/dev/null 2>&1 && exec py -3 "$@"; exec python "$@";; esac; exec python3 "$@"
@setlocal
@set "PYTHONUTF8=1"
@set "PYTHONIOENCODING=utf-8"
@if /i not "%CI%"=="true" @if exist "%~dp0..\kit\settings.defaults.env" @for /f "usebackq eol=# tokens=1 delims==" %%A in ("%~dp0..\kit\settings.defaults.env") do @set "%%A="
@for %%F in ("%~dp0..\settings.env" "%~dp0..\kit\settings.defaults.env") do @if exist %%F @for /f "usebackq eol=# tokens=1,* delims==" %%A in (%%F) do @if not "%%B"=="" @if not defined %%A @set "%%A=%%B"
@where py >nul 2>&1 && goto launcher
@for /f "delims=" %%P in ('where python 2^>nul ^| findstr /v /i /l "WindowsApps"') do @(set "found=%%P" & goto found)
@python %*
@exit /b %errorlevel%
:launcher
@py -3 %*
@exit /b %errorlevel%
:found
@"%found%" %*
@exit /b %errorlevel%
