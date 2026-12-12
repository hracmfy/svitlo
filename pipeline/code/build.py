"""Build outages_daily.json for the dashboard from scraped channels.

Usage: python3 -I build.py <workdir>
<workdir>/raw/ holds ukrenergo.jsonl and <channel>.jsonl files from scrape.py.
Writes <workdir>/obl.json, <workdir>/out.json and <workdir>/outages_daily.json ({rows, meta}).
"""
import sys, os, json, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
OBL = [("Zaporizhzhyaoblenergo_news", "Запорізька"), ("kharkivenergy", "Харківська"),
       ("khmelnytskoblenergo", "Хмельницька"), ("sumyoblenergo", "Сумська"),
       ("mk_energy_ua", "Миколаївська"), ("prykarpattyaoblenergo_official", "Івано-Франківська"),
       ("lvivoblenergo", "Львівська"), ("rivneoblenergo", "Рівненська")]


def main(w):
    raw = os.path.join(w, "raw")
    args = [sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "parse_obl.py"), os.path.join(w, "obl.json")]
    for ch, ob in OBL:
        p = os.path.join(raw, ch + ".jsonl")
        if os.path.exists(p):
            args += [p, ob]
    subprocess.run(args, check=True)
    # real schedules archive (sched_history.py) has priority over Telegram-parsed oblenergo schedules
    arch = os.path.join(w, "obl_archive.json")
    if os.path.exists(arch):
        o = json.load(open(os.path.join(w, "obl.json")))
        o.update(json.load(open(arch)))
        json.dump(o, open(os.path.join(w, "obl.json"), "w"))
    subprocess.run([sys.executable, "-I", "-X", "utf8", os.path.join(HERE, "parse.py"), os.path.join(raw, "ukrenergo.jsonl"),
                    os.path.join(w, "out.json"), os.path.join(w, "obl.json")], check=True)
    d = json.load(open(os.path.join(w, "out.json")))
    o = json.load(open(os.path.join(w, "obl.json")))
    cols = d["columns"]
    rows = [dict(zip(cols, r)) for r in d["rows"] if not (r[1] == "Луганська" and r[4] == 0 and r[5] == 0)]
    code = lambda n: open(os.path.join(HERE, n)).read()
    meta = [
        {"label": "Джерела", "value": "Публічні Telegram-канали: НЕК «Укренерго» (t.me/s/Ukrenergo, з жовтня 2022) і обленерго з травня 2024: "
         + ", ".join(f"{ob} (t.me/s/{ch})" for ch, ob in OBL) + ". Зібрано " + d["generated"]},
        {"label": "Дати масованих атак", "value": ", ".join(d["mass_attack_dates"])},
        {"label": "Днів з графіками Укренерго", "value": str(d["plan_days"])},
        {"label": "Днів×областей з графіками обленерго", "value": str(len(o))},
        {"label": "Епізодів аварійних відключень", "value": str(d["emerg_events"])},
    ] + [{"label": n, "value": code(n), "type": "code", "lang": "python"}
         for n in ("scrape.py", "parse_obl.py", "parse.py", "build.py", "sched_history.py", "queue_check.py", "make_public.py", "svitlobot.py")]
    json.dump({"rows": rows, "meta": meta}, open(os.path.join(w, "outages_daily.json"), "w"), ensure_ascii=False)
    print("rows", len(rows))


if __name__ == "__main__":
    main(sys.argv[1])
