"""Measured hours without power from Svitlobot sensors (https://svitlobot.in.ua).

Each sensor posts "Світло зникло" / "Світло з'явилося" to its public Telegram channel. We pick the most-followed
sensors in each oblast (by the city in the address), read their channels from t.me/s/<channel>, and count hours
without power per Kyiv day. Only full days between a sensor's first and last event are counted.
Usage: python3 -I svitlobot.py <out_dir> [since=2026-11-01] [per_oblast=8] [previous svitlobot_events.json]
Writes <out_dir>/svitlobot_events.json ({rows: [{channel, oblast, address, at, power}], meta}, kept and extended run
to run when passed back as the previous file) and
<out_dir>/svitlobot_daily.json ({rows: [{date, oblast, sensors, off_h_median, off_h_mean}], meta}).
"""
import sys, os, re, json, time, html, urllib.request, datetime as dt, statistics
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

class _Kyiv(dt.tzinfo):
    """EET/EEST rule, used only where the system has no tz database (Windows without the tzdata package)."""
    def utcoffset(self, d):
        return dt.timedelta(hours=2) + self.dst(d)

    def dst(self, d):
        if d is None:
            return dt.timedelta(0)
        y = d.year
        last_sun = lambda m: max(dt.datetime(y, m, day) for day in range(25, 32) if dt.datetime(y, m, day).weekday() == 6)
        start, end = last_sun(3).replace(hour=3), last_sun(10).replace(hour=4)
        naive = d.replace(tzinfo=None)
        return dt.timedelta(hours=1) if start <= naive < end else dt.timedelta(0)

    def tzname(self, d):
        return "EEST" if self.dst(d) else "EET"

    def fromutc(self, d):
        n = d.replace(tzinfo=None) + dt.timedelta(hours=2)
        return (n + self.dst(n)).replace(tzinfo=self)


try:
    KYIV = ZoneInfo("Europe/Kyiv")
except Exception:  # noqa: BLE001
    KYIV = _Kyiv()
CITY = {
    "Київ": "м. Київ", "Бровари": "Київська", "Бориспіль": "Київська", "Ірпінь": "Київська", "Буча": "Київська",
    "Біла Церква": "Київська", "Вишневе": "Київська", "Обухів": "Київська", "Фастів": "Київська", "Вишгород": "Київська",
    "Боярка": "Київська", "Васильків": "Київська", "Дніпро": "Дніпропетровська", "Кривий Ріг": "Дніпропетровська",
    "Кам'янське": "Дніпропетровська", "Павлоград": "Дніпропетровська", "Нікополь": "Дніпропетровська",
    "Харків": "Харківська", "Одеса": "Одеська", "Львів": "Львівська", "Запоріжжя": "Запорізька", "Вінниця": "Вінницька",
    "Житомир": "Житомирська", "Черкаси": "Черкаська", "Чернігів": "Чернігівська", "Суми": "Сумська",
    "Полтава": "Полтавська", "Кременчук": "Полтавська", "Миколаїв": "Миколаївська", "Херсон": "Херсонська",
    "Хмельницький": "Хмельницька", "Кам'янець-Подільський": "Хмельницька", "Рівне": "Рівненська", "Луцьк": "Волинська",
    "Ковель": "Волинська", "Тернопіль": "Тернопільська", "Івано-Франківськ": "Івано-Франківська", "Калуш": "Івано-Франківська",
    "Ужгород": "Закарпатська", "Мукачево": "Закарпатська", "Чернівці": "Чернівецька", "Кропивницький": "Кіровоградська",
    "Краматорськ": "Донецька", "Слов'янськ": "Донецька",
}


def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            time.sleep(2 * (i + 1))
    return ""


def channel_events(ch, since):
    ev, before = {}, None
    while True:
        page = get(f"https://t.me/s/{ch}" + (f"?before={before}" if before else ""))
        ids = []
        for m in re.finditer(r'data-post="[^/"]+/(\d+)"(.*?)(?=data-post="|\Z)', page, re.S):
            mid, body = int(m.group(1)), m.group(2)
            ids.append(mid)
            t = re.search(r'<time datetime="([^"]+)"', body)
            x = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', body, re.S)
            if not t or not x:
                continue
            txt = html.unescape(re.sub(r"<[^>]+>", " ", x.group(1)))
            if re.search(r"Світло\s+зникло", txt):
                ev[mid] = (t.group(1), 0)
            elif re.search(r"Світло\s+з.явилося", txt):
                ev[mid] = (t.group(1), 1)
        if not ids or min(ids) <= 1:
            break
        if before is not None and min(ids) >= before:
            break
        before = min(ids)
        first = page.find('<time datetime="')
        if first >= 0 and page[first + 16:first + 26] < since:
            break
        time.sleep(0.4)
    return [ev[k] for k in sorted(ev) if ev[k][0][:10] >= since]


