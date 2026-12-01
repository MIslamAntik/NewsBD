"""সেভ করা সার্চের অ্যালার্ট: নতুন মিলে যাওয়া খবর ইমেইলে পাঠানো।

`python -m newsbd alerts` চালালে প্রতিটি সেভ করা সার্চের জন্য শেষবার দেখার পরের নতুন
খবর খোঁজা হয়। SMTP সেট করা থাকলে ইমেইল যায়, না থাকলে টার্মিনালে দেখায়।
cron বা systemd timer দিয়ে প্রতি ১৫ মিনিটে চালানো যায়।
"""
from __future__ import annotations

import json
import logging
import smtplib
from dataclasses import fields
from datetime import datetime
from email.message import EmailMessage
from urllib.parse import urlencode

from . import config
from .analytics import Filters, build_where, hydrate
from .pipeline import BD_TZ

log = logging.getLogger("newsbd.alerts")


def filters_from_params(p: dict) -> Filters:
    names = {f.name for f in fields(Filters)}
    return Filters(**{k: v for k, v in p.items() if k in names})


def check(conn, send: bool = True) -> list[dict]:
    results = []
    for s in conn.execute("SELECT * FROM saved_searches").fetchall():
        f = filters_from_params(json.loads(s["params"]))
        frm, where, args, pq = build_where(conn, f)
        cond = (" AND " if where else " WHERE ") + "a.id > ?"
        ids = [r[0] for r in conn.execute(
            f"SELECT a.id FROM {frm}{where}{cond} ORDER BY a.id DESC LIMIT 50", args + [s["last_article_id"]])]
        if not ids and s["last_article_id"] == 0:
            pass
        max_id = max(ids) if ids else s["last_article_id"]
        items = hydrate(conn, ids, pq) if ids else []
        results.append({"id": s["id"], "name": s["name"], "email": s["email"], "new": len(ids), "items": items})
        if items and send:
            _notify(s, items)
        conn.execute("UPDATE saved_searches SET last_checked_at=?, last_article_id=? WHERE id=?",
                     (datetime.now(BD_TZ).isoformat(timespec="seconds"), max_id, s["id"]))
    conn.commit()
    return results


def _notify(s, items: list[dict]) -> None:
    params = json.loads(s["params"])
    link = f"{config.PUBLIC_URL}/#" + urlencode({k: v for k, v in params.items() if isinstance(v, str) and v})
    lines = [f"“{s['name']}” সার্চে {len(items)} টি নতুন খবর:", ""]
    for it in items[:30]:
        lines.append(f"• {it['title']} ({it['source']['name_bn']}, {it['published_at'][:16].replace('T', ' ')})")
        lines.append(f"  {it['url']}")
    lines += ["", f"প্লাটফর্মে দেখুন: {link}"]
    text = "\n".join(lines)
    if not (config.SMTP_HOST and s["email"]):
        print(text)
        return
    msg = EmailMessage()
    msg["Subject"] = f"[নিউজ অ্যালার্ট] {s['name']}: {len(items)} টি নতুন খবর"
    msg["From"] = config.SMTP_FROM
    msg["To"] = s["email"]
    msg.set_content(text)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as smtp:
            smtp.starttls()
            if config.SMTP_USER:
                smtp.login(config.SMTP_USER, config.SMTP_PASSWORD)
            smtp.send_message(msg)
    except (OSError, smtplib.SMTPException) as e:
        log.error("ইমেইল পাঠানো যায়নি (%s): %s", s["email"], e)
