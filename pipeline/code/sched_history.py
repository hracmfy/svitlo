"""Build the history of real outage schedules from the git history of termit-uanic/wattlo-data.

wattlo-data commits data/v1/regions/<region>.json whenever a schedule changes, so every commit is a version.
Usage: python3 -I sched_history.py <wattlo-data clone with history | github> <out_dir> [previous schedule_history.json] [valid_queues.json]
Queues that no longer exist (listed by aggregators with power on all day) are left out of the hours, see phantom_queues();
schedule_history keeps the raw versions, schedule_days lists what was left out in excluded_q.
Writes:
  <out_dir>/schedule_history.json  {rows: [{oblast, date, seen_at, source, queues: {q: 48 chars}}], meta}
      every distinct version of every day's schedule, with the time it was first seen (commit time, UTC)
  <out_dir>/schedule_days.json     {rows: [{date, oblast, versions, first_seen, last_change, first_h, final_h,
                                            hours_pct, changed_h}], meta}
  <out_dir>/obl_archive.json       {"<date>|<oblast>": {"frac": [24], "n": queues, "kind": "archive"}} for parse.py
Chars: 0 power on, 1 off, 2 may be off (switching half hour, counted as half).
"""
import sys, os, json, subprocess

REGIONS = {
    "cherkaska-oblast": "Черкаська", "chernihivska-oblast": "Чернігівська", "chernivetska-oblast": "Чернівецька",
    "dnipropetrovska-oblast": "Дніпропетровська", "ivano-frankivska-oblast": "Івано-Франківська",
    "kharkivska-oblast": "Харківська", "khmelnytska-oblast": "Хмельницька", "kirovohradska-oblast": "Кіровоградська",
    "kyiv": "м. Київ", "kyivska-oblast": "Київська", "lvivska-oblast": "Львівська", "mykolaivska-oblast": "Миколаївська",
    "odeska-oblast": "Одеська", "poltavska-oblast": "Полтавська", "rivnenska-oblast": "Рівненська",
    "sumska-oblast": "Сумська", "ternopilska-oblast": "Тернопільська", "vinnytska-oblast": "Вінницька",
    "volynska-oblast": "Волинська", "zakarpatska-oblast": "Закарпатська", "zaporizka-oblast": "Запорізька",
    "zhytomyrska-oblast": "Житомирська", "khersonska-oblast": "Херсонська", "donetska-oblast": "Донецька",
}
W = {"0": 0.0, "1": 1.0, "2": 0.5}


