import sys, re, json, time, html, urllib.request
from html.parser import HTMLParser
chan, out = sys.argv[1], sys.argv[2]
mindate = sys.argv[3] if len(sys.argv) > 3 else "0000"
def fetch(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent":"Mozilla/5.0"}), timeout=30) as r:
                return r.read().decode("utf-8","replace")
        except Exception as e:
            time.sleep(2*(i+1))
    raise SystemExit("fail "+url)
msg_re = re.compile(r'data-post="%s/(\d+)"(.*?)(?=data-post="%s/|\Z)' % (chan, chan), re.S | re.I)
def clean(t):
    t = re.sub(r'<br\s*/?>', '\n', t); t = re.sub(r'<[^>]+>', '', t); return html.unescape(t).strip()
seen = {}
before = None
while True:
    url = f"https://t.me/s/{chan}" + (f"?before={before}" if before else "")
    page = fetch(url)
    ids = []
    for m in msg_re.finditer(page):
        mid, body = int(m.group(1)), m.group(2)
        ids.append(mid)
        if mid in seen: continue
        dt = re.search(r'<time datetime="([^"]+)"', body)
        tx = re.search(r'tgme_widget_message_text[^>]*>(.*?)</div>', body, re.S)
        seen[mid] = {"id": mid, "date": dt.group(1) if dt else None, "text": clean(tx.group(1)) if tx else ""}
    if not ids or min(ids) <= 1: break
    if (seen[min(ids)]["date"] or "9") < mindate: break
    nb = min(ids)
    if before is not None and nb >= before: break
    before = nb
    print(chan, before, seen[min(ids)]["date"], file=sys.stderr, flush=True)
    time.sleep(0.7)
with open(out, "w") as f:
    for k in sorted(seen): f.write(json.dumps(seen[k], ensure_ascii=False)+"\n")
print("done", len(seen))
