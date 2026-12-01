"""কমান্ড লাইন টুল।

    python -m newsbd init                     ডেটাবেস তৈরি ও নলেজ বেস লোড
    python -m newsbd crawl                    সব সোর্স থেকে নতুন খবর আনা
    python -m newsbd crawl --loop 900         প্রতি ১৫ মিনিটে চালিয়ে যাওয়া
    python -m newsbd backfill prothomalo --from 2024-01-01 --to 2024-12-31
    python -m newsbd live বিএনপি --days 7 --source prothomalo --source dailystar
    python -m newsbd demo                     নমুনা ডেটা তৈরি
    python -m newsbd demo --clear             নমুনা ডেটা মুছে ফেলা
    python -m newsbd reindex                  KB বদলানোর পর সব খবর আবার বিশ্লেষণ
    python -m newsbd alerts                   সেভ করা সার্চের অ্যালার্ট পাঠানো
    python -m newsbd serve                    ওয়েবসাইট চালু (http://localhost:8000)
"""
from __future__ import annotations

import argparse
import logging
import sys
import time

from . import config, db, kb


def _conn():
    c = db.connect()
    db.init(c)
    return c


def cmd_init(a):
    c = _conn()
    n = kb.sync_kb(c)
    from .crawler import load_sources, sync_sources
    sync_sources(c, load_sources())
    print(f"ডেটাবেস প্রস্তুত: {config.DB_PATH}\nনলেজ বেসে {n} টি এন্ট্রি লোড হয়েছে।")


def cmd_crawl(a):
    from .crawler import crawl
    c = _conn()
    kb.sync_kb(c)
    while True:
        t0 = time.time()
        s = crawl(c, only=a.source or None, max_per_source=a.max, workers=a.workers)
        print(f"{s['new']} টি নতুন খবর, {s['sources']} টি সোর্স, {s['errors']} টি সমস্যা "
              f"({time.time() - t0:.0f} সেকেন্ড)")
        if not a.loop:
            break
        if a.alerts:
            from .alerts import check
            check(c)
        time.sleep(a.loop)


def cmd_backfill(a):
    from .crawler import backfill
    c = _conn()
    kb.sync_kb(c)
    print(backfill(c, a.source, a.date_from, a.date_to, max_items=a.max))


def cmd_demo(a):
    from . import demo
    from .pipeline import delete_demo
    c = _conn()
    if a.clear:
        print(f"{delete_demo(c)} টি নমুনা খবর মুছে ফেলা হয়েছে।")
        return
    kb.sync_kb(c)
    if c.execute("SELECT COUNT(*) FROM articles WHERE is_demo=1").fetchone()[0]:
        print("নমুনা ডেটা আগেই আছে। নতুন করে তৈরি করতে আগে `python -m newsbd demo --clear` চালান।")
        return
    t0 = time.time()
    n = demo.generate(c, days=a.days, per_day=a.per_day,
                      progress=lambda d, n: print(f"  {d.isoformat()} পর্যন্ত {n} টি খবর", flush=True))
    print(f"{n} টি নমুনা খবর তৈরি হয়েছে ({time.time() - t0:.0f} সেকেন্ড)।")


def cmd_reindex(a):
    """নলেজ বেস বদলানোর পর entity, ইস্যু ও উক্তি আবার বের করা।"""
    from .pipeline import Ingestor, RawArticle
    c = _conn()
    kb.sync_kb(c)
    rows = c.execute("SELECT * FROM articles ORDER BY id").fetchall()
    c.execute("DELETE FROM article_entities")
    c.execute("DELETE FROM quotes")
    c.execute("DELETE FROM articles_fts")
    c.execute("DELETE FROM articles")
    c.commit()
    ing = Ingestor(c)
    for i, r in enumerate(rows, 1):
        ing.ingest(RawArticle(source_id=r["source_id"], url=r["url"], title=r["title"], body=r["body"],
                              published_at=r["published_at"], author=r["author"], category=r["category"],
                              is_demo=bool(r["is_demo"])), commit=False)
        if i % 2000 == 0:
            c.commit()
            print(f"  {i}/{len(rows)}", flush=True)
    c.commit()
    c.execute("INSERT INTO articles_fts(articles_fts) VALUES ('optimize')")
    c.commit()
    print(f"{len(rows)} টি খবর আবার বিশ্লেষণ করা হয়েছে।")


