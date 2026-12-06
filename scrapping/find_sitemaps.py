"""Step 1 - find child sitemaps that each hold at least MIN_URLS urls.

Output: child_sitemaps.csv (one column: child_sitemap_url). Rows are saved as they are found,
so you can stop with Ctrl+C and run the script again to resume.

Run:  python find_sitemaps.py
"""
import csv
import gzip
import os
import random
import re
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter

BASE = Path(__file__).resolve().parent

# ---------------- settings ----------------
THREADS      = 20
TARGET_TOTAL = 500            # stop after this many child sitemaps in total
DOMAIN_CAP   = 12             # max child sitemaps from one website (use 10**9 to switch off)
MIN_URLS     = 3000           # each child sitemap must hold at least this many urls
MAX_DEPTH    = 3
OUTPUT_CSV   = BASE / "child_sitemaps.csv"

DOMAINS = [
    # education
    "edweek.org", "insidehighered.com", "chronicle.com", "timeshighereducation.com",
    "universityworldnews.com", "the74million.org", "hechingerreport.org", "chalkbeat.org",
    "edsurge.com", "k12dive.com", "highereddive.com", "eschoolnews.com",
    "thepienews.com", "campustechnology.com", "diverseeducation.com",
    # technology
    "techcrunch.com", "theverge.com", "wired.com", "arstechnica.com", "engadget.com",
    "zdnet.com", "cnet.com", "gizmodo.com", "venturebeat.com", "techradar.com",
    "mashable.com", "thenextweb.com", "9to5mac.com", "androidauthority.com",
    "tomshardware.com", "bleepingcomputer.com", "slashdot.org", "theregister.com",
    # politics
    "politico.com", "thehill.com", "rollcall.com", "axios.com", "vox.com",
    "realclearpolitics.com", "nationalreview.com", "washingtonexaminer.com",
    "huffpost.com", "theguardian.com", "newsweek.com", "foxnews.com", "msnbc.com",
    "thedailybeast.com", "motherjones.com", "dailycaller.com", "salon.com",
    # market
    "marketwatch.com", "investopedia.com", "fool.com", "seekingalpha.com", "cnbc.com",
    "forbes.com", "benzinga.com", "barrons.com", "thestreet.com", "businessinsider.com",
    "zerohedge.com", "investing.com", "bloomberg.com", "reuters.com", "ft.com",
    "kiplinger.com", "morningstar.com",
    # health
    "healthline.com", "medicalnewstoday.com", "webmd.com", "statnews.com",
    "everydayhealth.com", "health.com", "medscape.com", "fiercehealthcare.com",
    "healthday.com", "verywellhealth.com", "medpagetoday.com", "news-medical.net",
    "sciencedaily.com", "prevention.com", "menshealth.com", "womenshealthmag.com",
    # energy
    "oilprice.com", "utilitydive.com", "renewableenergyworld.com", "cleantechnica.com",
    "energy-storage.news", "pv-magazine.com", "rigzone.com", "power-technology.com",
    "offshore-technology.com", "electrek.co", "solarpowerworldonline.com",
    "canarymedia.com", "windpowermonthly.com", "energycentral.com", "powermag.com",
    "naturalgasintel.com", "world-nuclear-news.org",
]
DOMAINS = list(dict.fromkeys(DOMAINS))

# ---------------- internals ----------------
LOC_RE = re.compile(r"<loc>\s*(?:<!\[CDATA\[)?\s*(.*?)\s*(?:\]\]>)?\s*</loc>", re.I | re.S)
session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; NewsSitemapBot/1.0)"})
session.mount("https://", HTTPAdapter(pool_connections=50, pool_maxsize=THREADS * 3))
session.mount("http://",  HTTPAdapter(pool_connections=50, pool_maxsize=THREADS * 3))

lock = threading.Lock()
seen = set()
dom_counts = Counter()
total = 0
pending = 0
all_done = threading.Event()
stop = False
pool = None
csv_file = None
writer = None


def host_of(url):
    h = urlparse(url).netloc.lower()
    return h[4:] if h.startswith("www.") else h


def quota_full(url):
    return stop or total >= TARGET_TOTAL or dom_counts[host_of(url)] >= DOMAIN_CAP


def save_row(url):
    """Write the row to the CSV immediately (progressive saving)."""
    global total
    with lock:
        if quota_full(url):
            return
        writer.writerow([url])
        csv_file.flush()
        os.fsync(csv_file.fileno())
        dom_counts[host_of(url)] += 1
        total += 1
        print(f"[{total}/{TARGET_TOTAL}] {url}")


