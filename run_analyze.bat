@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONUTF8=1
call .venv\Scripts\activate.bat
python ksj.py analyze
echo.
echo 결과: results\summary 폴더 (tables.md, metrics.csv, paper_tab_*.tex, fig_qwen3_pairwise.png)
pause
