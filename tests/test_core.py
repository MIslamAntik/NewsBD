"""মূল অংশের টেস্ট: বাংলা প্রসেসিং, কোয়েরি পার্সার, পাইপলাইন, ক্রলার ও API।

চালান:  pytest -q
"""
import http.server
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from newsbd import bangla, db, kb
from newsbd.analytics import Filters, cooccurrence, district_map, entity_profile, facets, kwic, search, trends
from newsbd.pipeline import Ingestor, RawArticle
from newsbd.query import QueryError, parse

BD = timezone(timedelta(hours=6))


# ---------------------------------------------------------------- বাংলা

@pytest.mark.parametrize("a,b", [
    ("সরকার", "সরকারের"), ("নির্বাচন", "নির্বাচনে"), ("নির্বাচন", "নির্বাচনের"), ("ঢাকা", "ঢাকায়"),
    ("ঢাকা", "ঢাকার"), ("দল", "দলগুলোর"), ("সরকার", "শরকার"), ("ঈদ", "ইদ"), ("বাংলাদেশ", "বাঙলাদেশ"),
    ("চাঁদ", "চাদ"), ("Elections", "election"), ("policies", "policy"),
])
def test_same_term(a, b):
    assert bangla.term(a) == bangla.term(b)


def test_no_overstemming():
    # "সার" (fertiliser) আর "সারা" (whole) আলাদা থাকতে হবে, নইলে "সারা দেশে" কৃষির খবর হয়ে যায়
    assert bangla.term("সার") == bangla.term("সারের")
    assert bangla.term("সার") != bangla.term("সারা")


def test_digits_and_zero_width():
    assert bangla.normalize("২০২৪") == "2024"
    assert bangla.clean("২০২৪") == "২০২৪"          # প্রদর্শনের টেক্সটে বাংলা অঙ্ক থাকে
    assert bangla.term("র‍যাব") == bangla.term("রযাব")


def test_lang_detect():
    assert bangla.detect_lang("ঢাকায় আজ বৃষ্টি হয়েছে") == "bn"
    assert bangla.detect_lang("Heavy rain in Dhaka today") == "en"


# ---------------------------------------------------------------- কোয়েরি

def test_query_syntax():
    assert parse("ডেঙ্গু মৃত্যু").fts == '("ডেং্গু" AND "মৃত্যু")'
    assert "OR" in parse("বিদ্যুৎ OR গ্যাস").fts
    assert "NOT" in parse("নির্বাচন -স্থানীয়").fts
    assert parse('"পদ্মা সেতু"').fts == '"পদ্মা শেতু"'
    assert parse('"ডেঙ্গু মৃত্যু"~5').fts.startswith("NEAR(")
    assert parse("রোহিঙ্গা*").fts.endswith("*")
    assert parse("title:বাজেট").fts.startswith("title : ")
    assert parse("(বিদ্যুৎ OR গ্যাস) সংকট").fts.count("(") >= 2


@pytest.mark.parametrize("bad", ["", "-শুধুবাদ", "(ডেঙ্গু", "OR"])
def test_query_errors(bad):
    with pytest.raises(QueryError):
        parse(bad)


# ---------------------------------------------------------------- ডেটাবেস ফিক্সচার

@pytest.fixture()
def conn(tmp_path):
    c = db.connect(tmp_path / "t.sqlite3")
    db.init(c)
    kb.sync_kb(c)
    c.execute("INSERT INTO sources(id, name_bn, name_en, lang, type) VALUES ('s1','সোর্স ১','Source 1','bn','online')")
    c.execute("INSERT INTO sources(id, name_bn, name_en, lang, type) VALUES ('s2','সোর্স ২','Source 2','en','online')")
    c.commit()
    ing = Ingestor(c)
    base = datetime(2026, 1, 10, 10, 0, tzinfo=BD)
    docs = [
        ("s1", "ঢাকায় ডেঙ্গুতে ৫ জনের মৃত্যু", "ঢাকা শহরে ডেঙ্গু পরিস্থিতির অবনতি হয়েছে। হাসপাতালে রোগীর চাপ বাড়ছে। এডিস মশা নিধনে ব্যর্থতার অভিযোগ উঠেছে।", 0),
        ("s1", "ঢাকায় ডেঙ্গুতে ৫ জনের মৃত্যু", "ঢাকা শহরে ডেঙ্গু পরিস্থিতির অবনতি হয়েছে। হাসপাতালে রোগীর চাপ বাড়ছে। এডিস মশা নিধনে ব্যর্থতার অভিযোগ উঠেছে।।", 0),
        ("s1", "চট্টগ্রামে ডেঙ্গুতে ৩ জনের মৃত্যু", "চট্টগ্রাম শহরে ডেঙ্গু পরিস্থিতির অবনতি হয়েছে। হাসপাতালে রোগীর চাপ বাড়ছে। এডিস মশা নিধনে ব্যর্থতার অভিযোগ উঠেছে।", 1),
        ("s1", "ঢাকা-১০ আসনে বিএনপির প্রার্থী ঘোষণা", "আসন্ন নির্বাচনে ঢাকা-১০ আসনে প্রার্থী ঘোষণা করেছে বিএনপি। দলের মহাসচিব মির্জা ফখরুল ইসলাম আলমগীর বলেন, “জনগণ পরিবর্তন চায় এবং আমরা প্রস্তুত।”", 2),
        ("s2", "Tarique Rahman addresses rally in Sylhet", "BNP acting chairman Tarique Rahman said the election must be free and fair. Thousands joined the rally in Sylhet.", 3),
        ("s1", "পদ্মা সেতুতে রেকর্ড টোল আদায়", "পদ্মা সেতুতে ঈদের ছুটিতে রেকর্ড পরিমাণ টোল আদায় হয়েছে। যান চলাচলে স্বস্তি ফিরেছে, উন্নয়নের সুফল পাচ্ছেন মানুষ।", 30),
    ]
    for i, (src, t, b, day) in enumerate(docs):
        ing.ingest(RawArticle(source_id=src, url=f"https://x.test/{i}", title=t, body=b,
                              published_at=base + timedelta(days=day)))
    return c


