@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Path of Building + Claude 실행. 폴더 안의 python 을 쓰고, 없으면 PC에 설치된 Python 을 씁니다.
if exist "python\pythonw.exe" (
    start "" "python\pythonw.exe" -X utf8 start_pob.py
    goto :eof
)
where pythonw >nul 2>nul
if errorlevel 1 (
    echo  Python이 없습니다. "설치.bat"을 먼저 실행해 주세요.
    pause
    goto :eof
)
start "" pythonw -X utf8 start_pob.py
