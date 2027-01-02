"""Fetch IODA ping-slash24 signal per Ukrainian region, hourly, in 90-day chunks.
Usage: python3 -I ioda_fetch.py <out.json> [start=2024-05-01]
Output: {region_code: {"name":..., "series": {epoch: value}}}"""
import sys, json, time, urllib.request, datetime as dt
API = "https://api.ioda.inetintel.cc.gatech.edu/v2"
out = sys.argv[1]
start = dt.datetime.fromisoformat((sys.argv[2] if len(sys.argv) > 2 else "2024-05-01") + "T00:00:00+00:00")
end = dt.datetime.now(dt.timezone.utc).replace(minute=0, second=0, microsecond=0)

def get(url):
    for i in range(4):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return json.load(r)
        except Exception:
            time.sleep(3 * (i + 1))
    return None

ents = get(f"{API}/entities/query?entityType=region&relatedTo=country/UA")["data"]
res = {}
for e in ents:
    code = e["code"]
    ser = {}
    t = start
    while t < end:
        u = min(end, t + dt.timedelta(days=90))
        n = int((u - t).total_seconds() // 3600)
        d = get(f"{API}/signals/raw/region/{code}?from={int(t.timestamp())}&until={int(u.timestamp())}&datasource=ping-slash24&maxPoints={n}")
        for grp in (d or {}).get("data") or []:
            for s in (grp if isinstance(grp, list) else [grp]):
                if s.get("datasource") != "ping-slash24":
                    continue
                for i, v in enumerate(s.get("values") or []):
                    if v is not None:
                        ser[s["from"] + i * s["step"]] = v
        t = u
        time.sleep(0.3)
    res[code] = {"name": e["name"], "series": ser}
    print(code, e["name"], len(ser), file=sys.stderr, flush=True)
json.dump(res, open(out, "w"))
