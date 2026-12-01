"""লাইভ সার্চের টেস্ট: নকল Google News, GDELT ও নিউজ সাইট দিয়ে পুরো প্রক্রিয়া।"""
import http.server
import json
import threading
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from newsbd import config, db, kb, live
from newsbd.analytics import Filters, search
from newsbd.crawler import Fetcher

BD = timezone(timedelta(hours=6))
TODAY = datetime.now(BD).date()


def rfc822(d):
    return datetime(d.year, d.month, d.day, 6, 0, tzinfo=timezone.utc).strftime("%a, %d %b %Y %H:%M:%S GMT")


ART = """<html><head><title>{t}</title></head><body><article><h1>{t}</h1>
<p>{b}</p><p>দলের নেতারা জানিয়েছেন, সারা দেশে এই কর্মসূচি চলবে। ঢাকায় বড় সমাবেশের প্রস্তুতি নেওয়া হচ্ছে বলে জানা গেছে।
স্থানীয় নেতাকর্মীরা কর্মসূচি সফল করতে কাজ করছেন।</p></article></body></html>"""


class State:
    google_queries: list = []
    many: bool = False


def make_handler(base_holder):
    class H(http.server.BaseHTTPRequestHandler):
        def _send(self, body, ct="text/html", code=200):
            self.send_response(code)
            self.send_header("Content-Type", ct + "; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode() if isinstance(body, str) else body)

        def do_GET(self):
            base = base_holder[0]
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/robots.txt":
                return self._send("User-agent: *\nAllow: /\n", "text/plain")
            if u.path == "/rss/search":
                query = q["q"][0]
                State.google_queries.append(query)
                items = []
                if "site:" in query and "bn-site" in query and ("বিএনপি" in query):
                    n = 120 if State.many and "after:" in query and _span(query) > 0 else 3
                    for i in range(n):
                        d = TODAY - timedelta(days=i % 5)
                        # প্রথমটির লিংক Google এর ধাঁচের, যা আসল লিংকে খুলতে হবে
                        link = f"{base_holder[1]}/rss/articles/CBMiAbc{i}" if i == 0 else f"{base}/bn-site/news/{i}"
                        items.append(f"<item><title>বিএনপির কর্মসূচি ঘোষণা {i} - নকল বাংলা</title><link>{link}</link>"
                                     f"<pubDate>{rfc822(d)}</pubDate><description>বিএনপি নতুন কর্মসূচি দিয়েছে {i}</description>"
                                     f"<source url='{base}/bn-site'>নকল বাংলা</source></item>")
                if "en-site" in query and "BNP" in query:
                    items.append(f"<item><title>BNP announces rally in Dhaka - Fake English</title>"
                                 f"<link>{base}/en-site/story/1</link><pubDate>{rfc822(TODAY)}</pubDate>"
                                 f"<description>BNP rally</description></item>")
                    items.append(f"<item><title>BNP leader speaks to press - Fake English</title>"
                                 f"<link>{base}/en-site/missing</link><pubDate>{rfc822(TODAY)}</pubDate>"
                                 f"<description>BNP leader said the party is ready for polls.</description></item>")
                return self._send("<rss version='2.0'><channel><title>g</title>" + "".join(items) + "</channel></rss>",
                                  "application/rss+xml")
            if u.path.startswith("/rss/articles/"):
                return self._send('<html><c-wiz><div jscontroller="x" data-n-a-sg="SIG123" data-n-a-ts="1700000000">'
                                  '</div></c-wiz></html>')
            if u.path == "/gdelt":
                arts = [{"url": f"{base}/en-site/story/2", "title": "BNP holds talks with election commission",
                         "seendate": TODAY.strftime("%Y%m%d") + "T040000Z", "domain": "x"}] if "BNP" in q["query"][0] else []
                return self._send(json.dumps({"articles": arts}), "application/json")
            if u.path.startswith("/bn-site/"):
                n = u.path.rsplit("/", 1)[-1]
                return self._send(ART.format(t=f"বিএনপির কর্মসূচি ঘোষণা {n}", b=f"বিএনপি আজ নতুন কর্মসূচি ঘোষণা করেছে {n}।"))
            if u.path == "/en-site/story/1":
                return self._send(ART.format(t="BNP announces rally in Dhaka",
                                             b="The BNP announced a rally in Dhaka on Friday. Leaders said thousands would join the programme across the country."))
            if u.path == "/en-site/story/2":
                return self._send(ART.format(t="BNP holds talks with election commission",
                                             b="BNP leaders met the Election Commission to discuss the polls schedule and the voter list."))
            return self._send("not found", "text/plain", 404)

        def do_POST(self):
            base = base_holder[0]
            if self.path.startswith("/_/DotsSplashUi/data/batchexecute"):
                length = int(self.headers.get("Content-Length", 0))
                body = parse_qs(self.rfile.read(length).decode())
                freq = body["f.req"][0]
                assert "SIG123" in freq and "CBMiAbc0" in freq
                inner = json.dumps(["garturlres", f"{base}/bn-site/news/0", 1])
                resp = ")]}'\n\n" + json.dumps([["wrb.fr", "Fbv4je", inner, None, None, None, "generic"]])
                return self._send(resp, "application/json")
            return self._send("no", "text/plain", 404)

        def log_message(self, *a):
            pass

    return H


def _span(query):
    import re
    m = re.search(r"after:(\S+) before:(\S+)", query)
    a = datetime.fromisoformat(m.group(1)).date()
    b = datetime.fromisoformat(m.group(2)).date()
    return (b - a).days - 1


@pytest.fixture()
def env(tmp_path, monkeypatch):
    holder = [None, None]
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make_handler(holder))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"          # নকল নিউজ সাইট
    gbase = f"http://localhost:{srv.server_port}"         # নকল Google News (আলাদা হোস্টনেম)
    holder[0], holder[1] = base, gbase
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setattr(config, "GOOGLE_NEWS_BASE", gbase)
    monkeypatch.setattr(config, "GOOGLE_NEWS_RSS_URL", gbase + "/rss/search")
    monkeypatch.setattr(config, "GDELT_DOC_URL", gbase + "/gdelt")
    src = tmp_path / "sources.yaml"
    src.write_text(
        "sources:\n"
        f"  - {{id: bn1, name_bn: নকল বাংলা, name_en: Fake Bangla, url: '{base}/bn-site', lang: bn, type: online}}\n"
        f"  - {{id: en1, name_bn: নকল ইংরেজি, name_en: Fake English, url: '{base}/en-site', lang: en, type: online}}\n",
        encoding="utf-8")
    c = db.connect(tmp_path / "t.sqlite3")
    db.init(c)
    kb.sync_kb(c)
    State.google_queries = []
    State.many = False
    yield c, src, base
    srv.shutdown()


