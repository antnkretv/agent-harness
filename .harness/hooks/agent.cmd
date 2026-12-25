:; d="$(dirname "$0")"; [ -r "$d/../kit/lib/hook_dispatch.py" ] || exit 0; case "${OS:-}" in Windows_NT) command -v py >/dev/null 2>&1 || type -ap python 2>/dev/null | grep -qvi '/WindowsApps/' || exit 0;; *) command -v python3 >/dev/null 2>&1 || exit 0;; esac; exec "$d/python.cmd" "$d/dispatch.py" "$@"
@if not exist "%~dp0..\kit\lib\hook_dispatch.py" @exit /b 0
@where py >nul 2>&1 || where python 2>nul | findstr /v /i /l "WindowsApps" >nul || exit /b 0
@call "%~dp0python.cmd" "%~dp0dispatch.py" %*
@exit /b %errorlevel%
