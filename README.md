# WG Alerts Telegram Bot (Vienna-friendly)

A minimal Telegram bot that **checks WG-Gesucht and Willhaben saved searches**,
filters new listings, and **pushes them to your Telegram** chat.

> Scraping third‑party sites may be limited by their Terms of Service.
> Prefer official APIs/feeds when available. Use at your own discretion.

---

## 1) Prerequisites

- Python **3.10+**
- A Telegram bot token from **@BotFather**
- Your Telegram **numeric chat ID** (see step 2.3)

## 2) Setup (step-by-step)

### 2.1 Create a project folder and install deps
```bash
cd ~/projects
# (download the zip from ChatGPT message or copy files)
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2.2 Configure environment
Copy `.env.example` to `.env` and fill in values:
```bash
cp .env.example .env
nano .env  # or use any editor
```
- `TELEGRAM_BOT_TOKEN` — token from @BotFather
- `TELEGRAM_CHAT_ID` — your numeric chat id
- `SEARCH_URLS` — comma‑separated saved-search URLs from wg-gesucht.de / willhaben.at
- `INTERVAL_MIN` — how often to check (minutes), default 10
- Optional filters: `KEYWORDS_INCLUDE`, `KEYWORDS_EXCLUDE`
- Optional: `WG_APIFY_DATASET_URL` (JSON items endpoint) if you use Apify for WG‑Gesucht

### 2.3 Find your Telegram chat ID
- Start a chat with your bot (send any message)
- Open in browser (replace TOKEN):  
  `https://api.telegram.org/botTOKEN/getUpdates`
- Look for `"chat":{"id":123456789,...}` — that's your `TELEGRAM_CHAT_ID`

> Alternatively, message **@userinfobot** to get your ID.

## 3) Run
```bash
python main.py
```
The script runs continuously and sends new matching listings to your Telegram.
Stop with `Ctrl+C`.

## 4) Tips
- Use the **saved search** pages (with your filters) as `SEARCH_URLS`
- For **WG-Gesucht**, Apify dataset is the most robust option (paste its items URL into `.env`)
- Be gentle with intervals to avoid rate limits (10+ minutes recommended)

## 5) Extend
- Add per‑source filters, price range parsing, district allow‑list, etc.
- Deploy to a free host (Railway, Render) or as a systemd service.
