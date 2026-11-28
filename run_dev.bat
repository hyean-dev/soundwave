@echo off
rem 개발용: 깃허브 없이 이 PC에서 직접 실행해 보기 (처음 한 번 패키지 설치)
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv 2>nul || py -3 -m venv .venv || python -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" run.py %*
exit /b 0
:fail
echo Failed. & pause
