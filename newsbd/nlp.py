"""খবর বিশ্লেষণ: সেন্টিমেন্ট, উক্তি, কনটেন্ট টাইপ ও ডুপ্লিকেট শনাক্তকরণ (SimHash)।

সেন্টিমেন্ট এখানে শব্দতালিকা-ভিত্তিক (lexicon) একটা বেসলাইন। এটা স্বচ্ছ ও দ্রুত,
তবে মডেল-ভিত্তিক পদ্ধতির চেয়ে কম নির্ভুল। `score_sentiment` ফাংশনটা বদলে
BanglaBERT বা অন্য মডেল বসানো যাবে, বাকি সিস্টেম একই থাকবে।
"""
from __future__ import annotations

import hashlib
import re

from . import bangla

POSITIVE_RAW = """
উন্নয়ন সাফল্য সফল অর্জন প্রবৃদ্ধি সমৃদ্ধি স্বস্তি উদ্বোধন জয় বিজয় অগ্রগতি সমাধান চুক্তি সহযোগিতা
প্রশংসা স্বীকৃতি পুরস্কার উন্নতি সুখবর আশাবাদ আশা শান্তি স্থিতিশীল স্থিতিশীলতা ইতিবাচক রেকর্ড
বিনিয়োগ কর্মসংস্থান মুক্তি উদ্ধার সম্প্রীতি সুরক্ষা নিরাপদ ঐক্য সমঝোতা আনন্দ উৎসব উচ্ছ্বাস সংস্কার
success successful achieve achievement growth progress improve improvement agreement cooperation
praise award peace stable stability positive record investment relief recovery rescue welcome boost
"""
NEGATIVE_RAW = """
দুর্নীতি হত্যা খুন মৃত্যু নিহত আহত সহিংসতা সংঘর্ষ দুর্ঘটনা সংকট ভোগান্তি দুর্ভোগ অভিযোগ গ্রেপ্তার
ধর্ষণ অগ্নিকাণ্ড আগুন বন্যা লোডশেডিং ক্ষতি হামলা চাঁদাবাজি লুট লুটপাট ব্যর্থ ব্যর্থতা উদ্বেগ আতঙ্ক
নির্যাতন হুমকি অবনতি পতন ঘাটতি মূল্যস্ফীতি বেকারত্ব দারিদ্র্য অনিয়ম জালিয়াতি প্রতারণা পাচার ছিনতাই
ডাকাতি ভাঙচুর অগ্নিসংযোগ বিপর্যয় ঝুঁকি সমালোচনা নিন্দা বিক্ষোভ অবরোধ হরতাল ধর্মঘট গুম নিখোঁজ
ক্ষোভ অস্থিরতা অচলাবস্থা বিপদ মামলা কারাদণ্ড দুর্যোগ ঘূর্ণিঝড় ভাঙন অপহরণ ঘুষ খাদ্যসংকট
corruption murder killed death dead injured violence clash accident crisis allegation arrest rape fire
flood loss attack extortion looting failure fail concern panic torture threat decline deficit inflation
unemployment poverty fraud laundering robbery vandalism disaster risk criticism condemn protest blockade
strike abduction missing bribe chaos unrest
"""
NEGATORS_RAW = "না নয় নেই নি নাই not no never without"

POSITIVE = {bangla.term(w) for w in POSITIVE_RAW.split()}
NEGATIVE = {bangla.term(w) for w in NEGATIVE_RAW.split()}
NEGATORS = {bangla.term(w) for w in NEGATORS_RAW.split()}


