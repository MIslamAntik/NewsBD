"""বিশ্লেষণ ইঞ্জিন: সার্চ, ফিল্টার, ট্রেন্ড, হঠাৎ বৃদ্ধি, প্রেক্ষাপট (KWIC), সহ-উপস্থিতি,
জেলাভিত্তিক ম্যাপ, মিডিয়া তুলনা আর ব্যক্তি/দলের প্রোফাইল।

সব ফাংশন একই `Filters` নেয়, তাই UI এর যেকোনো ট্যাবে একই ফিল্টার কাজ করে।
"""
from __future__ import annotations

import json
import math
import sqlite3
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, timedelta

from . import bangla
from .query import AliasIndex, ParsedQuery, QueryError, parse

ENTITY_TYPES = ("person", "party", "org", "district", "theme", "seat")


@dataclass
class Filters:
    q: str = ""
    date_from: str | None = None
    date_to: str | None = None
    sources: list[str] = field(default_factory=list)
    source_types: list[str] = field(default_factory=list)
    lang: str | None = None
    content_types: list[str] = field(default_factory=list)
    sentiment: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)   # সবগুলো থাকতে হবে (AND)
    division: str | None = None
    title_only: bool = False
    expand_aliases: bool = True
    live_search: int | None = None    # শুধু এই লাইভ সার্চে আনা খবর


_alias_cache: dict[int, AliasIndex] = {}


def alias_index(conn: sqlite3.Connection) -> AliasIndex:
    key = conn.execute("SELECT COUNT(*) || ':' || COALESCE(MAX(rowid),0) FROM entities "
                       "WHERE type!='seat'").fetchone()[0]
    k = hash(key)
    if k not in _alias_cache:
        _alias_cache.clear()
        _alias_cache[k] = AliasIndex(conn)
    return _alias_cache[k]


def parse_q(conn, f: Filters) -> ParsedQuery | None:
    q = (f.q or "").strip()
    if not q:
        return None
    pq = parse(q, conn, f.expand_aliases, alias_index(conn) if f.expand_aliases else None)
    if f.title_only:
        pq.fts = "title : (" + pq.fts + ")"
    return pq


def build_where(conn, f: Filters, alias: str = "a"):
    """(from_sql, where_sql, args, parsed_query) ফেরত দেয়।"""
    pq = parse_q(conn, f)
    frm = f"articles {alias}"
    where, args = [], []
    if pq:
        frm += f" JOIN articles_fts ON articles_fts.rowid = {alias}.id"
        where.append("articles_fts MATCH ?")
        args.append(pq.fts)
    if f.date_from:
        where.append(f"{alias}.pub_date >= ?")
        args.append(f.date_from)
    if f.date_to:
        where.append(f"{alias}.pub_date <= ?")
        args.append(f.date_to)
    if f.sources:
        where.append(f"{alias}.source_id IN ({','.join('?' * len(f.sources))})")
        args += f.sources
    if f.source_types:
        where.append(f"{alias}.source_id IN (SELECT id FROM sources WHERE type IN "
                     f"({','.join('?' * len(f.source_types))}))")
        args += f.source_types
    if f.lang:
        where.append(f"{alias}.lang = ?")
        args.append(f.lang)
    if f.content_types:
        where.append(f"{alias}.content_type IN ({','.join('?' * len(f.content_types))})")
        args += f.content_types
    if f.sentiment:
        where.append(f"{alias}.sentiment_label IN ({','.join('?' * len(f.sentiment))})")
        args += f.sentiment
    for eid in f.entities:
        where.append(f"{alias}.id IN (SELECT article_id FROM article_entities WHERE entity_id = ?)")
        args.append(eid)
    if f.live_search:
        where.append(f"{alias}.id IN (SELECT article_id FROM live_search_articles WHERE search_id = ?)")
        args.append(f.live_search)
    if f.division:
        where.append(
            f"{alias}.id IN (SELECT ae.article_id FROM article_entities ae JOIN entities e ON e.id = ae.entity_id "
            "WHERE e.type='district' AND (json_extract(e.meta,'$.division_en') = ? "
            "OR json_extract(e.meta,'$.division_bn') = ?))")
        args += [f.division, f.division]
    return frm, (" WHERE " + " AND ".join(where)) if where else "", args, pq


# ---------------------------------------------------------------- হাইলাইট

