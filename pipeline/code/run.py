"""Unattended update of the site (runs in GitHub Actions; also works on Windows/Linux by hand).

Repository layout (root = the published site):
  index.html, data/*.json, fonts/*          the site; data/ is also the previous state for the next run
  pipeline/code/*.py, pipeline/page.html    the code and the page template
  pipeline/raw/*.jsonl                      archive of Telegram posts (grows; merged run to run)
Usage: python3 -I pipeline/code/run.py <repo root> [--ioda]
Collects fresh data, rebuilds the data files, keeps a previous file whenever a new one has fewer rows or failed,
and rebuilds index.html. Reads only public sources (t.me/s, IODA, Svitlobot, GitHub, operators' sites).
"""
import sys, os, json, shutil, subprocess, datetime, tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.abspath(sys.argv[1])
FORCE_IODA = "--ioda" in sys.argv
CODE = os.path.join(ROOT, "pipeline", "code")
RAW = os.path.join(ROOT, "pipeline", "raw")
DATA = os.path.join(ROOT, "data")
W = tempfile.mkdtemp(prefix="svitlo_")
FRESH = os.path.join(W, "fresh")
os.makedirs(FRESH)
PY = [sys.executable, "-I", "-X", "utf8"]
CHANS = ["Ukrenergo", "Zaporizhzhyaoblenergo_news", "kharkivenergy", "khmelnytskoblenergo", "sumyoblenergo",
         "mk_energy_ua", "prykarpattyaoblenergo_official", "lvivoblenergo", "rivneoblenergo"]
FILES = ["outages_daily.json", "ioda_daily.json", "schedule_days.json", "schedule_history.json",
         "svitlobot_daily.json", "svitlobot_events.json", "queue_check.json"]
report = []


def run(args, timeout=3600):
    p = subprocess.run(PY + args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)
    return p.returncode == 0, (p.stdout + p.stderr).strip()


def say(msg):
    print(msg, flush=True)
    report.append(msg)


today = datetime.datetime.now(datetime.timezone.utc)
since14 = (today - datetime.timedelta(days=14)).strftime("%Y-%m-%d")
since7 = (today - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
# IODA re-reads 2.5 years of hourly data: once a day is enough (evening run) unless forced
do_ioda = FORCE_IODA or 18 <= today.hour < 21 or not os.path.exists(os.path.join(DATA, "ioda_daily.json"))

# 1. collectors in parallel
jobs = {c: [os.path.join(CODE, "scrape.py"), c, os.path.join(FRESH, c + ".jsonl"), since14] for c in CHANS}
shutil.copy(os.path.join(DATA, "svitlobot_events.json"), os.path.join(W, "prev_svb_events.json"))
jobs["svitlobot"] = [os.path.join(CODE, "svitlobot.py"), W, since7, "8", os.path.join(W, "prev_svb_events.json")]
if do_ioda:
    jobs["ioda"] = [os.path.join(CODE, "ioda_fetch.py"), os.path.join(W, "ioda.json"), "2024-05-01"]
with ThreadPoolExecutor(6) as ex:
    futs = {k: ex.submit(run, a) for k, a in jobs.items()}
    # 2. meanwhile: official queue lists, then the real-schedule archive
    ok, out = run([os.path.join(CODE, "queue_check.py"), os.path.join(W, "valid_queues.json")], 600)
    print(out)
    shutil.copy(os.path.join(DATA, "schedule_history.json"), os.path.join(W, "prev_history.json"))
    ok, out = run([os.path.join(CODE, "sched_history.py"), "github", W, os.path.join(W, "prev_history.json"),
                   os.path.join(W, "valid_queues.json")], 1800)
    print(out[-2000:])
    if not ok:
        say("Архів графіків: помилка, лишаю попередні графіки")
    res = {k: f.result() for k, f in futs.items()}

# 3. merge Telegram posts into the archive (a failed channel keeps its archive)
for c in CHANS:
    good, out = res[c]
    fresh = os.path.join(FRESH, c + ".jsonl")
    arch = os.path.join(RAW, ("ukrenergo" if c == "Ukrenergo" else c) + ".jsonl")
    if good and os.path.exists(fresh):
        run([os.path.join(CODE, "merge_raw.py"), arch, fresh])
    else:
        say(f"Telegram {c}: не зібрано — {out[-200:]}")
if not res["svitlobot"][0]:
    say("Світлобот: не зібрано — " + res["svitlobot"][1][-200:])

# 4. build
shutil.copytree(RAW, os.path.join(W, "raw"))
ok, out = run([os.path.join(CODE, "build.py"), W])
print(out[-1500:])
if not ok:
    say("Збірка outages_daily: помилка")
if do_ioda:
    if res["ioda"][0] and os.path.getsize(os.path.join(W, "ioda.json")) > 100000:
        ok, out = run([os.path.join(CODE, "ioda_daily.py"), os.path.join(W, "ioda.json"), os.path.join(W, "ioda_daily.json")])
        if not ok:
            say("IODA: помилка обробки")
    else:
        say("IODA: не зібрано")

# 5. accept a new file only if it parses and has at least as many rows as the previous one
for f in FILES:
    new, old = os.path.join(W, f), os.path.join(DATA, f)
    if not os.path.exists(new):
        continue
    try:
        n = len(json.load(open(new, encoding="utf-8"))["rows"])
        o = len(json.load(open(old, encoding="utf-8"))["rows"]) if os.path.exists(old) else 0
    except (ValueError, KeyError) as e:
        say(f"{f}: НЕ оновлено ({e})")
        continue
    if n >= o:
        shutil.copy(new, old)
        print(f"{f}: {o} -> {n}")
    else:
        say(f"{f}: НЕ оновлено (було {o}, стало б {n})")

last = max(r["date"] for r in json.load(open(os.path.join(DATA, "outages_daily.json"), encoding="utf-8"))["rows"])
if last < (today - datetime.timedelta(days=1)).strftime("%Y-%m-%d"):
    say(f"Увага: остання дата в даних — {last}")

# 6. page
src = os.path.join(W, "pubsrc")
os.makedirs(src)
page = open(os.path.join(ROOT, "pipeline", "page.html"), encoding="utf-8-sig").read().replace("__UPLOAD_URL_OF__", "/_blob/")
open(os.path.join(src, "index.html"), "w", encoding="utf-8").write(page)
for f in os.listdir(DATA):
    shutil.copy(os.path.join(DATA, f), src)
ok, out = run([os.path.join(CODE, "make_public.py"), src, ROOT])
print(out)
if not ok:
    say("Сторінка: помилка збірки, лишаю попередню")
shutil.rmtree(W, ignore_errors=True)
print("\n".join(["ПІДСУМОК:"] + (report or ["усе зібрано"])))
