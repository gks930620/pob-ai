@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Path of Building 업데이트
echo.
echo  Path of Building을 최신 버전으로 올립니다. 바뀐 파일만 내려받습니다.
echo  Path of Building 창이 열려 있으면 먼저 닫아 주세요.
echo.
set PY=python
py -c "" >nul 2>nul && set PY=py
if exist "python\python.exe" set PY=python\python.exe
"%PY%" -X utf8 install.py --update --no-register
echo.
pause
