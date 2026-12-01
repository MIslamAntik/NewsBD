"""নলেজ বেস: JSON ফাইল থেকে ব্যক্তি, দল, প্রতিষ্ঠান, জেলা ও ইস্যু লোড করা,
আর খবরের টেক্সটে এগুলো খুঁজে বের করার জন্য দ্রুত alias matcher।

নামের সব রূপ (বাংলা, ইংরেজি, ডাকনাম) প্রসেস করা টার্মে রূপান্তর করে মেলানো হয়,
তাই "ঢাকায়", "ঢাকার", "Dhaka" সবই জেলা:ঢাকা হিসেবে ধরা পড়ে।
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import bangla, config

TYPE_FILES = {
    "person": "persons.json",
    "party": "parties.json",
    "org": "orgs.json",
    "district": "districts.json",
    "theme": "themes.json",
}
BN_DIGITS_OUT = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")


def load_json(name: str):
    path = config.KB_DIR / name
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def sync_kb(conn: sqlite3.Connection) -> int:
    """KB ফাইলগুলো ডেটাবেসে লেখা (আগে থাকলে আপডেট)। নমুনা (demo) এন্ট্রিতে হাত দেয় না।"""
    n = 0
    for etype, fname in TYPE_FILES.items():
        for item in load_json(fname):
            eid = f"{etype}:{item['id']}"
            aliases = list(item.get("aliases", []))
            if etype == "theme":
                aliases = list(item.get("keywords", []))
            meta = {k: v for k, v in item.items()
                    if k not in ("id", "name_bn", "name_en", "aliases", "keywords")}
            conn.execute(
                """INSERT INTO entities(id, type, name_bn, name_en, aliases, meta, is_demo)
                   VALUES (?,?,?,?,?,?,0)
                   ON CONFLICT(id) DO UPDATE SET name_bn=excluded.name_bn, name_en=excluded.name_en,
                       aliases=excluded.aliases, meta=excluded.meta""",
                (eid, etype, item["name_bn"], item["name_en"],
                 json.dumps(aliases, ensure_ascii=False), json.dumps(meta, ensure_ascii=False)),
            )
            n += 1
    conn.execute("DELETE FROM events")
    for ev in load_json("events.json"):
        conn.execute("INSERT INTO events(date, title_bn, title_en) VALUES (?,?,?)",
                     (ev["date"], ev["title_bn"], ev.get("title_en", "")))
    conn.commit()
    return n


@dataclass
class Matcher:
    """প্রসেস করা টার্মের ক্রমের উপর alias খোঁজা।"""
    # first_term -> [(terms_tuple, entity_id)]
    index: dict[str, list[tuple[tuple[str, ...], str]]] = field(default_factory=dict)
    entity_type: dict[str, str] = field(default_factory=dict)
    seat_re: re.Pattern | None = None
    seat_district: dict[str, dict] = field(default_factory=dict)

    def add(self, alias: str, eid: str) -> None:
        ts = tuple(t for t in bangla.terms(alias) if t)
        if not ts:
            return
        lst = self.index.setdefault(ts[0], [])
        if (ts, eid) not in lst:
            lst.append((ts, eid))
            lst.sort(key=lambda x: -len(x[0]))  # দীর্ঘতম মিল আগে

    def find(self, terms: list[str]) -> dict[str, int]:
        """terms এর মধ্যে কোন entity কতবার এসেছে।"""
        out: dict[str, int] = {}
        i, n = 0, len(terms)
        while i < n:
            cands = self.index.get(terms[i])
            matched = 0
            if cands:
                for ts, eid in cands:
                    L = len(ts)
                    if tuple(terms[i:i + L]) == ts:
                        out[eid] = out.get(eid, 0) + 1
                        matched = max(matched, L)
                        # একই অবস্থানে একই দৈর্ঘ্যের অন্য entity থাকলে (যেমন থিম কিওয়ার্ড) সেটাও গোনা হবে
                        continue
            i += matched if matched else 1
        return out

    def find_seats(self, text: str) -> dict[str, tuple[str, str, dict]]:
        """'ঢাকা-১০', 'Dhaka-10' ধরনের সংসদীয় আসন খোঁজা।"""
        out: dict[str, tuple[str, str, dict]] = {}
        if not self.seat_re:
            return out
        for m in self.seat_re.finditer(bangla.normalize(text)):
            name, num = m.group(1), int(m.group(2))
            d = self.seat_district.get(bangla.fold(name.lower()) if not bangla.is_bangla_token(name[0]) else bangla.fold(name))
            if not d or not (1 <= num <= 25):
                continue
            sid = f"seat:{d['id']}-{num}"
            out[sid] = (f"{d['name_bn']}-{str(num).translate(BN_DIGITS_OUT)}", f"{d['name_en']}-{num}",
                        {"district": d["id"], "number": num})
        return out


def build_matcher(conn: sqlite3.Connection) -> Matcher:
    m = Matcher()
    rows = conn.execute("SELECT id, type, name_bn, name_en, aliases, meta FROM entities "
                        "WHERE type != 'seat'").fetchall()
    seat_names = []
    for r in rows:
        eid, etype = r["id"], r["type"]
        m.entity_type[eid] = etype
        aliases = json.loads(r["aliases"])
        names = aliases if etype == "theme" else [r["name_bn"], r["name_en"], *aliases]
        for a in names:
            m.add(a, eid)
        if etype == "district":
            d = {"id": eid.split(":", 1)[1], "name_bn": r["name_bn"], "name_en": r["name_en"]}
            for a in [r["name_bn"], r["name_en"], *aliases]:
                key = bangla.fold(a) if bangla.is_bangla_token(a[0]) else bangla.fold(a.lower())
                m.seat_district[key] = d
                seat_names.append(re.escape(bangla.normalize(a)))
    if seat_names:
        seat_names.sort(key=len, reverse=True)
        m.seat_re = re.compile(r"(" + "|".join(seat_names) + r")\s?[-‐–—]\s?(\d{1,2})(?!\d)", re.IGNORECASE)
    return m
