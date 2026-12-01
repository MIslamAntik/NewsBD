"""একটি খবরকে প্রসেস করে ডেটাবেসে রাখা: ইনডেক্স, entity, ইস্যু, আসন, সেন্টিমেন্ট,
উক্তি আর স্টোরি ক্লাস্টার (একই ঘটনার একাধিক সোর্সের খবর একসাথে)।"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from . import bangla, kb, nlp

BD_TZ = timezone(timedelta(hours=6))


@dataclass
class RawArticle:
    source_id: str
    url: str
    title: str
    body: str
    published_at: datetime | str | None = None
    author: str | None = None
    category: str | None = None
    is_demo: bool = False
    text_status: str = "full"


def _to_bd_iso(dt: datetime | str | None) -> str:
    if dt is None:
        dt = datetime.now(BD_TZ)
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=BD_TZ)
    return dt.astimezone(BD_TZ).isoformat(timespec="seconds")


class Ingestor:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.refresh()

    def refresh(self) -> None:
        """KB বদলালে matcher আবার তৈরি করা।"""
        self.matcher = kb.build_matcher(self.conn)
        self.person_aliases: dict[str, list[tuple[str, ...]]] = {}
        for r in self.conn.execute("SELECT id, name_bn, name_en, aliases FROM entities WHERE type='person'"):
            names = [r["name_bn"], r["name_en"], *json.loads(r["aliases"])]
            self.person_aliases[r["id"]] = [tuple(bangla.terms(n)) for n in names if bangla.terms(n)]

    def exists(self, url: str) -> bool:
        return self.conn.execute("SELECT 1 FROM articles WHERE url=?", (url,)).fetchone() is not None

    def ingest(self, a: RawArticle, commit: bool = True) -> int | None:
        title = bangla.clean(a.title or "").strip()
        body = bangla.clean(a.body or "").strip()
        if not title or self.exists(a.url):
            return None
        published = _to_bd_iso(a.published_at)
        lang = bangla.detect_lang(title + " " + body)
        title_terms = bangla.terms(title)
        body_terms = bangla.terms(body)
        sent, label = nlp.score_sentiment(title, body)
        ctype = nlp.content_type(title, a.category, a.url)
        sh = nlp.simhash(title + " " + body[:3000])
        bands = nlp.simhash_bands(sh)

        # entity (ক্লাস্টারের আগে, কারণ একই স্টোরি হতে হলে জেলা/ব্যক্তি মিলতে হবে)
        in_title = self.matcher.find(title_terms)
        in_body = self.matcher.find(body_terms)
        found: dict[str, tuple[int, int]] = {}
        for eid in set(in_title) | set(in_body):
            mentions = in_title.get(eid, 0) + in_body.get(eid, 0)
            etype = self.matcher.entity_type.get(eid)
            # ইস্যু: শিরোনামে থাকলে, অথবা মূল লেখায় অন্তত ২ বার
            if etype == "theme" and not in_title.get(eid) and mentions < 2:
                continue
            found[eid] = (mentions, 1 if in_title.get(eid) else 0)
        seats = self.matcher.find_seats(title + "\n" + body)
        for sid, (name_bn, name_en, meta) in seats.items():
            found[sid] = (1, 1 if name_bn in title or name_en.lower() in title.lower() else 0)
            did = f"district:{meta['district']}"
            if did not in found:
                found[did] = (1, 0)
        key_ents = frozenset(e for e in found if e.startswith(("district:", "person:", "seat:")))
        cluster = self._find_cluster(sh, bands, title_terms, published[:10], a.source_id, key_ents)

        cur = self.conn.execute(
            """INSERT INTO articles(source_id, url, title, body, author, category, content_type, lang,
                   published_at, pub_date, fetched_at, sentiment, sentiment_label, simhash,
                   sh_b0, sh_b1, sh_b2, sh_b3, cluster_id, word_count, text_status, is_demo)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (a.source_id, a.url, title, body, a.author, a.category, ctype, lang,
             published, published[:10], datetime.now(BD_TZ).isoformat(timespec="seconds"),
             sent, label, sh, *bands, cluster, len(body_terms), a.text_status, int(a.is_demo)),
        )
        aid = cur.lastrowid
        if cluster is None:
            self.conn.execute("UPDATE articles SET cluster_id=? WHERE id=?", (aid, aid))
        self.conn.execute("INSERT INTO articles_fts(rowid, title, body) VALUES (?,?,?)",
                          (aid, " ".join(title_terms), " ".join(body_terms)))

        for sid, (name_bn, name_en, meta) in seats.items():
            self.conn.execute(
                "INSERT OR IGNORE INTO entities(id, type, name_bn, name_en, aliases, meta) VALUES (?,?,?,?,?,?)",
                (sid, "seat", name_bn, name_en, json.dumps([name_bn, name_en], ensure_ascii=False),
                 json.dumps(meta)),
            )
        self.conn.executemany(
            "INSERT OR IGNORE INTO article_entities(article_id, entity_id, mentions, in_title) VALUES (?,?,?,?)",
            [(aid, eid, m, t) for eid, (m, t) in found.items()],
        )

        # উক্তি (শুধু যেসব ব্যক্তি এই খবরে আছেন)
        persons = {eid: self.person_aliases[eid] for eid in found if eid in self.person_aliases}
        if persons:
            self.conn.executemany(
                "INSERT INTO quotes(article_id, entity_id, text) VALUES (?,?,?)",
                [(aid, eid, s) for eid, s in nlp.extract_quotes(body, persons)][:20],
            )
        if commit:
            self.conn.commit()
        return aid

    def _same_entities(self, aid: int, key_ents: frozenset) -> bool:
        other = frozenset(r[0] for r in self.conn.execute(
            "SELECT entity_id FROM article_entities WHERE article_id=? AND "
            "(entity_id LIKE 'district:%' OR entity_id LIKE 'person:%' OR entity_id LIKE 'seat:%')", (aid,)))
        return other == key_ents

    def _find_cluster(self, sh: int, bands: list[int], title_terms: list[str], day: str,
                      source_id: str, key_ents: frozenset = frozenset()) -> int | None:
        """±২ দিনের মধ্যে প্রায়-একই খবর (SimHash) বা প্রায়-একই শিরোনাম খুঁজে তার ক্লাস্টার ফেরত।

        একই ধাঁচের কিন্তু আলাদা ঘটনা (যেমন দুই জেলার ডেঙ্গু বুলেটিন) যাতে মিশে না যায়, তাই
        জেলা, ব্যক্তি ও আসনের সেট মিলতে হবে।"""
        d = datetime.fromisoformat(day)
        lo = (d - timedelta(days=2)).date().isoformat()
        hi = (d + timedelta(days=2)).date().isoformat()
        rows = self.conn.execute(
            """SELECT id, simhash, cluster_id FROM articles
               WHERE pub_date BETWEEN ? AND ? AND (sh_b0=? OR sh_b1=? OR sh_b2=? OR sh_b3=?) LIMIT 200""",
            (lo, hi, *bands),
        ).fetchall()
        for r in rows:
            if r["simhash"] is not None and nlp.hamming(sh, r["simhash"]) <= 6 \
                    and self._same_entities(r["id"], key_ents):
                return r["cluster_id"] or r["id"]

        key = [t for t in dict.fromkeys(title_terms) if t not in bangla.STOPWORDS and len(t) > 1]
        if len(key) < 3:
            return None
        q = " OR ".join(f'"{t}"' for t in key[:8])
        try:
            rows = self.conn.execute(
                """SELECT a.id, a.cluster_id, f.title AS tt FROM articles_fts f
                   JOIN articles a ON a.id = f.rowid
                   WHERE articles_fts MATCH ? AND a.pub_date BETWEEN ? AND ? AND a.source_id != ?
                   ORDER BY rank LIMIT 30""",
                ("title : (" + q + ")", lo, hi, source_id),
            ).fetchall()
        except sqlite3.OperationalError:
            return None
        ks = set(key)
        for r in rows:
            other = {t for t in r["tt"].split() if t not in bangla.STOPWORDS and len(t) > 1}
            if other and len(ks & other) / len(ks | other) >= 0.5 and self._same_entities(r["id"], key_ents):
                return r["cluster_id"] or r["id"]
        return None


def delete_demo(conn: sqlite3.Connection) -> int:
    ids = [r[0] for r in conn.execute("SELECT id FROM articles WHERE is_demo=1")]
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        ph = ",".join("?" * len(chunk))
        conn.execute(f"DELETE FROM articles_fts WHERE rowid IN ({ph})", chunk)
        conn.execute(f"DELETE FROM articles WHERE id IN ({ph})", chunk)
    conn.execute("DELETE FROM entities WHERE is_demo=1")
    conn.execute("DELETE FROM sources WHERE is_demo=1 AND id NOT IN (SELECT DISTINCT source_id FROM articles)")
    conn.execute("DELETE FROM entities WHERE type='seat' AND id NOT IN (SELECT entity_id FROM article_entities)")
    conn.commit()
    return len(ids)