def test_ingest_entities_and_dedup(conn):
    # হুবহু একই খবর আলাদা আইডি হলেও একই ক্লাস্টারে
    rows = conn.execute("SELECT id, cluster_id FROM articles ORDER BY id").fetchall()
    assert rows[0]["cluster_id"] == rows[1]["cluster_id"]
    # একই ধাঁচের কিন্তু অন্য জেলার খবর আলাদা ক্লাস্টারে
    assert rows[2]["cluster_id"] != rows[0]["cluster_id"]
    ents = {r[0] for r in conn.execute("SELECT entity_id FROM article_entities WHERE article_id=?", (rows[3]["id"],))}
    assert {"party:bnp", "person:mirza-fakhrul", "district:dhaka", "seat:dhaka-10", "theme:election"} <= ents
    seat = conn.execute("SELECT name_bn FROM entities WHERE id='seat:dhaka-10'").fetchone()[0]
    assert seat == "ঢাকা-১০"
    q = conn.execute("SELECT text FROM quotes WHERE entity_id='person:mirza-fakhrul'").fetchone()
    assert q and "জনগণ পরিবর্তন চায়" in q[0]
    # সংরক্ষিত শিরোনামে বাংলা অঙ্ক অক্ষত
    assert "৫" in conn.execute("SELECT title FROM articles WHERE id=?", (rows[0]["id"],)).fetchone()[0]


def test_sentiment(conn):
    labels = dict(conn.execute("SELECT url, sentiment_label FROM articles"))
    assert labels["https://x.test/0"] == "negative"
    assert labels["https://x.test/5"] == "positive"


def test_search_and_alias_expansion(conn):
    r = search(conn, Filters(q="ডেঙ্গু মৃত্যু"))
    assert r["total_articles"] == 3 and r["total"] == 2           # দুটো ঘটনা, তিনটি খবর
    assert r["items"][0]["title_marks"]
    r = search(conn, Filters(q="তারেক রহমান"))                       # বাংলায় লিখলে ইংরেজি খবরও আসে
    assert r["total_articles"] == 1 and "তারেক রহমান" in r["query"]["expanded"]
    assert search(conn, Filters(q="ডেঙ্গু -চট্টগ্রাম"))["total_articles"] == 2
    assert search(conn, Filters(q="title:টোল"))["total_articles"] == 1
    assert search(conn, Filters(entities=["district:sylhet"]))["total_articles"] == 1
    assert search(conn, Filters(division="চট্টগ্রাম"))["total_articles"] == 1
    assert search(conn, Filters(q="ডেঙ্গু", date_from="2026-01-11"))["total_articles"] == 1
    assert search(conn, Filters(lang="en"))["total_articles"] == 1


def test_analytics(conn):
    f = facets(conn, Filters(q="ডেঙ্গু"))
    assert f["theme"][0]["id"] == "theme:dengue"
    t = trends(conn, ["ডেঙ্গু", "নির্বাচন"], Filters(), interval="day")
    assert sum(t["series"][0]["counts"]) == 3 and len(t["series"]) == 2
    assert len(t["labels"]) == 31
    k = kwic(conn, Filters(q="ডেঙ্গু"))
    assert k["lines"] and "ডেঙ্গু" in k["lines"][0]["match"]
    m = district_map(conn, Filters(q="ডেঙ্গু"))
    assert next(d for d in m["districts"] if d["id"] == "district:dhaka")["n"] == 2
    p = entity_profile(conn, "party:bnp", Filters())
    assert p["total"] == 2
    c = cooccurrence(conn, Filters(q="ডেঙ্গু"))
    assert c["n"] == 3


