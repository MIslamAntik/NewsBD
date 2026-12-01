"""নমুনা ডেটা: প্লাটফর্মটা আসল খবর আসার আগেই চালিয়ে দেখার জন্য।

ভুল তথ্য ছড়ানো এড়াতে নমুনা খবরে সোর্স, ব্যক্তি ও রাজনৈতিক দল সবই কাল্পনিক
এবং "নমুনা" হিসেবে চিহ্নিত। জেলা ও ইস্যুগুলো আসল, যাতে ম্যাপ ও ফিল্টার
বাস্তবের মতো দেখায়। সব নমুনা ডেটা `python -m newsbd demo --clear` দিয়ে মুছে ফেলা যায়।
"""
from __future__ import annotations

import json
import math
import random
from datetime import date, datetime, timedelta

from . import kb
from .pipeline import BD_TZ, Ingestor, RawArticle

DEMO_SOURCES = [
    ("demo-dainik", "দৈনিক নমুনা বার্তা", "Dainik Sample Barta", "bn", "print_online"),
    ("demo-protidin", "নমুনা প্রতিদিন", "Sample Protidin", "bn", "print_online"),
    ("demo-online", "নমুনা নিউজ২৪", "Sample News24", "bn", "online"),
    ("demo-tv", "নমুনা টিভি", "Sample TV", "bn", "tv"),
    ("demo-regional", "নমুনা আঞ্চলিক কণ্ঠ", "Sample Regional Voice", "bn", "regional"),
    ("demo-times", "দ্য স্যাম্পল টাইমস", "The Sample Times", "en", "print_online"),
    ("demo-tribune", "স্যাম্পল ট্রিবিউন", "Sample Tribune", "en", "online"),
]

DEMO_PARTIES = [
    ("demo-nud", "নাগরিক উন্নয়ন দল (নমুনা)", "Nagorik Unnayan Dal (sample)", ["নাগরিক উন্নয়ন দল", "নাউদ", "Nagorik Unnayan Dal", "NUD"]),
    ("demo-jpp", "জনতা প্রগতি পার্টি (নমুনা)", "Janata Progoti Party (sample)", ["জনতা প্রগতি পার্টি", "জপ্রপা", "Janata Progoti Party", "JPP"]),
    ("demo-gmj", "গণমুক্তি জোট (নমুনা)", "Gonomukti Jot (sample)", ["গণমুক্তি জোট", "Gonomukti Jot"]),
]
DEMO_PERSONS = [
    ("demo-arif", "আরিফুজ্জামান তালুকদার", "Arifuzzaman Talukdar", "demo-nud", ["আরিফুজ্জামান তালুকদার", "Arifuzzaman Talukdar"]),
    ("demo-nasrin", "নাসরিন জাহান চৌধুরী", "Nasrin Jahan Chowdhury", "demo-jpp", ["নাসরিন জাহান চৌধুরী", "Nasrin Jahan Chowdhury"]),
    ("demo-kamrul", "কামরুল ইসলাম ভূঁইয়া", "Kamrul Islam Bhuiyan", "demo-gmj", ["কামরুল ইসলাম ভূঁইয়া", "Kamrul Islam Bhuiyan"]),
    ("demo-tanvir", "তানভীর মাহমুদ সিদ্দিকী", "Tanvir Mahmud Siddiqui", "demo-nud", ["তানভীর মাহমুদ সিদ্দিকী", "Tanvir Mahmud Siddiqui"]),
    ("demo-shirin", "শিরিন আক্তার মোল্লা", "Shirin Akter Molla", "demo-jpp", ["শিরিন আক্তার মোল্লা", "Shirin Akter Molla"]),
]
PARTY_SHORT = {"demo-nud": "নাগরিক উন্নয়ন দল", "demo-jpp": "জনতা প্রগতি পার্টি", "demo-gmj": "গণমুক্তি জোট"}
PARTY_EN = {"demo-nud": "Nagorik Unnayan Dal", "demo-jpp": "Janata Progoti Party", "demo-gmj": "Gonomukti Jot"}
BN_D = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

