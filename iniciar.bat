@echo off
title DnD 5e - Consultor de Regras
color 0A

echo.
echo  =====================================================
echo    Consultor de Regras DnD 5e
echo    Powered by Google Gemini AI
echo  =====================================================
echo.

cd /d "%~dp0"

REM --- Verifica .env ---
if not exist .env (
    color 0E
    echo  [AVISO] Arquivo .env nao encontrado!
    echo.
    echo  1. Copie .env.example e renomeie para .env
    echo  2. Abra o .env com o Bloco de Notas
    echo  3. Substitua SUA_CHAVE_AQUI pela sua chave Google
    echo  4. Chave gratuita: https://aistudio.google.com/app/apikey
    echo.
    pause
    exit /b 1
)

findstr /c:"SUA_CHAVE_AQUI" .env >nul 2>&1
if %errorlevel% equ 0 (
    color 0E
    echo  [AVISO] Configure sua GOOGLE_API_KEY no arquivo .env!
    echo  Chave gratuita: https://aistudio.google.com/app/apikey
    echo.
    pause
    exit /b 1
)

REM --- Verifica e inicia Docker ---
docker info >nul 2>&1
if %errorlevel% neq 0 (
    call :iniciar_docker
    if %errorlevel% neq 0 (
        pause
        exit /b 1
    )
) else (
    echo  [OK] Docker detectado.
)
echo.

REM --- Sobe os containers ---
echo  [1/3] Iniciando os containers...
echo.
echo  Na PRIMEIRA VEZ aguarde 5 a 10 minutos:
echo    - Instalando dependencias Python
echo    - Baixando modelo de linguagem local
echo    - Buscando e indexando regras do SRD
echo.
echo  Nas proximas vezes: menos de 1 minuto.
echo.

start "Logs - Consultor DnD" cmd /k "docker compose up --build"

echo  [2/3] Aguardando o sistema ficar pronto...
echo        Acompanhe o progresso na janela de Logs.
echo.

set TENTATIVAS=0
:AGUARDA_BACKEND
set /a TENTATIVAS+=1
timeout /t 8 /nobreak >nul
curl -s -f http://localhost:8001/api/v1/health >nul 2>&1
if %errorlevel% neq 0 (
    if %TENTATIVAS% lss 75 (
        echo        Ainda iniciando... [%TENTATIVAS%/75]
        goto AGUARDA_BACKEND
    ) else (
        color 0C
        echo.
        echo  [ERRO] Timeout: o sistema nao respondeu em tempo habil.
        echo  Verifique a janela de Logs para detalhes.
        echo.
        pause
        exit /b 1
    )
)

timeout /t 6 /nobreak >nul

echo.
echo  [3/3] Sistema pronto! Abrindo o navegador...
echo.
start "" http://localhost:8501

echo.
echo  =====================================================
echo    Consultor disponivel em: http://localhost:8501
echo    Para encerrar: rode parar.bat
echo  =====================================================
echo.
pause
exit /b 0

REM =====================================================
:iniciar_docker
echo  Docker Desktop nao esta rodando. Tentando iniciar...
if not exist "C:\Program Files\Docker\Docker\Docker Desktop.exe" (
    color 0C
    echo  [ERRO] Docker Desktop nao encontrado no sistema.
    echo  Instale em: https://www.docker.com/products/docker-desktop/
    exit /b 1
)
start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe"
echo  Aguardando Docker iniciar (pode levar ate 60 segundos)...
:loop_docker
timeout /t 10 /nobreak >nul
docker info >nul 2>&1
if %errorlevel% neq 0 goto loop_docker
echo  [OK] Docker pronto!
echo.
exit /b 0