def cmd_live(a):
    from . import live
    c = _conn()
    kb.sync_kb(c)
    d0, d1 = (a.date_from, a.date_to) if a.date_from and a.date_to else live.default_range(a.days)
    params = live.LiveParams(keyword=a.keyword, date_from=d0, date_to=d1, sources=a.source or [],
                             providers=a.provider or ["google"], fetch_full=not a.no_fetch, max_links=a.max)
    sid = live.create(c, params)
    r = live.LiveSearch(c, sid, params).run()
    print(f"লাইভ সার্চ #{sid}: {r.get('status')} · পাওয়া {r.get('found', 0)} · নতুন {r.get('added', 0)} · "
          f"আগে ছিল {r.get('existing', 0)} · ব্যর্থ {r.get('failed', 0)}")
    print(f"ওয়েবসাইটে দেখুন: http://localhost:8000/#live={sid}")


def cmd_alerts(a):
    from .alerts import check
    for r in check(_conn(), send=not a.dry_run):
        print(f"{r['name']}: {r['new']} টি নতুন খবর")


def cmd_serve(a):
    import uvicorn
    c = _conn()
    kb.sync_kb(c)
    c.close()
    uvicorn.run("newsbd.api:app", host=a.host, port=a.port, reload=a.reload, workers=a.workers)


def main(argv=None):
    p = argparse.ArgumentParser(prog="newsbd", description="বাংলাদেশ নিউজ অ্যানালাইসিস প্লাটফর্ম")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="ডেটাবেস তৈরি ও নলেজ বেস লোড").set_defaults(fn=cmd_init)

    s = sub.add_parser("crawl", help="সোর্সগুলো থেকে নতুন খবর আনা")
    s.add_argument("--source", action="append", help="শুধু এই সোর্স (একাধিকবার দেওয়া যায়)")
    s.add_argument("--max", type=int, default=100, help="প্রতি সোর্সে সর্বোচ্চ নতুন খবর")
    s.add_argument("--workers", type=int, default=8)
    s.add_argument("--loop", type=int, default=0, help="এত সেকেন্ড পরপর আবার চালানো")
    s.add_argument("--alerts", action="store_true", help="প্রতিবার ক্রলের পর অ্যালার্ট পাঠানো")
    s.set_defaults(fn=cmd_crawl)

    s = sub.add_parser("backfill", help="সাইটম্যাপ থেকে পুরনো খবর আনা")
    s.add_argument("source")
    s.add_argument("--from", dest="date_from", required=True)
    s.add_argument("--to", dest="date_to", required=True)
    s.add_argument("--max", type=int, default=1000)
    s.set_defaults(fn=cmd_backfill)

    s = sub.add_parser("demo", help="নমুনা ডেটা তৈরি বা মুছে ফেলা")
    s.add_argument("--clear", action="store_true")
    s.add_argument("--days", type=int, default=730)
    s.add_argument("--per-day", type=int, default=22)
    s.set_defaults(fn=cmd_demo)

    sub.add_parser("reindex", help="সব খবর আবার বিশ্লেষণ").set_defaults(fn=cmd_reindex)

    s = sub.add_parser("live", help="লাইভ সার্চ: Google News/GDELT থেকে তখনই খবর আনা")
    s.add_argument("keyword")
    s.add_argument("--days", type=int, default=7, help="গত কত দিন (ডিফল্ট ৭)")
    s.add_argument("--from", dest="date_from")
    s.add_argument("--to", dest="date_to")
    s.add_argument("--source", action="append", help="শুধু এই মিডিয়া (sources.yaml এর id), একাধিকবার দেওয়া যায়")
    s.add_argument("--provider", action="append", choices=["google", "gdelt"])
    s.add_argument("--max", type=int, default=1000)
    s.add_argument("--no-fetch", action="store_true", help="পুরো লেখা না এনে শুধু শিরোনাম/সংক্ষেপ")
    s.set_defaults(fn=cmd_live)

    s = sub.add_parser("alerts", help="সেভ করা সার্চের অ্যালার্ট পাঠানো")
    s.add_argument("--dry-run", action="store_true")
    s.set_defaults(fn=cmd_alerts)

    s = sub.add_parser("serve", help="ওয়েবসাইট চালু")
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--port", type=int, default=8000)
    s.add_argument("--reload", action="store_true")
    s.add_argument("--workers", type=int, default=1)
    s.set_defaults(fn=cmd_serve)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
