"""Turn IODA hourly ping-slash24 into daily 'connectivity-loss hours' per oblast.
loss for an hour = max(0, 1 - value / baseline), baseline = 95th percentile of the previous 14 days.
Daily loss_h = sum of hourly loss (Kyiv calendar day). Usage: ioda_daily.py ioda.json ioda_daily.json  (writes {rows, meta} for the dashboard)"""
import sys, json, datetime as dt
from zoneinfo import ZoneInfo
try:
    KYIV = ZoneInfo("Europe/Kyiv")
except Exception:  # no tz database (Windows without tzdata): EET/EEST rule
    class _Kyiv(dt.tzinfo):
        def dst(self, d):
            if d is None:
                return dt.timedelta(0)
            last_sun = lambda m: max(dt.datetime(d.year, m, x) for x in range(25, 32) if dt.datetime(d.year, m, x).weekday() == 6)
            n = d.replace(tzinfo=None)
            return dt.timedelta(hours=1) if last_sun(3).replace(hour=3) <= n < last_sun(10).replace(hour=4) else dt.timedelta(0)

        def utcoffset(self, d):
            return dt.timedelta(hours=2) + self.dst(d)

        def tzname(self, d):
            return "EET"

        def fromutc(self, d):
            n = d.replace(tzinfo=None) + dt.timedelta(hours=2)
            return (n + self.dst(n)).replace(tzinfo=self)
    KYIV = _Kyiv()
NAMES = {"Mykolayiv": "Миколаївська", "Chernihiv": "Чернігівська", "Rivne": "Рівненська", "Chernivtsi": "Чернівецька",
         "Ivano-Frankivs'k": "Івано-Франківська", "Khmel'nyts'kyy": "Хмельницька", "L'viv": "Львівська", "Ternopil'": "Тернопільська",
         "Transcarpathia": "Закарпатська", "Volyn": "Волинська", "Cherkasy": "Черкаська", "Kirovohrad": "Кіровоградська",
         "Kiev": "Київська", "Odessa": "Одеська", "Vinnytsya": "Вінницька", "Zhytomyr": "Житомирська", "Sumy": "Сумська",
         "Dnipropetrovs'k": "Дніпропетровська", "Donets'k": "Донецька", "Kharkiv": "Харківська", "Poltava": "Полтавська",
         "Zaporizhzhya": "Запорізька", "Kiev City": "м. Київ", "Kherson": "Херсонська"}
src = json.load(open(sys.argv[1]))
rows = []
for code, e in src.items():
    ob = NAMES.get(e["name"])
    if not ob:
        continue
    pts = sorted((int(t), v) for t, v in e["series"].items())
    hourly = {}
    for t, v in pts:
        hourly.setdefault(t - t % 3600, []).append(v)
    hrs = sorted(hourly)
    vals = [sum(hourly[h]) / len(hourly[h]) for h in hrs]
    day = {}
    win = []
    for i, h in enumerate(hrs):
        lo = h - 14 * 86400
        win = [x for x in win if x[0] >= lo]
        if len(win) >= 48:
            b = sorted(x[1] for x in win)[int(0.95 * (len(win) - 1))]
            if b > 0:
                d = dt.datetime.fromtimestamp(h, KYIV).date().isoformat()
                acc = day.setdefault(d, [0.0, 0])
                acc[0] += max(0.0, 1 - vals[i] / b)
                acc[1] += 1
        win.append((h, vals[i]))
    for d, (s, n) in day.items():
        if n >= 18:
            rows.append({"date": d, "oblast": ob, "ioda_loss_h": round(s * 24 / n, 2)})
rows.sort(key=lambda r: (r["date"], r["oblast"]))
here = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
code = lambda n: open(here + "/" + n).read()
meta = [{"label": "Джерело", "value": "IODA (Internet Outage Detection and Analysis, Georgia Tech), сигнал ping-slash24 (активне опитування /24-мереж) по регіонах України, з травня 2024. Дані © Georgia Tech Research Corporation."},
        {"label": "Метод", "value": "Погодинна втрата зв'язності = max(0, 1 − значення / 95-й процентиль за попередні 14 днів). Добова сума — «години втраченої зв'язності»."}] + \
       [{"label": n, "value": code(n), "type": "code", "lang": "python"} for n in ("ioda_fetch.py", "ioda_daily.py")]
json.dump({"rows": rows, "meta": meta}, open(sys.argv[2], "w"), ensure_ascii=False)
print(len(rows))
