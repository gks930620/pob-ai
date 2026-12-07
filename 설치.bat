@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title Path of Building + Claude 설치

echo.
echo  Path of Building + Claude 설치
echo  ------------------------------
echo  필요한 프로그램을 확인하고, Path of Building을 내려받아 [약 1.2GB]
echo  바탕화면에 실행 아이콘을 만듭니다. 몇 분 걸립니다.
echo.

set PY=python
if exist "python\python.exe" set PY=python\python.exe
if exist "python\python.exe" goto :have_git

where python >nul 2>nul
if not errorlevel 1 goto :have_python
echo  [!] Python이 없습니다.
choice /c YN /m "  지금 Python을 설치할까요 [Microsoft winget 사용]"
if errorlevel 2 goto :need_python
winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
if errorlevel 1 goto :need_python
echo.
echo  Python 설치가 끝났습니다. 이 창을 닫고 "설치.bat"을 한 번 더 실행해 주세요.
goto :end

:have_python
where git >nul 2>nul
if not errorlevel 1 goto :have_git
echo  [!] Git이 없습니다. Path of Building을 내려받는 데 필요합니다.
choice /c YN /m "  지금 Git을 설치할까요 [Microsoft winget 사용]"
if errorlevel 2 goto :need_git
winget install -e --id Git.Git --accept-source-agreements --accept-package-agreements
if errorlevel 1 goto :need_git
echo.
echo  Git 설치가 끝났습니다. 이 창을 닫고 "설치.bat"을 한 번 더 실행해 주세요.
goto :end

:have_git
"%PY%" -X utf8 install.py %*
if errorlevel 1 goto :failed

where claude >nul 2>nul
if not errorlevel 1 goto :done
echo.
echo  [!] Claude Code가 설치되어 있지 않습니다.
echo      PoB 안에서 Claude에게 질문하려면 Claude Code가 필요합니다.
echo      설치 방법: https://claude.com/claude-code
echo      설치 후 명령 프롬프트에서 claude 를 한 번 실행해 로그인하고,
echo      "설치.bat"을 다시 실행해 주세요.

:done
echo.
echo  끝났습니다. 바탕화면의 "Path of Building (Claude)" 아이콘을 더블클릭하세요.
goto :end

:failed
echo.
echo  설치가 끝나지 않았습니다. 위에 표시된 [X] 줄을 확인해 주세요.
goto :end

:need_python
echo.
echo  Python을 직접 설치해 주세요: https://www.python.org/downloads/
echo  설치 화면에서 "Add python.exe to PATH"를 체크하고, 그런 다음 "설치.bat"을 다시 실행하세요.
goto :end

:need_git
echo.
echo  Git을 직접 설치해 주세요: https://git-scm.com/download/win
echo  그런 다음 "설치.bat"을 다시 실행하세요.

:end
echo.
pause
