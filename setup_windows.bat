@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1

echo ============================================================
echo  korean-small-judge : Windows 초기 설정
echo ============================================================

where python >nul 2>nul
if errorlevel 1 (
  echo [오류] Python 을 찾지 못했습니다. https://www.python.org 에서 3.11 또는 3.12 를 설치하고
  echo        설치 화면에서 "Add python.exe to PATH" 를 꼭 체크하세요.
  pause
  exit /b 1
)

if not exist .venv (
  echo [1/4] 가상환경 만드는 중...
  python -m venv .venv
)
call .venv\Scripts\activate.bat

echo [2/4] 기본 패키지 설치...
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [3/4] llama.cpp (CUDA) 설치 + 변환 도구 설치...
python ksj.py setup
if errorlevel 1 goto :fail

echo [4/4] KUDGE 데이터 준비...
python ksj.py data
if errorlevel 1 goto :fail

python ksj.py check
echo.
echo 설정 완료! 다음 단계: run_pilot.bat
pause
exit /b 0

:fail
echo.
echo [오류] 위의 메시지를 확인하세요.
pause
exit /b 1
