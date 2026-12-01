"""REST API ও ওয়েবসাইট সার্ভার (FastAPI)।

চালু করুন:  python -m newsbd serve
API ডকুমেন্টেশন:  http://localhost:8000/docs
"""
from __future__ import annotations

import base64
import csv
import io
import json
import secrets
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import analytics, config, db
from .analytics import Filters
from .pipeline import BD_TZ
from .query import QueryError

app = FastAPI(
    title="বাংলাদেশ নিউজ অ্যানালাইসিস API",
    description="বাংলাদেশের সংবাদমাধ্যমের খবর খোঁজা ও বিশ্লেষণের API। সব endpoint একই ফিল্টার নেয়।",
    version="1.0.0",
)


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """NEWSBD_AUTH_USER ও NEWSBD_AUTH_PASSWORD দেওয়া থাকলে পুরো সাইটে লগইন লাগবে।"""
    if config.AUTH_USER and config.AUTH_PASSWORD and request.url.path != "/healthz":
        ok = False
        h = request.headers.get("authorization", "")
        if h.lower().startswith("basic "):
            try:
                user, _, pw = base64.b64decode(h[6:]).decode().partition(":")
                ok = secrets.compare_digest(user, config.AUTH_USER) and secrets.compare_digest(pw, config.AUTH_PASSWORD)
            except (ValueError, UnicodeDecodeError):
                ok = False
        if not ok:
            return JSONResponse({"detail": "লগইন প্রয়োজন"}, status_code=401,
                                headers={"WWW-Authenticate": 'Basic realm="newsbd"'})
    return await call_next(request)


@app.exception_handler(QueryError)
async def query_error(_: Request, exc: QueryError):
    return JSONResponse({"detail": str(exc)}, status_code=400)


def conn():
    return db.get()


def filters(
    q: str = Query("", description="সার্চ কোয়েরি। যেমন: ডেঙ্গু মৃত্যু, \"পদ্মা সেতু\", বিদ্যুৎ OR গ্যাস, নির্বাচন -স্থানীয়"),
    date_from: str | None = Query(None, alias="from", description="শুরুর তারিখ YYYY-MM-DD"),
    date_to: str | None = Query(None, alias="to", description="শেষ তারিখ YYYY-MM-DD"),
    source: list[str] = Query([], description="সোর্স আইডি (একাধিক দেওয়া যায়)"),
    source_type: list[str] = Query([], description="print_online | online | tv | agency | international | regional"),
    lang: str | None = Query(None, description="bn | en"),
    content_type: list[str] = Query([], description="news | opinion | editorial | interview"),
    sentiment: list[str] = Query([], description="positive | negative | neutral"),
    entity: list[str] = Query([], description="entity আইডি, যেমন person:tarique-rahman, district:dhaka, theme:dengue, seat:dhaka-10"),
    division: str | None = Query(None, description="বিভাগ (বাংলা বা ইংরেজি নাম)"),
    title_only: bool = Query(False, description="শুধু শিরোনামে খুঁজুন"),
    expand: bool = Query(True, description="নামের বাংলা/ইংরেজি সব রূপ যোগ করা"),
    live: int | None = Query(None, description="শুধু এই লাইভ সার্চে আনা খবর (লাইভ সার্চের আইডি)"),
) -> Filters:
    return Filters(q=q, date_from=date_from or None, date_to=date_to or None, sources=source,
                   source_types=source_type, lang=lang or None, content_types=content_type, sentiment=sentiment,
                   entities=entity, division=division or None, title_only=title_only, expand_aliases=expand,
                   live_search=live)


@app.get("/healthz", include_in_schema=False)
def healthz():
    return {"ok": True}


@app.get("/api/stats", summary="ডেটাবেসের সারসংক্ষেপ: মোট খবর, সোর্স, তারিখের সীমা")
def api_stats(c=Depends(conn)):
    return analytics.stats(c)


@app.get("/api/search", summary="খবর খোঁজা (ফিল্টার, সাজানো ও পেজিনেশনসহ)")
def api_search(f: Filters = Depends(filters), page: int = 1, size: int = 20,
               sort: str = Query("relevance", description="relevance | newest | oldest | sentiment_pos | sentiment_neg"),
               group: bool = Query(True, description="একই ঘটনার একাধিক সোর্সের খবর একসাথে দেখানো"),
               c=Depends(conn)):
    return analytics.search(c, f, page=page, size=size, sort=sort, group=group)