def git(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout


def blobs_git(repo):
    """(commit time, path, file bytes) for every commit touching data/v1/regions, oldest first"""
    log = git(repo, "log", "--reverse", "--format=@%H %cI", "--name-only", "--", "data/v1/regions")
    commit = when = None
    todo = []
    for ln in log.splitlines():
        if ln.startswith("@"):
            commit, when = ln[1:].split(" ", 1)
        elif ln.startswith("data/v1/regions/") and ln.endswith(".json"):
            todo.append((commit, when, ln))
    p = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for commit, when, path in todo:
        p.stdin.write(f"{commit}:{path}\n".encode()); p.stdin.flush()
        head = p.stdout.readline().split()
        if len(head) < 3 or head[1] != b"blob":
            continue
        body = p.stdout.read(int(head[2])); p.stdout.read(1)
        yield when, path, body
    p.stdin.close(); p.wait()


GH = "termit-uanic/wattlo-data"


def blobs_github(since):
    """Same as blobs_git without git: GitHub API lists the commits of each region file since `since`
    (one request per region, fits the 60/hour anonymous limit), raw.githubusercontent.com serves each version."""
    import urllib.request, urllib.parse
    hdr = {"User-Agent": "outages-dashboard", "Accept": "application/vnd.github+json"}
    tok = os.environ.get("GITHUB_TOKEN", "")
    tf = os.path.join(os.path.expanduser("~"), ".svitlo_github_token")  # the publishing token also lifts the 60/hour limit
    if not tok and os.path.exists(tf):
        tok = open(tf, encoding="utf-8").read().strip()
    if tok:
        hdr["Authorization"] = "Bearer " + tok

    def get(url):
        with urllib.request.urlopen(urllib.request.Request(url, headers=hdr), timeout=60) as r:
            return r.read()
    todo = []
    for region in REGIONS:
        path = f"data/v1/regions/{region}.json"
        page = 1
        while True:
            q = urllib.parse.urlencode({"path": path, "since": since, "per_page": 100, "page": page})
            try:
                cs = json.loads(get(f"https://api.github.com/repos/{GH}/commits?{q}"))
            except Exception as e:  # noqa: BLE001
                print(f"{region}: список змін недоступний ({e})")
                break
            todo += [(c["sha"], c["commit"]["committer"]["date"], path) for c in cs]
            if len(cs) < 100:
                break
            page += 1
    todo.sort(key=lambda t: t[1])
    print("commits to read:", len(todo))
    for sha, when, path in todo:
        try:
            yield when, path, get(f"https://raw.githubusercontent.com/{GH}/{sha}/{path}")
        except Exception as e:  # noqa: BLE001
            print(f"{sha[:8]} {path}: не прочитано ({e})")


MIN_RUN = 6  # a queue with 0 h off on this many outage days in a row (while others are off) is treated as non-existent


def off_hours(queues, skip=()):
    """mean hours off over queues (except skipped phantom queues), and per-hour share off"""
    qs = [v for k, v in queues.items() if k not in skip and isinstance(v, str) and len(v) == 48]
    if not qs:
        return None, None
    frac = [sum(W.get(v[2 * h], 0) + W.get(v[2 * h + 1], 0) for v in qs) / (2 * len(qs)) for h in range(24)]
    return sum(frac), frac


def q_hours(v):
    return sum(W.get(c, 0) for c in v) / 2


def phantom_queues(versions, valid=None):
    """(oblast, date) -> set of queues to leave out of the estimate.

    Aggregators (bezsvitla & co.) sometimes keep listing queues the operator no longer uses, with power on
    all day — e.g. Dnipro x.2 since 26.11.2026, Ternopil 4.x/6.x/7.2/12.2. Two rules, both only ever drop a
    queue that has 0 h off on that date:
      1) it is 0 h off on >= MIN_RUN consecutive outage days of the oblast (days where some queue is >= 1 h off);
      2) an official list (queue_check.py, DTEK pages) exists for the oblast from that date on and lacks the queue.
    At least 2 queues are always kept.
    """
    days = {}
    for (oblast, date), vs in versions.items():
        last = max(vs, key=lambda v: v[0])[2]
        days.setdefault(oblast, {})[date] = {q: q_hours(v) for q, v in last.items() if isinstance(v, str) and len(v) == 48}
    excl = {}
    for oblast, by_date in days.items():
        outage_days = sorted(d for d, qh in by_date.items() if qh and max(qh.values()) >= 1)
        for q in set().union(*by_date.values()):
            run = []
            for d in outage_days + [None]:
                if d is not None and by_date[d].get(q) == 0:
                    run.append(d)
                    continue
                if len(run) >= MIN_RUN:
                    for x in run:
                        excl.setdefault((oblast, x), set()).add(q)
                run = []
        off = (valid or {}).get(oblast)
        if off and off.get("queues"):
            ok = set(off["queues"])
            for d, qh in by_date.items():
                drop = {q for q, h in qh.items() if q not in ok and h == 0}
                if d >= off["date"] and ok & set(qh) and drop:
                    excl.setdefault((oblast, d), set()).update(drop)
    for key, s in list(excl.items()):
        qh = days[key[0]][key[1]]
        if len(set(qh) - s) < 2:
            del excl[key]
    return excl


def qkey(q):
    return [int(x) if x.isdigit() else 0 for x in str(q).split(".")]


def queue_report(versions, excl, valid):
    """One row per oblast for its latest day: which queues the archive lists, which were left out and why,
    and how that compares with the operator's own list (queue_check.py), if one was read."""
    last_day = {}
    for (oblast, date) in versions:
        if date > last_day.get(oblast, ""):
            last_day[oblast] = date
    rows = []
    for oblast in sorted(set(last_day) | set(valid or {})):
        date = last_day.get(oblast)
        qs = {}
        if date:
            last = max(versions[(oblast, date)], key=lambda v: v[0])[2]
            qs = {q: q_hours(v) for q, v in last.items() if isinstance(v, str) and len(v) == 48}
        off = (valid or {}).get(oblast) or {}
        ok = set(off["queues"]) if off.get("queues") else None
        drop = excl.get((oblast, date), set()) if date else set()
        groups = {}
        for q in sorted(drop, key=qkey):
            reason = ("немає в переліку обленерго" if ok is not None and q not in ok
                      else "на сайті обленерго є, але в архіві 0 год ≥" + str(MIN_RUN) + " днів поспіль (неповні дані агрегатора)" if ok is not None
                      else "0 год щодня ≥" + str(MIN_RUN) + " днів поспіль, коли інші черги вимикають")
            groups.setdefault(reason, []).append(q)
        why = [", ".join(qs) + " — " + reason for reason, qs in groups.items()]
        ho = off.get("hours") or {}
        arch_h = off_hours(max(versions[(oblast, date)], key=lambda v: v[0])[2], drop)[0] if date else None
        a = set(qs)
        if ok is None:
            status = "офіційний перелік не прочитано"
        elif not a:
            status = "немає даних в архіві"
        elif (a - drop) == ok:
            status = "збігається"
        elif not (a - ok - drop) and not (ok - a):
            status = "частина черг без даних"
        else:
            status = "розбіжність"
        rows.append({
            "oblast": oblast, "date": date or "", "archive_n": len(a), "used_n": len(a - drop),
            "excluded": "; ".join(why),
            "official_source": off.get("source", "") if ok is not None else "", "official_date": off.get("date", "") if ok is not None else "",
            "official_n": len(ok) if ok is not None else None,
            "not_in_official": ", ".join(sorted(a - ok - drop, key=qkey)) if ok is not None else "",
            "missing_in_archive": ", ".join(sorted(ok - a, key=qkey)) if ok is not None and a else "",
            "status": status,
            "archive_h": round(arch_h, 1) if arch_h is not None and ho.get("date") == date else None,
            "official_h": ho.get("h") if ho.get("date") == date else None,
            "hours_source": ho.get("source", ""), "hours_update": ho.get("update", "")})
    return rows


def main(repo, out, prev=None, valid_path=None):
    versions = {}  # (oblast, date) -> list of (seen_at, source, queues)
    if prev and os.path.exists(prev):
        for r in json.load(open(prev, encoding="utf-8"))["rows"]:
            versions.setdefault((r["oblast"], r["date"]), []).append((r["seen_at"], r.get("source"), r["queues"]))
    if repo == "github":  # no git: read only the changes since the previous file (minus a day of overlap)
        last = max((v[0] for vs in versions.values() for v in vs), default="2026-11-22T00:00:00Z")
        import datetime
        since = (datetime.datetime.fromisoformat(last.replace("Z", "+00:00")) - datetime.timedelta(days=1))
        blobs = blobs_github(since.strftime("%Y-%m-%dT%H:%M:%SZ"))
    else:
        blobs = blobs_git(repo)
    for when, path, body in blobs:
        oblast = REGIONS.get(os.path.basename(path)[:-5])
        if not oblast:
            continue
        try:
            d = json.loads(body)
        except ValueError:
            continue
        when = when.replace("+00:00", "Z")
        for date, queues in (d.get("days") or {}).items():
            vs = versions.setdefault((oblast, date), [])
            if not vs or vs[-1][2] != queues:
                if not any(v[2] == queues and v[0] == when for v in vs):
                    vs.append((when, d.get("source"), queues))

    valid = json.load(open(valid_path, encoding="utf-8")) if valid_path and os.path.exists(valid_path) else {}
    excl = phantom_queues(versions, valid)
    hist, days, arch = [], [], {}
    for (oblast, date), vs in sorted(versions.items(), key=lambda kv: (kv[0][1], kv[0][0])):
        vs.sort(key=lambda v: v[0])
        dedup = []
        for v in vs:
            if not dedup or dedup[-1][2] != v[2]:
                dedup.append(v)
        for seen, src, q in dedup:
            hist.append({"oblast": oblast, "date": date, "seen_at": seen, "source": src, "queues": q})
        skip = excl.get((oblast, date), set())
        f_h, _ = off_hours(dedup[0][2], skip)
        l_h, frac = off_hours(dedup[-1][2], skip)
        if l_h is None:
            continue
        hs = [round(off_hours(v[2], skip)[0] or 0, 2) for v in dedup]
        days.append({"date": date, "oblast": oblast, "versions": len(dedup), "first_seen": dedup[0][0],
                     "last_change": dedup[-1][0], "first_h": round(f_h or 0, 2), "final_h": round(l_h, 2),
                     "min_h": min(hs), "max_h": max(hs), "changed_h": round(l_h - (f_h or 0), 2),
                     "hours_pct": ",".join(str(round(x * 100)) for x in frac),
                     "excluded_q": ",".join(sorted(skip, key=lambda q: [int(x) if x.isdigit() else 0 for x in q.split(".")]))})
        n = len([k for k in dedup[-1][2] if k not in skip])
        arch[f"{date}|{oblast}"] = {"frac": [round(x, 4) for x in frac], "n": n, "kind": "archive"}
    here = os.path.dirname(os.path.abspath(__file__))
    src_meta = {"label": "Джерело", "value": "Архів графіків termit-uanic/wattlo-data (MIT; https://github.com/termit-uanic/wattlo-data): збирач щокілька хвилин опитує YASNO, DTEK (через outage-data-ua), OE_OUTAGE_DATA (https://github.com/yaroslav2901/OE_OUTAGE_DATA, обговорення помилок — https://t.me/OUTAGE_CHAT) і bezsvitla.com.ua (https://bezsvitla.com.ua/) та комітить файл при кожній зміні графіка. Історія з 22.11.2026."}
    code = {"label": "sched_history.py", "value": open(os.path.join(here, "sched_history.py"), encoding="utf-8").read(), "type": "code", "lang": "python"}
    json.dump({"rows": hist, "meta": [src_meta, code]}, open(os.path.join(out, "schedule_history.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump({"rows": days, "meta": [src_meta, code]}, open(os.path.join(out, "schedule_days.json"), "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(arch, open(os.path.join(out, "obl_archive.json"), "w"))
    qmeta = [{"label": "Джерело", "value": "Перевірка черг: архів графіків wattlo-data проти переліку черг на сайтах обленерго (queue_check.py). Черга, якої немає в офіційному переліку або яка ≥" + str(MIN_RUN) + " днів поспіль має 0 год, коли інші черги області вимикають, у розрахунок не йде."}, code]
    json.dump({"rows": queue_report(versions, excl, valid), "meta": qmeta},
              open(os.path.join(out, "queue_check.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print("versions", len(hist), "oblast-days", len(days))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None, sys.argv[4] if len(sys.argv) > 4 else None)
