@echo off
chcp 65001 >nul
setlocal
rem Windows에서 더블클릭: 필요한 것 설치 -> 점검 -> 화면 열기. (진짜 돈 0원, 기본은 모의 모드)
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8
echo == AI 트레이너 시작 ==

set PY=python
where python >nul 2>nul || set PY=py
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo [준비 필요] 파이썬이 없어요. https://www.python.org 에서 설치할 때 "Add Python to PATH"를 꼭 체크하세요.
  pause
  exit /b 1
)

if not exist state mkdir state
if not exist state\.installed (
  echo [1] 필요한 라이브러리 설치 중... 처음 한 번, 1~2분
  %PY% -m pip install -q -r requirements.txt
  if errorlevel 1 (
    echo 설치 실패. 위 메시지를 Claude에게 보여 주세요.
    pause
    exit /b 1
  )
  echo done> state\.installed
)

echo [2] 안전장치 점검
%PY% -m broker.selfcheck
if errorlevel 1 (
  echo 점검 실패. 위 메시지를 Claude에게 보여 주세요.
  pause
  exit /b 1
)

echo [3] 화면 여는 중 -^> 브라우저에서 http://localhost:8501  (끄려면 이 창에서 Ctrl+C)
%PY% -m streamlit run app.py
pause