@app.get("/api/facets", summary="বর্তমান ফিল্টারে সোর্স, ভাষা, সেন্টিমেন্ট, ব্যক্তি, দল, জেলা ইত্যাদির সংখ্যা")
def api_facets(f: Filters = Depends(filters), c=Depends(conn)):
    return analytics.facets(c, f)


@app.get("/api/trends", summary="সময় ধরে কিওয়ার্ডের ট্রেন্ড ও তুলনা, হঠাৎ বৃদ্ধিসহ")
def api_trends(term: list[str] = Query([], description="তুলনার জন্য এক বা একাধিক কিওয়ার্ড/কোয়েরি"),
               interval: str = Query("auto", description="auto | day | week | month | year"),
               normalize: bool = Query(True, description="মোট খবরের শতাংশ হিসেবে"),
               f: Filters = Depends(filters), c=Depends(conn)):
    if not term and f.q:
        term, f.q = [f.q], ""
    return analytics.trends(c, term, f, interval=interval, normalize=normalize)


@app.get("/api/kwic", summary="কিওয়ার্ডের আশেপাশের বাক্য (শব্দের প্রেক্ষাপট)")
def api_kwic(f: Filters = Depends(filters), width: int = 70, limit: int = 100, c=Depends(conn)):
    return analytics.kwic(c, f, width=min(width, 200), limit=min(limit, 500))


@app.get("/api/cooccurrence", summary="একই খবরে বেশি আসা ব্যক্তি, দল, জেলা, ইস্যু ও গুরুত্বপূর্ণ শব্দ")
def api_cooc(f: Filters = Depends(filters), c=Depends(conn)):
    return analytics.cooccurrence(c, f)


@app.get("/api/map", summary="জেলাভিত্তিক খবরের সংখ্যা")
def api_map(f: Filters = Depends(filters), c=Depends(conn)):
    return analytics.district_map(c, f)


@app.get("/api/sources/compare", summary="কোন মিডিয়া কতটা কভারেজ দিয়েছে ও কোন সুরে")
def api_sources(f: Filters = Depends(filters), c=Depends(conn)):
    return analytics.compare_sources(c, f)


@app.get("/api/entities", summary="ব্যক্তি/দল/প্রতিষ্ঠান/জেলা/ইস্যু/আসনের তালিকা, বর্তমান ফিল্টারে উল্লেখের সংখ্যাসহ")
def api_entities(type: str | None = Query(None, description="person | party | org | district | theme | seat"),
                 name: str = "", limit: int = 100, f: Filters = Depends(filters), c=Depends(conn)):
    return analytics.entities_list(c, type, f, name=name, limit=min(limit, 500))


@app.get("/api/entities/{eid:path}", summary="একটি ব্যক্তি/দল/জেলা/ইস্যুর পূর্ণ প্রোফাইল")
def api_entity(eid: str, f: Filters = Depends(filters), c=Depends(conn)):
    p = analytics.entity_profile(c, eid, f)
    if not p:
        raise HTTPException(404, "পাওয়া যায়নি")
    return p


@app.get("/api/articles/{aid}", summary="একটি খবরের বিস্তারিত ও একই ঘটনার অন্য সোর্সের খবর")
def api_article(aid: int, q: str = Query("", description="হাইলাইটের জন্য কোয়েরি"), expand: bool = True,
                c=Depends(conn)):
    a = analytics.article(c, aid, q, expand)
    if not a:
        raise HTTPException(404, "পাওয়া যায়নি")
    return a


@app.get("/api/events", summary="টাইমলাইনে দেখানোর জন্য গুরুত্বপূর্ণ ঘটনার তালিকা")
def api_events(c=Depends(conn)):
    return [dict(r) for r in c.execute("SELECT date, title_bn, title_en FROM events ORDER BY date")]


