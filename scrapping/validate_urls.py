"""Step 3 - keep only the URLs that actually load (HTTP 200 and an HTML page).

Input : article_urls.csv   (column: url)
Output: working_urls.csv   (column: url)

Each working URL is written as soon as it is confirmed, so you can stop with Ctrl+C and run the
script again to resume. It also stops by itself once TARGET_TOTAL working URLs are saved.

Run:  python validate_urls.py
"""
import csv
import queue
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import requests
from requests.adapters import HTTPAdapter

BASE = Path(__file__).resolve().parent

# ---------------- settings ----------------
INPUT_CSV    = BASE / "article_urls.csv"
OUTPUT_CSV   = BASE / "working_urls.csv"
TARGET_TOTAL = 120000          # stop after this many working urls (use 50 for a quick test)
THREADS      = 20
PER_DOMAIN   = 3               # max parallel checks per website
TIMEOUT      = (5, 10)         # connect, read (seconds)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
session.mount("https://", HTTPAdapter(pool_connections=100, pool_maxsize=THREADS * 2))
session.mount("http://",  HTTPAdapter(pool_connections=100, pool_maxsize=THREADS * 2))

# ---------------- shared state ----------------
lock = threading.Lock()
stats = Counter()
done = set()
stop = threading.Event()
q = queue.Queue()
dom_sems = {}


def dom_sem(url):
    d = urlparse(url).netloc.lower()
    with lock:
        if d not in dom_sems:
            dom_sems[d] = threading.BoundedSemaphore(PER_DOMAIN)
        return dom_sems[d]


def append_row(row):
    for _ in range(90):                        # waits up to ~3 minutes if the file is open elsewhere
        try:
            with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
            return True
        except PermissionError:
            time.sleep(2)
    return False


def is_working(url):
    """True if the page loads (HTTP 200) and is an HTML page."""
    try:
        with dom_sem(url):
            r = session.get(url, timeout=TIMEOUT, stream=True, allow_redirects=True)
            try:
                ok = r.status_code == 200 and "html" in r.headers.get("content-type", "").lower()
                code = r.status_code
            finally:
                r.close()                      # do not download the whole page
        return ok, code
    except Exception:
        return False, None


def worker():
    while not stop.is_set():
        try:
            url = q.get_nowait()
        except queue.Empty:
            return
        try:
            with lock:
                if len(done) >= TARGET_TOTAL or url in done:
                    continue
            ok, code = is_working(url)
            with lock:
                if ok:
                    if len(done) < TARGET_TOTAL and append_row([url]):
                        done.add(url)
                        stats["working"] += 1
                else:
                    stats[f"bad_{code}"] += 1
        except Exception:
            with lock:
                stats["error"] += 1            # one bad url must never kill the thread


def run():
    if OUTPUT_CSV.exists():                    # resume
        old = pd.read_csv(OUTPUT_CSV, usecols=["url"], engine="python", on_bad_lines="skip")
        done.update(old["url"].dropna())
        print("Resuming with", len(done), "working URLs already saved")
    else:
        append_row(["url"])

    urls = pd.read_csv(INPUT_CSV, usecols=["url"]).dropna().drop_duplicates("url")
    todo = urls[~urls["url"].isin(done)].sample(frac=1, random_state=1)["url"].tolist()
    print(f"{len(urls)} input urls | {len(todo)} still to check")
    for u in todo:
        q.put(u)

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(THREADS)]
    for t in threads:
        t.start()

    t0 = time.time()
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(10)
            if len(done) >= TARGET_TOTAL:
                stop.set()
            bad = sum(v for k, v in stats.items() if k.startswith("bad_"))
            print(f"{int(time.time() - t0) // 60}m | working={len(done)}/{TARGET_TOTAL} "
                  f"| bad={bad} | queue left={q.qsize()}")
    except KeyboardInterrupt:
        print("Stopping... saved URLs are kept, run the script again to resume.")
        stop.set()
    finally:
        for t in threads:
            t.join(timeout=30)
        print("\nFinished:", len(done), "working urls saved")
        print("Failure codes:", {k: v for k, v in stats.items() if k.startswith("bad_")})


if __name__ == "__main__":
    run()
