"""Build the public, standalone version of the dashboard.

Takes the dashboard page (index.html of the Data artifact), adds a small stand-in for the dashboard runtime
(dash.calc / dash.data / dash.draw / dash.params / dash.setParams / dash.colors) that reads the data files
published beside the page, and writes <out>/index.html plus <out>/data/*.json.
Usage: python3 -I make_public.py <dir with index.html and data files> <out dir>
"""
import sys, os, re, shutil, json, datetime as dt

FILES = {
    "daily": "outages_daily.json", "ioda": "ioda_daily.json", "map": "ukraine_map.json",
    "sched_days": "schedule_days.json", "sched_history": "schedule_history.json",
    "svb_daily": "svitlobot_daily.json", "svb_events": "svitlobot_events.json",
    "qcheck": "queue_check.json",
}

THEME = r"""<script>
{
  const root = document.documentElement;
  const apply = (m) => {
    if (m === 'light' || m === 'dark') root.setAttribute('data-theme', m); else root.removeAttribute('data-theme');
    document.querySelectorAll('[data-theme-set]').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.themeSet === (m || 'auto'))));
  };
  let m = 'auto';
  try { m = localStorage.getItem('outages-theme') || 'auto'; } catch (e) {}
  apply(m);
  document.querySelectorAll('[data-theme-set]').forEach((b) => b.addEventListener('click', () => {
    m = b.dataset.themeSet;
    try { localStorage.setItem('outages-theme', m); } catch (e) {}
    apply(m);
    if (window.dash) window.dash.setParams({});
  }));
  matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { if (m === 'auto' && window.dash) window.dash.setParams({}); });
}
</script>
"""

HEAD = r"""<!DOCTYPE html>
<html lang="uk">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Відключення світла в Україні</title>
<meta name="claude:search" content="Публічна сторінка зі статистикою відключень світла по областях України: карта, теплові карти по місяцях, тижнях і днях, години доби, порівняння сезонів, зв'язок з атаками, реальні графіки обленерго з історією змін і виміри датчиків. Перемикачі періоду й кроку, клік по області фільтрує графіки. Дані з відкритих джерел: Укренерго, обленерго, IODA, Світлобот.">
<style>
@font-face{font-family:"Golos Text";font-style:normal;font-weight:400;font-display:swap;src:url(fonts/golos-cyr-400.woff2) format("woff2");unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:400;font-display:swap;src:url(fonts/golos-lat-400.woff2) format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:600;font-display:swap;src:url(fonts/golos-cyr-600.woff2) format("woff2");unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:600;font-display:swap;src:url(fonts/golos-lat-600.woff2) format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:700;font-display:swap;src:url(fonts/golos-cyr-700.woff2) format("woff2");unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Golos Text";font-style:normal;font-weight:700;font-display:swap;src:url(fonts/golos-lat-700.woff2) format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
@font-face{font-family:"Unbounded";font-style:normal;font-weight:600;font-display:swap;src:url(fonts/unbounded-cyr-600.woff2) format("woff2");unicode-range:U+0301,U+0400-045F,U+0490-0491,U+04B0-04B1,U+2116}
@font-face{font-family:"Unbounded";font-style:normal;font-weight:600;font-display:swap;src:url(fonts/unbounded-lat-600.woff2) format("woff2");unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+0304,U+0308,U+0329,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
:root{color-scheme:light dark;
--color-bg:light-dark(#fdfdfc,#121418);--color-fg:light-dark(#171a1f,#e9ebef);--color-fg-muted:light-dark(#5a606b,#a2a8b3);
--color-panel:light-dark(#f2f4f7,#1b1e24);--color-border-line:light-dark(#e1e4ea,#2e333b);
--cds-text-secondary:light-dark(#5a606b,#a2a8b3);--cds-chart-grid:light-dark(#eceef2,#23272e);--cds-chart-axis:light-dark(#b4b9c2,#535a65);
--cds-chart-reference:light-dark(#858b96,#8a909b);--cds-chart-muted:light-dark(#c6cad2,#565c67);
--cds-surface-popover:light-dark(#ffffff,#20242b);--cds-border:light-dark(#d9dde4,#373c45);--cds-shadow-popover:0 6px 24px rgb(0 0 0 / .14);
--cds-gap-xs:4px;--cds-gap-sm:8px;--cds-gap-md:12px;--cds-gap-lg:clamp(20px,3vw,32px);--cds-pad-lg:16px;--cds-radius:10px;
--cds-font-size-caption:13px;--cds-font-size-heading:19px;--cds-font-weight-medium:600;
--font-anthropic-serif:"Unbounded","Golos Text",sans-serif;--font-anthropic-sans:"Golos Text",system-ui,sans-serif}
:root[data-theme=light]{color-scheme:light}:root[data-theme=dark]{color-scheme:dark}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:var(--color-bg);color:var(--color-fg)}
body{font:16px/1.5 "Golos Text",system-ui,sans-serif;overflow-x:clip}
.dash-select{min-height:40px;border:1px solid var(--color-border-line);border-radius:6px;background-color:var(--color-bg);color:var(--color-fg);font:inherit;font-size:15px;padding:0 8px}
.theme{display:inline-flex;margin-left:auto;border:1px solid var(--color-border-line);border-radius:6px;padding:2px;background:var(--color-panel)}
.theme button{min-height:32px;padding:0 10px;border:0;border-radius:4px;background:transparent;color:var(--color-fg-muted);font:inherit;font-size:13px;cursor:pointer}
.theme button[aria-pressed=true]{background:var(--color-bg);color:var(--color-fg);box-shadow:0 0 0 1px var(--color-border-line)}
.theme button:focus-visible{outline:2px solid var(--color-fg);outline-offset:1px}
#dash-root{max-width:1240px;margin:0 auto;padding:clamp(16px,3vw,40px) max(4vw,16px) 48px;background:var(--color-bg)}
.dash-skeleton{background:var(--color-panel);border-radius:var(--cds-radius)}
.pubbar{display:flex;flex-wrap:wrap;gap:6px 16px;align-items:center;font-size:13px;color:var(--color-fg-muted);margin:0 0 18px}
.pubbar progress{width:160px;height:6px}
.pubfoot{margin-top:40px;padding-top:16px;border-top:1px solid var(--color-border-line);font-size:14px;color:var(--color-fg-muted)}
.pubfoot a{color:inherit}
.pubfoot ul{padding-left:18px;margin:6px 0}
</style>
"""

