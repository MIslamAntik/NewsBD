"""সার্চ কোয়েরি পার্সার: ব্যবহারকারীর কোয়েরিকে SQLite FTS5 এক্সপ্রেশনে রূপান্তর।

সমর্থিত সিনট্যাক্স:
    ডেঙ্গু মৃত্যু                  দুটো শব্দই থাকতে হবে (AND)
    ডেঙ্গু OR চিকুনগুনিয়া          যেকোনো একটি (OR, |, অথবা)
    নির্বাচন -স্থানীয়              "স্থানীয়" বাদ (-, NOT, বাদে)
    "পদ্মা সেতু"                  হুবহু বাক্যাংশ
    "ডেঙ্গু মৃত্যু"~10              দুই শব্দ ১০ শব্দের মধ্যে
    রোহিঙ্গা*                      এই শব্দ দিয়ে শুরু এমন সব শব্দ
    title:বাজেট                   শুধু শিরোনামে
    (বিদ্যুৎ OR গ্যাস) সংকট         বন্ধনী দিয়ে গ্রুপ

ব্যক্তি/দল/প্রতিষ্ঠান/জেলার নাম লিখলে নলেজ বেসের সব রূপ (বাংলা, ইংরেজি, ডাকনাম)
নিজে থেকেই যোগ হয়: "তারেক রহমান" খুঁজলে "Tarique Rahman"-ও আসবে।
"""
from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import bangla


class QueryError(ValueError):
    pass


TOKEN_RE = re.compile(
    r'\s*(?:(?P<lp>\()|(?P<rp>\))|(?P<phrase>"[^"]*")(?:~(?P<near>\d+))?|'
    r'(?P<word>[^\s()"]+))'
)
OR_WORDS = {"OR", "|", "অথবা"}
AND_WORDS = {"AND", "&", "এবং", "ও"}
NOT_WORDS = {"NOT", "বাদে"}


@dataclass
class Node:
    kind: str                      # term | phrase | and | or | not
    text: str = ""
    prefix: bool = False
    near: int | None = None
    title_only: bool = False
    children: list["Node"] = field(default_factory=list)


@dataclass
class ParsedQuery:
    fts: str
    highlight: list[tuple[tuple[str, ...], bool]]   # (টার্ম tuple, prefix কিনা)
    expanded: dict[str, list[str]]                  # কোন নাম কোন রূপে বিস্তৃত হলো (UI তে দেখানোর জন্য)


def _lex(q: str):
    pos = 0
    q = bangla.normalize(q)
    while pos < len(q):
        m = TOKEN_RE.match(q, pos)
        if not m or m.end() == pos:
            if q[pos:].strip() == "":
                break
            raise QueryError(f"কোয়েরি বোঝা যায়নি: '{q[pos:pos + 20]}'")
        pos = m.end()
        if m.group("lp"):
            yield ("(", None)
        elif m.group("rp"):
            yield (")", None)
        elif m.group("phrase"):
            yield ("phrase", (m.group("phrase")[1:-1], int(m.group("near")) if m.group("near") else None))
        else:
            yield ("word", m.group("word"))


class _Parser:
    def __init__(self, q: str):
        self.toks = list(_lex(q))
        self.i = 0

    def peek(self):
        return self.toks[self.i] if self.i < len(self.toks) else (None, None)

    def take(self):
        t = self.peek()
        self.i += 1
        return t

    def parse(self) -> Node:
        if not self.toks:
            raise QueryError("খোঁজার জন্য কিছু লিখুন")
        n = self.or_expr()
        if self.i < len(self.toks):
            raise QueryError("বন্ধনী মেলেনি")
        return n

    def or_expr(self) -> Node:
        kids = [self.and_expr()]
        while self.peek()[0] == "word" and self.peek()[1] in OR_WORDS:
            self.take()
            kids.append(self.and_expr())
        return kids[0] if len(kids) == 1 else Node("or", children=kids)

    def and_expr(self) -> Node:
        kids = []
        while True:
            k, v = self.peek()
            if k is None or k == ")" or (k == "word" and v in OR_WORDS):
                break
            if k == "word" and v in AND_WORDS:
                self.take()
                continue
            kids.append(self.unary())
        if not kids:
            raise QueryError("OR বা বন্ধনীর পাশে কোনো শব্দ নেই")
        return kids[0] if len(kids) == 1 else Node("and", children=kids)

    def unary(self) -> Node:
        k, v = self.peek()
        if k == "word" and v in NOT_WORDS:
            self.take()
            return Node("not", children=[self.unary()])
        if k == "word" and v.startswith("-") and len(v) > 1:
            self.toks[self.i] = ("word", v[1:])
            return Node("not", children=[self.unary()])
        return self.primary()

    def primary(self) -> Node:
        k, v = self.take()
        if k == "(":
            n = self.or_expr()
            if self.take()[0] != ")":
                raise QueryError("বন্ধনী ')' বন্ধ করা হয়নি")
            return n
        if k == "phrase":
            text, near = v
            title_only = False
            return Node("phrase", text=text, near=near, title_only=title_only)
        if k == "word":
            title_only = False
            if v.lower().startswith("title:"):
                title_only, v = True, v[6:]
                if not v:
                    nk, nv = self.take()
                    if nk == "phrase":
                        return Node("phrase", text=nv[0], near=nv[1], title_only=True)
                    v = nv or ""
            prefix = v.endswith("*")
            v = v.rstrip("*")
            return Node("term", text=v, prefix=prefix, title_only=title_only)
        raise QueryError("কোয়েরিতে ভুল আছে")


