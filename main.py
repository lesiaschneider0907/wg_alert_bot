\
import os
import re
import time
import json
import html
import sqlite3
import logging
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv

# -------------------- Config & Logging --------------------

load_dotenv()

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
SEARCH_URLS = [u.strip() for u in os.getenv("SEARCH_URLS", "").split(",") if u.strip()]
INTERVAL_MIN = int(os.getenv("INTERVAL_MIN", "10"))
KEYWORDS_INCLUDE = [k.strip().lower() for k in os.getenv("KEYWORDS_INCLUDE", "").split(",") if k.strip()]
KEYWORDS_EXCLUDE = [k.strip().lower() for k in os.getenv("KEYWORDS_EXCLUDE", "").split(",") if k.strip()]
WG_APIFY_DATASET_URL = os.getenv("WG_APIFY_DATASET_URL", "").strip()

assert TOKEN, "TELEGRAM_BOT_TOKEN is required"
assert CHAT_ID, "TELEGRAM_CHAT_ID is required"
assert SEARCH_URLS or WG_APIFY_DATASET_URL, "Provide at least one SEARCH_URL or WG_APIFY_DATASET_URL"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
logger = logging.getLogger("wg-bot")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 \
(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
}

DB_PATH = "data.db"

# -------------------- Database --------------------

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS listings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source TEXT,
            url TEXT UNIQUE,
            title TEXT,
            price INTEGER,
            location TEXT,
            first_seen INTEGER
        );
    """)
    conn.commit()
    return conn

def seen_before(conn, url):
    cur = conn.execute("SELECT 1 FROM listings WHERE url = ?", (url,))
    return cur.fetchone() is not None

def save_listing(conn, source, url, title, price, location):
    conn.execute(
        "INSERT OR IGNORE INTO listings (source, url, title, price, location, first_seen) VALUES (?, ?, ?, ?, ?, ?)",
        (source, url, title, price, location, int(time.time())),
    )
    conn.commit()

# -------------------- Telegram --------------------

def send_telegram_message(text: str):
    api_url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    try:
        r = requests.post(api_url, data={
            "chat_id": CHAT_ID,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True
        }, timeout=20)
        if r.status_code != 200:
            logger.warning("Telegram send failed: %s - %s", r.status_code, r.text[:200])
    except Exception as e:
        logger.exception("Error sending Telegram message: %s", e)

def fmt_msg(item):
    parts = []
    title = html.escape(item.get("title") or "New listing")
    url = item.get("url")
    price = item.get("price")
    location = item.get("location")
    source = item.get("source")

    parts.append(f"🆕 <b>{title}</b>")
    if price is not None:
        parts.append(f"💶 <b>{price} €</b>")
    if location:
        parts.append(f"📍 {html.escape(location)}")
    parts.append(f"🔗 {html.escape(url)}")
    if source:
        parts.append(f"🏷️ {html.escape(source)}")

    return "\n".join(parts)

# -------------------- Helpers --------------------

PRICE_RE = re.compile(r"(\d[\d\.\s]{1,6})\s*€")

def to_int_price(text):
    if not text:
        return None
    m = PRICE_RE.search(text.replace("\xa0", " "))
    if not m:
        return None
    # Remove separators
    digits = re.sub(r"[^\d]", "", m.group(1))
    try:
        return int(digits)
    except:
        return None

def keyword_ok(blob: str) -> bool:
    blob_l = (blob or "").lower()
    if KEYWORDS_INCLUDE:
        if not any(k in blob_l for k in KEYWORDS_INCLUDE):
            return False
    if KEYWORDS_EXCLUDE:
        if any(k in blob_l for k in KEYWORDS_EXCLUDE):
            return False
    return True

def fetch(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return r.text

def absolute(base, href):
    try:
        return urljoin(base, href)
    except:
        return href

# -------------------- Parsers --------------------

def parse_wg_gesucht(html_text, base_url):
    """
    Best-effort HTML parser.
    WG-Gesucht markup changes; this extracts anchors that look like listing pages
    and tries to pull nearby price/location text.
    """
    soup = BeautifulSoup(html_text, "lxml")
    items = []
    for a in soup.select("a[href]"):
        href = a.get("href", "")
        if not href:
            continue
        if "/wg-zimmer-in-" not in href and "/wg-zimmer-" not in href:
            continue
        url = absolute(base_url, href)
        # Skip non-detail links like search pagination
        if "html?" in url or "#nachricht" in url or "angebote.html" in url:
            continue

        # Title heuristics
        title = a.get_text(strip=True)
        # Look upward for a container to extract more text
        container = a.find_parent(["article", "div", "li"])
        text_blob = ""
        if container:
            text_blob = container.get_text(" ", strip=True)

        price = to_int_price(text_blob)
        # Location heuristic
        location = None
        # Common pattern: something like "Wien, 7. Bezirk" often appears near title
        m_loc = re.search(r"(Wien[^•\|]{0,60})", text_blob)
        if m_loc:
            location = m_loc.group(1).strip()

        items.append({
            "source": "WG-Gesucht",
            "url": url,
            "title": title or "WG-Gesucht listing",
            "price": price,
            "location": location,
            "blob": text_blob
        })
    # De-duplicate by URL (keep first occurrence)
    uniq = {}
    for it in items:
        uniq[it["url"]] = it
    return list(uniq.values())

def parse_willhaben(html_text, base_url):
    """
    Naive HTML parser for Willhaben. Finds listing anchors and extracts price from nearby text.
    """
    soup = BeautifulSoup(html_text, "lxml")
    items = []
    for a in soup.select("a[href]"):
        href = a.get("href", "")
        if not href:
            continue
        # Willhaben immobilien listing detail links typically contain '/iad/immobilien/d/'
        if "/iad/immobilien/" not in href:
            continue
        url = absolute(base_url, href)
        # Title
        title = a.get_text(" ", strip=True)
        container = a.find_parent(["article", "div", "li"])
        text_blob = ""
        if container:
            text_blob = container.get_text(" ", strip=True)
        price = to_int_price(text_blob)
        # Location heuristic: look for 'Wien' substring nearby
        location = None
        m_loc = re.search(r"(Wien[^•\|]{0,60})", text_blob)
        if m_loc:
            location = m_loc.group(1).strip()

        items.append({
            "source": "Willhaben",
            "url": url,
            "title": title or "Willhaben listing",
            "price": price,
            "location": location,
            "blob": text_blob
        })
    uniq = {}
    for it in items:
        uniq[it["url"]] = it
    return list(uniq.values())

def parse_apify_dataset(json_text):
    """
    If you supply WG_APIFY_DATASET_URL, it should return a JSON array of listings
    with fields like title, url, price, location. We normalize here.
    """
    items_raw = json.loads(json_text)
    items = []
    for r in items_raw:
        url = r.get("url") or r.get("link")
        title = r.get("title") or r.get("headline") or "WG-Gesucht listing"
        price = None
        # try various keys
        for k in ("price", "rent", "totalRent"):
            if r.get(k) is not None:
                try:
                    price = int(re.sub(r"[^\d]", "", str(r[k])))
                    break
                except:
                    pass
        location = r.get("city") or r.get("location") or r.get("address")
        blob = json.dumps(r, ensure_ascii=False)
        if url:
            items.append({
                "source": "WG-Gesucht (Apify)",
                "url": url,
                "title": title,
                "price": price,
                "location": location,
                "blob": blob
            })
    return items

# -------------------- Main Loop --------------------

def classify(url):
    host = urlparse(url).hostname or ""
    if "wg-gesucht.de" in host:
        return "wg"
    if "willhaben.at" in host:
        return "willhaben"
    return "other"

def collect_all():
    """Fetch & parse from each configured source URL."""
    all_items = []

    # Optional Apify dataset for WG-Gesucht
    if WG_APIFY_DATASET_URL:
        try:
            r = requests.get(WG_APIFY_DATASET_URL, headers=HEADERS, timeout=40)
            r.raise_for_status()
            all_items.extend(parse_apify_dataset(r.text))
        except Exception as e:
            logger.warning("Apify dataset fetch failed: %s", e)

    for url in SEARCH_URLS:
        stype = classify(url)
        try:
            html_text = fetch(url)
            if stype == "wg":
                items = parse_wg_gesucht(html_text, url)
            elif stype == "willhaben":
                items = parse_willhaben(html_text, url)
            else:
                # generic fallback: try to extract any immobilien-like anchors
                items = parse_willhaben(html_text, url)
            all_items.extend(items)
        except Exception as e:
            logger.warning("Fetch/parse failed for %s: %s", url, e)

    return all_items

def main():
    logger.info("Starting WG alert bot. Interval: %s min", INTERVAL_MIN)
    conn = init_db()
    send_telegram_message("✅ WG Alert bot started. I'll send new listings that match your filters.")

    while True:
        try:
            items = collect_all()
            logger.info("Fetched %d items total", len(items))

            for it in items:
                url = it["url"]
                title = it.get("title") or ""
                blob = " ".join([title, it.get("location") or "", it.get("blob") or ""])

                if not keyword_ok(blob):
                    continue

                if seen_before(conn, url):
                    continue

                save_listing(conn, it["source"], url, title, it.get("price"), it.get("location"))
                send_telegram_message(fmt_msg(it))

        except KeyboardInterrupt:
            logger.info("Stopping...")
            break
        except Exception as e:
            logger.exception("Loop error: %s", e)

        time.sleep(max(1, INTERVAL_MIN) * 60)

if __name__ == "__main__":
    main()
