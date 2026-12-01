"""কনফিগারেশন। সব মান environment variable দিয়ে বদলানো যায়।"""
from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("NEWSBD_DATA_DIR", ROOT / "data"))
KB_DIR = Path(os.environ.get("NEWSBD_KB_DIR", DATA_DIR / "kb"))
SOURCES_FILE = Path(os.environ.get("NEWSBD_SOURCES", DATA_DIR / "sources.yaml"))
DB_PATH = Path(os.environ.get("NEWSBD_DB", DATA_DIR / "newsbd.sqlite3"))
WEB_DIR = ROOT / "web"

# ক্রলার
USER_AGENT = os.environ.get(
    "NEWSBD_USER_AGENT",
    "NewsBD-Research-Crawler/1.0 (+news analysis; respects robots.txt)",
)
CRAWL_DELAY_SEC = float(os.environ.get("NEWSBD_CRAWL_DELAY", "1.5"))
HTTP_TIMEOUT_SEC = float(os.environ.get("NEWSBD_HTTP_TIMEOUT", "20"))

# লাইভ সার্চের উৎস (পরীক্ষার সময় নকল সার্ভারে পাঠানোর জন্য বদলানো যায়)
GOOGLE_NEWS_BASE = os.environ.get("NEWSBD_GOOGLE_NEWS_BASE", "https://news.google.com")
GOOGLE_NEWS_RSS_URL = os.environ.get("NEWSBD_GOOGLE_NEWS_RSS", GOOGLE_NEWS_BASE + "/rss/search")
GDELT_DOC_URL = os.environ.get("NEWSBD_GDELT_DOC", "https://api.gdeltproject.org/api/v2/doc/doc")

# প্রবেশাধিকার: দুটোই দিলে পুরো সাইট ও API তে HTTP Basic লগইন লাগবে
AUTH_USER = os.environ.get("NEWSBD_AUTH_USER", "")
AUTH_PASSWORD = os.environ.get("NEWSBD_AUTH_PASSWORD", "")

# অ্যালার্ট ইমেইল (SMTP)
SMTP_HOST = os.environ.get("NEWSBD_SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("NEWSBD_SMTP_PORT", "587"))
SMTP_USER = os.environ.get("NEWSBD_SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("NEWSBD_SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("NEWSBD_SMTP_FROM", SMTP_USER)
PUBLIC_URL = os.environ.get("NEWSBD_PUBLIC_URL", "http://localhost:8000")

# CSV এক্সপোর্টের সর্বোচ্চ সারি
EXPORT_MAX_ROWS = int(os.environ.get("NEWSBD_EXPORT_MAX_ROWS", "50000"))
