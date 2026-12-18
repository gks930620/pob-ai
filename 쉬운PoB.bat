@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 쉬운 PoB 실행. 브라우저에 화면이 열립니다. 검은 창을 닫으면 꺼집니다.
rem 기존 Path of Building 과는 따로 돌고, 저장도 easy_pob\builds 에 따로 합니다.
if exist "python\python.exe" (
    start "쉬운 PoB" /min "python\python.exe" -X utf8 easy_pob\server.py
    goto :eof
)
where python >nul 2>nul
if errorlevel 1 (
    echo  Python이 없습니다. "설치.bat"을 먼저 실행해 주세요.
    pause
    goto :eof
)
start "쉬운 PoB" /min python -X utf8 easy_pob\server.py
