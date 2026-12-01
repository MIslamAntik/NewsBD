"""নিউজ ক্রলার।

- sources.yaml থেকে সোর্সের তালিকা নেয়
- হোমপেজ থেকে RSS/Atom ফিড নিজে খুঁজে নেয়; না পেলে প্রচলিত পাথগুলো চেষ্টা করে
- robots.txt মেনে চলে, প্রতি সাইটে অনুরোধের মাঝে বিরতি রাখে
- প্রতিটি খবরের পূর্ণ টেক্সট, তারিখ ও লেখক trafilatura দিয়ে বের করে
- `backfill`: সাইটম্যাপ থেকে নির্দিষ্ট সময়ের পুরনো খবর এনে আর্কাইভ তৈরি করে

এক সাইটের অনুরোধ ক্রমানুসারে যায়, আলাদা সাইট সমান্তরালে চলে। ডেটাবেসে লেখা হয় শুধু
মূল থ্রেড থেকে (SQLite একসাথে একজন লেখক পছন্দ করে)।
"""
from __future__ import annotations

import gzip
import json
import logging
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree as ET

import feedparser
import httpx
import trafilatura
import yaml

from . import config
from .pipeline import BD_TZ, Ingestor, RawArticle

log = logging.getLogger("newsbd.crawler")

COMMON_FEED_PATHS = ["/feed", "/rss", "/rss.xml", "/feed/rss.xml", "/feeds/rss.xml", "/feed/", "/rss/",
                     "/atom.xml", "/index.xml", "/rss/latest.xml"]
FEED_CACHE = config.DATA_DIR / "feeds_cache.json"


@dataclass
class Source:
    id: str
    name_bn: str
    name_en: str
    url: str
    lang: str = "bn"
    type: str = "online"
    feeds: list[str] | None = None
    enabled: bool = True


def load_sources(path=None) -> list[Source]:
    data = yaml.safe_load(open(path or config.SOURCES_FILE, encoding="utf-8")) or {}
    out = []
    for s in data.get("sources", []):
        out.append(Source(id=s["id"], name_bn=s["name_bn"], name_en=s["name_en"], url=s["url"].rstrip("/"),
                          lang=s.get("lang", "bn"), type=s.get("type", "online"), feeds=s.get("feeds"),
                          enabled=s.get("enabled", True)))
    return out


def sync_sources(conn: sqlite3.Connection, sources: list[Source]) -> None:
    for s in sources:
        conn.execute(
            """INSERT INTO sources(id, name_bn, name_en, url, lang, type) VALUES (?,?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET name_bn=excluded.name_bn, name_en=excluded.name_en,
                   url=excluded.url, lang=excluded.lang, type=excluded.type""",
            (s.id, s.name_bn, s.name_en, s.url, s.lang, s.type))
    conn.commit()


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.feeds: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = dict(attrs)
        if (a.get("rel") or "").lower() == "alternate" and \
                (a.get("type") or "").lower() in ("application/rss+xml", "application/atom+xml", "application/xml"):
            if a.get("href"):
                self.feeds.append(a["href"])