# ---------------------------------------------------------------- ক্রলার (লোকাল নকল সাইট)

RSS = """<?xml version="1.0" encoding="UTF-8"?><rss version="2.0"><channel><title>Test</title>
<item><title>রাজশাহীতে আমের বাম্পার ফলন</title><link>{base}/a1.html</link>
<pubDate>Mon, 30 Nov 2026 04:00:00 GMT</pubDate><description>সংক্ষেপ</description></item>
</channel></rss>"""
ARTICLE = """<html><head><title>রাজশাহীতে আমের বাম্পার ফলন</title></head><body><article>
<h1>রাজশাহীতে আমের বাম্পার ফলন</h1>
<p>এ বছর রাজশাহী অঞ্চলে আমের বাম্পার ফলন হয়েছে। কৃষকেরা ভালো দাম পাচ্ছেন বলে জানিয়েছে কৃষি বিভাগ।</p>
<p>ব্যবসায়ীরা বলছেন, রপ্তানির সুযোগ বাড়লে কৃষকের আয় আরও বাড়বে। স্থানীয় বাজারে আমের সরবরাহ স্বাভাবিক রয়েছে।</p>
</article></body></html>"""


@pytest.fixture()
def fake_site():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            base = f"http://127.0.0.1:{self.server.server_port}"
            routes = {
                "/": ('<html><head><link rel="alternate" type="application/rss+xml" href="/feed.xml"></head></html>', "text/html"),
                "/feed.xml": (RSS.format(base=base), "application/rss+xml"),
                "/a1.html": (ARTICLE, "text/html"),
                "/robots.txt": ("User-agent: *\nAllow: /\n", "text/plain"),
            }
            if self.path not in routes:
                self.send_response(404)
                self.end_headers()
                return
            body, ct = routes[self.path]
            self.send_response(200)
            self.send_header("Content-Type", ct + "; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_crawler(conn, fake_site, tmp_path, monkeypatch):
    from newsbd import crawler
    monkeypatch.setattr(crawler, "FEED_CACHE", tmp_path / "feeds.json")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    src = tmp_path / "sources.yaml"
    src.write_text(f"sources:\n  - {{id: fake, name_bn: নকল, name_en: Fake, url: '{fake_site}', lang: bn, type: online}}\n",
                   encoding="utf-8")
    stats = crawler.crawl(conn, delay=0, sources_file=src)
    assert stats["new"] == 1, stats
    row = conn.execute("SELECT * FROM articles WHERE source_id='fake'").fetchone()
    assert "বাম্পার" in row["title"] and "কৃষি বিভাগ" in row["body"]
    assert row["pub_date"] == "2026-11-30"
    ents = {r[0] for r in conn.execute("SELECT entity_id FROM article_entities WHERE article_id=?", (row["id"],))}
    assert "district:rajshahi" in ents
    assert crawler.crawl(conn, delay=0, sources_file=src)["new"] == 0   # দ্বিতীয়বার নতুন কিছু নয়


# ---------------------------------------------------------------- API

def test_api(conn, monkeypatch):
    from fastapi.testclient import TestClient
    from newsbd import api
    monkeypatch.setattr(api.db, "get", lambda: conn)
    client = TestClient(api.app)
    assert client.get("/api/stats").json()["articles"] == 6
    r = client.get("/api/search", params={"q": "ডেঙ্গু", "entity": "district:dhaka"}).json()
    assert r["total_articles"] == 2
    assert client.get("/api/search", params={"q": "(ডেঙ্গু"}).status_code == 400
    assert client.get("/api/trends", params=[("term", "ডেঙ্গু"), ("term", "পদ্মা সেতু")]).json()["series"][1]["total"] == 1
    assert client.get("/api/entities", params={"type": "seat"}).json()[0]["id"] == "seat:dhaka-10"
    assert client.get("/api/entities/person:tarique-rahman").json()["total"] == 1
    csv_text = client.get("/api/export.csv", params={"q": "ডেঙ্গু"}).text
    assert csv_text.count("\n") == 4 and "ঢাকা" in csv_text
    sid = client.post("/api/saved", json={"name": "ডেঙ্গু", "params": {"q": "ডেঙ্গু"}}).json()["id"]
    assert any(s["id"] == sid for s in client.get("/api/saved").json())
    assert client.get("/").status_code == 200
