"""Parse Ukrenergo Telegram posts into per-oblast daily outage estimates.

Output: daily rows per oblast with
  plan_min, plan_max  - scheduled (GPV) hours without power for an average consumer
                        (queues / 6 per hour; min/max of the announced range)
  emerg_h             - hours the oblast was under emergency outages (GAV)
  attack              - 1 if Ukrenergo reported consumers de-energized by attacks
"""
import sys, re, json, datetime as dt
from zoneinfo import ZoneInfo

try:
    KYIV = ZoneInfo("Europe/Kyiv")
except Exception:  # no tz database (Windows without tzdata): EET/EEST rule
    class KyivTZ(dt.tzinfo):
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
    KYIV = KyivTZ()
QUEUES_TOTAL = 6
UNK_QUEUES = 2.08   # mean announced queues, used where volume was not announced
EMERG_SHARE = 0.35  # share of consumers off during emergency outages, calibrated on IODA (2026-12)

MONTHS = {"січ": 1, "лют": 2, "берез": 3, "квіт": 4, "трав": 5, "черв": 6, "лип": 7,
          "серп": 8, "верес": 9, "жовт": 10, "листоп": 11, "груд": 12}

OBLASTS = [
    ("Вінницька", r"Вінниц\w*|Вінниччин\w*"),
    ("Волинська", r"Волин\w*|Луцьк\w*"),
    ("Дніпропетровська", r"Дніпропетров\w*|Дніпр(?:о|і|а|ом)\b|Дніпровщин\w*"),
    ("Донецька", r"Донеч\w*|Донецьк\w*|Краматорськ\w*|Слов.янськ\w*"),
    ("Житомирська", r"Житомир\w*"),
    ("Закарпатська", r"Закарпат\w*|Ужгород\w*"),
    ("Запорізька", r"Запоріз\w*|Запоріжж\w*"),
    ("Івано-Франківська", r"Івано-Франків\w*|Прикарпатт\w*"),
    ("м. Київ", r"Києв[іау]\b|Київ\b|м\.\s*Київ|столиц[іяю]\w*"),
    ("Київська", r"Київськ\w*|Київщин\w*"),
    ("Кіровоградська", r"Кіровоград\w*|Кропивницьк\w*"),
    ("Луганська", r"Луганськ\w*|Луганщин\w*"),
    ("Львівська", r"Львів\w*"),
    ("Миколаївська", r"Миколаїв\w*"),
    ("Одеська", r"Одес\w*"),
    ("Полтавська", r"Полтав\w*|Кременчу\w*"),
    ("Рівненська", r"Рівнен\w*|Рівному|Рівне\b"),
    ("Сумська", r"Сумськ\w*|Сумщин\w*|Сум(?:и|ах)\b"),
    ("Тернопільська", r"Терноп\w*"),
    ("Харківська", r"Харків\w*|Харков\w*|Харківщин\w*"),
    ("Херсонська", r"Херсон\w*"),
    ("Хмельницька", r"Хмельниц\w*"),
    ("Черкаська", r"Черкас\w*|Черкащин\w*"),
    ("Чернівецька", r"Чернівец\w*|Чернівц\w*|Буковин\w*"),
    ("Чернігівська", r"Чернігів\w*|Чернігов\w*|Чернігівщин\w*"),
]
OBL_RE = [(n, re.compile(p)) for n, p in OBLASTS]
ALL_RE = re.compile(r"(у|в)\s+(усіх|всіх|більшості)\s+(регіон|област)|по\s+всій\s+(країні|Україні)", re.I)

WORDNUM = [(r"півтор[аи]", 1.5), (r"одн(?:а|у|ієї|ій)", 1), (r"дв(?:і|ох|ом)", 2), (r"тр(?:и|ьох|ьом)", 3),
           (r"чотир\w*", 4), (r"п.ят\w*", 5), (r"шіст\w*|шість", 6)]