def daily_off(events):
    """hours off per full Kyiv day between first and last event"""
    pts = sorted((dt.datetime.fromisoformat(t).astimezone(KYIV), s) for t, s in events)
    out = {}
    if len(pts) < 2:
        return out
    d0 = pts[0][0].date() + dt.timedelta(days=1)
    d1 = pts[-1][0].date() - dt.timedelta(days=1)
    for i in range(len(pts) - 1):
        a, sa = pts[i]
        b = pts[i + 1][0]
        if sa != 0:
            continue
        t = a
        while t < b:
            nxt = min(b, dt.datetime.combine(t.date() + dt.timedelta(days=1), dt.time(0), KYIV))
            if d0 <= t.date() <= d1:
                out[t.date().isoformat()] = out.get(t.date().isoformat(), 0) + (nxt - t).total_seconds() / 3600
            t = nxt
    d = d0
    while d <= d1:
        out.setdefault(d.isoformat(), 0.0)
        d += dt.timedelta(days=1)
    return out


def main(out, since="2026-11-01", per=8, prev=None):
    lst = get("https://api.svitlobot.in.ua/website/getChannels")
    by = {}
    for ln in lst.splitlines():
        f = ln.split(";&;")
        if len(f) < 5:
            continue
        city = f[2].split("->")[0].strip()
        ob = CITY.get(city)
        if ob:
            by.setdefault(ob, []).append((int(f[4]) if f[4].strip().isdigit() else 0, f[3].strip(), f[2].strip()))
    picks = [(ob, ch, addr) for ob, l in by.items() for _, ch, addr in sorted(l, reverse=True)[:per]]
    old = {}
    if prev and os.path.exists(prev):
        pj = json.load(open(prev))
        if isinstance(pj, dict) and "rows" in pj:  # rows format written by this script
            for r in pj["rows"]:
                old.setdefault(r["channel"], {"oblast": r["oblast"], "address": r["address"], "events": []})["events"].append((r["at"], r["power"]))
        else:
            old = pj
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda p: (p, channel_events(p[1], since)), picks))
    store = old
    for (ob, ch, addr), evs in res:
        e = store.setdefault(ch, {"oblast": ob, "address": addr, "events": []})
        seen = {tuple(x) for x in e["events"]}
        e["events"] = sorted(seen | {tuple(x) for x in evs})
    ev_rows = [{"channel": ch, "oblast": v["oblast"], "address": v["address"], "at": t, "power": s}
               for ch, v in store.items() for t, s in v["events"]]
    per_day = {}
    for ch, e in store.items():
        for d, h in daily_off(e["events"]).items():
            per_day.setdefault((d, e["oblast"]), []).append(min(24, h))
    rows = [{"date": d, "oblast": ob, "sensors": len(v), "off_h_median": round(statistics.median(v), 2),
             "off_h_mean": round(sum(v) / len(v), 2)} for (d, ob), v in sorted(per_day.items()) if len(v) >= 3]
    here = os.path.dirname(os.path.abspath(__file__))
    meta = [{"label": "Джерело", "value": "Датчики Світлобота (https://svitlobot.in.ua/): кожен публікує в Telegram «Світло зникло / з'явилося». Беремо до " + str(per) + " найпопулярніших датчиків на область, рахуємо години без світла за кожну повну добу; область — медіана по датчиках (не менше 3). Датчик показує одну адресу, а не всю область; без світла датчик також «зникає», якщо пропав інтернет."},
            {"label": "svitlobot.py", "value": open(os.path.join(here, "svitlobot.py")).read(), "type": "code", "lang": "python"}]
    json.dump({"rows": rows, "meta": meta}, open(os.path.join(out, "svitlobot_daily.json"), "w"), ensure_ascii=False)
    ev_meta = [{"label": "Джерело", "value": "Події «Світло зникло / з'явилося» датчиків Світлобота (https://svitlobot.in.ua/) з їхніх публічних Telegram-каналів. power: 1 — світло з'явилося, 0 — зникло; at — час допису (UTC)."}, meta[1]]
    json.dump({"rows": ev_rows, "meta": ev_meta}, open(os.path.join(out, "svitlobot_events.json"), "w"), ensure_ascii=False)
    print("channels", len(store), "rows", len(rows))


if __name__ == "__main__":
    a = sys.argv[1:]
    main(a[0], a[1] if len(a) > 1 else "2026-11-01", int(a[2]) if len(a) > 2 else 8, a[3] if len(a) > 3 else None)