def submit(fn, *args):
    """Submit a task and track pending work so we know when everything is finished."""
    global pending
    with lock:
        pending += 1

    def run_task():
        global pending
        try:
            fn(*args)
        except Exception:
            pass
        finally:
            with lock:
                pending -= 1
                if pending == 0:
                    all_done.set()

    pool.submit(run_task)


def handle(url, depth):
    """Fetch a sitemap ONCE: if it is an index -> queue its children; if it is a urlset -> count and save."""
    if quota_full(url):
        return
    with lock:
        if url in seen:
            return
        seen.add(url)

    r = session.get(url, timeout=(5, 15), stream=True)
    try:
        if r.status_code != 200:
            return

        # --- .gz sitemaps: the whole file has to be downloaded ---
        if url.endswith(".gz"):
            text = gzip.decompress(r.content).decode("utf-8", errors="ignore")
            if "<sitemapindex" in text[:3000].lower():
                if depth < MAX_DEPTH:
                    for child in LOC_RE.findall(text):
                        submit(handle, child, depth + 1)
            elif "<urlset" in text[:3000].lower():
                if len(re.findall(r"<loc>", text, re.I)) >= MIN_URLS:
                    save_row(url)
            return

        # --- normal xml: stream it and stop early ---
        it = r.iter_content(65536)
        first = next(it, b"")
        head = first[:3000].decode("utf-8", errors="ignore").lower()

        if "<sitemapindex" in head:                     # index file (small) -> read all of it
            text = (first + b"".join(it)).decode("utf-8", errors="ignore")
            if depth < MAX_DEPTH:
                for child in LOC_RE.findall(text):
                    submit(handle, child, depth + 1)

        elif "<urlset" in head:                         # leaf -> count until MIN_URLS
            count = first.count(b"<loc>")
            tail = first[-4:]
            if count >= MIN_URLS:
                save_row(url)
                return
            for chunk in it:
                if stop:
                    return
                chunk = tail + chunk
                count += chunk.count(b"<loc>")
                if count >= MIN_URLS:
                    save_row(url)
                    return
                tail = chunk[-4:]
    finally:
        r.close()


def handle_domain(domain):
    base = domain if domain.startswith("http") else f"https://{domain}"
    roots = []
    try:
        r = session.get(base + "/robots.txt", timeout=(5, 10))
        if r.status_code == 200:
            for line in r.text.splitlines():
                if line.lower().startswith("sitemap:"):
                    roots.append(line.split(":", 1)[1].strip())
    except Exception:
        pass
    if not roots:
        roots = [urljoin(base, p) for p in ("/sitemap_index.xml", "/sitemap.xml", "/sitemap-index.xml")]
    for root in dict.fromkeys(roots):
        submit(handle, root, 0)


def run():
    global pool, csv_file, writer, total, pending, stop

    # resume support: load what is already saved
    if os.path.exists(OUTPUT_CSV):
        with open(OUTPUT_CSV, newline="", encoding="utf-8") as f:
            rd = csv.reader(f)
            next(rd, None)
            for row in rd:
                if row and row[0].startswith("http"):
                    seen.add(row[0])
                    dom_counts[host_of(row[0])] += 1
                    total += 1
        print(f"Resuming: {total} rows already saved")

    new_file = not os.path.exists(OUTPUT_CSV)
    csv_file = open(OUTPUT_CSV, "a", newline="", encoding="utf-8")
    writer = csv.writer(csv_file)
    if new_file:
        writer.writerow(["child_sitemap_url"])
        csv_file.flush()

    pool = ThreadPoolExecutor(max_workers=THREADS)
    pending = 1   # sentinel so we do not finish early while still submitting
    all_done.clear()

    domains = DOMAINS[:]
    random.Random(42).shuffle(domains)                  # mix websites so no group of sites is always first
    for domain in domains:
        submit(handle_domain, domain)

    with lock:
        pending -= 1
        if pending == 0:
            all_done.set()

    try:
        while not all_done.wait(1):
            if total >= TARGET_TOTAL:
                break
    except KeyboardInterrupt:
        print("Interrupted - rows saved so far are kept in the CSV")
    finally:
        stop = True
        pool.shutdown(wait=False, cancel_futures=True)
        csv_file.close()
        print(f"\nDone. {total} rows saved in {OUTPUT_CSV}")
        print(dict(dom_counts.most_common(10)), "...")


if __name__ == "__main__":
    run()
