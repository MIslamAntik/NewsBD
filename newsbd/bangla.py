"""বাংলা ও ইংরেজি টেক্সট প্রসেসিং।

সার্চ ইনডেক্স আর কোয়েরি দুটোই এই একই ফাংশন দিয়ে প্রসেস হয়, তাই
বানানের ভিন্নতা (যেমন "সরকার/শরকার", "ঈদ/ইদ") আর বিভক্তি
("নির্বাচনে", "নির্বাচনের") থাকলেও একই শব্দ হিসেবে মিলে যায়।

ধাপগুলো:
1. normalize(): Unicode NFC, zero-width অক্ষর বাদ, বাংলা অঙ্ক -> ইংরেজি অঙ্ক
2. tokenize(): শব্দে ভাগ করা (মূল টেক্সটে অবস্থানসহ)
3. fold(): বানানের ভিন্নতা এক রূপে আনা (ী->ি, ূ->ু, ণ->ন, ষ/স->শ, চন্দ্রবিন্দু বাদ ...)
4. stem(): বিভক্তি/প্রত্যয় ছেঁটে মূল রূপ (একবারে একটি, দীর্ঘতমটি)
"""
from __future__ import annotations

import re
import unicodedata

BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍﻿­"), None)

# বানানের ভিন্নতা মেলানোর জন্য অক্ষর-ম্যাপ (শুধু ইনডেক্স/কোয়েরির জন্য, প্রদর্শনের জন্য নয়)
FOLD_MAP = str.maketrans({
    "ী": "ি", "ূ": "ু", "ঈ": "ই", "ঊ": "উ",
    "ণ": "ন", "ষ": "শ", "স": "শ",
    "ঁ": None,          # চন্দ্রবিন্দু
    "ঙ": "ং",
    "্": "্",           # হসন্ত রাখা হয়, শেষে থাকলে আলাদাভাবে বাদ
    "ৈ": "ৈ",
})
# য় / ড় / ঢ় এর দুই ধরনের এনকোডিং NFC তে একই হয়ে যায়; তবুও নিরাপত্তার জন্য
PRE_FOLD = [
    ("য়", "য়"),  # য়
    ("ড়", "ড়"),  # ড়
    ("ঢ়", "ঢ়"),  # ঢ়
    ("ৎ", "ত"),
]

TOKEN_RE = re.compile(r"[ঀ-৿]+|[A-Za-z0-9]+(?:'[A-Za-z]+)?")
BN_CHAR_RE = re.compile(r"[ঀ-৿]")
LATIN_CHAR_RE = re.compile(r"[A-Za-z]")

# দীর্ঘতম প্রথমে। প্রতিটি শব্দ থেকে সর্বোচ্চ একটি প্রত্যয় বাদ যায়।
BN_SUFFIXES = sorted({
    "গুলোর", "গুলোতে", "গুলোকে", "গুলিতে", "গুলির", "গুলিকে", "গুলো", "গুলি",
    "দেরকে", "দের", "েরা", "রা", "ের", "এর", "য়ের", "কে", "তে", "েতে",
    "টির", "টিতে", "টাকে", "টার", "টা", "টি", "খানা", "খানি",
    "য়", "য়ে", "ে", "র",
    "সমূহ", "সমূহের", "বৃন্দ",
}, key=len, reverse=True)
# ফোল্ড করার পরে প্রত্যয়গুলোও ফোল্ড করা রূপে মেলাতে হবে
_MIN_STEM = 2  # প্রত্যয় বাদের পর অন্তত এতগুলো অক্ষর (code point) থাকতে হবে


def clean(text: str) -> str:
    """সংরক্ষণ ও প্রদর্শনের জন্য: NFC আর zero-width অক্ষর বাদ। বাংলা অঙ্ক যেমন আছে তেমন থাকে।"""
    if not text:
        return ""
    return unicodedata.normalize("NFC", text).translate(ZERO_WIDTH)


def normalize(text: str) -> str:
    """ইনডেক্স ও কোয়েরির জন্য: clean() + বাংলা অঙ্ক -> ইংরেজি অঙ্ক (দৈর্ঘ্য একই থাকে)।"""
    return clean(text).translate(BN_DIGITS)


def is_bangla_token(tok: str) -> bool:
    return bool(BN_CHAR_RE.match(tok))


def fold(tok: str) -> str:
    """বানানের ভিন্নতা এক রূপে আনা। ইংরেজি হলে lowercase।"""
    if not is_bangla_token(tok):
        return tok.lower()
    for a, b in PRE_FOLD:
        tok = tok.replace(a, b)
    tok = unicodedata.normalize("NFC", tok)
    tok = tok.translate(FOLD_MAP)
    tok = tok.rstrip("্")
    return tok


_FOLDED_SUFFIXES = sorted({fold(s) if is_bangla_token(s) else s for s in BN_SUFFIXES},
                          key=len, reverse=True)