NUM = r"(\d+(?:[.,]\d+)?|(?<!\w)(?:півтор[аи]|одн(?:а|у|ієї|ій)|дв(?:і|ох|ом)|тр(?:и|ьох|ьом)|чотир(?:и|ьох)|п.ят(?:ь|и)|шіст(?:ь|ох)|шість)(?!\w))"
QRE = re.compile(r"(?<![:\d.,])(?:від\s+)?" + NUM + r"(?:\s*(?:до|-|–)\s*" + NUM + r")?\s*черг", re.I)
UNK = (-1, -1)
EOD = re.compile(r"з\s*(\d{1,2})[:.](\d{2})\s*до\s+кінця\s+доби", re.I)
TRE = re.compile(r"(\d{1,2})[:.](\d{2})\s*(?:–|-|—|до)\s*(\d{1,2})[:.](\d{2})")


def num(s):
    s = s.lower().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        pass
    for p, v in WORDNUM:
        if re.fullmatch(p, s):
            return v
    return None


def oblasts_in(text):
    found = []
    for n, r in OBL_RE:
        if r.search(text):
            found.append(n)
    # "Київськ" contains city stem "Київ" only with suffix, city regex is anchored; fine
    return found


def local(m):
    return dt.datetime.fromisoformat(m["date"]).astimezone(KYIV)


def target_date(text, posted):
    head = text[:400]
    mm = None
    for cand_m in re.finditer(r"(\d{1,2})\s+(січ|лют|берез|квіт|трав|черв|лип|серп|верес|жовт|листоп|груд)\w*", head, re.I):
        if not re.search(r"вчора[,\s]*$", head[max(0, cand_m.start() - 12):cand_m.start()], re.I):
            mm = cand_m
            break
    if mm:
        d, mon = int(mm.group(1)), MONTHS[mm.group(2).lower()]
        y = posted.year
        cand = dt.date(y, mon, d) if d <= 31 else None
        try:
            cand = dt.date(y, mon, d)
        except ValueError:
            cand = None
        if cand:
            if (cand - posted.date()).days < -200:
                cand = dt.date(y + 1, mon, d)
            if -1 <= (cand - posted.date()).days <= 2:
                return cand
    if re.search(r"\bзавтра\b", head, re.I):
        return posted.date() + dt.timedelta(days=1)
    return posted.date()


