@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 쉬운 PoB 실행. 브라우저에 화면이 열립니다. 검은 창을 닫으면 꺼집니다.
rem 기존 Path of Building 과는 따로 돌고, 저장도 easy_pob\builds 에 따로 합니다.
rem 폴더 안의 python, 없으면 PC의 py, python 순서로 실제로 실행되는 것을 고릅니다.
rem (Windows에는 설치 안내만 띄우는 가짜 python.exe가 있어서 "있는지"만 보면 안 됩니다)
set PY=
if exist "python\python.exe" set PY=python\python.exe
if not defined PY py -c "" >nul 2>nul && set PY=py
if not defined PY python -c "" >nul 2>nul && set PY=python
if not defined PY (
    echo  Python이 없습니다. "설치.bat"을 먼저 실행해 주세요.
    pause
    goto :eof
)
start "쉬운 PoB" /min "%PY%" -X utf8 easy_pob\server.py
