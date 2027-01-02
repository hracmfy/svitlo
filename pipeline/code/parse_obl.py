"""Parse oblenergo Telegram posts that list outage hours per queue/subqueue.

Output JSON: {"<date>|<oblast>": {"frac": [24 floats], "src": post_id, "n": queues}}
frac[h] = share of the oblast's queues without power during hour h.
"""
import sys, os, re, json, datetime as dt
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import parse as UP  # Ukrenergo-style "з HH:MM до HH:MM - N черг" parser
from zoneinfo import ZoneInfo

KYIV = UP.KYIV  # parse.py falls back to an EET/EEST rule where the tz database is missing
MONTHS = {"січ": 1, "лют": 2, "берез": 3, "квіт": 4, "трав": 5, "черв": 6, "лип": 7,
          "серп": 8, "верес": 9, "жовт": 10, "листоп": 11, "груд": 12}
TIME = r"(\d{1,2})[:.](\d{2})\s*[–\-—]\s*(\d{1,2})[:.](\d{2})"
# a line that starts with a queue id: "1.1:", "Підчерга 1.2 –", "Черга 3:", "3 черга", "1 група"
QLINE = re.compile(r"^\s*(?:[^\w\s]{0,3}\s*)?(?:під)?(?:черга|група|черги)?\s*(\d)(?:[.,/](\d))?\s*(?:черга|група)?\s*[:–\-—)]?\s*(.*)$", re.I)


def target_date(text, posted):
    m = re.search(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b", text[:300])
    cands = []
    if m and 1 <= int(m.group(2)) <= 12:
        y = int(m.group(3)) if m.group(3) else posted.year
        if y < 100:
            y += 2000
        try:
            cands.append(dt.date(y, int(m.group(2)), int(m.group(1))))
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})\s+(січ|лют|берез|квіт|трав|черв|лип|серп|верес|жовт|листоп|груд)\w*", text[:300], re.I)
    if m:
        try:
            cands.append(dt.date(posted.year, MONTHS[m.group(2).lower()], int(m.group(1))))
        except ValueError:
            pass
    for c in cands:
        if (c - posted.date()).days < -200:
            c = c.replace(year=c.year + 1)
        if -1 <= (c - posted.date()).days <= 2:
            return c
    if re.search(r"\bзавтра\b", text[:300], re.I):
        return posted.date() + dt.timedelta(days=1)
    if re.search(r"\bсьогодні\b", text[:300], re.I):
        return posted.date()
    return None


def hours_of(spec):
    """Return 48 half-hour slots (1 = off) for a time spec string."""
    slots = [0] * 48
    found = False
    for h1, m1, h2, m2 in re.findall(TIME, spec):
        s = int(h1) * 2 + (1 if int(m1) >= 30 else 0)
        e = int(h2) * 2 + (1 if int(m2) >= 30 else 0)
        if int(h2) == 0 and int(m2) == 0 or e <= s:
            e = 48
        for i in range(s, min(e, 48)):
            slots[i] = 1
        found = True
    return slots, found


def parse(msg):
    text = msg["text"]
    if not re.search(r"ГПВ|погодинн|відсутност\w* електро|графік", text, re.I):
        return None
    queues = {}
    for ln in text.split("\n"):
        m = QLINE.match(ln)
        if not m:
            continue
        q = m.group(1) + "." + (m.group(2) or "0")
        if int(m.group(1)) < 1 or int(m.group(1)) > 6:
            continue
        rest = m.group(3)
        slots, found = hours_of(rest)
        if found:
            queues[q] = slots
        elif re.search(r"не\s+вимика|без\s+(відключ|вимкн)|світло\s+є|^\s*[-–—]\s*$", rest, re.I):
            queues[q] = [0] * 48
    if len(queues) < 4:
        return None
    # if subqueues present, ignore bare queue ids
    if any(not k.endswith(".0") for k in queues):
        queues = {k: v for k, v in queues.items() if not k.endswith(".0")}
    posted = dt.datetime.fromisoformat(msg["date"]).astimezone(KYIV)
    date = target_date(text, posted)
    if not date:
        return None
    n = len(queues)
    frac = [round(sum(queues[q][2 * h] + queues[q][2 * h + 1] for q in queues) / (2 * n), 4) for h in range(24)]
    return date, frac, n


def parse_volume(msg):
    """Oblast-specific queue volume per hour ("з 08:00 до 11:00 - 0,5 черги"). Ranges are rejected:
    a range like "від 0,5 до 1,5" is the national announcement reposted, not this oblast's volume."""
    if re.search(r"від\s+\d+(?:[.,]\d+)?\s+до\s+\d", msg["text"]):
        return None
    p = UP.parse_plan(msg)
    if not p:
        return None
    date, forecast, hours, _ = p
    if not hours or any(a < 0 or a != b for a, b in hours.values()):
        return None
    return date, forecast, {h: a / 6 for h, (a, b) in hours.items()}


def main(out, pairs):
    res = {}
    for path, oblast in pairs:
        ms = [json.loads(l) for l in open(path)]
        ms.sort(key=lambda m: m["date"] or "")
        cnt = 0
        for m in ms:
            if not m["date"] or not m["text"]:
                continue
            p = parse(m)
            if p:
                date, frac, n = p
                res[f"{date.isoformat()}|{oblast}"] = {"frac": frac, "src": m["id"], "n": n, "kind": "subqueue"}
                cnt += 1
                continue
            v = parse_volume(m)
            if v:
                date, forecast, hours = v
                k = f"{date.isoformat()}|{oblast}"
                cur = res.get(k)
                frac = [0.0] * 24 if forecast or not cur else list(cur["frac"])
                for h, f in hours.items():
                    frac[h] = round(f, 4)
                res[k] = {"frac": frac, "src": m["id"], "n": 6, "kind": "volume"}
                cnt += 1
        days = sorted({k.split("|")[0] for k in res if k.endswith("|" + oblast)})
        print(f"{oblast:18s} posts parsed {cnt:5d} days {len(days):4d} {days[:1]}..{days[-1:]}")
    json.dump(res, open(out, "w"))


if __name__ == "__main__":
    a = sys.argv[2:]
    main(sys.argv[1], [(a[i], a[i + 1]) for i in range(0, len(a), 2)])