def run(c, src, **kw):
    d0, d1 = live.default_range(7)
    p = live.LiveParams(keyword=kw.pop("keyword", "বিএনপি"), date_from=d0, date_to=d1, **kw)
    sid = live.create(c, p)
    return sid, live.LiveSearch(c, sid, p, fetcher=Fetcher(delay=0), sources_file=src).run()


def test_variants(env):
    c, _, _ = env
    v = live.keyword_variants(c, "বিএনপি")
    assert "বিএনপি" in v["bn"] and "BNP" in v["en"]
    v = live.keyword_variants(c, "ডেঙ্গু")
    assert v == {"bn": ["ডেঙ্গু"], "en": []}


def test_live_search_end_to_end(env):
    c, src, base = env
    sid, r = run(c, src)
    assert r["status"] == "done", r
    # বাংলা সাইটে বাংলা রূপ, ইংরেজি সাইটে ইংরেজি রূপ দিয়ে খোঁজা হয়েছে
    assert any("বিএনপি" in q and "bn-site" in q for q in State.google_queries)
    assert any("BNP" in q and "en-site" in q for q in State.google_queries)
    assert r["found"] == 5 and r["added"] == 5 and r["failed"] == 0
    rows = {x["url"]: x for x in map(dict, c.execute("SELECT url, title, text_status, body FROM articles"))}
    # Google এর লিংক আসল লিংকে খোলা হয়েছে, আর শিরোনামের শেষের " - নকল বাংলা" বাদ গেছে
    assert f"{base}/bn-site/news/0" in rows
    assert rows[f"{base}/bn-site/news/0"]["title"] == "বিএনপির কর্মসূচি ঘোষণা 0"
    assert rows[f"{base}/bn-site/news/1"]["text_status"] == "full"
    # পাতা না পাওয়া গেলে সংক্ষেপ দিয়ে রাখা
    assert rows[f"{base}/en-site/missing"]["text_status"] == "snippet"
    # সার্চের ফলাফল ফিল্টার করে দেখা যায়, সব বিশ্লেষণ একই রকম কাজ করে
    res = search(c, Filters(live_search=sid))
    assert res["total_articles"] == 5
    ents = {r[0] for r in c.execute("SELECT DISTINCT entity_id FROM article_entities")}
    assert "party:bnp" in ents and "district:dhaka" in ents
    st = live.get(c, sid)
    assert st["linked"] == 5 and any("শেষ" in line for line in st["log"])