class AliasIndex:
    """নলেজ বেসের নামগুলো: টার্ম tuple -> একই entity এর সব নামের টার্ম tuple।"""

    def __init__(self, conn: sqlite3.Connection | None):
        self.map: dict[tuple[str, ...], tuple[str, list[tuple[str, ...]]]] = {}
        if conn is None:
            return
        for r in conn.execute("SELECT id, type, name_bn, name_en, aliases FROM entities "
                              "WHERE type IN ('person','party','org','district')"):
            names = [r["name_bn"], r["name_en"], *json.loads(r["aliases"])]
            tuples = []
            for n in names:
                ts = tuple(bangla.terms(n))
                if ts and ts not in tuples:
                    tuples.append(ts)
            for ts in tuples:
                self.map.setdefault(ts, (r["id"], tuples))


def _merge_name_runs(children: list[Node], aliases: AliasIndex) -> list[Node]:
    """উদ্ধৃতি ছাড়া লেখা নাম (তারেক রহমান) নলেজ বেসের কোনো নামের সঙ্গে মিললে বাক্যাংশ হিসেবে ধরা।"""
    out, i = [], 0
    while i < len(children):
        best = 0
        for j in range(min(len(children), i + 6), i + 1, -1):
            run = children[i:j]
            if all(c.kind == "term" and not c.prefix and not c.title_only for c in run):
                ts = tuple(t for c in run for t in bangla.terms(c.text))
                if ts in aliases.map:
                    best = j - i
                    break
        if best:
            out.append(Node("phrase", text=" ".join(c.text for c in children[i:i + best])))
            i += best
        else:
            out.append(children[i])
            i += 1
    return out


def _q(t: str) -> str:
    return '"' + t.replace('"', "") + '"'


def _compile(n: Node, aliases: AliasIndex, hl: list, expanded: dict, expand: bool) -> str:
    if n.kind in ("term", "phrase"):
        col = "title : " if n.title_only else ""
        if n.kind == "term" and n.prefix:
            raw = [bangla.fold(t) for t, _, _ in bangla.tokenize(n.text)]
            if not raw:
                raise QueryError(f"'{n.text}*' এ কোনো শব্দ নেই")
            hl.append((tuple(raw), True))
            if len(raw) == 1:
                return f"{col}{_q(raw[0])}*"
            return col + "(" + " ".join(_q(t) for t in raw[:-1]) + f" {_q(raw[-1])}*)"
        ts = tuple(t for t in bangla.terms(n.text) if t)
        if not ts:
            raise QueryError(f"'{n.text}' এ খোঁজার মতো শব্দ নেই")
        if n.kind == "phrase" and n.near is not None and len(ts) > 1:
            hl.extend(((t,), False) for t in ts)
            return f"{col}NEAR(" + " ".join(_q(t) for t in ts) + f", {n.near})"
        variants = [ts]
        if expand and ts in aliases.map:
            variants = aliases.map[ts][1]
            if len(variants) > 1:
                expanded[n.text] = [" ".join(v) for v in variants]
        parts = []
        for v in variants:
            hl.append((v, False))
            parts.append(_q(v[0]) if len(v) == 1 else '"' + " ".join(v) + '"')
        expr = parts[0] if len(parts) == 1 else "(" + " OR ".join(parts) + ")"
        return col + expr
    if n.kind == "or":
        return "(" + " OR ".join(_compile(c, aliases, hl, expanded, expand) for c in n.children) + ")"
    if n.kind == "not":
        # একা NOT FTS5 এ চলে না; AND এর ভেতর থেকে সামলানো হয়
        raise QueryError("শুধু বাদ দেওয়ার শর্ত দিয়ে খোঁজা যায় না, অন্তত একটা শব্দ দিন")
    if n.kind == "and":
        if expand:
            n = Node("and", children=_merge_name_runs(n.children, aliases))
            if len(n.children) == 1:
                return _compile(n.children[0], aliases, hl, expanded, expand)
        pos = [c for c in n.children if c.kind != "not"]
        neg = [c.children[0] for c in n.children if c.kind == "not"]
        if not pos:
            raise QueryError("শুধু বাদ দেওয়ার শর্ত দিয়ে খোঁজা যায় না, অন্তত একটা শব্দ দিন")
        expr = " AND ".join(_compile(c, aliases, hl, expanded, expand) for c in pos)
        if len(pos) > 1:
            expr = "(" + expr + ")"
        for c in neg:
            expr = f"({expr} NOT {_compile(c, aliases, [], {}, expand)})"
        return expr
    raise QueryError("অজানা কোয়েরি")


def parse(q: str, conn: sqlite3.Connection | None = None, expand_aliases: bool = True,
          alias_index: AliasIndex | None = None) -> ParsedQuery:
    tree = _Parser(q).parse()
    aliases = alias_index or AliasIndex(conn if expand_aliases else None)
    hl: list = []
    expanded: dict = {}
    fts = _compile(tree, aliases, hl, expanded, expand_aliases)
    return ParsedQuery(fts=fts, highlight=hl, expanded=expanded)
