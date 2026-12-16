#!/bin/bash
# 맥에서 더블클릭하면: 필요한 것 설치 → 점검 → 화면 열기. (진짜 돈 0원, 기본은 모의 모드)
cd "$(dirname "$0")" || exit 1
echo "== AI 트레이너 시작 =="

if ! command -v python3 >/dev/null 2>&1; then
  echo "[준비 필요] python3가 없어요. https://www.python.org 에서 설치한 뒤 다시 더블클릭하세요."
  read -r -p "엔터를 누르면 닫혀요"; exit 1
fi

# 설치는 처음 한 번만 (requirements.txt가 바뀌면 다시)
if [ ! -f state/.installed ] || [ requirements.txt -nt state/.installed ]; then
  echo "① 필요한 라이브러리 설치 중... (처음 한 번, 1~2분)"
  python3 -m pip install -q -r requirements.txt || { echo "설치 실패. 위 메시지를 Claude Code에 보여 주세요."; read -r -p "엔터"; exit 1; }
  mkdir -p state && touch state/.installed
fi

echo "② 안전장치 점검"
python3 -m broker.selfcheck || { echo "점검 실패. 위 메시지를 Claude Code에 보여 주세요."; read -r -p "엔터"; exit 1; }

echo "③ 화면 여는 중 → 브라우저에서 http://localhost:8501 (끄려면 이 창에서 Ctrl+C)"
python3 -m streamlit run app.py
