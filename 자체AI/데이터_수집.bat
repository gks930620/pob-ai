@echo off
chcp 65001 >nul
cd /d "%~dp0.."
title 자체 AI 데이터 수집
echo.
echo  리그 상위 캐릭터의 빌드를 공식 사이트에서 받습니다.
echo  사이트의 속도 제한 때문에 1시간에 약 70개씩 받습니다. 켜 두기만 하면 됩니다.
echo  이 창을 닫으면 멈추고, 다시 실행하면 이어서 받습니다.
echo.
set PY=python
py -c "" >nul 2>nul && set PY=py
if exist "python\python.exe" set PY=python\python.exe
"%PY%" -X utf8 "자체AI\수집\collect.py" ladder --top 10000
"%PY%" -X utf8 "자체AI\수집\collect.py" builds --limit 100000 --to-rank 10000
echo.
pause
