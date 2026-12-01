"""লাইভ সার্চ: ব্যবহারকারী কিওয়ার্ড দিলে তখনই ইন্টারনেট থেকে খবর খুঁজে এনে বিশ্লেষণ করা।

কাজের ধাপ:
1. কিওয়ার্ডের সব রূপ বের করা (নলেজ বেস থেকে): "বিএনপি" -> বাংলা পত্রিকায় "বিএনপি",
   ইংরেজি পত্রিকায় "BNP"
2. বাছাই করা প্রতিটি মিডিয়ার জন্য খোঁজা:
   - Google News RSS: "বিএনপি site:prothomalo.com after:... before:..."
     এক সার্চে Google প্রায় ১০০টির বেশি ফল দেয় না, তাই ফল ভরে গেলে সময়টা
     অর্ধেক অর্ধেক করে আবার খোঁজা হয় (সর্বনিম্ন ১ দিন)।
   - GDELT DOC API (ঐচ্ছিক): সরাসরি খবরের লিংক দেয়, শেষ ৩ মাস পর্যন্ত।
3. প্রতিটি খবরের পাতায় গিয়ে পুরো লেখা আনা (robots.txt মেনে, প্রতি সাইটে বিরতি রেখে)।
   পুরো লেখা আনা না গেলে শিরোনাম ও সংক্ষেপ দিয়েই রাখা হয় (text_status = 'snippet')।
4. সাধারণ পাইপলাইনে বিশ্লেষণ করে ডেটাবেসে রাখা এবং এই সার্চের সঙ্গে যুক্ত করা।
   ফলে আনা খবর আর্কাইভেও থেকে যায়, আর পরে যেকোনো ট্যাবে বিশ্লেষণ করা যায়।

সতর্কতা: Google News RSS অফিশিয়াল API নয়। Google যেকোনো সময় এর ধরন বদলাতে বা
অনুরোধ সীমিত করতে পারে। সেক্ষেত্রে GDELT বা নিজস্ব ক্রলার বিকল্প হিসেবে থাকে।
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta, timezone
from html import unescape
from urllib.parse import quote_plus, urlparse

import feedparser

from . import bangla, config, db
from .crawler import Fetcher, Source, extract_article, load_sources, sync_sources
from .pipeline import BD_TZ, Ingestor, RawArticle
from .query import AliasIndex

log = logging.getLogger("newsbd.live")

GOOGLE_CAP = 90          # এর বেশি ফল এলে ধরে নেওয়া হয় কিছু বাদ পড়েছে, তাই সময় ভাগ করা হয়
MAX_LINKS = 3000         # এক সার্চে সর্বোচ্চ খবর


@dataclass
class LiveParams:
    keyword: str
    date_from: str                       # YYYY-MM-DD
    date_to: str                         # YYYY-MM-DD
    sources: list[str] = field(default_factory=list)   # খালি মানে সব
    providers: list[str] = field(default_factory=lambda: ["google"])  # google | gdelt
    fetch_full: bool = True
    max_links: int = 1000


@dataclass
class Hit:
    url: str
    title: str
    source_id: str
    published: datetime | None
    snippet: str = ""
    provider: str = "google"


# ---------------------------------------------------------------- কিওয়ার্ডের রূপ

def keyword_variants(conn: sqlite3.Connection, keyword: str) -> dict[str, list[str]]:
    """ভাষা অনুযায়ী কিওয়ার্ডের রূপ: {'bn': [...], 'en': [...]}"""
    kw = keyword.strip()
    out = {"bn": [], "en": []}
    lang = bangla.detect_lang(kw)
    out[lang if lang in out else "bn"].append(kw)
    idx = AliasIndex(conn)
    hit = idx.map.get(tuple(bangla.terms(kw)))
    if hit:
        eid = hit[0]
        row = conn.execute("SELECT name_bn, name_en, aliases FROM entities WHERE id=?", (eid,)).fetchone()
        names = [row["name_bn"], row["name_en"], *json.loads(row["aliases"])]
        for n in names:
            n = re.sub(r"\s*\(.*?\)\s*", " ", n).strip()   # "(বিএনপি)" ধরনের বন্ধনী বাদ
            if not n:
                continue
            L = bangla.detect_lang(n)
            if L in out and n not in out[L]:
                out[L].append(n)
    # প্রতিটি ভাষায় সর্বোচ্চ ৩টি রূপ (বেশি হলে Google কোয়েরি অনেক লম্বা হয়)
    return {k: v[:3] for k, v in out.items()}


def _or_query(variants: list[str]) -> str:
    parts = [f'"{v}"' if " " in v else v for v in variants]
    return parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"


def source_site(src: Source) -> str:
    p = urlparse(src.url)
    host = p.netloc.lower().removeprefix("www.")
    path = p.path.strip("/")
    return f"{host}/{path}" if path else host


# ---------------------------------------------------------------- Google News RSS

def google_url(query: str, site: str, d0: date, d1: date, lang: str) -> str:
    # before: তারিখটি নিজে বাদ যায়, তাই এক দিন যোগ
    q = f"{query} site:{site} after:{d0.isoformat()} before:{(d1 + timedelta(days=1)).isoformat()}"
    if lang == "bn":
        loc = "hl=bn&gl=BD&ceid=BD:bn"
    else:
        loc = "hl=en-BD&gl=BD&ceid=BD:en"
    return f"{config.GOOGLE_NEWS_RSS_URL}?q={quote_plus(q)}&{loc}"


def _parse_google(content: bytes, src: Source) -> list[Hit]:
    feed = feedparser.parse(content)
    hits = []
    for e in feed.entries:
        title = unescape(e.get("title", "")).strip()
        # Google শিরোনামের শেষে " - প্রথম আলো" যোগ করে; সেটা বাদ
        src_title = (e.get("source") or {}).get("title")
        if src_title and title.endswith(" - " + src_title):
            title = title[: -len(src_title) - 3].strip()
        else:
            title = re.sub(r"\s+-\s+[^-]{2,40}$", "", title).strip()
        t = e.get("published_parsed")
        pub = datetime(*t[:6], tzinfo=timezone.utc).astimezone(BD_TZ) if t else None
        snippet = re.sub(r"<[^>]+>", " ", unescape(e.get("summary", "") or ""))
        snippet = re.sub(r"\s+", " ", snippet).strip()
        if snippet.startswith(title):
            snippet = ""
        if e.get("link") and title:
            hits.append(Hit(url=e["link"], title=title, source_id=src.id, published=pub, snippet=snippet))
    return hits


def search_google(fetcher: Fetcher, src: Source, variants: dict[str, list[str]], d0: date, d1: date,
                  progress=None, depth: int = 0) -> list[Hit]:
    words = variants.get(src.lang) or variants.get("bn") or variants.get("en")
    if not words:
        return []
    url = google_url(_or_query(words), source_site(src), d0, d1, src.lang)
    r = fetcher.get(url, check_robots=False)
    if r is None:
        if progress:
            progress(f"{src.name_bn}: Google News থেকে উত্তর পাওয়া যায়নি ({d0} - {d1})")
        return []
    hits = _parse_google(r.content, src)
    if len(hits) >= GOOGLE_CAP and d1 > d0 and depth < 8:
        mid = d0 + (d1 - d0) // 2
        if progress:
            progress(f"{src.name_bn}: অনেক খবর, সময় ভাগ করে খোঁজা হচ্ছে ({d0} - {d1})")
        a = search_google(fetcher, src, variants, d0, mid, progress, depth + 1)
        b = search_google(fetcher, src, variants, mid + timedelta(days=1), d1, progress, depth + 1)
        return a + b
    return hits


# ---------------------------------------------------------------- GDELT

def search_gdelt(fetcher: Fetcher, src: Source, variants: dict[str, list[str]], d0: date, d1: date,
                 progress=None) -> list[Hit]:
    """GDELT অনুবাদ করা ইংরেজি লেখায় খোঁজে, তাই ইংরেজি রূপ ব্যবহার করা হয়।"""
    words = variants.get("en") or variants.get("bn")
    if not words:
        return []
    host = urlparse(src.url).netloc.lower().removeprefix("www.")
    query = f"{_or_query(words)} domain:{host}"
    url = (f"{config.GDELT_DOC_URL}?query={quote_plus(query)}&mode=artlist&format=json&maxrecords=250&sort=datedesc"
           f"&startdatetime={d0.strftime('%Y%m%d')}000000&enddatetime={d1.strftime('%Y%m%d')}235959")
    r = fetcher.get(url, check_robots=False)
    if r is None:
        return []
    try:
        data = r.json()
    except ValueError:
        if progress:
            progress(f"{src.name_bn}: GDELT এর উত্তর বোঝা যায়নি")
        return []
    hits = []
    for a in data.get("articles", []) or []:
        pub = None
        sd = a.get("seendate")
        if sd:
            try:
                pub = datetime.strptime(sd, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc).astimezone(BD_TZ)
            except ValueError:
                pub = None
        if a.get("url") and a.get("title"):
            hits.append(Hit(url=a["url"], title=a["title"].strip(), source_id=src.id, published=pub, provider="gdelt"))
    return hits


# ---------------------------------------------------------------- Google লিংক থেকে আসল লিংক

GN_ARTICLE_RE = re.compile(r"/(?:rss/)?(?:articles|read)/([A-Za-z0-9_\-]+)")


def _google_host() -> str:
    return urlparse(config.GOOGLE_NEWS_BASE).netloc


def is_google_link(url: str) -> bool:
    return urlparse(url).netloc == _google_host()


def resolve_google_link(fetcher: Fetcher, url: str) -> str | None:
    """Google News এর লিংক (news.google.com/rss/articles/...) থেকে খবরের আসল লিংক বের করা।

    Google এখন সরাসরি redirect দেয় না; পাতায় থাকা সংকেত দিয়ে আরেকটি অনুরোধ করতে হয়।
    এটা অফিশিয়াল নয়, তাই ব্যর্থ হলে None ফেরত দেয় এবং শিরোনাম/সংক্ষেপ দিয়েই কাজ চলে।
    """
    if not is_google_link(url):
        return url
    m = GN_ARTICLE_RE.search(urlparse(url).path)
    if not m:
        return None
    gid = m.group(1)
    r = fetcher.get(f"{config.GOOGLE_NEWS_BASE}/rss/articles/{gid}", check_robots=False)
    if r is None:
        return None
    if not is_google_link(str(r.url)):
        return str(r.url)   # সরাসরি redirect হয়ে গেছে
    sg = re.search(r'data-n-a-sg="([^"]+)"', r.text)
    ts = re.search(r'data-n-a-ts="([^"]+)"', r.text)
    if not (sg and ts):
        return None
    inner = json.dumps(["garturlreq", [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1, None, None,
                                         None, None, None, 0, 1], "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                        gid, int(ts.group(1)), sg.group(1)], separators=(",", ":"))
    payload = json.dumps([[["Fbv4je", inner, None, "generic"]]], separators=(",", ":"))
    try:
        rr = fetcher.post(f"{config.GOOGLE_NEWS_BASE}/_/DotsSplashUi/data/batchexecute",
                          data={"f.req": payload})
        if rr is None:
            return None
        body = rr.text.split("\n\n", 1)[-1]
        outer = json.loads(body)
        for row in outer:
            if isinstance(row, list) and len(row) > 2 and row[0] == "wrb.fr" and row[2]:
                res = json.loads(row[2])
                if isinstance(res, list) and len(res) > 1 and isinstance(res[1], str) and res[1].startswith("http"):
                    return res[1]
    except (ValueError, IndexError, TypeError) as e:
        log.debug("Google লিংক খোলা যায়নি: %s", e)
    return None


# ---------------------------------------------------------------- মূল কাজ

class LiveSearch:
    """একটি লাইভ সার্চ চালানো। অগ্রগতি ডেটাবেসের live_searches টেবিলে লেখা হয়, যাতে
    ওয়েবসাইট থেকে দেখা যায়।"""

    def __init__(self, conn: sqlite3.Connection, search_id: int, params: LiveParams,
                 fetcher: Fetcher | None = None, sources_file=None):
        self.conn = conn
        self.id = search_id
        self.p = params
        self.fetcher = fetcher or Fetcher()
        self.sources_file = sources_file
        self.logs: list[str] = []
        self.cancelled = False
        self._lock = threading.Lock()   # সার্চের থ্রেডগুলো একসাথে অগ্রগতি লিখতে পারে

    # ---- অগ্রগতি
    def _update(self, **kw) -> None:
        if not kw:
            return
        cols = ", ".join(f"{k} = ?" for k in kw)
        with self._lock:
            self.conn.execute(f"UPDATE live_searches SET {cols} WHERE id = ?", [*kw.values(), self.id])
            self.conn.commit()

    def say(self, msg: str) -> None:
        log.info("[লাইভ %s] %s", self.id, msg)
        with self._lock:
            self.logs.append(f"{datetime.now(BD_TZ).strftime('%H:%M:%S')} {msg}")
            self.logs = self.logs[-200:]
            text = json.dumps(self.logs, ensure_ascii=False)
        self._update(log=text)

    def _check_cancel(self) -> bool:
        row = self.conn.execute("SELECT status FROM live_searches WHERE id=?", (self.id,)).fetchone()
        self.cancelled = bool(row and row[0] == "cancelled")
        return self.cancelled

    # ---- চালানো
    def run(self) -> dict:
        try:
            return self._run()
        except Exception as e:  # noqa: BLE001 - ব্যবহারকারীকে দেখানোর জন্য সব এরর ধরা হয়
            log.exception("লাইভ সার্চ ব্যর্থ")
            self.say(f"সমস্যা: {e}")
            self._update(status="error", error=str(e), finished_at=_now())
            return {"status": "error", "error": str(e)}

    def _run(self) -> dict:
        p = self.p
        self._update(status="running", stage="search")
        all_sources = load_sources(self.sources_file)
        sync_sources(self.conn, all_sources)
        sources = [s for s in all_sources if s.enabled and (not p.sources or s.id in p.sources)]
        if not sources:
            raise ValueError("কোনো মিডিয়া বাছাই করা হয়নি")
        d0, d1 = date.fromisoformat(p.date_from), date.fromisoformat(p.date_to)
        if d1 < d0:
            d0, d1 = d1, d0
        variants = keyword_variants(self.conn, p.keyword)
        shown = ", ".join(variants["bn"] + variants["en"])
        self.say(f"“{p.keyword}” খোঁজা হচ্ছে ({shown}), {len(sources)} টি মিডিয়ায়, {d0} থেকে {d1}")

        # ১. সার্চ (প্রতিটি মিডিয়া আলাদা থ্রেডে; Google এর অনুরোধগুলো Fetcher এ এক এক করে যায়)
        hits: list[Hit] = []
        jobs = []
        with ThreadPoolExecutor(max_workers=4) as ex:
            for s in sources:
                if "google" in p.providers:
                    jobs.append(ex.submit(search_google, self.fetcher, s, variants, d0, d1, self.say))
                if "gdelt" in p.providers:
                    jobs.append(ex.submit(search_gdelt, self.fetcher, s, variants, d0, d1, self.say))
            for j in as_completed(jobs):
                try:
                    hits.extend(j.result())
                except Exception as e:  # noqa: BLE001
                    self.say(f"একটি সার্চে সমস্যা: {e}")
                self._update(found=len(hits))
        hits = self._dedupe(hits, d0, d1)[: min(p.max_links, MAX_LINKS)]
        per = {}
        for h in hits:
            per[h.source_id] = per.get(h.source_id, 0) + 1
        names = {s.id: s.name_bn for s in sources}
        self.say("পাওয়া গেছে: " + (", ".join(f"{names.get(k, k)} {v}" for k, v in
                                            sorted(per.items(), key=lambda x: -x[1])) or "কিছুই না"))
        self._update(found=len(hits), stage="fetch")
        if self._check_cancel():
            return self._finish("cancelled")

        # ২. পুরো লেখা আনা ও ৩. বিশ্লেষণ
        ing = Ingestor(self.conn)
        counts = {"fetched": 0, "added": 0, "existing": 0, "failed": 0}
        todo: list[Hit] = []
        for h in hits:
            aid = self._existing_id(h)
            if aid:
                self._link(aid, h.provider)
                counts["existing"] += 1
            else:
                todo.append(h)
        self._update(existing=counts["existing"])
        if counts["existing"]:
            self.say(f"{counts['existing']} টি খবর আগেই ডেটাবেসে ছিল")
        self.say(f"{len(todo)} টি নতুন খবরের লেখা আনা হচ্ছে…")

        with ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(self._fetch_one, h): h for h in todo}
            for i, fut in enumerate(as_completed(futs), 1):
                h = futs[fut]
                try:
                    art = fut.result()
                except Exception as e:  # noqa: BLE001
                    log.warning("আনা যায়নি %s: %s", h.url, e)
                    art = None
                if art is None:
                    counts["failed"] += 1
                else:
                    if art.text_status == "full":
                        counts["fetched"] += 1
                    aid = ing.ingest(art, commit=False)
                    if aid is None:            # ঠিক এই লিংক অন্যভাবে আগেই এসেছে
                        aid = self._existing_id(Hit(url=art.url, title=art.title, source_id=art.source_id,
                                                    published=None))
                        counts["existing"] += 1
                    else:
                        counts["added"] += 1
                    if aid:
                        self._link(aid, h.provider)
                if i % 5 == 0 or i == len(todo):
                    self.conn.commit()
                    self._update(**counts)
                    if self._check_cancel():
                        for f in futs:
                            f.cancel()
                        break
        self.conn.commit()
        self._update(**counts)
        snip = counts["added"] - counts["fetched"]
        self.say(f"শেষ: {counts['added']} টি নতুন খবর যোগ হয়েছে"
                 + (f" (এর মধ্যে {snip} টির শুধু শিরোনাম/সংক্ষেপ পাওয়া গেছে)" if snip > 0 else "")
                 + (f", {counts['failed']} টি আনা যায়নি" if counts["failed"] else ""))
        return self._finish("cancelled" if self.cancelled else "done")

    def _finish(self, status: str) -> dict:
        self._update(status=status, stage="done", finished_at=_now())
        row = dict(self.conn.execute("SELECT * FROM live_searches WHERE id=?", (self.id,)).fetchone())
        return row

    def _dedupe(self, hits: list[Hit], d0: date, d1: date) -> list[Hit]:
        seen_url, seen_title, out = set(), set(), []
        for h in sorted(hits, key=lambda x: (x.provider != "gdelt",)):   # GDELT এর সরাসরি লিংক আগে
            if h.published and not (d0 <= h.published.date() <= d1 + timedelta(days=1)):
                continue
            tkey = (h.source_id, " ".join(bangla.terms(h.title)))
            if h.url in seen_url or tkey in seen_title:
                continue
            seen_url.add(h.url)
            seen_title.add(tkey)
            out.append(h)
        return out

    def _existing_id(self, h: Hit) -> int | None:
        r = self.conn.execute("SELECT id FROM articles WHERE url=?", (h.url,)).fetchone()
        if r:
            return r[0]
        # একই সোর্সে হুবহু একই শিরোনাম থাকলে সেটাই ধরা (Google এর লিংক আর আসল লিংক আলাদা হলেও)
        r = self.conn.execute("SELECT id FROM articles WHERE source_id=? AND title=? LIMIT 1",
                              (h.source_id, bangla.clean(h.title).strip())).fetchone()
        return r[0] if r else None

    def _link(self, aid: int, provider: str) -> None:
        self.conn.execute("INSERT OR IGNORE INTO live_search_articles(search_id, article_id, provider) VALUES (?,?,?)",
                          (self.id, aid, provider))

    def _fetch_one(self, h: Hit) -> RawArticle | None:
        """একটি খবরের পুরো লেখা আনা। না পারলে শিরোনাম + সংক্ষেপ দিয়ে RawArticle।"""
        url = h.url
        if h.provider == "google":
            real = resolve_google_link(self.fetcher, h.url)
            if real:
                url = real
        art = None
        if self.p.fetch_full and not is_google_link(url):
            art = extract_article(self.fetcher, url, fallback_date=h.published)
        if art and art.get("body") and len(art["body"]) > max(200, len(h.snippet)):
            return RawArticle(source_id=h.source_id, url=url, title=h.title or art["title"], body=art["body"],
                              published_at=h.published or art.get("date"), author=art.get("author"),
                              category=art.get("category"))
        return RawArticle(source_id=h.source_id, url=url, title=h.title, body=h.snippet,
                          published_at=h.published, text_status="snippet")


def _now() -> str:
    return datetime.now(BD_TZ).isoformat(timespec="seconds")


def create(conn: sqlite3.Connection, params: LiveParams) -> int:
    cur = conn.execute(
        "INSERT INTO live_searches(keyword, params, status, created_at) VALUES (?,?,?,?)",
        (params.keyword, json.dumps(asdict(params), ensure_ascii=False), "queued", _now()))
    conn.commit()
    return cur.lastrowid


def start_background(params: LiveParams) -> int:
    """ওয়েবসাইট থেকে: নতুন থ্রেডে নিজস্ব ডেটাবেস সংযোগ দিয়ে চালানো।"""
    conn = db.connect()
    db.init(conn)
    sid = create(conn, params)

    def work():
        try:
            LiveSearch(conn, sid, params).run()
        finally:
            conn.close()

    threading.Thread(target=work, name=f"live-{sid}", daemon=True).start()
    return sid


def get(conn: sqlite3.Connection, sid: int) -> dict | None:
    r = conn.execute("SELECT * FROM live_searches WHERE id=?", (sid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["params"] = json.loads(d["params"])
    d["log"] = json.loads(d["log"])
    d["linked"] = conn.execute("SELECT COUNT(*) FROM live_search_articles WHERE search_id=?", (sid,)).fetchone()[0]
    return d


def history(conn: sqlite3.Connection, limit: int = 30) -> list[dict]:
    rows = conn.execute(
        """SELECT s.id, s.keyword, s.params, s.status, s.found, s.added, s.existing, s.failed, s.created_at,
                  s.finished_at, (SELECT COUNT(*) FROM live_search_articles WHERE search_id = s.id) AS linked
           FROM live_searches s ORDER BY s.id DESC LIMIT ?""", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["params"] = json.loads(d["params"])
        out.append(d)
    return out


def default_range(days: int) -> tuple[str, str]:
    end = datetime.now(BD_TZ).date()
    return (end - timedelta(days=max(1, days) - 1)).isoformat(), end.isoformat()


def wait(conn: sqlite3.Connection, sid: int, timeout: float = 600) -> dict | None:
    t0 = time.time()
    while time.time() - t0 < timeout:
        d = get(conn, sid)
        if d and d["status"] in ("done", "error", "cancelled"):
            return d
        time.sleep(0.5)
    return get(conn, sid)