def score_sentiment(title: str, body: str) -> tuple[float, str]:
    """-1 (নেতিবাচক) থেকে +1 (ইতিবাচক)। শিরোনামের শব্দ দ্বিগুণ গুরুত্ব পায়।"""
    def _count(text: str, weight: float) -> tuple[float, float]:
        ts = bangla.terms(text)
        pos = neg = 0.0
        for i, t in enumerate(ts):
            pol = 1 if t in POSITIVE else (-1 if t in NEGATIVE else 0)
            if not pol:
                continue
            # পরের দুই শব্দের মধ্যে নেতিবাচক শব্দ থাকলে ("উন্নয়ন হয়নি", "not success") উল্টে যায়
            window = ts[i + 1:i + 3] + ts[max(0, i - 2):i]
            if any(w in NEGATORS for w in window):
                pol = -pol
            if pol > 0:
                pos += weight
            else:
                neg += weight
        return pos, neg

    p1, n1 = _count(title, 2.0)
    p2, n2 = _count(body[:6000], 1.0)
    pos, neg = p1 + p2, n1 + n2
    total = pos + neg
    if total == 0:
        return 0.0, "neutral"
    score = (pos - neg) / (total + 2.0)   # +2 দিয়ে অল্প শব্দে চরম মান এড়ানো
    score = max(-1.0, min(1.0, score))
    label = "positive" if score > 0.15 else ("negative" if score < -0.15 else "neutral")
    return round(score, 3), label


OPINION_HINTS = re.compile(r"(মতামত|উপসম্পাদকীয়|উপ-সম্পাদকীয়|কলাম|opinion|op-ed|column)", re.I)
EDITORIAL_HINTS = re.compile(r"(সম্পাদকীয়|editorial)", re.I)
INTERVIEW_HINTS = re.compile(r"(সাক্ষাৎকার|interview)", re.I)


def content_type(title: str, category: str | None, url: str) -> str:
    hay = " ".join([title or "", category or "", url or ""])
    if EDITORIAL_HINTS.search(hay) and not OPINION_HINTS.search(title or ""):
        return "editorial"
    if OPINION_HINTS.search(hay):
        return "opinion"
    if INTERVIEW_HINTS.search(hay):
        return "interview"
    return "news"


SPEECH_VERBS = re.compile(
    r"(বলেন|বলেছেন|বলেছে|জানান|জানিয়েছেন|দাবি করেন|অভিযোগ করেন|মন্তব্য করেন|উল্লেখ করেন|"
    r"\bsaid\b|\bsays\b|\btold\b|\bclaimed\b|\balleged\b)"
)
QUOTE_MARKS = re.compile(r"[“\"‘'].{10,}?[”\"’']")


def extract_quotes(body: str, alias_terms: dict[str, list[tuple[str, ...]]]) -> list[tuple[str, str]]:
    """যে বাক্যে কোনো ব্যক্তির নাম + উক্তির চিহ্ন বা 'বলেন/said' আছে, সেটা উক্তি হিসেবে ধরা।

    alias_terms: entity_id -> [alias এর টার্ম tuple]
    ফেরত দেয়: [(entity_id, বাক্য)]
    """
    out = []
    for s in bangla.sentences(body)[:200]:
        if len(s) < 25 or len(s) > 600:
            continue
        if not (SPEECH_VERBS.search(s) or QUOTE_MARKS.search(s)):
            continue
        ts = bangla.terms(s)
        joined = " " + " ".join(ts) + " "
        for eid, alias_list in alias_terms.items():
            if any(" " + " ".join(a) + " " in joined for a in alias_list):
                out.append((eid, s))
    return out


def simhash(text: str, bits: int = 64) -> int:
    """প্রায়-একই খবর শনাক্তের জন্য ৬৪-বিট SimHash (৩-শব্দের shingle)।"""
    ts = [t for t in bangla.terms(text) if t not in bangla.STOPWORDS]
    if len(ts) < 3:
        ts = ts + ["_"] * (3 - len(ts))
    v = [0] * bits
    for i in range(len(ts) - 2):
        h = int.from_bytes(hashlib.blake2b(" ".join(ts[i:i + 3]).encode(), digest_size=8).digest(), "big")
        for b in range(bits):
            v[b] += 1 if (h >> b) & 1 else -1
    out = 0
    for b in range(bits):
        if v[b] > 0:
            out |= 1 << b
    # SQLite INTEGER signed 64-bit
    return out - (1 << 64) if out >= (1 << 63) else out


def simhash_bands(h: int) -> list[int]:
    u = h & ((1 << 64) - 1)
    return [(u >> (16 * i)) & 0xFFFF for i in range(4)]


def hamming(a: int, b: int) -> int:
    return bin((a ^ b) & ((1 << 64) - 1)).count("1")
