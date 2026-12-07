@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
call .venv\Scripts\activate.bat
echo ============================================================
echo  노트북에서 돌릴 모든 구성을 실행합니다.
echo  - 중간에 창을 닫아도 다시 실행하면 이어서 진행합니다.
echo  - 전원 연결 + 고성능 모드 + 절전 끄기 를 확인하세요.
echo ============================================================
python ksj.py run --target local %*
python ksj.py status
pause
