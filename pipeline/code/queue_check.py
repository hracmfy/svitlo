"""Official list of outage queues (черги/підчерги) that exist today, read from DTEK shutdown pages.

Each DTEK page embeds `DisconSchedule.fact = {...}` with today's (and tomorrow's) schedule for every
queue that actually exists, e.g. GPV1.1 ... GPV18.1. Aggregators sometimes keep showing queues that the
grid operator no longer uses (e.g. Dnipro 1.2/2.2/... after 26.11.2026), all "power on" — those would
pull the estimate down. sched_history.py drops such queues (only when they have zero hours off that day).

Usage: python3 -I queue_check.py <out valid_queues.json>
Writes {oblast: {"queues": ["1.1", ...] or null, "checked_at": ISO UTC, "date": "YYYY-MM-DD", "source": url,
                 "hours": {"h": mean hours off today over the operator's queues, "n", "date", "update", "source"}}}.
Sources: YASNO API (Kyiv, Dnipro), TOE/LOE APIs, ROE/HOE/ZOE/Chernivtsi pages, DTEK pages; hours from
community mirrors of the operators' schedules on GitHub (OE_OUTAGE_DATA, gpv-voe-vinnytsia, outage-data-ua).
A page that cannot be read (bot protection, network) is skipped and reported; nothing else is touched.
"""
import sys, json, re, datetime, urllib.request

PAGES = {
    "Дніпропетровська": "https://www.dtek-dnem.com.ua/ua/shutdowns",
    "Одеська": "https://www.dtek-oem.com.ua/ua/shutdowns",
    "Київська": "https://www.dtek-krem.com.ua/ua/shutdowns",
    "м. Київ": "https://www.dtek-kem.com.ua/ua/shutdowns",
}
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "uk"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def groups(html):
    m = re.search(r"DisconSchedule\.fact\s*=\s*(\{.*?\})\s*</script>", html, re.S)
    if not m:
        return None, None
    fact = json.loads(m.group(1).rstrip(";"))
    data = fact.get("data") or {}
    if not data:
        return None, None
    ts = str(fact.get("today") or min(data, key=int))
    day = data.get(ts) or data[min(data, key=int)]
    date = datetime.datetime.fromtimestamp(int(ts), datetime.timezone(datetime.timedelta(hours=2))).date().isoformat()
    qs = set()
    for k in day:
        mm = re.fullmatch(r"GPV(\d+)\.(\d+)", k)
        if mm and int(mm.group(1)) < 1000:  # 1000+ are other operators' lists (e.g. ЦЕК) on the same page
            qs.add(f"{int(mm.group(1))}.{mm.group(2)}")
    return sorted(qs, key=lambda q: [int(x) for x in q.split(".")]), date


def qsort(qs):
    return sorted(set(qs), key=lambda q: [int(x) for x in q.split(".")])


def kyiv_today():
    # EET/EEST without a tz database: last Sunday of March 01:00 UTC .. last Sunday of October 01:00 UTC
    now = datetime.datetime.now(datetime.timezone.utc)
    ls = lambda m: max(datetime.datetime(now.year, m, d, 1, tzinfo=datetime.timezone.utc) for d in range(25, 32)
                       if datetime.date(now.year, m, d).weekday() == 6)
    return (now + datetime.timedelta(hours=3 if ls(3) <= now < ls(10) else 2)).date().isoformat()


# --- official sources other than DTEK pages (found 09.12.2026; each returns the operator's own queue list) ---
def yasno(region, dso):
    def f():
        url = f"https://app.yasno.ua/api/blackout-service/public/shutdowns/regions/{region}/dsos/{dso}/planned-outages"
        d = json.loads(fetch(url))
        qs = [k for k in d if re.fullmatch(r"\d+\.\d+", k)]
        return qsort(qs), url
    return f


def toe():  # Ternopil: list of subqueues the operator assigns to buildings
    url = "https://api-poweron.toe.com.ua/api/pw-accounts/building-groups"
    d = json.loads(fetch(url))
    qs = [re.match(r"\d+\.\d+", g.get("chergGpv", "")) for g in d.get("buildingGroups", [])]
    return qsort(m.group(0) for m in qs if m), "https://poweron.toe.com.ua/"


def loe():  # Lviv: "Група 1.1. Електроенергії немає з ..."
    url = "https://api.loe.lviv.ua/api/menus?page=1&type=photo-grafic"
    text = json.dumps(json.loads(fetch(url)), ensure_ascii=False)  # the API escapes Cyrillic as \\uXXXX
    return qsort(re.findall(r"Груп[аи]\s+(\d+\.\d+)", text)), "https://poweron.loe.lviv.ua/"


def page_regex(url, pattern):
    def f():
        return qsort(re.findall(pattern, fetch(url))), url
    return f


def cv():  # Chernivtsi uses its own groups 1..12 (the archive lists them the same way)
    url = "https://oblenergo.cv.ua/shutdowns/"
    return qsort(re.findall(r'id="grp\d+"[^>]*>\s*Група\s*<b>\s*(\d{1,2})\s*</b>', fetch(url))), url


