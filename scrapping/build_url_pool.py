"""Step 2 - build the article-URL pool from the child sitemaps.

Input : child_sitemaps.csv   (column: child_sitemap_url)
Output: article_urls.csv     (column: url)

If article_urls.csv already exists it is loaded and left unchanged. Delete it to rebuild.

Run:  python build_url_pool.py
"""
import gzip
import math
import random
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

BASE = Path(__file__).resolve().parent

# ---------------- settings ----------------
SITEMAP_CSV  = BASE / "child_sitemaps.csv"
URLS_CSV     = BASE / "article_urls.csv"
TARGET_TOTAL = 120000          # articles you want in total (use a small number like 120 for a test)
POOL_FACTOR  = 2.0             # collect 2x as many URLs as the target to cover failures
THREADS      = 16
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

LOC_RE  = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.I | re.S)
BAD_EXT = re.compile(r"\.(xml|jpg|jpeg|png|gif|webp|svg|pdf|mp4|mp3|zip|gz)(\?|$)", re.I)

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
session.mount("https://", HTTPAdapter(pool_connections=100, pool_maxsize=THREADS * 2))
session.mount("http://",  HTTPAdapter(pool_connections=100, pool_maxsize=THREADS * 2))


def fetch_sitemap_urls(sm_url):
    try:
        data = session.get(sm_url, timeout=(5, 40)).content
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        urls = LOC_RE.findall(data.decode("utf-8", errors="ignore"))
        return [u.strip() for u in urls if not BAD_EXT.search(u)]
    except Exception:
        return []


def build_url_pool():
    if URLS_CSV.exists():
        df = pd.read_csv(URLS_CSV, usecols=["url"])
        print("Loaded existing", URLS_CSV.name, df.shape)
        return df

    sitemaps = (pd.read_csv(SITEMAP_CSV, usecols=["child_sitemap_url"])["child_sitemap_url"]
                .dropna().drop_duplicates().tolist())
    per_sm = math.ceil(TARGET_TOTAL * POOL_FACTOR / len(sitemaps))     # equal share from every sitemap
    print(f"{len(sitemaps)} sitemaps, taking up to {per_sm} urls from each")

    def work(s):
        urls = fetch_sitemap_urls(s)
        random.shuffle(urls)                    # random sample, not only the oldest or newest urls
        return urls[:per_sm]

    rows = []
    with ThreadPoolExecutor(THREADS) as ex:
        for urls in ex.map(work, sitemaps):
            rows.extend(urls)

    df = (pd.DataFrame({"url": rows}).drop_duplicates("url")
          .sample(frac=1, random_state=1).reset_index(drop=True))       # shuffled final pool
    df.to_csv(URLS_CSV, index=False)
    print("Saved", URLS_CSV.name, df.shape)
    return df


if __name__ == "__main__":
    url_df = build_url_pool()
    print(len(url_df), "urls in the pool")
