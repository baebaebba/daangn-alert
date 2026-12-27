import os
import re
import json
import traceback
import requests
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright, Error as PlaywrightError

TARGET_URL = os.environ["TARGET_URL"]
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

# True로 바꾸면 '바로구매' 또는 '택배' 글자가 포함된 매물만 알림 발송
ONLY_DIRECT_BUY = False
# 최대 몇 페이지까지 자동으로 넘기며 확인할지 설정
MAX_PAGES = 5
# 한 번 실행 시 최대 알림 발송 개수
MAX_ALERTS_PER_RUN = 5
SEEN_FILE = "seen_ids.json"


def load_seen_ids():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def save_seen_ids(ids):
    with open(SEEN_FILE, "w", encoding="utf-8") as f:
        json.dump(ids[-2000:], f, ensure_ascii=False, indent=2)


def send_telegram(text):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "disable_web_page_preview": False,
    }
    res = requests.post(url, json=payload, timeout=15)
    res.raise_for_status()


def wait_page_settled(page, extra_ms=1500):
    try:
        page.wait_for_load_state("domcontentloaded", timeout=15000)
    except PlaywrightError:
        pass
    page.wait_for_timeout(extra_ms)


def scroll_to_bottom(page, times=3):
    for _ in range(times):
        try:
            wait_page_settled(page, extra_ms=300)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        except PlaywrightError as e:
            if "Execution context was destroyed" in str(e):
                # 스크롤 중 페이지 이동이 발생하면 새 화면이 뜰 때까지 대기 후 계속 진행
                wait_page_settled(page, extra_ms=2000)
                continue
            raise
        page.wait_for_timeout(1200)


def parse_items_from_html(html, seen_in_page):
    soup = BeautifulSoup(html, "html.parser")
    extracted = []

    for a_tag in soup.find_all("a", href=True):
        href = a_tag["href"].split("?")[0]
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
        extracted.append({
            "id": item_id,
            "summary": raw_text,
            "url": full_url,
        })

    return extracted


def move_to_next_page(page, next_page_num):
    candidates = page.locator("a, button").all()
    for el in reversed(candidates):
        try:
            label = el.inner_text().strip()
            if label in (str(next_page_num), "더보기") and el.is_visible():
                el.click()
                wait_page_settled(page, extra_ms=2500)
                return True
        except Exception:
            continue

    base_url = re.sub(r"([?&])page=\d+", "", TARGET_URL).rstrip("?&")
    sep = "&" if "?" in base_url else "?"
    page.goto(f"{base_url}{sep}page={next_page_num}", wait_until="domcontentloaded", timeout=30000)
    wait_page_settled(page, extra_ms=2500)
    return True


def fetch_items():
    items = []
    seen_in_page = set()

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
        wait_page_settled(page, extra_ms=2500)

        for current_page in range(1, MAX_PAGES + 1):
            if current_page > 1:
                move_to_next_page(page, current_page)

            scroll_to_bottom(page, times=3)
            wait_page_settled(page, extra_ms=500)
            new_found = parse_items_from_html(page.content(), seen_in_page)
            items.extend(new_found)
            print(f"{current_page}페이지 확인 완료 (새로 발견: {len(new_found)}건 / 누적: {len(items)}건)")

            if len(new_found) == 0:
                break

        browser.close()

    return items


def run_monitor():
    seen_ids = load_seen_ids()
    is_first_run = len(seen_ids) == 0

    items = fetch_items()
    print(f"최종 발견된 전체 매물 수: {len(items)}건")

    if not items:
        send_telegram(
            "⚠️ [당근 알림 점검 필요]\n\n"
            "조회된 매물이 0건입니다. 당근 페이지 구조 변경이나 일시적 접속 차단일 수 있으니 GitHub Actions 로그를 확인해 주세요."
        )
        return

    new_items = [item for item in items if item["id"] not in seen_ids]
    print(f"미확인 신규 매물 수: {len(new_items)}건")

    if is_first_run:
        targets = new_items[:1]
    else:
        targets = list(reversed(new_items))[:MAX_ALERTS_PER_RUN]

    for item in targets:
        msg = f"🥕 [당근 새 매물 알림]\n\n{item['summary']}\n\n🔗 {item['url']}"
        send_telegram(msg)

    for item in new_items:
        seen_ids.append(item["id"])

    save_seen_ids(seen_ids)
    print("작업 완료.")


def main():
    try:
        run_monitor()
    except Exception as e:
        error_summary = f"{type(e).__name__}: {str(e)}"
        print("실행 중 오류 발생:\n", traceback.format_exc())
        try:
            send_telegram(
                f"🚨 [당근 알리미 오류 발생]\n\n"
                f"원인: {error_summary}\n\n"
                f"일시적 네트워크 지연일 경우 다음 주기에 자동 복구됩니다."
            )
        except Exception as tg_err:
            print(f"텔레그램 에러 알림 전송 실패: {tg_err}")
        raise


if __name__ == "__main__":
    main()
