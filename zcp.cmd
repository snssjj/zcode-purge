@echo off
rem zcode-purge 单入口（Windows）。用法：zcp.cmd <serve|mcp|status|apply|revert|inject|shim|fixture|selftest>
setlocal
set "HERE=%~dp0"
where python >nul 2>nul
if %errorlevel%==0 (
  python "%HERE%zcp.py" %*
) else (
  py -3 "%HERE%zcp.py" %*
)
exit /b %errorlevel%
