@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt
REM Chỉ cần thư viện Playwright, không cần tải Chromium vì dùng trình duyệt của GPM
echo Xong. Chay run.bat de mo tool.
pause
