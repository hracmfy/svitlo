"""Merge freshly scraped Telegram posts into the stored archive (one JSON object per line, keyed by post id).
Fresh posts replace stored ones with the same id (edited posts); stored posts missing from the fresh scrape are kept.
Usage: python3 -I merge_raw.py <archive.jsonl> <fresh.jsonl>   (rewrites archive.jsonl)
"""
import sys, json, os

arch, fresh = sys.argv[1], sys.argv[2]
posts = {}
for path in (arch, fresh):
    if os.path.exists(path):
        for ln in open(path, encoding="utf-8"):
            if ln.strip():
                p = json.loads(ln)
                posts[p["id"]] = p
with open(arch + ".tmp", "w", encoding="utf-8") as f:
    for k in sorted(posts):
        f.write(json.dumps(posts[k], ensure_ascii=False) + "\n")
os.replace(arch + ".tmp", arch)
print(os.path.basename(arch), len(posts))