def parse_plan(m):
    """Return (date, is_forecast, {hour: (qmin,qmax)}) or None."""
    text = m["text"]
    low = text.lower()
    NEG = r"відключ\w*[^.\n]{0,60}не\s+(прогноз|план|застосов)|не\s+застосовуватим\w*\s+(графік|відключ)|без\s+відключень"
    GPV = re.search(r"графік\w*\s+погодинн\w*\s+відключ|погодинн\w*\s+відключен", low)
    if "черг" not in low and not re.search(NEG, low) and not GPV:
        return None
    posted = local(m)
    date = target_date(text, posted)
    forecast = date > posted.date()
    hours = {}
    # stop at explanatory sections; split a line into clauses at ", з HH:MM"
    plan_lines = [ln for ln in re.split(r"[\n;]|(?<=[.!])\s+(?=[А-ЯІЇЄҐ])|,\s*(?=(?:а\s+)?з\s*\d{1,2}[:.]\d{2})", text)
                  if not re.search(r"умовно|нагадуємо|це\s+група|визначає|наприклад|означає|тривалість", ln, re.I)]
    orphan_q = None
    other_q = None
    obl_hours = {}
    for ln in plan_lines:
        q = QRE.search(ln)
        if not q:
            if re.search(r"скасован|не\s+застосовуватим|не\s+діятим|без\s+обмежень", ln, re.I):
                for h1, m1, h2, m2 in TRE.findall(ln) + [(h, mi, "24", "00") for h, mi in EOD.findall(ln)]:
                    s0, e0 = int(h1) + (1 if int(m1) >= 30 else 0), int(h2) + (1 if int(m2) >= 30 else 0)
                    if e0 == 0 or e0 < s0:
                        e0 = 24
                    for h in range(s0, min(e0, 24)):
                        hours[h] = (0, 0)
            continue
        if re.search(r"промисл|бізнес", ln, re.I) and "побут" not in ln.lower():
            continue
        a = num(q.group(1))
        b = num(q.group(2)) if q.group(2) else a
        if a is None or b is None or a > 8 or b > 8:
            continue
        rng = (min(a, b), max(a, b))
        times = TRE.findall(ln) + [(h, mi, "24", "00") for h, mi in EOD.findall(ln)]
        named = oblasts_in(ln)
        if named and not ALL_RE.search(ln):
            # a volume announced for named oblasts only
            hh = set()
            for h1, m1, h2, m2 in times:
                s0, e0 = int(h1), int(h2) + (1 if int(m2) >= 30 else 0)
                if e0 == 0 or e0 < s0:
                    e0 = 24
                hh.update(range(s0, min(e0, 24)))
            if not hh:
                hh = set(range(24)) if forecast else set(range(posted.hour, 24))
            for o in named:
                for h in hh:
                    obl_hours.setdefault(o, {})[h] = rng
            continue
        if times:
            for h1, m1, h2, m2 in times:
                s, e = int(h1), int(h2) + (1 if int(m2) >= 30 else 0)
                if e == 0 or e < s:
                    e = 24
                for h in range(s, min(e, 24)):
                    hours[h] = rng
        elif re.search(r"інші\s+години|решт[уа]\s+годин|інший\s+час", ln, re.I):
            other_q = rng
        elif re.search(r"цілодоб|(протягом|упродовж|впродовж)\s+(всієї\s+|усієї\s+)?доби|00:00\s*до\s*24", ln, re.I):
            for h in range(24):
                hours[h] = rng
        else:
            orphan_q = rng
    if orphan_q and not hours:
        if re.search(r"до\s+кінця\s+доби", low) and not forecast:
            for h in range(posted.hour, 24):
                hours[h] = orphan_q
        elif re.search(r"цілодоб|(протягом|упродовж|впродовж)\s+(всієї\s+|усієї\s+)?доби", low):
            for h in range(24):
                hours[h] = orphan_q
        else:
            times = TRE.findall(text)
            for h1, m1, h2, m2 in times:
                s, e = int(h1), int(h2) + (1 if int(m2) >= 30 else 0)
                if e == 0 or e < s:
                    e = 24
                for h in range(s, min(e, 24)):
                    hours[h] = orphan_q
    if other_q:
        for h in range(24):
            hours.setdefault(h, other_q)
    if not hours and GPV and "черг" not in low and re.search(r"будуть\s+застосовуват|діятим|застосовуються\s+графік", low) \
            and re.search(r"завтра|сьогодні", low[:300]) and "аварійн" not in low[:200]:
        times = TRE.findall(text) + [(h, mi, "24", "00") for h, mi in EOD.findall(text)]
        if times:
            for h1, m1, h2, m2 in times:
                s, e = int(h1), int(h2) + (1 if int(m2) >= 30 else 0)
                if e == 0 or e < s:
                    e = 24
                for h in range(s, min(e, 24)):
                    hours[h] = UNK
        else:
            for h in range(24):
                hours[h] = UNK
        return date, forecast, hours, obl_hours
    announced = re.search(r"завтра|сьогодні|діятим|діють|застосовуват|застосову|задіюват|буде\s+діяти|обсяг|прогноз|запроваджен", low)
    if not hours:
        if obl_hours and announced:
            return date, forecast, {}, obl_hours
        if re.search(NEG, low) and "аварійн" not in low:
            return date, True, {h: (0, 0) for h in range(24)}, {}
        return None
    # guard against generic explanatory posts: require announcement-like wording
    if not announced:
        return None
    return date, forecast, hours, obl_hours