SHIM = r"""<script>
{
  const FILES = __FILES__;
  const DEF = {grain: 'month', span: 'all', oblast: '', heatmode: 'diff', day: 'today'};
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('outages-params') || '{}'); } catch (e) { saved = {}; }
  const S = {raw: {}, status: {}, calcs: {}, draws: {}, memo: {}, params: Object.assign({}, DEF, saved)};
  const dash = window.dash = {
    // s1 = [0] blue (matches the map ramp), s2 = [3] amber, s3 = [7] red for emergencies/attacks, s4 = [2] teal
    colors: ['#2c67b4', '#e0742c', '#15937f', '#d39a1a', '#d97aa5', '#3d8b37', '#6a58c9', '#d0463b'],
    params: () => Object.assign({}, S.params),
    setParams(p) {
      for (const k in p) S.params[k] = p[k] == null ? '' : p[k];
      S.memo = {};
      try { localStorage.setItem('outages-params', JSON.stringify(S.params)); } catch (e) {}
      redraw();
    },
    calc(id, o) { S.calcs[id] = o; },
    setLink(name) { try { history.replaceState(null, '', '#' + name); } catch (e) {} },
    draw(name, fn) { S.draws[name] = fn; },
    data(id) {
      if (S.calcs[id]) return calcData(id);
      const st = S.status[id] || 'loading';
      return {status: st, data: st === 'ok' ? S.raw[id] : []};
    },
  };
  function calcData(id) {
    if (id in S.memo) return S.memo[id];
    const c = S.calcs[id], ins = c.inputs.map((i) => dash.data(i));
    if (ins.some((x) => x.status === 'error')) return {status: 'error', data: null};
    if (ins.some((x) => x.status !== 'ok')) return {status: 'loading', data: null};
    let v;
    try { v = {status: 'ok', data: c.fn(...ins.map((x) => x.data))}; } catch (e) { console.error(id, e); v = {status: 'error', data: null}; }
    S.memo[id] = v;
    return v;
  }
  function redraw() {
    for (const name of Object.keys(S.draws)) {
      document.querySelectorAll('[data-draw="' + name + '"]').forEach((el) => {
        if (el.closest('[hidden]')) return;
        try { S.draws[name](el); } catch (e) { console.error(name, e); }
      });
    }
  }
  let t = 0;
  window.addEventListener('resize', () => { clearTimeout(t); t = setTimeout(redraw, 150); });
  new MutationObserver(() => { clearTimeout(t); t = setTimeout(redraw, 30); })
    .observe(document.documentElement, {subtree: true, attributes: true, attributeFilter: ['hidden']});
  window.dashStart = async () => {
    redraw();
    const bar = document.getElementById('pubprog'), txt = document.getElementById('pubprogtxt');
    let got = 0;
    const total = __TOTAL__;
    await Promise.all(Object.entries(FILES).map(async ([id, url]) => {
      try {
        const r = await fetch(url);
        if (!r.ok) throw new Error(r.status);
        const rd = r.body.getReader(), parts = [];
        for (;;) {
          const {done, value} = await rd.read();
          if (done) break;
          parts.push(value); got += value.length;
          if (bar) { bar.value = Math.min(got / total, 1); txt.textContent = 'Завантаження даних: ' + (got / 1e6).toFixed(1) + ' з ' + (total / 1e6).toFixed(1) + ' МБ'; }
        }
        const j = JSON.parse(new TextDecoder().decode(await new Blob(parts).arrayBuffer()));
        S.raw[id] = Array.isArray(j) ? j : (j.rows || []);
        S.status[id] = 'ok';
      } catch (e) {
        console.error(url, e);
        S.status[id] = 'error';
      }
      S.memo = {};
      redraw();
    }));
    if (bar) { bar.hidden = true; txt.textContent = Object.values(S.status).includes('error') ? 'Частину даних не вдалося завантажити — оновіть сторінку.' : ''; }
  };
}
</script>
"""