def find_matches(text: str, hl: list[tuple[tuple[str, ...], bool]]) -> list[tuple[int, int]]:
    """মূল টেক্সটে কোয়েরির শব্দগুলোর অবস্থান।"""
    if not hl or not text:
        return []
    toks = list(bangla.tokenize(text))
    terms = [bangla.term(t) for t, _, _ in toks]
    folds = [bangla.fold(bangla.normalize(t)) for t, _, _ in toks]
    out = []
    for i in range(len(toks)):
        for seq, prefix in hl:
            L = len(seq)
            if i + L > len(toks):
                continue
            if prefix:
                ok = all(folds[i + j] == seq[j] for j in range(L - 1)) and folds[i + L - 1].startswith(seq[-1])
            else:
                ok = tuple(terms[i:i + L]) == seq
            if ok:
                out.append((toks[i][1], toks[i + L - 1][2]))
                break
    return out


def snippet(text: str, hl, width: int = 220) -> dict:
    """সবচেয়ে বেশি মিল থাকা অংশ, হাইলাইটের অবস্থানসহ।"""
    text = text or ""
    ms = find_matches(text, hl)
    if not ms:
        s = text[:width]
        return {"text": s + ("…" if len(text) > width else ""), "marks": []}
    best, best_n = ms[0][0], 0
    for s, _ in ms:
        n = sum(1 for a, _ in ms if s <= a < s + width)
        if n > best_n:
            best, best_n = s, n
    start = max(0, best - width // 4)
    sp = text.rfind(" ", 0, start)
    start = sp + 1 if sp != -1 and start - sp < 30 else start
    end = min(len(text), start + width)
    pre = "…" if start > 0 else ""
    post = "…" if end < len(text) else ""
    marks = [(a - start + len(pre), b - start + len(pre)) for a, b in ms if a >= start and b <= end]
    return {"text": pre + text[start:end] + post, "marks": marks}


# ---------------------------------------------------------------- সার্চ

SORTS = {
    "newest": ("a.published_at", "DESC"),
    "oldest": ("a.published_at", "ASC"),
    "sentiment_pos": ("a.sentiment", "DESC"),
    "sentiment_neg": ("a.sentiment", "ASC"),
}


def search(conn, f: Filters, page: int = 1, size: int = 20, sort: str = "relevance",
           group: bool = True) -> dict:
    t0 = time.perf_counter()
    frm, where, args, pq = build_where(conn, f)
    if sort == "relevance" and pq:
        expr, direction = "bm25(articles_fts, 6.0, 1.0)", "ASC"
    else:
        expr, direction = SORTS.get(sort, SORTS["newest"])
    order = f"{expr} {direction}"
    size = max(1, min(size, 100))
    offset = (max(1, page) - 1) * size
    if group:
        # bm25() window function এর ভেতরে চলে না, তাই আগে MATERIALIZED CTE তে হিসাব করে রাখা
        total = conn.execute(f"SELECT COUNT(DISTINCT a.cluster_id), COUNT(*) FROM {frm}{where}", args).fetchone()
        rows = conn.execute(
            f"""WITH m AS MATERIALIZED (SELECT a.id, a.cluster_id, {expr} AS ord, a.published_at AS pa
                                       FROM {frm}{where}),
                     w AS (SELECT id, ord, pa, COUNT(*) OVER (PARTITION BY cluster_id) AS csize,
                                  ROW_NUMBER() OVER (PARTITION BY cluster_id ORDER BY ord {direction}, pa DESC) AS rn
                           FROM m)
                SELECT id, csize FROM w WHERE rn = 1 ORDER BY ord {direction}, pa DESC LIMIT ? OFFSET ?""",
            args + [size, offset]).fetchall()
        total_groups, total_articles = total[0], total[1]
    else:
        total_articles = conn.execute(f"SELECT COUNT(*) FROM {frm}{where}", args).fetchone()[0]
        total_groups = total_articles
        rows = conn.execute(f"SELECT a.id, 1 AS csize FROM {frm}{where} ORDER BY {order} LIMIT ? OFFSET ?",
                            args + [size, offset]).fetchall()
    ids = [r["id"] for r in rows]
    csize = {r["id"]: r["csize"] for r in rows}
    items = hydrate(conn, ids, pq)
    for it in items:
        it["cluster_size"] = csize.get(it["id"], 1)
    return {
        "total": total_groups,
        "total_articles": total_articles,
        "page": page, "size": size,
        "items": items,
        "query": {"fts": pq.fts if pq else None, "expanded": pq.expanded if pq else {}},
        "took_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def hydrate(conn, ids: list[int], pq: ParsedQuery | None) -> list[dict]:
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    rows = {r["id"]: r for r in conn.execute(
        f"""SELECT a.*, s.name_bn AS source_bn, s.name_en AS source_en, s.type AS source_type
            FROM articles a JOIN sources s ON s.id = a.source_id WHERE a.id IN ({ph})""", ids)}
    ents = defaultdict(list)
    for r in conn.execute(
            f"""SELECT ae.article_id, e.id, e.type, e.name_bn, e.name_en, ae.mentions FROM article_entities ae
                JOIN entities e ON e.id = ae.entity_id WHERE ae.article_id IN ({ph})
                ORDER BY ae.in_title DESC, ae.mentions DESC""", ids):
        ents[r["article_id"]].append({"id": r["id"], "type": r["type"], "name_bn": r["name_bn"],
                                      "name_en": r["name_en"]})
    hl = pq.highlight if pq else []
    out = []
    for i in ids:
        r = rows.get(i)
        if not r:
            continue
        title_marks = find_matches(r["title"], hl)
        out.append({
            "id": r["id"], "url": r["url"], "title": r["title"], "title_marks": title_marks,
            "snippet": snippet(r["body"], hl),
            "source": {"id": r["source_id"], "name_bn": r["source_bn"], "name_en": r["source_en"],
                       "type": r["source_type"]},
            "published_at": r["published_at"], "lang": r["lang"], "author": r["author"],
            "category": r["category"], "content_type": r["content_type"],
            "sentiment": r["sentiment"], "sentiment_label": r["sentiment_label"],
            "cluster_id": r["cluster_id"], "word_count": r["word_count"], "is_demo": bool(r["is_demo"]),
            "entities": ents.get(i, [])[:12],
        })
    return out


def article(conn, aid: int, q: str = "", expand: bool = True) -> dict | None:
    pq = None
    if q.strip():
        try:
            pq = parse(q, conn, expand, alias_index(conn) if expand else None)
        except QueryError:
            pq = None
    items = hydrate(conn, [aid], pq)
    if not items:
        return None
    it = items[0]
    it["body"] = conn.execute("SELECT body FROM articles WHERE id=?", (aid,)).fetchone()[0]
    it["body_marks"] = find_matches(it["body"], pq.highlight) if pq else []
    it["cluster"] = [dict(r) for r in conn.execute(
        """SELECT a.id, a.title, a.url, a.published_at, s.name_bn AS source_bn FROM articles a
           JOIN sources s ON s.id=a.source_id WHERE a.cluster_id = ? AND a.id != ? ORDER BY a.published_at""",
        (it["cluster_id"], aid))]
    return it


# ---------------------------------------------------------------- ফ্যাসেট

def facets(conn, f: Filters, top: int = 15) -> dict:
    frm, where, args, _ = build_where(conn, f)
    cte = f"WITH m AS (SELECT a.id, a.source_id, a.lang, a.sentiment_label, a.content_type FROM {frm}{where})"
    out: dict = {}
    out["sources"] = [dict(r) for r in conn.execute(
        f"""{cte} SELECT s.id, s.name_bn, s.name_en, s.type, COUNT(*) AS n FROM m JOIN sources s ON s.id = m.source_id
            GROUP BY s.id ORDER BY n DESC""", args)]
    for col, key in (("lang", "lang"), ("sentiment_label", "sentiment"), ("content_type", "content_type")):
        out[key] = [{"id": r[0], "n": r[1]} for r in conn.execute(
            f"{cte} SELECT {col}, COUNT(*) AS n FROM m GROUP BY {col} ORDER BY n DESC", args)]
    rows = conn.execute(
        f"""{cte}, c AS (SELECT ae.entity_id, COUNT(*) AS n FROM m JOIN article_entities ae ON ae.article_id = m.id
                       GROUP BY ae.entity_id)
            SELECT e.id, e.type, e.name_bn, e.name_en, c.n FROM c JOIN entities e ON e.id = c.entity_id
            ORDER BY c.n DESC""", args).fetchall()
    per = defaultdict(list)
    for r in rows:
        if len(per[r["type"]]) < (64 if r["type"] == "district" else top):
            per[r["type"]].append(dict(r))
    for t in ENTITY_TYPES:
        out[t] = per.get(t, [])
    return out


# ---------------------------------------------------------------- ট্রেন্ড

BUCKETS = {
    "day": "a.pub_date",
    "week": "date(a.pub_date, '-' || ((CAST(strftime('%w', a.pub_date) AS INTEGER) + 6) % 7) || ' days')",
    "month": "substr(a.pub_date, 1, 7) || '-01'",
    "year": "substr(a.pub_date, 1, 4) || '-01-01'",
}


def _bucket_labels(start: str, end: str, interval: str) -> list[str]:
    d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
    out = []
    if interval == "day":
        d = d0
        while d <= d1:
            out.append(d.isoformat())
            d += timedelta(days=1)
    elif interval == "week":
        d = d0 - timedelta(days=d0.weekday())
        while d <= d1:
            out.append(d.isoformat())
            d += timedelta(days=7)
    elif interval == "month":
        y, m = d0.year, d0.month
        while (y, m) <= (d1.year, d1.month):
            out.append(f"{y:04d}-{m:02d}-01")
            m += 1
            if m > 12:
                y, m = y + 1, 1
    else:
        for y in range(d0.year, d1.year + 1):
            out.append(f"{y:04d}-01-01")
    return out


def auto_interval(start: str, end: str) -> str:
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days
    if days <= 120:
        return "day"
    if days <= 730:
        return "week"
    if days <= 365 * 8:
        return "month"
    return "year"


def date_bounds(conn, f: Filters) -> tuple[str, str] | None:
    base = replace(f, q="")
    frm, where, args, _ = build_where(conn, base)
    r = conn.execute(f"SELECT MIN(a.pub_date), MAX(a.pub_date) FROM {frm}{where}", args).fetchone()
    if not r or not r[0]:
        return None
    return (f.date_from or r[0], f.date_to or r[1])


def detect_spikes(labels: list[str], counts: list[float], window: int = 8, z_min: float = 2.5,
                  baseline: list[int] | None = None) -> list[dict]:
    """আগের `window` টি সময়ের গড়ের তুলনায় অস্বাভাবিক বৃদ্ধি (z-score)।
    baseline দিলে যেসব সময়ে মোট খবর খুব কম (যেমন অসম্পূর্ণ শেষ মাস), সেগুলো বাদ যায়।"""
    out = []
    med = sorted(baseline)[len(baseline) // 2] if baseline else 0
    for i in range(len(counts)):
        if baseline and baseline[i] < 0.3 * med:
            continue
        hist = counts[max(0, i - window):i]
        if len(hist) < 4:
            continue
        mean = sum(hist) / len(hist)
        sd = math.sqrt(sum((x - mean) ** 2 for x in hist) / len(hist))
        c = counts[i]
        z = (c - mean) / (sd if sd > 0 else max(1.0, mean ** 0.5))
        if z >= z_min and c >= max(3, 2 * mean):
            out.append({"bucket": labels[i], "count": c, "baseline": round(mean, 1), "z": round(z, 1)})
    out.sort(key=lambda x: -x["z"])
    return out[:6]


def trends(conn, terms: list[str], f: Filters, interval: str = "auto", normalize: bool = True,
           spikes: bool = True) -> dict:
    t0 = time.perf_counter()
    terms = [t.strip() for t in terms if t and t.strip()][:8]
    bounds = date_bounds(conn, f)
    if not bounds:
        return {"labels": [], "series": [], "events": [], "interval": interval, "baseline": []}
    start, end = bounds
    if interval not in BUCKETS:
        interval = auto_interval(start, end)
    labels = _bucket_labels(start, end, interval)
    idx = {l: i for i, l in enumerate(labels)}
    bexpr = BUCKETS[interval]

    base_f = replace(f, q="", date_from=start, date_to=end)
    frm, where, args, _ = build_where(conn, base_f)
    baseline = [0] * len(labels)
    for r in conn.execute(f"SELECT {bexpr} AS b, COUNT(*) FROM {frm}{where} GROUP BY b", args):
        if r[0] in idx:
            baseline[idx[r[0]]] = r[1]

    series = []
    for term in terms or [""]:
        if not term:
            break
        tf = replace(base_f, q=term if not f.q else f"({term}) ({f.q})")
        try:
            frm, where, args, pq = build_where(conn, tf)
        except QueryError as e:
            series.append({"term": term, "error": str(e), "counts": [0] * len(labels), "share": [0] * len(labels)})
            continue
        counts = [0] * len(labels)
        sent = [None] * len(labels)
        for r in conn.execute(f"SELECT {bexpr} AS b, COUNT(*), AVG(a.sentiment) FROM {frm}{where} GROUP BY b", args):
            if r[0] in idx:
                counts[idx[r[0]]] = r[1]
                sent[idx[r[0]]] = round(r[2], 3) if r[2] is not None else None
        share = [round(100.0 * c / b, 3) if b else 0 for c, b in zip(counts, baseline)]
        s = {"term": term, "counts": counts, "share": share, "sentiment": sent, "total": sum(counts),
             "expanded": pq.expanded if pq else {}}
        if spikes:
            sp = detect_spikes(labels, share if normalize else counts, baseline=baseline)
            for x in sp:
                x["count"] = counts[idx[x["bucket"]]]
                x["headlines"] = _bucket_headlines(conn, tf, x["bucket"], interval)
            s["spikes"] = sp
        series.append(s)

    events = [dict(r) for r in conn.execute(
        "SELECT date, title_bn, title_en FROM events WHERE date BETWEEN ? AND ? ORDER BY date", (start, end))]
    return {"labels": labels, "interval": interval, "baseline": baseline, "series": series,
            "events": events, "normalized": normalize, "date_from": start, "date_to": end,
            "took_ms": round((time.perf_counter() - t0) * 1000, 1)}


def _bucket_range(bucket: str, interval: str) -> tuple[str, str]:
    d = date.fromisoformat(bucket)
    if interval == "day":
        e = d
    elif interval == "week":
        e = d + timedelta(days=6)
    elif interval == "month":
        nm = date(d.year + (d.month // 12), d.month % 12 + 1, 1)
        e = nm - timedelta(days=1)
    else:
        e = date(d.year, 12, 31)
    return d.isoformat(), e.isoformat()


def _bucket_headlines(conn, f: Filters, bucket: str, interval: str, n: int = 3) -> list[dict]:
    lo, hi = _bucket_range(bucket, interval)
    res = search(conn, replace(f, date_from=lo, date_to=hi), size=n, sort="relevance", group=True)
    # বড় ক্লাস্টার (অনেক সোর্সে এসেছে) আগে
    items = sorted(res["items"], key=lambda x: -x["cluster_size"])
    return [{"id": i["id"], "title": i["title"], "source": i["source"]["name_bn"],
             "published_at": i["published_at"], "cluster_size": i["cluster_size"], "url": i["url"]} for i in items]


# ---------------------------------------------------------------- KWIC (শব্দের প্রেক্ষাপট)

def kwic(conn, f: Filters, width: int = 70, limit: int = 100) -> dict:
    frm, where, args, pq = build_where(conn, f)
    if not pq:
        raise QueryError("প্রেক্ষাপট দেখতে একটা শব্দ লিখুন")
    rows = conn.execute(
        f"""SELECT a.id, a.title, a.body, a.published_at, a.url, s.name_bn AS source_bn FROM {frm}
            JOIN sources s ON s.id = a.source_id {where} ORDER BY a.published_at DESC LIMIT 80""", args).fetchall()
    lines = []
    for r in rows:
        for field_name in ("title", "body"):
            text = r[field_name]
            for a, b in find_matches(text, pq.highlight)[:4]:
                left = text[max(0, a - width):a]
                right = text[b:b + width]
                lines.append({"left": ("…" if a > width else "") + left.replace("\n", " "),
                              "match": text[a:b], "right": right.replace("\n", " ") + ("…" if b + width < len(text) else ""),
                              "article_id": r["id"], "title": r["title"], "source": r["source_bn"],
                              "published_at": r["published_at"], "url": r["url"], "in_title": field_name == "title"})
                if len(lines) >= limit:
                    return {"lines": lines}
    return {"lines": lines}


# ---------------------------------------------------------------- সহ-উপস্থিতি ও গুরুত্বপূর্ণ শব্দ

def _ensure_vocab(conn):
    conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS articles_vocab USING fts5vocab(articles_fts, 'row')")


def cooccurrence(conn, f: Filters, top: int = 20) -> dict:
    frm, where, args, pq = build_where(conn, f)
    n_sub = conn.execute(f"SELECT COUNT(*) FROM {frm}{where}", args).fetchone()[0]
    n_all = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0] or 1
    if n_sub == 0:
        return {"n": 0, "entities": {}, "terms": []}
    rows = conn.execute(
        f"""WITH m AS (SELECT a.id FROM {frm}{where}),
                 c AS (SELECT ae.entity_id, COUNT(*) AS n FROM m JOIN article_entities ae ON ae.article_id = m.id
                       GROUP BY ae.entity_id),
                 g AS (SELECT entity_id, COUNT(*) AS n FROM article_entities
                       WHERE entity_id IN (SELECT entity_id FROM c) GROUP BY entity_id)
            SELECT e.id, e.type, e.name_bn, e.name_en, c.n, g.n AS n_all FROM c
            JOIN g ON g.entity_id = c.entity_id JOIN entities e ON e.id = c.entity_id
            ORDER BY c.n DESC LIMIT 400""", args).fetchall()
    ents = defaultdict(list)
    for r in rows:
        lift = (r["n"] / n_sub) / (r["n_all"] / n_all)
        d = dict(r)
        d["share"] = round(100 * r["n"] / n_sub, 1)
        d["lift"] = round(lift, 2)
        if len(ents[r["type"]]) < top:
            ents[r["type"]].append(d)

    # গুরুত্বপূর্ণ শব্দ: এই খবরগুলোতে সাধারণের তুলনায় বেশি আসা শব্দ
    _ensure_vocab(conn)
    sample = conn.execute(f"SELECT a.id, a.title, a.body FROM {frm}{where} ORDER BY a.published_at DESC LIMIT 400",
                          args).fetchall()
    qterms = {t for seq, _ in (pq.highlight if pq else []) for t in seq}
    df = Counter()
    surface = defaultdict(Counter)
    for r in sample:
        seen = set()
        for tok, _, _ in bangla.tokenize(r["title"] + " " + r["body"][:5000]):
            t = bangla.term(tok)
            if len(t) < 2 or t.isdigit() or t in bangla.STOPWORDS or t in qterms:
                continue
            surface[t][tok] += 1
            seen.add(t)
        df.update(seen)
    ns = len(sample) or 1
    cand = [t for t, c in df.items() if c >= max(3, ns * 0.03)]
    gdf = {}
    for i in range(0, len(cand), 500):
        chunk = cand[i:i + 500]
        for r in conn.execute(f"SELECT term, doc FROM articles_vocab WHERE term IN ({','.join('?' * len(chunk))})",
                              chunk):
            gdf[r[0]] = r[1]
    scored = []
    for t in cand:
        p_sub = df[t] / ns
        p_all = (gdf.get(t, df[t]) + 1) / (n_all + 1)
        lift = p_sub / p_all
        if lift < 1.5:
            continue
        scored.append({"term": surface[t].most_common(1)[0][0], "key": t, "docs": df[t],
                       "share": round(100 * p_sub, 1), "lift": round(lift, 2),
                       "score": round(p_sub * math.log(lift), 4)})
    scored.sort(key=lambda x: -x["score"])
    return {"n": n_sub, "sample": ns, "entities": ents, "terms": scored[:40]}


# ---------------------------------------------------------------- ম্যাপ

def district_map(conn, f: Filters) -> dict:
    frm, where, args, _ = build_where(conn, f)
    rows = conn.execute(
        f"""WITH m AS (SELECT a.id FROM {frm}{where}),
                 c AS (SELECT ae.entity_id, COUNT(*) AS n FROM m JOIN article_entities ae ON ae.article_id = m.id
                       WHERE ae.entity_id LIKE 'district:%' GROUP BY ae.entity_id)
            SELECT e.id, e.name_bn, e.name_en, e.meta, COALESCE(c.n, 0) AS n FROM entities e
            LEFT JOIN c ON c.entity_id = e.id WHERE e.type = 'district' ORDER BY n DESC""", args).fetchall()
    # তুলনার জন্য: একই তারিখ/সোর্স ফিল্টারে প্রতিটি জেলার মোট খবর
    base = replace(f, q="", entities=[e for e in f.entities if not e.startswith("district:")])
    frm2, where2, args2, _ = build_where(conn, base)
    totals = {r[0]: r[1] for r in conn.execute(
        f"""SELECT ae.entity_id, COUNT(*) FROM ({f'SELECT a.id FROM {frm2}{where2}'}) m
            JOIN article_entities ae ON ae.article_id = m.id WHERE ae.entity_id LIKE 'district:%'
            GROUP BY ae.entity_id""", args2)}
    out, div = [], defaultdict(int)
    for r in rows:
        meta = json.loads(r["meta"])
        tot = totals.get(r["id"], 0)
        out.append({"id": r["id"], "name_bn": r["name_bn"], "name_en": r["name_en"], "n": r["n"],
                    "total": tot, "share": round(100 * r["n"] / tot, 2) if tot else 0,
                    "lat": meta.get("lat"), "lon": meta.get("lon"),
                    "division_bn": meta.get("division_bn"), "division_en": meta.get("division_en")})
        div[meta.get("division_bn")] += r["n"]
    return {"districts": out, "divisions": [{"name_bn": k, "n": v} for k, v in sorted(div.items(), key=lambda x: -x[1])]}


# ---------------------------------------------------------------- মিডিয়া তুলনা

def compare_sources(conn, f: Filters) -> dict:
    frm, where, args, pq = build_where(conn, f)
    rows = {r["source_id"]: dict(r) for r in conn.execute(
        f"""SELECT a.source_id, COUNT(*) AS n, AVG(a.sentiment) AS avg_sent,
                   SUM(a.sentiment_label='positive') AS pos, SUM(a.sentiment_label='negative') AS neg,
                   SUM(a.sentiment_label='neutral') AS neu, SUM(a.content_type!='news') AS opinion,
                   MIN(a.published_at) AS first_at
            FROM {frm}{where} GROUP BY a.source_id""", args)}
    base = replace(f, q="")
    frm2, where2, args2, _ = build_where(conn, base)
    totals = {r[0]: r[1] for r in conn.execute(
        f"SELECT a.source_id, COUNT(*) FROM {frm2}{where2} GROUP BY a.source_id", args2)}
    out = []
    for s in conn.execute("SELECT id, name_bn, name_en, type, lang FROM sources ORDER BY name_bn"):
        r = rows.get(s["id"])
        tot = totals.get(s["id"], 0)
        if not tot and not r:
            continue
        n = r["n"] if r else 0
        out.append({"id": s["id"], "name_bn": s["name_bn"], "name_en": s["name_en"], "type": s["type"],
                    "lang": s["lang"], "n": n, "total": tot,
                    "share": round(100 * n / tot, 3) if tot else 0,
                    "avg_sentiment": round(r["avg_sent"], 3) if r and r["avg_sent"] is not None else None,
                    "pos": r["pos"] if r else 0, "neg": r["neg"] if r else 0, "neu": r["neu"] if r else 0,
                    "opinion": r["opinion"] if r else 0, "first_at": r["first_at"] if r else None})
    out.sort(key=lambda x: -x["share"])
    return {"sources": out}


# ---------------------------------------------------------------- entity

def entities_list(conn, etype: str | None, f: Filters, name: str = "", limit: int = 100) -> list[dict]:
    frm, where, args, _ = build_where(conn, f)
    cond, cargs = [], []
    if etype:
        cond.append("e.type = ?")
        cargs.append(etype)
    if name:
        cond.append("(e.name_bn LIKE ? OR e.name_en LIKE ? OR e.aliases LIKE ?)")
        cargs += [f"%{name}%"] * 3
    cw = (" WHERE " + " AND ".join(cond)) if cond else ""
    rows = conn.execute(
        f"""WITH m AS (SELECT a.id, a.sentiment FROM {frm}{where}),
                 c AS (SELECT ae.entity_id, COUNT(*) AS n, AVG(m.sentiment) AS s FROM m
                       JOIN article_entities ae ON ae.article_id = m.id GROUP BY ae.entity_id)
            SELECT e.id, e.type, e.name_bn, e.name_en, e.meta, COALESCE(c.n,0) AS n, c.s AS avg_sentiment
            FROM entities e LEFT JOIN c ON c.entity_id = e.id {cw}
            ORDER BY n DESC, e.name_bn LIMIT ?""", args + cargs + [limit]).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["meta"] = json.loads(d["meta"])
        d["avg_sentiment"] = round(d["avg_sentiment"], 3) if d["avg_sentiment"] is not None else None
        out.append(d)
    return out


def entity_profile(conn, eid: str, f: Filters) -> dict | None:
    e = conn.execute("SELECT * FROM entities WHERE id=?", (eid,)).fetchone()
    if not e:
        return None
    ef = replace(f, entities=[*f.entities, eid])
    frm, where, args, pq = build_where(conn, ef)
    total = conn.execute(f"SELECT COUNT(*) FROM {frm}{where}", args).fetchone()[0]
    bounds = date_bounds(conn, ef)
    timeline = {"labels": [], "counts": [], "sentiment": [], "interval": None}
    if bounds:
        interval = auto_interval(*bounds)
        labels = _bucket_labels(*bounds, interval)
        idx = {l: i for i, l in enumerate(labels)}
        counts, sent = [0] * len(labels), [None] * len(labels)
        for r in conn.execute(f"SELECT {BUCKETS[interval]} AS b, COUNT(*), AVG(a.sentiment) FROM {frm}{where} "
                              f"GROUP BY b", args):
            if r[0] in idx:
                counts[idx[r[0]]] = r[1]
                sent[idx[r[0]]] = round(r[2], 3)
        timeline = {"labels": labels, "counts": counts, "sentiment": sent, "interval": interval}
    sent_dist = {r[0]: r[1] for r in conn.execute(
        f"SELECT a.sentiment_label, COUNT(*) FROM {frm}{where} GROUP BY a.sentiment_label", args)}
    co = conn.execute(
        f"""WITH m AS (SELECT a.id FROM {frm}{where})
            SELECT e.id, e.type, e.name_bn, e.name_en, COUNT(*) AS n FROM m
            JOIN article_entities ae ON ae.article_id = m.id JOIN entities e ON e.id = ae.entity_id
            WHERE e.id != ? GROUP BY e.id ORDER BY n DESC LIMIT 300""", args + [eid]).fetchall()
    related = defaultdict(list)
    for r in co:
        if len(related[r["type"]]) < 12:
            related[r["type"]].append(dict(r))
    srcs = [dict(r) for r in conn.execute(
        f"""SELECT s.id, s.name_bn, COUNT(*) AS n, AVG(a.sentiment) AS avg_sentiment FROM {frm}
            JOIN sources s ON s.id = a.source_id {where} GROUP BY s.id ORDER BY n DESC""", args)]
    qw, qargs = "", []
    if f.date_from:
        qw += " AND a.pub_date >= ?"
        qargs.append(f.date_from)
    if f.date_to:
        qw += " AND a.pub_date <= ?"
        qargs.append(f.date_to)
    quotes = [dict(r) for r in conn.execute(
        f"""SELECT q.text, a.id AS article_id, a.title, a.url, a.published_at, s.name_bn AS source
            FROM quotes q JOIN articles a ON a.id = q.article_id JOIN sources s ON s.id = a.source_id
            WHERE q.entity_id = ? {qw} ORDER BY a.published_at DESC LIMIT 30""", [eid, *qargs])]
    recent = search(conn, ef, size=10, sort="newest")["items"]
    d = dict(e)
    d["aliases"] = json.loads(d["aliases"])
    d["meta"] = json.loads(d["meta"])
    return {"entity": d, "total": total, "timeline": timeline, "sentiment": sent_dist,
            "related": related, "sources": srcs, "quotes": quotes, "recent": recent}


# ---------------------------------------------------------------- সাধারণ তথ্য

def stats(conn) -> dict:
    r = conn.execute("SELECT COUNT(*), MIN(pub_date), MAX(pub_date), MAX(fetched_at), SUM(is_demo) "
                     "FROM articles").fetchone()
    return {
        "articles": r[0], "date_from": r[1], "date_to": r[2], "last_fetched": r[3],
        "demo_articles": r[4] or 0,
        "sources": [dict(x) for x in conn.execute(
            """SELECT s.id, s.name_bn, s.name_en, s.type, s.lang, COUNT(a.id) AS n, MAX(a.published_at) AS latest
               FROM sources s LEFT JOIN articles a ON a.source_id = s.id GROUP BY s.id ORDER BY n DESC, s.name_bn""")],
        "entities": {x[0]: x[1] for x in conn.execute("SELECT type, COUNT(*) FROM entities GROUP BY type")},
        "divisions": [x[0] for x in conn.execute(
            "SELECT DISTINCT json_extract(meta,'$.division_bn') FROM entities WHERE type='district' ORDER BY 1")],
    }


def export_rows(conn, f: Filters, max_rows: int):
    frm, where, args, pq = build_where(conn, f)
    cur = conn.execute(
        f"""SELECT a.id, a.published_at, s.name_bn AS source, s.name_en AS source_en, a.lang, a.content_type,
                   a.title, a.url, a.author, a.category, a.sentiment, a.sentiment_label, a.cluster_id, a.word_count,
                   (SELECT group_concat(e.name_bn, '; ') FROM article_entities ae JOIN entities e ON e.id = ae.entity_id
                    WHERE ae.article_id = a.id AND e.type='person') AS persons,
                   (SELECT group_concat(e.name_bn, '; ') FROM article_entities ae JOIN entities e ON e.id = ae.entity_id
                    WHERE ae.article_id = a.id AND e.type='party') AS parties,
                   (SELECT group_concat(e.name_bn, '; ') FROM article_entities ae JOIN entities e ON e.id = ae.entity_id
                    WHERE ae.article_id = a.id AND e.type='district') AS districts,
                   (SELECT group_concat(e.name_bn, '; ') FROM article_entities ae JOIN entities e ON e.id = ae.entity_id
                    WHERE ae.article_id = a.id AND e.type='theme') AS themes,
                   (SELECT group_concat(e.name_bn, '; ') FROM article_entities ae JOIN entities e ON e.id = ae.entity_id
                    WHERE ae.article_id = a.id AND e.type='seat') AS seats
            FROM {frm} JOIN sources s ON s.id = a.source_id {where}
            ORDER BY a.published_at DESC LIMIT ?""", args + [max_rows])
    cols = [c[0] for c in cur.description]
    yield cols
    for r in cur:
        yield list(r)
