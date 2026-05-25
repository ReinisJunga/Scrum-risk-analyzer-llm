@echo off
cd /d "%~dp0"
echo Start Risku Analizes Riku...
echo Atver parluku: http://localhost:8080
python -m uvicorn main:app --host 127.0.0.1 --port 8080 --reload
pause