class Fetcher:
    """robots.txt ও বিরতি মেনে HTTP অনুরোধ। প্রতি হোস্টে একটা লক।"""

    def __init__(self, delay: float | None = None):
        self.delay = config.CRAWL_DELAY_SEC if delay is None else delay
        self.client = httpx.Client(headers={"User-Agent": config.USER_AGENT,
                                            "Accept-Language": "bn,en;q=0.8"},
                                   timeout=config.HTTP_TIMEOUT_SEC, follow_redirects=True)
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._glock = threading.Lock()

    def _host_lock(self, host: str) -> threading.Lock:
        with self._glock:
            return self._locks.setdefault(host, threading.Lock())

    def robots(self, url: str) -> RobotFileParser | None:
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self._robots:
            rp = RobotFileParser()
            try:
                r = self.client.get(base + "/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[base] = rp
                else:
                    self._robots[base] = None
            except httpx.HTTPError:
                self._robots[base] = None
        return self._robots[base]

    def allowed(self, url: str) -> bool:
        rp = self.robots(url)
        return True if rp is None else rp.can_fetch(config.USER_AGENT, url)

    def sitemaps(self, url: str) -> list[str]:
        rp = self.robots(url)
        sm = (rp.site_maps() if rp else None) or []
        if not sm:
            p = urlparse(url)
            sm = [f"{p.scheme}://{p.netloc}/sitemap.xml"]
        return sm

    def get(self, url: str, check_robots: bool = True) -> httpx.Response | None:
        return self.request("GET", url, check_robots=check_robots)

    def post(self, url: str, data: dict) -> httpx.Response | None:
        return self.request("POST", url, data=data, check_robots=False)

    def request(self, method: str, url: str, data: dict | None = None,
                check_robots: bool = True) -> httpx.Response | None:
        if check_robots and not self.allowed(url):
            log.info("robots.txt অনুমতি দেয়নি: %s", url)
            return None
        host = urlparse(url).netloc
        with self._host_lock(host):
            wait = self._last.get(host, 0) + self.delay - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            try:
                r = self.client.request(method, url, data=data)
            except httpx.HTTPError as e:
                log.warning("আনা যায়নি %s: %s", url, e)
                return None
            finally:
                self._last[host] = time.monotonic()
        if r.status_code != 200:
            log.info("HTTP %s: %s", r.status_code, url)
            return None
        return r


def _load_cache() -> dict:
    try:
        return json.loads(FEED_CACHE.read_text())
    except (OSError, ValueError):
        return {}


def _save_cache(c: dict) -> None:
    try:
        FEED_CACHE.write_text(json.dumps(c, indent=1))
    except OSError:
        pass


def discover_feeds(fetcher: Fetcher, src: Source, cache: dict) -> list[str]:
    if src.feeds:
        return src.feeds
    if src.id in cache and cache[src.id]:
        return cache[src.id]
    found: list[str] = []
    r = fetcher.get(src.url + "/")
    if r is not None:
        lp = _LinkParser()
        try:
            lp.feed(r.text)
        except Exception:  # noqa: BLE001 - ভাঙা HTML
            pass
        found = [urljoin(str(r.url), h) for h in lp.feeds]
    if not found:
        for path in COMMON_FEED_PATHS:
            rr = fetcher.get(src.url + path)
            if rr is not None and feedparser.parse(rr.content).entries:
                found = [src.url + path]
                break
    cache[src.id] = list(dict.fromkeys(found))[:5]
    return cache[src.id]


def _entry_date(e) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        t = e.get(key)
        if t:
            # feedparser এর *_parsed সবসময় UTC
            return datetime(*t[:6], tzinfo=timezone.utc).astimezone(BD_TZ)
    return None


def extract_article(fetcher: Fetcher, url: str, fallback_title: str = "", fallback_body: str = "",
                    fallback_date: datetime | None = None, author: str | None = None,
                    category: str | None = None) -> dict | None:
    r = fetcher.get(url)
    if r is None:
        if fallback_title and fallback_body:
            return {"title": fallback_title, "body": fallback_body, "date": fallback_date,
                    "author": author, "category": category}
        return None
    html = r.text
    data = None
    try:
        out = trafilatura.extract(html, url=url, output_format="json", with_metadata=True,
                                  include_comments=False, include_tables=False, favor_precision=True)
        data = json.loads(out) if out else None
    except Exception as ex:  # noqa: BLE001
        log.warning("টেক্সট বের করা যায়নি %s: %s", url, ex)
    title = (data or {}).get("title") or fallback_title
    body = (data or {}).get("text") or fallback_body
    if not title or not body:
        return None
    dt = fallback_date
    if not dt and data and data.get("date"):
        try:
            dt = datetime.fromisoformat(data["date"]).replace(tzinfo=BD_TZ)
        except ValueError:
            dt = None
    cat = category or ((data or {}).get("categories") or None)
    return {"title": title, "body": body, "date": dt,
            "author": author or (data or {}).get("author"),
            "category": cat if isinstance(cat, str) else (", ".join(cat) if cat else None)}


def crawl_source(fetcher: Fetcher, src: Source, known: set[str], cache: dict, max_items: int = 100) -> list[RawArticle]:
    out: list[RawArticle] = []
    for feed_url in discover_feeds(fetcher, src, cache):
        r = fetcher.get(feed_url)
        if r is None:
            continue
        feed = feedparser.parse(r.content)
        for e in feed.entries:
            if len(out) >= max_items:
                return out
            link = e.get("link")
            if not link or link in known:
                continue
            known.add(link)
            summary = re.sub(r"<[^>]+>", " ", e.get("summary", "") or "")
            tags = [t.get("term") for t in e.get("tags", []) if t.get("term")]
            art = extract_article(fetcher, link, e.get("title", ""), summary, _entry_date(e),
                                  e.get("author"), ", ".join(tags) if tags else None)
            if art:
                out.append(RawArticle(source_id=src.id, url=link, title=art["title"], body=art["body"],
                                      published_at=art["date"], author=art["author"], category=art["category"]))
    return out


def crawl(conn: sqlite3.Connection, only: list[str] | None = None, max_per_source: int = 100,
          workers: int = 8, delay: float | None = None, sources_file=None) -> dict:
    sources = [s for s in load_sources(sources_file) if s.enabled and (not only or s.id in only)]
    sync_sources(conn, sources)
    ing = Ingestor(conn)
    known = {r[0] for r in conn.execute("SELECT url FROM articles")}
    cache = _load_cache()
    fetcher = Fetcher(delay)
    stats = {"sources": len(sources), "new": 0, "errors": 0, "per_source": {}}
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {ex.submit(crawl_source, fetcher, s, known, cache, max_per_source): s for s in sources}
        for fut in as_completed(futs):
            s = futs[fut]
            try:
                arts = fut.result()
            except Exception as e:  # noqa: BLE001
                log.exception("%s ক্রল করতে সমস্যা: %s", s.id, e)
                stats["errors"] += 1
                continue
            n = 0
            for a in arts:
                if ing.ingest(a, commit=False):
                    n += 1
            conn.commit()
            stats["per_source"][s.id] = n
            stats["new"] += n
            log.info("%s: %d টি নতুন খবর", s.name_bn, n)
    _save_cache(cache)
    return stats


# ---------------------------------------------------------------- সাইটম্যাপ থেকে আর্কাইভ

SM_NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9",
         "news": "http://www.google.com/schemas/sitemap-news/0.9"}