# (থিম, ভাষা, শিরোনাম, মূল লেখা)। {d}=জেলা, {n}=সংখ্যা, {p}=ব্যক্তি, {party}=দল, {seat}=আসন
TEMPLATES = [
    ("dengue", "bn", "{d}ে ডেঙ্গুতে আরও {n} জনের মৃত্যু, হাসপাতালে রোগীর চাপ",
     "{d} জেলায় গত ২৪ ঘণ্টায় ডেঙ্গু আক্রান্ত হয়ে আরও {n} জনের মৃত্যু হয়েছে। স্বাস্থ্য অধিদপ্তর জানিয়েছে, হাসপাতালে নতুন করে ভর্তি হয়েছেন কয়েকশ রোগী। চিকিৎসকেরা বলছেন, এডিস মশার বিস্তার রোধে এখনই কার্যকর উদ্যোগ না নিলে পরিস্থিতির আরও অবনতি হতে পারে। স্থানীয় বাসিন্দারা মশা নিধন কার্যক্রম নিয়ে ক্ষোভ প্রকাশ করেছেন।"),
    ("dengue", "en", "Dengue claims {n} more lives in {de} as hospitals struggle",
     "Dengue killed {n} more people in {de} in the past 24 hours, according to the DGHS. Hospitals reported a surge in patients and doctors warned of a worsening crisis unless aedes mosquito control is stepped up. Residents expressed concern over the lack of regular spraying."),
    ("prices", "bn", "বাজারে চাল-পেঁয়াজের দাম আবার বাড়ল, ভোগান্তিতে {d}ের মানুষ",
     "{d}ের বাজারে চাল, পেঁয়াজ ও ডিমের দাম গত সপ্তাহের তুলনায় কেজিতে {n} টাকা পর্যন্ত বেড়েছে। নিম্ন আয়ের মানুষ সবচেয়ে বেশি দুর্ভোগে পড়েছেন। ব্যবসায়ীরা সরবরাহ সংকটকে দায়ী করছেন। মূল্যস্ফীতি নিয়ন্ত্রণে বাজার তদারকি জোরদারের দাবি জানিয়েছেন ক্রেতারা।"),
    ("prices", "bn", "দ্রব্যমূল্য নিয়ন্ত্রণে সরকারের নতুন উদ্যোগ, কিছুটা স্বস্তি",
     "দ্রব্যমূল্য নিয়ন্ত্রণে খোলাবাজারে ন্যায্যমূল্যে পণ্য বিক্রির কার্যক্রম শুরু হয়েছে। {d}সহ বিভিন্ন জেলায় {n}টি কেন্দ্রে এই কার্যক্রম চলবে। ক্রেতারা বলছেন, এতে কিছুটা স্বস্তি মিলেছে। অর্থনীতিবিদরা মনে করেন, সরবরাহ ব্যবস্থার উন্নয়ন ছাড়া স্থায়ী সমাধান সম্ভব নয়।"),
    ("prices", "en", "Commodity prices rise again, inflation pressure mounts",
     "Prices of rice, onion and eggs rose by up to Tk {n} per kg in {de} markets this week. Low-income families face mounting pressure as inflation remains high. Traders blamed supply disruptions, while consumers demanded tighter market monitoring."),
    ("energy", "bn", "তীব্র গরমে লোডশেডিং, {d}ে দিনে {n} ঘণ্টা বিদ্যুৎ থাকছে না",
     "তীব্র গরমের মধ্যে {d}ে দিনে গড়ে {n} ঘণ্টা লোডশেডিং হচ্ছে। গ্যাস সংকটের কারণে বিদ্যুৎ উৎপাদন কমে যাওয়ায় এই পরিস্থিতি তৈরি হয়েছে বলে জানিয়েছে বিতরণ সংস্থা। কৃষক ও ক্ষুদ্র ব্যবসায়ীরা ক্ষতির মুখে পড়েছেন।"),
    ("energy", "en", "Load-shedding worsens in {de} amid gas shortage",
     "Residents of {de} are facing up to {n} hours of load-shedding a day as a gas shortage cuts power generation. Small businesses and farmers reported losses, and the power division said LNG imports would ease the crisis within weeks."),
    ("road-accident", "bn", "{d}ে সড়ক দুর্ঘটনায় নিহত {n}, আহত অনেকে",
     "{d}ের মহাসড়কে বাস ও ট্রাকের মুখোমুখি সংঘর্ষে {n} জন নিহত হয়েছেন। আহত অনেককে স্থানীয় হাসপাতালে ভর্তি করা হয়েছে। পুলিশ জানিয়েছে, বেপরোয়া গতির কারণে দুর্ঘটনাটি ঘটেছে। নিহতদের পরিবারে শোকের মাতম চলছে।"),
    ("climate", "bn", "{d}ে বন্যা পরিস্থিতির অবনতি, পানিবন্দী হাজারো মানুষ",
     "উজানের ঢল ও টানা বৃষ্টিতে {d}ের নিম্নাঞ্চল প্লাবিত হয়েছে। প্রায় {n} হাজার মানুষ পানিবন্দী হয়ে পড়েছেন। ফসলের ব্যাপক ক্ষতি হয়েছে, অনেক এলাকায় নদীভাঙন দেখা দিয়েছে। স্থানীয় প্রশাসন আশ্রয়কেন্দ্র খুলেছে এবং ত্রাণ বিতরণ শুরু করেছে।"),
    ("climate", "en", "Floods leave thousands stranded in {de}",
     "Flash floods and heavy rain have inundated low-lying areas of {de}, leaving about {n} thousand people stranded. Crops were damaged and river erosion was reported in several unions. The local administration opened shelters and began relief distribution."),
    ("election", "bn", "{seat} আসনে মনোনয়ন নিয়ে {party}-এ উত্তাপ",
     "আসন্ন জাতীয় সংসদ নির্বাচনকে সামনে রেখে {seat} আসনে মনোনয়ন নিয়ে {party}-এর তৃণমূলে উত্তাপ ছড়িয়েছে। অন্তত {n} জন প্রার্থী মনোনয়ন চাইছেন। দলের কেন্দ্রীয় নেতা {p} বলেন, “যোগ্য ও জনপ্রিয় প্রার্থীকেই মনোনয়ন দেওয়া হবে।” স্থানীয় ভোটাররা উন্নয়ন ও নিরাপত্তাকে প্রধান ইস্যু হিসেবে দেখছেন।"),
    ("election", "bn", "অবাধ ও সুষ্ঠু নির্বাচনের দাবিতে {party}-এর সমাবেশ",
     "অবাধ, সুষ্ঠু ও অংশগ্রহণমূলক নির্বাচনের দাবিতে {d}ে সমাবেশ করেছে {party}। সমাবেশে প্রধান অতিথির বক্তব্যে {p} বলেন, “ভোটারদের আস্থা ফেরাতে নির্বাচন কমিশনকে নিরপেক্ষ ভূমিকা রাখতে হবে।” সমাবেশে কয়েক হাজার নেতাকর্মী অংশ নেন।"),
    ("election", "bn", "নির্বাচন কমিশনের প্রস্তুতি: {n} লাখ নতুন ভোটার তালিকাভুক্ত",
     "নির্বাচন কমিশন জানিয়েছে, হালনাগাদ ভোটার তালিকায় {n} লাখ নতুন ভোটার যুক্ত হয়েছেন। ব্যালট ও নির্বাচনী সরঞ্জাম বিতরণের প্রস্তুতি চলছে। {d}সহ সব জেলায় প্রশিক্ষণ কার্যক্রম শুরু হয়েছে। কমিশন আশা করছে, নির্বাচন শান্তিপূর্ণ ও উৎসবমুখর হবে।"),
    ("election", "en", "{partyen} unveils manifesto ahead of polls",
     "{partyen} unveiled its election manifesto on Saturday, pledging job creation, price stability and governance reform. Party leader {pen} said the manifesto was prepared after consultations in {n} districts. Analysts said the pledges on reform could resonate with young voters."),
    ("political-violence", "bn", "{d}ে {party} ও প্রতিপক্ষের সংঘর্ষে আহত {n}",
     "{d}ে {party}-এর কর্মসূচিকে কেন্দ্র করে দুই পক্ষের সংঘর্ষে অন্তত {n} জন আহত হয়েছেন। এ সময় কয়েকটি দোকানে ভাঙচুর ও অগ্নিসংযোগ করা হয়। পুলিশ পরিস্থিতি নিয়ন্ত্রণে আনে এবং কয়েকজনকে গ্রেপ্তার করে। ঘটনার নিন্দা জানিয়ে {p} বলেন, “সহিংসতার রাজনীতি কারও কাম্য নয়।”"),
    ("protest", "bn", "দাবি আদায়ে {d}ে শিক্ষার্থীদের বিক্ষোভ ও সড়ক অবরোধ",
     "বিভিন্ন দাবিতে {d}ে বিক্ষোভ করেছেন শিক্ষার্থীরা। প্রায় {n} ঘণ্টা সড়ক অবরোধের কারণে যান চলাচল বন্ধ থাকে, ভোগান্তিতে পড়েন যাত্রীরা। পরে প্রশাসনের আশ্বাসে তাঁরা অবরোধ তুলে নেন।"),
    ("rmg", "bn", "বকেয়া বেতনের দাবিতে পোশাকশ্রমিকদের বিক্ষোভ",
     "বকেয়া বেতন ও ভাতার দাবিতে {d}ের একটি পোশাক কারখানার {n}শ শ্রমিক বিক্ষোভ করেছেন। বিজিএমইএ জানিয়েছে, দ্রুত সমস্যার সমাধান করা হবে। শ্রমিকনেতারা বলছেন, পোশাক শিল্পে অস্থিরতা রপ্তানিতে প্রভাব ফেলতে পারে।"),
    ("rmg", "en", "RMG exports grow {n} percent despite challenges",
     "Bangladesh's garment exports grew {n} percent year-on-year, according to BGMEA. Factory owners credited new orders from Europe, while warning that energy shortages and wage unrest remain risks to the RMG sector's growth."),
    ("economy", "bn", "রেমিট্যান্সে রেকর্ড, রিজার্ভে স্বস্তি",
     "চলতি মাসে প্রবাসী আয় বা রেমিট্যান্স এসেছে প্রায় {n}০০ কোটি ডলার, যা একটি রেকর্ড। বাংলাদেশ ব্যাংক জানিয়েছে, এতে বৈদেশিক মুদ্রার রিজার্ভে স্বস্তি ফিরেছে। অর্থনীতিবিদরা এই প্রবৃদ্ধিকে ইতিবাচক হিসেবে দেখছেন।"),
    ("economy", "bn", "বাজেটে কৃষি ও সামাজিক নিরাপত্তায় বরাদ্দ বাড়ল",
     "নতুন অর্থবছরের বাজেটে কৃষি ও সামাজিক নিরাপত্তা খাতে বরাদ্দ {n} শতাংশ বাড়ানো হয়েছে। সংসদে বাজেট উপস্থাপনের পর বিভিন্ন মহল একে স্বাগত জানিয়েছে, তবে মূল্যস্ফীতি নিয়ন্ত্রণে স্পষ্ট দিকনির্দেশনা না থাকায় সমালোচনাও হয়েছে। {p} বলেন, “এই বাজেট সাধারণ মানুষের জন্য স্বস্তির নয়।”"),
    ("corruption", "bn", "{d}ে প্রকল্পের অর্থ আত্মসাতের অভিযোগে দুদকের মামলা",
     "{d}ে একটি উন্নয়ন প্রকল্পের প্রায় {n} কোটি টাকা আত্মসাতের অভিযোগে মামলা করেছে দুর্নীতি দমন কমিশন। অভিযুক্তদের বিরুদ্ধে ঘুষ ও অনিয়মের তথ্যপ্রমাণ পাওয়া গেছে বলে জানিয়েছে দুদক। স্থানীয়রা দ্রুত বিচার দাবি করেছেন।"),
    ("corruption", "en", "ACC files case over Tk {n} crore embezzlement in {de}",
     "The Anti-Corruption Commission filed a case over the alleged embezzlement of Tk {n} crore from a development project in {de}. Investigators said they found evidence of bribery and irregularities. Locals demanded swift trial."),
    ("law-order", "bn", "{d}ে চাঁদাবাজির অভিযোগে {n} জন গ্রেপ্তার",
     "{d}ে ব্যবসায়ীদের কাছ থেকে চাঁদাবাজির অভিযোগে {n} জনকে গ্রেপ্তার করেছে পুলিশ। ব্যবসায়ীরা বলছেন, চাঁদাবাজির কারণে তাঁরা দীর্ঘদিন ধরে আতঙ্কে ছিলেন। পুলিশ জানিয়েছে, অভিযান অব্যাহত থাকবে।"),
    ("education", "bn", "এসএসসির ফল প্রকাশ, পাসের হার {n} শতাংশ",
     "এ বছরের এসএসসি ও সমমান পরীক্ষার ফল প্রকাশিত হয়েছে। গড় পাসের হার {n} শতাংশ। {d} বোর্ডের শিক্ষার্থীরা ভালো ফল করেছে। শিক্ষাবিদরা শিক্ষার মান উন্নয়নে আরও বিনিয়োগের তাগিদ দিয়েছেন।"),
    ("rohingya", "bn", "রোহিঙ্গা প্রত্যাবাসন নিয়ে নতুন আলোচনা, অনিশ্চয়তা কাটেনি",
     "রোহিঙ্গা প্রত্যাবাসন নিয়ে জাতিসংঘ ও সংশ্লিষ্ট দেশগুলোর সঙ্গে নতুন করে আলোচনা হয়েছে। কক্সবাজারের শিবিরগুলোতে বর্তমানে প্রায় {n} লাখ রোহিঙ্গা বসবাস করছেন। প্রত্যাবাসন কবে শুরু হবে, তা নিয়ে অনিশ্চয়তা রয়ে গেছে।"),
    ("agriculture", "bn", "{d}ে আমনের বাম্পার ফলন, খুশি কৃষক",
     "এ বছর {d}ে আমন ধানের বাম্পার ফলন হয়েছে। হেক্টরপ্রতি গড়ে {n} টন ধান পাওয়া যাচ্ছে বলে জানিয়েছে কৃষি বিভাগ। ভালো দাম পাওয়ায় কৃষকেরা খুশি, তবে সারের দাম নিয়ে উদ্বেগ রয়েছে।"),
    ("health", "bn", "{d}ে নতুন হাসপাতাল উদ্বোধন, স্বাস্থ্যসেবায় অগ্রগতি",
     "{d}ে {n} শয্যার একটি নতুন হাসপাতালের উদ্বোধন করা হয়েছে। এতে জেলার মানুষের স্বাস্থ্যসেবায় উল্লেখযোগ্য উন্নয়ন হবে বলে আশা করা হচ্ছে। চিকিৎসক ও নার্স নিয়োগের প্রক্রিয়া চলছে।"),
    ("border", "bn", "{d} সীমান্তে উত্তেজনা, বিজিবির টহল জোরদার",
     "{d} সীমান্তে উত্তেজনার পর বিজিবি টহল জোরদার করেছে। স্থানীয়রা জানিয়েছেন, সীমান্ত এলাকায় আতঙ্ক বিরাজ করছে। দুই দেশের সীমান্তরক্ষী বাহিনীর মধ্যে পতাকা বৈঠকে সমঝোতার চেষ্টা চলছে।"),
    ("governance", "bn", "সংস্কার প্রস্তাব নিয়ে দলগুলোর সঙ্গে সংলাপ, {party} এর ভিন্নমত",
     "রাষ্ট্র সংস্কারের প্রস্তাব নিয়ে রাজনৈতিক দলগুলোর সঙ্গে সংলাপ হয়েছে। সংবিধান সংস্কারের কয়েকটি প্রস্তাবে {party} ভিন্নমত দিয়েছে। দলের পক্ষে {p} বলেন, “জনগণের মতামত ছাড়া মৌলিক সংস্কার টেকসই হবে না।” আলোচনায় {n}টি প্রস্তাবে ঐকমত্য হয়েছে।"),
    ("governance", "en", "Reform talks: parties agree on {n} proposals",
     "Political parties reached consensus on {n} reform proposals at the latest round of talks. {partyen} expressed reservations on constitutional changes, with {pen} saying lasting reform needs public consent."),
    ("minority", "bn", "{d}ে মন্দিরে হামলার ঘটনায় উদ্বেগ, নিরাপত্তা জোরদার",
     "{d}ে একটি মন্দিরে হামলার ঘটনায় সংখ্যালঘু সম্প্রদায়ের মধ্যে উদ্বেগ দেখা দিয়েছে। পুলিশ {n} জনকে গ্রেপ্তার করেছে এবং এলাকায় নিরাপত্তা জোরদার করা হয়েছে। বিভিন্ন সংগঠন ঘটনার নিন্দা জানিয়েছে।"),
    ("migration", "bn", "মালয়েশিয়ায় শ্রমবাজার খুলছে, যাবেন {n} হাজার কর্মী",
     "দীর্ঘ অপেক্ষার পর মালয়েশিয়ার শ্রমবাজার খুলছে। প্রথম ধাপে প্রায় {n} হাজার কর্মী যাওয়ার সুযোগ পাবেন। প্রবাসী কল্যাণ মন্ত্রণালয় জানিয়েছে, অভিবাসন ব্যয় কমাতে নতুন উদ্যোগ নেওয়া হয়েছে।"),
]

