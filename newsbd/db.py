"""SQLite ডেটাবেস: স্কিমা ও সংযোগ।

SQLite + FTS5 বেছে নেওয়া হয়েছে কারণ এটা একটা ফাইলেই চলে, আলাদা সার্ভার লাগে না,
আর কয়েক মিলিয়ন খবর পর্যন্ত দ্রুত কাজ করে। আরও বড় হলে OpenSearch/ClickHouse এ
সরানোর পথ README তে আছে।

FTS টেবিলে মূল টেক্সট নয়, প্রসেস করা টার্ম (bangla.index_text) রাখা হয়।
'ascii' টোকেনাইজার সব non-ASCII অক্ষরকে শব্দের অংশ ধরে, তাই বাংলা শব্দ ভাঙে না।
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from . import config

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS sources (
    id TEXT PRIMARY KEY,
    name_bn TEXT NOT NULL,
    name_en TEXT NOT NULL,
    url TEXT,
    lang TEXT,
    type TEXT,
    is_demo INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS articles (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES sources(id),
    url TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    author TEXT,
    category TEXT,
    content_type TEXT NOT NULL DEFAULT 'news',   -- news | opinion | editorial | interview
    lang TEXT NOT NULL,
    published_at TEXT NOT NULL,                  -- ISO 8601 (বাংলাদেশ সময়)
    pub_date TEXT NOT NULL,                      -- YYYY-MM-DD, দ্রুত গ্রুপিংয়ের জন্য
    fetched_at TEXT NOT NULL,
    sentiment REAL NOT NULL DEFAULT 0,           -- -1 .. +1
    sentiment_label TEXT NOT NULL DEFAULT 'neutral',
    simhash INTEGER,
    sh_b0 INTEGER, sh_b1 INTEGER, sh_b2 INTEGER, sh_b3 INTEGER,
    cluster_id INTEGER,
    word_count INTEGER NOT NULL DEFAULT 0,
    text_status TEXT NOT NULL DEFAULT 'full',    -- full | snippet (পুরো লেখা আনা যায়নি)
    is_demo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_articles_date ON articles(pub_date);
CREATE INDEX IF NOT EXISTS ix_articles_source_date ON articles(source_id, pub_date);
CREATE INDEX IF NOT EXISTS ix_articles_cluster ON articles(cluster_id);
CREATE INDEX IF NOT EXISTS ix_sh0 ON articles(sh_b0);
CREATE INDEX IF NOT EXISTS ix_sh1 ON articles(sh_b1);
CREATE INDEX IF NOT EXISTS ix_sh2 ON articles(sh_b2);
CREATE INDEX IF NOT EXISTS ix_sh3 ON articles(sh_b3);

CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    title, body, tokenize = 'ascii'
);

-- ব্যক্তি, দল, প্রতিষ্ঠান, জেলা, ইস্যু, সংসদীয় আসন
CREATE TABLE IF NOT EXISTS entities (
    id TEXT PRIMARY KEY,                 -- যেমন person:sheikh-hasina, district:dhaka, seat:ঢাকা-১০
    type TEXT NOT NULL,                  -- person | party | org | district | theme | seat
    name_bn TEXT NOT NULL,
    name_en TEXT NOT NULL,
    aliases TEXT NOT NULL DEFAULT '[]',  -- JSON
    meta TEXT NOT NULL DEFAULT '{}',     -- JSON (দল, বিভাগ, অক্ষাংশ ইত্যাদি)
    is_demo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_entities_type ON entities(type);

CREATE TABLE IF NOT EXISTS article_entities (
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    mentions INTEGER NOT NULL DEFAULT 1,
    in_title INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (article_id, entity_id)
);
CREATE INDEX IF NOT EXISTS ix_ae_entity ON article_entities(entity_id, article_id);

-- উক্তি: কে কী বলেছেন
CREATE TABLE IF NOT EXISTS quotes (
    id INTEGER PRIMARY KEY,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    entity_id TEXT NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_quotes_entity ON quotes(entity_id);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    date TEXT NOT NULL,
    title_bn TEXT NOT NULL,
    title_en TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS saved_searches (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    params TEXT NOT NULL,                -- JSON: q + ফিল্টার
    email TEXT,
    created_at TEXT NOT NULL,
    last_checked_at TEXT,
    last_article_id INTEGER NOT NULL DEFAULT 0
);

-- লাইভ সার্চ: ব্যবহারকারী চাইলে তখনই Google News/GDELT থেকে খবর আনা
CREATE TABLE IF NOT EXISTS live_searches (
    id INTEGER PRIMARY KEY,
    keyword TEXT NOT NULL,
    params TEXT NOT NULL,                -- JSON: তারিখ, সোর্স, প্রোভাইডার
    status TEXT NOT NULL,                -- queued | running | done | error | cancelled
    stage TEXT NOT NULL DEFAULT '',
    found INTEGER NOT NULL DEFAULT 0,    -- সার্চে পাওয়া লিংক
    fetched INTEGER NOT NULL DEFAULT 0,  -- পুরো লেখা আনা হয়েছে
    added INTEGER NOT NULL DEFAULT 0,    -- নতুন যোগ হয়েছে
    existing INTEGER NOT NULL DEFAULT 0, -- আগেই ডেটাবেসে ছিল
    failed INTEGER NOT NULL DEFAULT 0,
    log TEXT NOT NULL DEFAULT '[]',      -- JSON: প্রতিটি ধাপের বার্তা
    error TEXT,
    created_at TEXT NOT NULL,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS live_search_articles (
    search_id INTEGER NOT NULL REFERENCES live_searches(id) ON DELETE CASCADE,
    article_id INTEGER NOT NULL REFERENCES articles(id) ON DELETE CASCADE,
    provider TEXT,
    PRIMARY KEY (search_id, article_id)
);
CREATE INDEX IF NOT EXISTS ix_lsa_article ON live_search_articles(article_id);

CREATE TABLE IF NOT EXISTS crawl_state (
    url TEXT PRIMARY KEY,
    source_id TEXT,
    status TEXT,
    checked_at TEXT
);
"""

_local = threading.local()


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    path = str(path or config.DB_PATH)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


# পুরনো ডেটাবেসে নতুন কলাম যোগ করার জন্য (ব্যবহারকারীর জমা খবর না মুছে)
MIGRATIONS = [
    ("articles", "text_status", "ALTER TABLE articles ADD COLUMN text_status TEXT NOT NULL DEFAULT 'full'"),
]


def init(conn: sqlite3.Connection) -> None:
    for table, col, sql in MIGRATIONS:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if cols and col not in cols:
            conn.execute(sql)
    conn.executescript(SCHEMA)
    conn.commit()


def get() -> sqlite3.Connection:
    """প্রতি থ্রেডে একটি সংযোগ (API সার্ভারের জন্য)।"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = connect()
        init(conn)
        _local.conn = conn
    return conn