FOOT = """
<footer class="pubfoot">
  <p>Публічна версія дашборда. Усі числа — оцінки з відкритих джерел; як саме рахується, описано у вкладці «Методика».</p>
  <p>Джерела:</p>
  <ul>
    <li>НЕК «Укренерго»: <a href="https://t.me/s/Ukrenergo">t.me/Ukrenergo</a>; канали обленерго в Telegram.</li>
    <li>Реальні графіки та їхні зміни: <a href="https://github.com/termit-uanic/wattlo-data">wattlo-data</a> (MIT), який збирає <a href="https://github.com/yaroslav2901/OE_OUTAGE_DATA">OE_OUTAGE_DATA</a> (про помилки в графіках — <a href="https://t.me/OUTAGE_CHAT">OUTAGE_CHAT</a>), <a href="https://bezsvitla.com.ua/">bezsvitla.com.ua</a>, YASNO і ДТЕК.</li>
    <li>Виміри датчиків: <a href="https://svitlobot.in.ua/">Світлобот</a>.</li>
    <li>Інтернет-зв'язність: <a href="https://ioda.inetintel.cc.gatech.edu/country/UA">IODA</a>, Georgia Tech.</li>
    <li>Контури областей: SVG Maps «Ukraine», Victor Cazanave, CC BY 4.0.</li>
  </ul>
  <p>Усі дані цієї сторінки (JSON): __LINKS__</p>
</footer>
"""


def main(src, out):
    page = open(os.path.join(src, "index.html")).read()
    style = re.search(r"<style>.*?</style>", page, re.S).group(0)
    style = re.sub(r"@font-face\{[^}]*/_blob/[^}]*\}\n?", "", style)  # dashboard's own font files; the public page ships its own
    body = page[page.index("</style>") + len("</style>"):]
    body = re.sub(r"<meta name=\"dash-[^>]*>\n?", "", body)
    os.makedirs(os.path.join(out, "data"), exist_ok=True)
    total = 0
    for f in FILES.values():
        shutil.copyfile(os.path.join(src, f), os.path.join(out, "data", f))
        total += os.path.getsize(os.path.join(src, f))
    if os.path.isdir(os.path.join(src, "fonts")):
        shutil.copytree(os.path.join(src, "fonts"), os.path.join(out, "fonts"), dirs_exist_ok=True)
    upd = json.load(open(os.path.join(src, "outages_daily.json")))["rows"][-1]["date"]
    upd = upd[8:10] + "." + upd[5:7] + "." + upd[:4]
    shim = SHIM.replace("__FILES__", json.dumps({k: "data/" + v for k, v in FILES.items()})).replace("__TOTAL__", str(total)).replace("__UPDATED__", json.dumps(upd))
    links = ", ".join(f'<a href="data/{v}">{v}</a>' for v in FILES.values())
    html = (HEAD + style + "\n</head>\n<body>\n<div id=\"dash-root\">\n"
            + '<div class="pubbar"><progress id="pubprog" max="1" value="0"></progress><span id="pubprogtxt">Завантаження даних…</span>'
            + '<div class="theme" role="group" aria-label="Тема"><button type="button" data-theme-set="auto">Авто</button><button type="button" data-theme-set="light">Світла</button><button type="button" data-theme-set="dark">Темна</button></div></div>\n'
            + THEME
            + '<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js"></script>\n'
            + shim + body + FOOT.replace("__LINKS__", links)
            + "</div>\n<script>window.dashStart();</script>\n</body>\n</html>\n")
    open(os.path.join(out, "index.html"), "w").write(html)
    print("ok", len(html), "data MB", round(total / 1e6, 1))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