# প্রতিটি থিমের মৌসুমি ওজন: মাস -> গুণক
SEASON = {
    "dengue": {7: 2.5, 8: 4, 9: 5, 10: 4, 11: 2},
    "climate": {6: 3, 7: 4, 8: 3, 5: 1.5},
    "energy": {4: 3, 5: 3.5, 6: 2.5, 9: 1.5},
    "prices": {3: 2.5, 2: 1.8, 6: 1.5},
    "education": {5: 2, 7: 1.5},
    "economy": {6: 2.5},
}


def _election_weight(d: date) -> float:
    """ত্রয়োদশ সংসদ নির্বাচন (২০২৬-০২-১২) ঘিরে নির্বাচনী খবরের ঢেউ।"""
    peak = date(2026, 2, 12)
    days = (d - peak).days
    if days < -120 or days > 20:
        return 0.6
    if days <= 0:
        return 1 + 9 * math.exp(days / 25)
    return 1 + 9 * math.exp(-days / 4)


def _theme_weight(theme: str, d: date) -> float:
    w = SEASON.get(theme, {}).get(d.month, 1.0)
    if theme in ("election", "political-violence"):
        w *= _election_weight(d)
    return w


_VOWEL_END = tuple("ািীুূেৈোৌঅআইঈউঊএঐওঔ")