SOURCES = [
    ("Дніпропетровська", yasno(3, 301)),
    ("м. Київ", yasno(25, 902)),
    ("Тернопільська", toe),
    ("Львівська", loe),
    ("Рівненська", page_regex("https://www.roe.vsei.ua/disconnections", r"\b([1-6]\.[12])\b")),
    ("Хмельницька", page_regex("https://hoe.com.ua/page/pogodinni-vidkljuchennja", r"Підчерга\s+([1-6]\.[12])")),
    ("Запорізька", page_regex("https://www.zoe.com.ua/%D0%B3%D1%80%D0%B0%D1%84%D1%96%D0%BA%D0%B8-%D0%BF%D0%BE%D0%B3%D0%BE%D0%B4%D0%B8%D0%BD%D0%BD%D0%B8%D1%85-%D1%81%D1%82%D0%B0%D0%B1%D1%96%D0%BB%D1%96%D0%B7%D0%B0%D1%86%D1%96%D0%B9%D0%BD%D0%B8%D1%85/",
                              r"(?m)^\s*(?:<[^>]+>\s*)*([1-6]\.[12])\s*:")),
    ("Чернівецька", cv),
]


# --- today's hours per queue as published by the operators, collected by community scrapers on GitHub
# (same DisconSchedule format as the DTEK pages). Used only to compare hours, never to decide which queues exist:
# these files may always carry a fixed set of keys.
RAW = "https://raw.githubusercontent.com/"
HOURS = {
    "Черкаська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Cherkasyoblenergo.json",
    "Чернігівська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Chernihivoblenergo.json",
    "Харківська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Kharkivoblenerho.json",
    "Хмельницька": "yaroslav2901/OE_OUTAGE_DATA/main/data/Khmelnytskoblenerho.json",
    "Львівська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Lvivoblenerho.json",
    "Полтавська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Poltavaoblenergo.json",
    "Івано-Франківська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Prykarpattiaoblenerho.json",
    "Рівненська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Rivneoblenergo.json",
    "Тернопільська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Ternopiloblenerho.json",
    "Закарпатська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Zakarpattiaoblenerho.json",
    "Запорізька": "yaroslav2901/OE_OUTAGE_DATA/main/data/Zaporizhzhiaoblenergo.json",
    "Житомирська": "yaroslav2901/OE_OUTAGE_DATA/main/data/Zhytomyroblenergo.json",
    "Вінницька": "vn-progr/gpv-voe-vinnytsia/main/data/Vinnytsiaoblenerho.json",
    "м. Київ": "uapowerguardkit/outage-data-ua/main/data/kyiv.json",
    "Київська": "uapowerguardkit/outage-data-ua/main/data/kyiv-region.json",
    "Дніпропетровська": "uapowerguardkit/outage-data-ua/main/data/dnipro.json",
    "Одеська": "uapowerguardkit/outage-data-ua/main/data/odesa.json",
}
HW = {"yes": 0.0, "no": 1.0, "first": 0.5, "second": 0.5, "mfirst": 0.5, "msecond": 0.5, "maybe": 0.5}


def day_hours(path, today):
    d = json.loads(fetch(RAW + path))
    fact = d.get("fact") or d
    data = fact.get("data") or {}
    tz = datetime.timezone(datetime.timedelta(hours=2))
    for ts, groups_ in data.items():
        dd = datetime.datetime.fromtimestamp(int(ts), tz).date().isoformat()
        if dd != today:
            continue
        hs = [sum(HW.get(v, 0) for v in h.values()) for k, h in groups_.items()
              if re.fullmatch(r"GPV\d+\.\d+", k) and int(k[3:].split(".")[0]) < 1000 and isinstance(h, dict)]
        if hs:
            return round(sum(hs) / len(hs), 2), len(hs), str(fact.get("update") or d.get("lastUpdated") or "")
    return None


def main(out):
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    today = kyiv_today()
    res = {}
    for oblast, fn in SOURCES:
        try:
            qs, url = fn()
        except Exception as e:  # noqa: BLE001 - report and continue
            print(f"{oblast}: недоступно ({type(e).__name__} {getattr(e, 'code', '')})")
            continue
        if len(qs) < 4:  # too few to be a real list: page layout changed
            print(f"{oblast}: перелік черг не знайдено")
            continue
        res[oblast] = {"queues": qs, "checked_at": now, "date": today, "source": url}
        print(f"{oblast}: {len(qs)} черг: {', '.join(qs)}")
    for oblast, url in PAGES.items():  # DTEK pages (often blocked); only where nothing else was read
        if oblast in res:
            continue
        try:
            qs, date = groups(fetch(url))
        except Exception as e:  # noqa: BLE001 - report and continue
            print(f"{oblast}: ДТЕК недоступно ({type(e).__name__} {getattr(e, 'code', '')})")
            continue
        if not qs:
            print(f"{oblast}: ДТЕК — графік на сторінці не знайдено (можливо, захист від ботів)")
            continue
        res[oblast] = {"queues": qs, "checked_at": now, "date": date, "source": url}
        print(f"{oblast}: {len(qs)} черг на {date}: {', '.join(qs)}")
    for oblast, path in HOURS.items():
        try:
            got = day_hours(path, today)
        except Exception as e:  # noqa: BLE001
            print(f"{oblast}: години обленерго недоступні ({type(e).__name__})")
            continue
        if not got:
            print(f"{oblast}: у даних обленерго немає графіка на {today}")
            continue
        h, n, upd = got
        e = res.setdefault(oblast, {"queues": None, "checked_at": now, "date": today, "source": ""})
        e["hours"] = {"h": h, "n": n, "date": today, "update": upd,
                      "source": "https://github.com/" + "/".join(path.split("/")[:2])}
        print(f"{oblast}: за обленерго {h} год на {today} ({n} черг, оновлено {upd})")
    json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1])
