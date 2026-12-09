@echo off
chcp 65001 >nul
title Painel de Requisitos
cd /d "%~dp0"
set "PY=python"
where py >nul 2>nul && set "PY=py -3"
echo Iniciando o painel... (para parar, feche esta janela)
%PY% -X utf8 painel\painel.py
if errorlevel 1 (
  echo.
  echo Nao consegui rodar o Python. Instale em https://www.python.org/downloads/
  echo e marque a opcao "Add python.exe to PATH" na instalacao.
  pause
)
