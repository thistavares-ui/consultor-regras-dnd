@echo off
title Parando - Consultor DnD 5e
color 0C

cd /d "%~dp0"

echo.
echo  Parando o Consultor de Regras DnD 5e...
echo.

docker compose down

echo.
echo  Containers encerrados.
echo.
pause