CANCEL = re.compile(r"скасован|скасува|припинен|завершен|більше\s+не\s+(діють|застосов)|замість\s+аварійн|повертаються\s+до\s+графік|повернулися\s+до\s+графік|переходять\s+на\s+графік|повертаються\s+до\s+погодинн|усунути\s+причину|повернули\s+до\s+графік|аварійні\s+відключення\s+не\s+діють", re.I)


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def main(inp, out, obl_path=None):
    obl_data = json.load(open(obl_path)) if obl_path else {}
    ms = [json.loads(l) for l in open(inp)]
    ms = [m for m in ms if m["date"] and m["date"] >= "2022-10-01" and m["text"]]
    ms.sort(key=lambda m: m["date"])

    plan = {}          # date -> [None|(min,max)]*24
    obl_plan = {}      # (date, oblast) -> {hour: (min,max)} volumes Ukrenergo announced for named oblasts
    plan_src = {}      # date -> post id
    emerg_events = []  # (oblast, start_dt, end_dt, post_id)
    active = {}        # oblast -> (start, post)
    attack = {}        # (date, oblast) -> 1
    names = [n for n, _ in OBLASTS] + ["Не уточнено"]

    def close(obl, when):
        if obl in active:
            s, pid = active.pop(obl)
            if when > s:
                emerg_events.append((obl, s, when, pid))

    for m in ms:
        posted = local(m)
        # close emergency events that never got a cancel message by end of their day
        for obl in list(active):
            s, pid = active[obl]
            eod = dt.datetime.combine(s.date() + dt.timedelta(days=1), dt.time(0), KYIV)
            if posted >= eod:
                close(obl, eod)

        p = parse_plan(m)
        if p:
            date, forecast, hours, oh = p
            if hours:
                day = plan.get(date)
                if forecast or day is None:
                    day = [(0, 0)] * 24
                day = list(day)
                for h, r in hours.items():
                    day[h] = r
                plan[date] = day
                plan_src.setdefault(date, []).append(m["id"])
            for o, hh in oh.items():
                obl_plan.setdefault((date, o), {}).update(hh)

        prev_obl = []
        for s in sentences(m["text"]):
            obls = oblasts_in(s)
            low = s.lower()
            if re.search(r"знеструмлен|без\s+(електропостачання|світла|електроенергії)", low) and obls and "аварійн" not in low:
                for o in obls:
                    attack[(posted.date(), o)] = 1
            if "аварійн" in low and re.search(r"відключ|знеструм", low):
                if re.search(r"(у|в)\s+(цих|цьому)\s+регіон|там\b", low) and not obls:
                    obls = prev_obl
                if re.search(r"не\s+виключа|можлив|можуть\s+бути|ризик|у разі|якщо|просимо|закликаємо", low):
                    prev_obl = obls or prev_obl
                    continue
                if CANCEL.search(s):
                    targets = obls or list(active)
                    for o in targets:
                        close(o, posted)
                else:
                    if not obls:
                        obls = [n for n in names[:-1] if n != "Луганська"] if ALL_RE.search(s) else ["Не уточнено"]
                    for o in obls:
                        if o not in active:
                            active[o] = (posted, m["id"])
            if obls:
                prev_obl = obls
    for obl in list(active):
        s, _ = active[obl]
        close(obl, min(dt.datetime.now(KYIV), dt.datetime.combine(s.date() + dt.timedelta(days=1), dt.time(0), KYIV)))

    # emergency hours per (date, oblast)
    emerg_h = {}
    emerg_hours_set = {}
    for obl, s, e, pid in emerg_events:
        t = s
        while t < e:
            nxt = min(e, dt.datetime.combine(t.date() + dt.timedelta(days=1), dt.time(0), KYIV))
            k = (t.date(), obl)
            emerg_h[k] = emerg_h.get(k, 0) + (nxt - t).total_seconds() / 3600
            hs = emerg_hours_set.setdefault(k, set())
            for h in range(t.hour, (nxt.hour if nxt.date() == t.date() else 24) + (1 if nxt.minute and nxt.date() == t.date() else 0)):
                hs.add(h)
            t = nxt

    # a day with no announcement between two days with schedules: schedules kept running, volume unknown
    if plan:
        dd = min(plan)
        while dd < max(plan):
            if dd not in plan:
                pv, nx = plan.get(dd - dt.timedelta(days=1)), plan.get(dd + dt.timedelta(days=1))
                busy = lambda day: day is not None and any(x[1] > 0 or x[0] < 0 for x in day)
                if busy(pv) and busy(nx):
                    plan[dd] = [UNK if (x[1] > 0 or x[0] < 0) else (0, 0) for x in pv]
                    plan_src[dd] = ["gap"]
            dd += dt.timedelta(days=1)
    # dates of massive strikes on the grid: a sentence that reports a massive attack that just happened
    mass = set()
    for m in ms:
        for snt in sentences(m["text"]):
            if re.search(r"масован\w*\s+(ракетн|комбінован|атак|удар|обстріл|дронов)|масовано\s+атакува", snt, re.I) \
                    and re.search(r"вночі|уночі|цієї\s+ночі|сьогодні|зранку|вранці", snt, re.I) \
                    and not re.search(r"наслідк|попередн|після\s+масован|у\s+разі|можлив|загроз|ризик|нагада|минулої\s+зими|зазнали", snt, re.I):
                mass.add(local(m).date())
                break
    start = min(list(plan) + [k[0] for k in emerg_h] + [k[0] for k in attack])
    end = dt.datetime.now(KYIV).date()
    rows = []
    d = start
    while d <= end:
        day = plan.get(d)
        for obl in names:
            if obl == "Не уточнено":
                eh = emerg_h.get((d, obl), 0)
                if eh:
                    rows.append([d.isoformat(), obl, 0, 0, round(eh, 2), 0, 0, 0, 0, 0, "", "", 1 if d in mass else 0])
                continue
            hs = emerg_hours_set.get((d, obl), set())
            hv = [0.0] * 24  # estimated share of consumers without power, per hour
            pmin = pmax = 0.0
            pmin_x = pmax_x = 0.0  # plan in hours NOT under emergency
            unk = unk_x = 0
            od = obl_data.get(f"{d.isoformat()}|{obl}")
            src = ("archive" if od.get("kind") == "archive" else "oblenergo") if od else ("ukrenergo" if day else "")
            if not od and (d, obl) in obl_plan:
                base = day or [(0, 0)] * 24
                fr = [(UNK_QUEUES if x[0] < 0 else (x[0] + x[1]) / 2) / QUEUES_TOTAL for x in base]
                for h, (a1, b1) in obl_plan[(d, obl)].items():
                    fr[h] = (a1 + b1) / 2 / QUEUES_TOTAL
                od = {"frac": fr}
                src = "ukrenergo_oblast"
            if od:
                for h in range(24):
                    f = od["frac"][h]
                    hv[h] = f
                    pmin += f
                    pmax += f
                    if h not in hs:
                        pmin_x += f
                        pmax_x += f
            elif day:
                for h in range(24):
                    a, b = day[h]
                    hv[h] = UNK_QUEUES / QUEUES_TOTAL if a < 0 else (a + b) / 2 / QUEUES_TOTAL
                    if a < 0:
                        unk += 1
                        if h not in hs:
                            unk_x += 1
                        continue
                    pmin += a / QUEUES_TOTAL
                    pmax += b / QUEUES_TOTAL
                    if h not in hs:
                        pmin_x += a / QUEUES_TOTAL
                        pmax_x += b / QUEUES_TOTAL
            eh = emerg_h.get((d, obl), 0)
            at = attack.get((d, obl), 0)
            for h in hs:
                hv[h] = EMERG_SHARE
            if pmax or eh or at or unk:
                rows.append([d.isoformat(), obl, round(pmin, 3), round(pmax, 3), round(min(eh, 24), 2), at,
                             round(pmin_x, 3), round(pmax_x, 3), unk, unk_x, src,
                             ",".join(str(round(min(1, x) * 100)) for x in hv), 1 if d in mass else 0])
        d += dt.timedelta(days=1)

    plan_days = sorted(d.isoformat() for d in plan)
    json.dump({
        "generated": dt.datetime.now(KYIV).isoformat(timespec="minutes"),
        "columns": ["date", "oblast", "plan_min_h", "plan_max_h", "emerg_h", "attack", "plan_min_ex_h", "plan_max_ex_h", "plan_unknown_h", "plan_unknown_ex_h", "plan_source", "hours_pct", "mass_attack"],
        "oblasts": names,
        "rows": rows,
        "plan_days": len(plan_days),
        "mass_attack_dates": sorted(x.isoformat() for x in mass),
        "emerg_events": len(emerg_events),
        "plan_hourly": {d.isoformat(): plan[d] for d in sorted(plan)},
        "plan_src": {d.isoformat(): v for d, v in plan_src.items()},
    }, open(out, "w"), ensure_ascii=False)
    print("rows", len(rows), "plan days", len(plan_days), "emerg events", len(emerg_events))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
