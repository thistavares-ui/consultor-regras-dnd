@echo off
title DnD 5e - Resetar Banco de Dados
color 0E

echo.
echo  =====================================================
echo    Resetar Banco de Regras DnD 5e
echo    Isso apaga o banco e recria com todos os dados
echo    (regras + classes + condicoes + magias + talentos + itens SRD + 7877 homebrew)
echo  =====================================================
echo.
echo  [AVISO] Todos os documentos indexados serao apagados.
echo  O processo de re-seed leva 5 a 10 minutos.
echo.
set /p CONFIRMA="Deseja continuar? (S/N): "
if /i "%CONFIRMA%" neq "S" (
    echo  Cancelado.
    pause
    exit /b 0
)

cd /d "%~dp0"

echo.
echo  [1/4] Exportando itens do vault para vault_items.json...
python exportar_vault.py
if %errorlevel% neq 0 (
    color 0C
    echo  [ERRO] Falha ao exportar itens do vault. Verifique o Python.
    pause
    exit /b 1
)

echo.
echo  [1b/4] Exportando regras do vault para vault_rules.json...
python exportar_vault_regras.py
if %errorlevel% neq 0 (
    color 0C
    echo  [ERRO] Falha ao exportar regras do vault. Verifique o Python.
    pause
    exit /b 1
)

echo.
echo  [2/4] Parando containers...
docker compose down

echo.
echo  [3/4] Apagando volume do banco de dados...
docker volume rm consultor-regras-dnd_chroma_data 2>nul
if %errorlevel% neq 0 (
    docker volume rm %cd:~-30%_chroma_data 2>nul
)
echo  Volume apagado.

echo.
echo  [4/4] Reiniciando com banco zerado...
echo  Acompanhe o progresso na janela de Logs.
echo.
start "Logs - Re-seed DnD" cmd /k "docker compose up --build"

echo.
echo  =====================================================
echo    Re-seed iniciado! Aguarde 5 a 10 minutos.
echo    O frontend estara em: http://localhost:8501
echo    Para abrir o browser rode: iniciar.bat
echo  =====================================================
echo.
pause
exit /b 0
