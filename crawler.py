import os
import re
import json
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

TARGET_URL = os.environ["TARGET_URL"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

# True로 설정하면 '바로구매' 또는 '택배' 글자가 포함된 매물만 알림 발송
ONLY_DIRECT_BUY = False
SEEN_FILE = "seen_ids.json"


def load_seen_ids():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_seen_ids(ids):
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
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            locale="ko-KR",
        )
        page = context.new_page()
        page.goto(TARGET_URL, wait_until="networkidle", timeout=30000)
        page.wait_for_timeout(3000)  # 동적 매물 카드 로딩 대기
        html = page.content()
        browser.close()

    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen_in_page = set()

    for a_tag in soup.find_all("a", href=re.compile(r"/kr/buy-sell/[^/?#]+-\d+")):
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

        full_url = href if href.startswith("http") else f"https://www.daangn.com{href}"
        items.append({
            "id": item_id,
            "summary": raw_text,
            "url": full_url,
        })

    return items


def main():
    seen_ids = load_seen_ids()
    is_first_run = len(seen_ids) == 0

    items = fetch_items()
    print(f"페이지에서 발견된 전체 매물 수: {len(items)}건")
    if not items:
        return

    new_items = [item for item in items if item["id"] not in seen_ids]

    if is_first_run:
        targets = new_items[:1]  # 첫 실행 시 확인용 1건만 발송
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
