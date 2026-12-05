import os
import re
import json
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

TARGET_URL = os.environ["TARGET_URL"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

# True로 설정하면 '바로구매' 또는 '택배'가 표시된 매물만 알림 발송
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
            timezone_id="Asia/Seoul",
        )
        page = context.new_page()
        page.goto(TARGET_URL, wait_until="domcontentloaded", timeout=30000)
        page.wait_for_timeout(4000)
        title = page.title()
        html = page.content()
        browser.close()

    print(f"접속된 페이지 제목: {title}")
    soup = BeautifulSoup(html, "html.parser")
    items = []
    seen_in_page = set()

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].split("?")[0]
        # 영문+숫자 혼합 ID(/kr/buy-sell/제목-abc123/ 또는 /articles/abc123) 인식
        match = re.search(r"(?:/kr/buy-sell/[^/]+-|/articles/)([a-zA-Z0-9]+)/?$", href)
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
    print(f"미확인 신규 매물 수: {len(new_items)}건")

    if is_first_run:
        targets = new_items[:1]
    else:
        targets = reversed(new_items)

    for item in targets:
        msg = f"🥕 [당근 새 매물 알림]\n\n{item['summary']}\n\n🔗 {item['url']}"
        send_telegram(msg)

    for item in new_items:
        seen_ids.append(item["id"])

    save_seen_ids(seen_ids)
    print("작업 완료.")


if __name__ == "__main__":
    main()