def _stem_bn(tok: str) -> str:
    # দুবার পর্যন্ত: "সরকারের" -> "সরকার" -> "সরকা", আর "সরকার" -> "সরকা"; ফলে দুটো মিলে যায়
    for _ in range(2):
        new = _stem_bn_once(tok)
        if new == tok:
            break
        tok = new
    return tok


def _stem_bn_once(tok: str) -> str:
    for suf in _FOLDED_SUFFIXES:
        # কার-চিহ্ন দিয়ে শুরু প্রত্যয় (ের, ে) ছোট শব্দেও কাটা যায় (দলের -> দল); কিন্তু ব্যঞ্জন দিয়ে শুরু
        # প্রত্যয় (র, রা, য়) কাটার পর অন্তত ৩ অক্ষর থাকতে হবে, নইলে সার/সারা -> "শা" হয়ে যায়
        # লম্বা প্রত্যয় (গুলোর, দের) ভুলভাবে মেলার সম্ভাবনা কম, তাই সেগুলোতেও ২ অক্ষর যথেষ্ট
        short_consonant = not unicodedata.category(suf[0]).startswith("M") and len(suf) < 3
        min_len = _MIN_STEM + 1 if short_consonant else _MIN_STEM
        if tok.endswith(suf) and len(tok) - len(suf) >= min_len:
            stem = tok[: -len(suf)]
            # স্টেমের শেষে শুধু কার-চিহ্ন/নুকতা থাকলে সেটা ভুল কাটা, বাদ দেওয়া
            if unicodedata.category(stem[-1]) == "Mn" and stem[-1] == "়":
                continue
            return stem
    return tok


def _stem_en(tok: str) -> str:
    if tok.endswith("'s"):
        tok = tok[:-2]
    if len(tok) > 4 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 3 and tok.endswith("s") and not tok.endswith("ss") and not tok.endswith("us"):
        return tok[:-1]
    return tok


def stem(folded_tok: str) -> str:
    if is_bangla_token(folded_tok):
        return _stem_bn(folded_tok)
    return _stem_en(folded_tok)


def term(tok: str) -> str:
    """একটি কাঁচা শব্দকে ইনডেক্স/কোয়েরি টার্মে রূপান্তর।"""
    return stem(fold(normalize(tok)))


def tokenize(text: str):
    """(raw_token, start, end) ফেরত দেয়, মূল টেক্সটের অবস্থানসহ।"""
    for m in TOKEN_RE.finditer(text):
        yield m.group(0), m.start(), m.end()


def terms(text: str) -> list[str]:
    text = normalize(text)
    return [term(t) for t, _, _ in tokenize(text)]


def index_text(text: str) -> str:
    """FTS ইনডেক্সে রাখার জন্য স্পেস দিয়ে যুক্ত টার্ম।"""
    return " ".join(terms(text))


def detect_lang(text: str) -> str:
    sample = text[:3000]
    bn = len(BN_CHAR_RE.findall(sample))
    en = len(LATIN_CHAR_RE.findall(sample))
    if bn == 0 and en == 0:
        return "unknown"
    return "bn" if bn >= en else "en"


SENT_SPLIT_RE = re.compile(r"(?<=[।!?\.])\s+|\n+")


def sentences(text: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT_RE.split(text) if s and s.strip()]


STOPWORDS_RAW = """
এবং ও আর এই সেই যে যা কি কী না নয় নেই হয় হয়েছে হবে হচ্ছে ছিল ছিলেন করে করা করেন করেছে করেছেন
জন্য থেকে দিয়ে নিয়ে সঙ্গে সাথে মধ্যে পরে আগে বলে বলেন বলেছেন জানান জানিয়েছেন তিনি তারা তাদের তার
এক একটি এ কোন কোনো সব সকল অনেক বিভিন্ন এর এখন তবে কিন্তু যদি তাহলে আমরা আমাদের আমি
গত চলতি প্রতি উপর নিচে পর্যন্ত দিন বছর মাস সময় হিসেবে মতো কারণে বিষয়ে সম্পর্কে প্রায় শুধু আরও
হতে হলে নিলে দিলে এখনই করতে থাকা থাকে থাকবে দেওয়া নেওয়া গেছে পারে পারেন রয়েছে রয়েছেন দেখা জন টি
কয়েক কয়েকটি নতুন করে বলছেন বলছে জানিয়েছে জানায় অন্তত মোট ধরে দিকে কাছে কাছ চলছে হলেও যায় যাবে
তাঁরা তাঁর তাঁদের তিনি এমন এতে এসব সেখানে এখানে কেউ কিছু অনেকে প্রথম পর্যায়ে বেশি কম প্রয়োজন
there these those into about after before more most other such only over under while during per
the a an and or of to in on for with by from at as is are was were be been this that it its
said says will would has have had not but also than which who their they he she his her
"""
STOPWORDS = {term(w) for w in STOPWORDS_RAW.split()}
