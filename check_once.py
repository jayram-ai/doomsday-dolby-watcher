import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import requests
from playwright.sync_api import sync_playwright

TARGET_DATE = "20261217"
URL = f"https://in.bookmyshow.com/cinemas/hyderabad/allu-cinemas-kokapet/buytickets/ALUC/{TARGET_DATE}"
STATE_FILE = Path("seen_dolby_shows.json")
IST = timezone(timedelta(hours=5, minutes=30))

TELEGRAM_BOT_TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
TELEGRAM_CHAT_ID = os.environ["TELEGRAM_CHAT_ID"]

MOVIE_PATTERN = re.compile(r"avengers:\s*doomsday|doomsday", re.IGNORECASE)
DOLBY_PATTERN = re.compile(r"dolby\s*cinema", re.IGNORECASE)
TIME_PATTERN = re.compile(r"^\d{1,2}:\d{2}\s*(AM|PM)$", re.IGNORECASE)
STOP_MARKERS = (
    "top cinemas in hyderabad",
    "movies now showing in hyderabad",
    "upcoming movies in hyderabad",
    "movies in 4dx",
)


def now_ist() -> str:
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S IST")


def load_seen() -> set[str]:
    if STATE_FILE.exists():
        return set(json.loads(STATE_FILE.read_text(encoding="utf-8")))
    return set()


def save_seen(seen: set[str]) -> None:
    STATE_FILE.write_text(json.dumps(sorted(seen), indent=2), encoding="utf-8")


def send_telegram(message: str) -> None:
    api_url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(
        api_url,
        json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "disable_web_page_preview": False,
        },
        timeout=15,
    )
    resp.raise_for_status()


def extract_dolby_slots(block_lines: list[str]) -> list[str]:
    slots = []
    for idx, line in enumerate(block_lines):
        if DOLBY_PATTERN.search(line):
            prev_line = block_lines[idx - 1] if idx > 0 else ""
            next_line = block_lines[idx + 1] if idx + 1 < len(block_lines) else ""
            if TIME_PATTERN.match(prev_line):
                slots.append(f"{prev_line} ({line})")
            elif TIME_PATTERN.match(next_line):
                slots.append(f"{next_line} ({line})")
            else:
                slots.append(line)
    return list(dict.fromkeys(slots))


def find_dolby_doomsday_shows(page) -> list[str]:
    page.goto(URL, wait_until="networkidle", timeout=45000)
    page.wait_for_timeout(2500)

    raw_lines = page.evaluate(
        """() => {
            const text = document.body.innerText || "";
            return text.split("\\n").map(l => l.trim()).filter(Boolean);
        }"""
    )

    scoped_lines = []
    for line in raw_lines:
        if any(marker in line.lower() for marker in STOP_MARKERS):
            break
        scoped_lines.append(line)

    matches = []
    i = 0
    while i < len(scoped_lines):
        if MOVIE_PATTERN.search(scoped_lines[i]):
            end = min(len(scoped_lines), i + 35)
            for j in range(i + 1, end):
                if re.search(r"\((U|UA|UA13\+|UA16\+|A)\)", scoped_lines[j], re.IGNORECASE):
                    end = j
                    break
            block = scoped_lines[max(0, i - 1) : end]
            dolby_slots = extract_dolby_slots(block)
            if dolby_slots:
                matches.append(f"{scoped_lines[i]} — {', '.join(dolby_slots)}")
            i = end
        else:
            i += 1

    return list(dict.fromkeys(matches))


def main() -> None:
    seen = load_seen()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (X11; Linux x86_64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )
        page = context.new_page()
        try:
            found = find_dolby_doomsday_shows(page)
        finally:
            browser.close()

    new_shows = [s for s in found if s not in seen]
    if new_shows:
        for show in new_shows:
            seen.add(show)
            send_telegram(f"ALLU Cinemas Dolby Cinema Live (Dec 17)!\n\n{show}\n\nBook now: {URL}")
        save_seen(seen)
        print(f"[{now_ist()}] Sent {len(new_shows)} alert(s).")
    else:
        print(f"[{now_ist()}] No new Dolby Cinema shows ({len(found)} matched).")


if __name__ == "__main__":
    main()