def test_rerun_reuses_existing(env):
    c, src, _ = env
    run(c, src)
    sid2, r2 = run(c, src)
    assert r2["added"] == 0 and r2["existing"] == 5
    assert live.get(c, sid2)["linked"] == 5


def test_gdelt_and_source_filter(env):
    c, src, base = env
    sid, r = run(c, src, sources=["en1"], providers=["google", "gdelt"])
    assert r["status"] == "done"
    urls = {x[0] for x in c.execute("SELECT url FROM articles")}
    assert f"{base}/en-site/story/2" in urls            # GDELT থেকে
    assert not any("bn-site" in u for u in urls)         # বাছাই না করা মিডিয়া বাদ


def test_split_when_capped(env):
    c, src, _ = env
    State.many = True
    sid, r = run(c, src, sources=["bn1"], fetch_full=False)
    assert r["status"] == "done"
    # অনেক ফল আসায় সময় ভাগ করে একাধিকবার খোঁজা হয়েছে
    assert len([q for q in State.google_queries if "bn-site" in q]) > 3


def test_api_live(env, monkeypatch):
    c, src, _ = env
    from fastapi.testclient import TestClient
    from newsbd import api, crawler
    monkeypatch.setattr(api.db, "get", lambda: c)
    monkeypatch.setattr(config, "SOURCES_FILE", src)
    monkeypatch.setattr(crawler.config, "SOURCES_FILE", src)
    monkeypatch.setattr(config, "CRAWL_DELAY_SEC", 0)
    # ব্যাকগ্রাউন্ড থ্রেডও একই টেস্ট ডেটাবেস ব্যবহার করবে
    path = c.execute("PRAGMA database_list").fetchone()[2]
    orig_connect = db.connect
    monkeypatch.setattr(live.db, "connect", lambda *a, **k: orig_connect(path))
    client = TestClient(api.app)
    assert {s["id"] for s in client.get("/api/live/sources").json()} == {"bn1", "en1"}
    assert client.post("/api/live", json={"keyword": " "}).status_code == 400
    sid = client.post("/api/live", json={"keyword": "বিএনপি", "days": 7}).json()["id"]
    d = live.wait(c, sid, timeout=60)
    assert d["status"] == "done", d
    assert client.get(f"/api/live/{sid}").json()["linked"] == 5
    assert client.get("/api/search", params={"live": sid}).json()["total_articles"] == 5
    assert client.get("/api/live").json()[0]["id"] == sid
