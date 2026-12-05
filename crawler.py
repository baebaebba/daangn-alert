import os
import re
import json
import requests
from bs4 import BeautifulSoup

TARGET_URL = os.environ["TARGET_URL"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

# True로 설정하면 제목이나 배지에 '바로구매' 또는 '택배'가 포함된 매물만 알림 발송
ONLY_DIRECT_BUY = False
SEEN_FILE = "seen_ids.json"


def load_seen_ids():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_seen_ids(ids):
    # 최근 500개 ID만 유지해 파일 크기 관리
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(ids[-500:], f, ensure_ascii=False, indent=2)


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "disable_web_page_preview": False,
    }
    res = requests.post(url, json=payload, timeout=15)
    res.raise_for_status()


def fetch_items():
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "ko-KR,ko;q=0.9",
    }
    res = requests.get(TARGET_URL, headers=headers, timeout=20)
    res.raise_for_status()

    soup = BeautifulSoup(res.text, "html.parser")
    items = []
    seen_in_page = set()

    # 당근 웹 검색 결과의 매물 링크(/kr/buy-sell/...) 추출
    for a_tag in soup.find_all("a", href=re.compile(r"^/kr/buy-sell/[^?]+-\d+/?")):
        href = a_tag.get("href", "").split("?")[0]
        match = re.search(r"-(\d+)/?$", href)
        if not match:
            continue

        item_id = match.group(1)
        if item_id in seen_in_page:
            continue
        seen_in_page.add(item_id)

        raw_text = " | ".join(t.strip() for t in a_tag.stripped_strings if t.strip())
        if not raw_text:
            continue

        if ONLY_DIRECT_BUY and not any(k in raw_text for k in ["바로구매", "택배"]):
            continue

        items.append({
            "id": item_id,
            "summary": raw_text,
            "url": f"https://www.daangn.com{href}",
        })

    return items


def main():
    seen_ids = load_seen_ids()
    is_first_run = len(seen_ids) == 0

    items = fetch_items()
    if not items:
        print("조회된 매물이 없습니다.")
        return

    new_items = [item for item in items if item["id"] not in seen_ids]

    # 처음 실행할 때는 작동 확인용으로 최신 2개만 알림을 보내고 나머지는 읽음 처리
    if is_first_run:
        targets = new_items[:2]
    else:
        targets = reversed(new_items)

    for item in targets:
        msg = f"🥕 [당근 새 매물 알림]\n\n{item['summary']}\n\n🔗 {item['url']}"
        send_telegram(msg)

    for item in new_items:
        seen_ids.append(item["id"])

    save_seen_ids(seen_ids)
    print(f"신규 매물 {len(new_items)}건 처리 완료.")


if __name__ == "__main__":
    main()