def _parse_sitemap(content: bytes):
    if content[:2] == b"\x1f\x8b":
        content = gzip.decompress(content)
    try:
        root = ET.fromstring(content)
    except ET.ParseError:
        return [], []
    tag = root.tag.split("}")[-1]
    children, urls = [], []
    if tag == "sitemapindex":
        for sm in root.findall("sm:sitemap", SM_NS):
            loc = sm.findtext("sm:loc", default="", namespaces=SM_NS).strip()
            lm = sm.findtext("sm:lastmod", default="", namespaces=SM_NS).strip()
            if loc:
                children.append((loc, lm[:10]))
    else:
        for u in root.findall("sm:url", SM_NS):
            loc = u.findtext("sm:loc", default="", namespaces=SM_NS).strip()
            d = (u.findtext("news:news/news:publication_date", default="", namespaces=SM_NS)
                 or u.findtext("sm:lastmod", default="", namespaces=SM_NS)).strip()
            if loc:
                urls.append((loc, d[:10], d))
    return children, urls


def backfill(conn: sqlite3.Connection, source_id: str, date_from: str, date_to: str, max_items: int = 1000,
             delay: float | None = None, sources_file=None) -> dict:
    src = next((s for s in load_sources(sources_file) if s.id == source_id), None)
    if not src:
        raise ValueError(f"সোর্স পাওয়া যায়নি: {source_id}")
    sync_sources(conn, [src])
    fetcher = Fetcher(delay)
    ing = Ingestor(conn)
    d0, d1 = date.fromisoformat(date_from), date.fromisoformat(date_to)
    queue = list(dict.fromkeys(fetcher.sitemaps(src.url)))
    seen_sm, n_new, n_seen = set(), 0, 0
    while queue and n_new < max_items:
        sm = queue.pop(0)
        if sm in seen_sm:
            continue
        seen_sm.add(sm)
        r = fetcher.get(sm)
        if r is None:
            continue
        children, urls = _parse_sitemap(r.content)
        for loc, lm in children:
            # lastmod সীমার আগের হলে সেই সাইটম্যাপে নতুন কিছু থাকার কথা নয়
            if lm and lm < date_from:
                continue
            queue.append(loc)
        for loc, d, full in urls:
            if n_new >= max_items:
                break
            if d:
                try:
                    dd = date.fromisoformat(d)
                    if not (d0 <= dd <= d1):
                        continue
                except ValueError:
                    pass
            n_seen += 1
            if ing.exists(loc):
                continue
            dt = None
            if full:
                try:
                    dt = datetime.fromisoformat(full.replace("Z", "+00:00"))
                except ValueError:
                    dt = None
            art = extract_article(fetcher, loc, fallback_date=dt)
            if art and ing.ingest(RawArticle(source_id=src.id, url=loc, title=art["title"], body=art["body"],
                                             published_at=art["date"], author=art["author"],
                                             category=art["category"])):
                n_new += 1
                if n_new % 50 == 0:
                    log.info("%s: %d টি পুরনো খবর যোগ হয়েছে", src.name_bn, n_new)
    return {"source": source_id, "new": n_new, "candidates": n_seen, "sitemaps": len(seen_sm)}