def _locative(name: str) -> str:
    """ঢাকা -> ঢাকায়, গাজীপুর -> গাজীপুরে"""
    return name + ("য়" if name.endswith(_VOWEL_END) else "ে")


def _genitive(name: str) -> str:
    """ঢাকা -> ঢাকার, গাজীপুর -> গাজীপুরের"""
    return name + ("র" if name.endswith(_VOWEL_END) else "ের")


def _fix(t: str) -> str:
    return t.replace("{d}ের", "{dg}").replace("{d}ে", "{dl}")


def _setup(conn) -> None:
    for sid, bn, en, lang, typ in DEMO_SOURCES:
        conn.execute("INSERT OR IGNORE INTO sources(id, name_bn, name_en, url, lang, type, is_demo) "
                     "VALUES (?,?,?,?,?,?,1)", (sid, bn, en, f"https://example.org/{sid}", lang, typ))
    for pid, bn, en, aliases in DEMO_PARTIES:
        conn.execute("INSERT OR IGNORE INTO entities(id, type, name_bn, name_en, aliases, meta, is_demo) "
                     "VALUES (?,?,?,?,?,?,1)",
                     (f"party:{pid}", "party", bn, en, json.dumps(aliases, ensure_ascii=False),
                      json.dumps({"demo": True}, ensure_ascii=False)))
    for pid, bn, en, party, aliases in DEMO_PERSONS:
        conn.execute("INSERT OR IGNORE INTO entities(id, type, name_bn, name_en, aliases, meta, is_demo) "
                     "VALUES (?,?,?,?,?,?,1)",
                     (f"person:{pid}", "person", bn, en, json.dumps(aliases, ensure_ascii=False),
                      json.dumps({"party": party, "demo": True}, ensure_ascii=False)))
    conn.commit()


