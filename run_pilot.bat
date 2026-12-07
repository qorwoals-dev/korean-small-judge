@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
call .venv\Scripts\activate.bat
echo 파일럿: Qwen3-1.7B Q4_K_M 로 과제마다 30문항만 돌려 봅니다. (모델 다운로드·변환 포함 10~30분)
python ksj.py pilot
pause