@app.get("/api/export.csv", summary="ফিল্টার করা খবর CSV ফাইলে ডাউনলোড")
def api_export(f: Filters = Depends(filters), max_rows: int = 10000, c=Depends(conn)):
    rows = analytics.export_rows(c, f, min(max_rows, config.EXPORT_MAX_ROWS))

    def gen():
        yield "﻿"  # Excel যাতে বাংলা ঠিকমতো দেখায়
        buf = io.StringIO()
        w = csv.writer(buf)
        for r in rows:
            w.writerow(r)
            yield buf.getvalue()
            buf.seek(0)
            buf.truncate(0)

    name = f"newsbd-{datetime.now(BD_TZ).strftime('%Y%m%d-%H%M')}.csv"
    return StreamingResponse(gen(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


class SavedSearchIn(BaseModel):
    name: str
    params: dict
    email: str | None = None


@app.get("/api/saved", summary="সেভ করা সার্চের তালিকা")
def saved_list(c=Depends(conn)):
    out = []
    for r in c.execute("SELECT * FROM saved_searches ORDER BY id DESC"):
        d = dict(r)
        d["params"] = json.loads(d["params"])
        out.append(d)
    return out


@app.post("/api/saved", summary="সার্চ সেভ করা (অ্যালার্টের জন্য ইমেইল দেওয়া যায়)")
def saved_create(body: SavedSearchIn, c=Depends(conn)):
    if not body.name.strip():
        raise HTTPException(400, "নাম দিন")
    max_id = c.execute("SELECT COALESCE(MAX(id),0) FROM articles").fetchone()[0]
    cur = c.execute("INSERT INTO saved_searches(name, params, email, created_at, last_article_id) VALUES (?,?,?,?,?)",
                    (body.name.strip(), json.dumps(body.params, ensure_ascii=False), body.email or None,
                     datetime.now(BD_TZ).isoformat(timespec="seconds"), max_id))
    c.commit()
    return {"id": cur.lastrowid}


@app.delete("/api/saved/{sid}", summary="সেভ করা সার্চ মুছে ফেলা")
def saved_delete(sid: int, c=Depends(conn)):
    c.execute("DELETE FROM saved_searches WHERE id=?", (sid,))
    c.commit()
    return {"ok": True}


# ---- লাইভ সার্চ

class LiveIn(BaseModel):
    keyword: str
    date_from: str | None = None
    date_to: str | None = None
    days: int = 7
    sources: list[str] = []
    providers: list[str] = ["google"]
    fetch_full: bool = True
    max_links: int = 1000


@app.get("/api/live/sources", summary="লাইভ সার্চের জন্য মিডিয়ার তালিকা (sources.yaml থেকে)")
def live_sources():
    from .crawler import load_sources
    from .live import source_site
    return [{"id": s.id, "name_bn": s.name_bn, "name_en": s.name_en, "lang": s.lang, "type": s.type,
             "site": source_site(s)} for s in load_sources() if s.enabled]


@app.post("/api/live", summary="লাইভ সার্চ শুরু: Google News/GDELT থেকে তখনই খবর আনা")
def live_start(body: LiveIn):
    from . import live
    if not body.keyword.strip():
        raise HTTPException(400, "কিওয়ার্ড দিন")
    providers = [p for p in body.providers if p in ("google", "gdelt")] or ["google"]
    if body.date_from and body.date_to:
        d0, d1 = body.date_from, body.date_to
    else:
        d0, d1 = live.default_range(body.days)
    try:
        span = (datetime.fromisoformat(d1) - datetime.fromisoformat(d0)).days
    except ValueError:
        raise HTTPException(400, "তারিখ YYYY-MM-DD আকারে দিন")
    if span > 366:
        raise HTTPException(400, "লাইভ সার্চে সর্বোচ্চ এক বছরের সময় দেওয়া যায়")
    sid = live.start_background(live.LiveParams(
        keyword=body.keyword.strip(), date_from=d0, date_to=d1, sources=body.sources, providers=providers,
        fetch_full=body.fetch_full, max_links=max(10, min(body.max_links, live.MAX_LINKS))))
    return {"id": sid}


@app.get("/api/live", summary="আগের লাইভ সার্চগুলো")
def live_history(c=Depends(conn)):
    from . import live
    return live.history(c)


@app.get("/api/live/{sid}", summary="লাইভ সার্চের অগ্রগতি")
def live_status(sid: int, c=Depends(conn)):
    from . import live
    d = live.get(c, sid)
    if not d:
        raise HTTPException(404, "পাওয়া যায়নি")
    return d


@app.post("/api/live/{sid}/cancel", summary="চলমান লাইভ সার্চ থামানো")
def live_cancel(sid: int, c=Depends(conn)):
    c.execute("UPDATE live_searches SET status='cancelled' WHERE id=? AND status IN ('queued','running')", (sid,))
    c.commit()
    return {"ok": True}


# ---- ওয়েবসাইট
app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(config.WEB_DIR / "index.html")