def generate(conn, days: int = 730, per_day: int = 22, seed: int = 42, end: date | None = None,
             progress=None) -> int:
    rnd = random.Random(seed)
    _setup(conn)
    ing = Ingestor(conn)
    districts = kb.load_json("districts.json")
    # জনসংখ্যা অনুযায়ী মোটামুটি ওজন: বড় শহরগুলোর খবর বেশি
    dweights = [6 if d["id"] == "dhaka" else 3 if d["id"] in ("chattogram", "gazipur", "narayanganj") else
                2 if d["id"] in ("sylhet", "rajshahi", "khulna", "cumilla", "coxsbazar", "mymensingh") else 1
                for d in districts]
    now = datetime.now(BD_TZ)
    end = end or now.date()
    start = end - timedelta(days=days - 1)
    bn_sources = [s for s in DEMO_SOURCES if s[3] == "bn"]
    en_sources = [s for s in DEMO_SOURCES if s[3] == "en"]
    n = 0
    d = start
    while d <= end:
        weights = [_theme_weight(t[0], d) for t in TEMPLATES]
        k = max(4, int(rnd.gauss(per_day, per_day * 0.15)))
        for _ in range(k):
            tpl = rnd.choices(TEMPLATES, weights=weights)[0]
            theme, lang, title_t, body_t = tpl
            dist = rnd.choices(districts, weights=dweights)[0]
            if theme == "rohingya":
                dist = next(x for x in districts if x["id"] == "coxsbazar")
            person = rnd.choice(DEMO_PERSONS)
            party_id = person[3] if rnd.random() < 0.8 else rnd.choice(DEMO_PARTIES)[0]
            num = rnd.randint(2, 40)
            seat_no = rnd.randint(1, 6 if dist["id"] != "dhaka" else 20)
            vals = {
                "dl": _locative(dist["name_bn"]), "dg": _genitive(dist["name_bn"]),
                "d": dist["name_bn"], "de": dist["name_en"], "n": str(num).translate(BN_D) if lang == "bn" else str(num),
                "p": person[1], "pen": person[2], "party": PARTY_SHORT[party_id], "partyen": PARTY_EN[party_id],
                "seat": f"{dist['name_bn']}-{str(seat_no).translate(BN_D)}",
            }
            title = "[নমুনা] " + _fix(title_t).format(**vals)
            body = _fix(body_t).format(**vals) + (" এটি প্লাটফর্ম পরীক্ষার জন্য তৈরি একটি কাল্পনিক নমুনা খবর।"
                                           if lang == "bn" else " This is a fictional sample article for testing.")
            # একই খবর একাধিক সোর্সে (স্টোরি ক্লাস্টার পরীক্ষার জন্য)
            pool = bn_sources if lang == "bn" else en_sources
            copies = rnd.choices([1, 2, 3], weights=[6, 3, 1])[0]
            srcs = rnd.sample(pool, min(copies, len(pool)))
            hour = rnd.randint(6, 23)
            for j, src in enumerate(srcs):
                ts = datetime(d.year, d.month, d.day, hour, rnd.randint(0, 59), tzinfo=BD_TZ) + timedelta(hours=j)
                ts = min(ts, now)
                aid = ing.ingest(RawArticle(source_id=src[0], url=f"https://example.org/{src[0]}/{d.isoformat()}/{n}-{j}",
                                            title=title, body=body, published_at=ts,
                                            category=theme, is_demo=True), commit=False)
                if aid:
                    n += 1
        if d.day == 1:
            conn.commit()
            if progress:
                progress(d, n)
        d += timedelta(days=1)
    conn.commit()
    return n
