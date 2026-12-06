"""Step 4 - scrape the articles.

Input : working_urls.csv   (column: url)
Output: articles.csv       (columns: title, url, author, published_date, content)

Three tiers, each article goes to the next tier only if the one before it failed:
  1) requests + trafilatura   (fast, most pages)
  2) Playwright               (JavaScript-rendered or bot-blocked pages)
  3) Selenium                 (whatever Playwright could not get)

Every article is written the moment it is scraped, so you can stop with Ctrl+C and run the script
again to resume. Do not open articles.csv in Excel while it runs.

Setup:  pip install requests pandas trafilatura lxml playwright selenium
        python -m playwright install chromium
Run:    python scrape_articles.py
"""
import csv
import json
import queue
import threading
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd
import requests
import trafilatura
from requests.adapters import HTTPAdapter

BASE = Path(__file__).resolve().parent

# ---------------- settings ----------------
URLS_CSV           = BASE / "working_urls.csv"      # needs a column named: url
OUTPUT_CSV         = BASE / "articles.csv"
TARGET_TOTAL       = 120000                         # stop after this many articles (use 50 for a quick test)
STATIC_THREADS     = 40
PLAYWRIGHT_THREADS = 3
SELENIUM_THREADS   = 1
PER_DOMAIN         = 4                              # max parallel requests per website
MIN_CHARS          = 500                            # shorter text = not a real article
COLUMNS = ["title", "url", "author", "published_date", "content"]
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

session = requests.Session()
session.headers.update({"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
session.mount("https://", HTTPAdapter(pool_connections=100, pool_maxsize=STATIC_THREADS * 2))
session.mount("http://",  HTTPAdapter(pool_connections=100, pool_maxsize=STATIC_THREADS * 2))

# ---------------- shared state ----------------
lock = threading.Lock()
stats = Counter()
done = set()
stop = threading.Event()
static_finished, playwright_finished = threading.Event(), threading.Event()
url_q, pw_q, sel_q = queue.Queue(), queue.Queue(), queue.Queue()
dom_sems, tl = {}, threading.local()


def dom_sem(url):
    d = urlparse(url).netloc.lower()
    with lock:
        if d not in dom_sems:
            dom_sems[d] = threading.BoundedSemaphore(PER_DOMAIN)
        return dom_sems[d]


def target_reached():
    return len(done) >= TARGET_TOTAL


# ---------------- extraction + progressive saving ----------------
def extract(html, url):
    if not html:
        return None
    try:
        js = trafilatura.extract(html, url=url, output_format="json", with_metadata=True,
                                 include_comments=False, include_tables=False)
        if not js:
            return None
        art = json.loads(js)
        if len(art.get("text") or "") < MIN_CHARS:
            return None
        return art
    except Exception:
        return None


def append_row(row):
    for _ in range(90):                        # waits up to ~3 minutes
        try:
            with open(OUTPUT_CSV, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)
            return True
        except PermissionError:
            time.sleep(2)                      # file is open elsewhere, wait and retry
    return False


def save(url, art, method):
    row = [art.get("title") or "", url, art.get("author") or "",
           art.get("date") or "", art["text"]]
    with lock:
        if target_reached() or url in done:
            return
        if not append_row(row):
            return
        done.add(url)
        stats[method] += 1


# ================= TIER 1: static (requests) =================
def fetch_static(url):
    try:
        with dom_sem(url):
            r = session.get(url, timeout=(5, 15))
        if r.status_code == 200 and "html" in r.headers.get("content-type", ""):
            return 200, r.text
        return r.status_code, None
    except Exception:
        return None, None


def static_worker():
    while not stop.is_set():
        try:
            url = url_q.get_nowait()
        except queue.Empty:
            return
        try:
            if target_reached() or url in done:
                continue
            status, html = fetch_static(url)
            art = extract(html, url)
            if art:
                save(url, art, "static")
            elif status in (None, 200, 202, 403, 429, 503):
                pw_q.put(url)                  # JS-rendered or blocked -> Playwright
            else:
                with lock:
                    stats["failed"] += 1
        except Exception:
            with lock:
                stats["failed"] += 1           # never let one bad page kill the thread


# ================= TIER 2: Playwright =================
def get_context():
    if getattr(tl, "ctx", None) is None:
        from playwright.sync_api import sync_playwright
        tl.pw = sync_playwright().start()
        tl.browser = tl.pw.chromium.launch(headless=True)
        tl.ctx = tl.browser.new_context(user_agent=UA, locale="en-US")
        tl.ctx.route("**/*", lambda route: route.abort()
                     if route.request.resource_type in ("image", "media", "font", "stylesheet")
                     else route.continue_())
    return tl.ctx


def close_playwright():
    for name in ("ctx", "browser"):
        try:
            getattr(tl, name).close()
        except Exception:
            pass
    try:
        tl.pw.stop()
    except Exception:
        pass
    tl.ctx = None


def fetch_playwright(url):
    page = None
    try:
        with dom_sem(url):
            page = get_context().new_page()
            page.goto(url, wait_until="domcontentloaded", timeout=25000)
            page.wait_for_timeout(1500)        # let JavaScript render
            page.mouse.wheel(0, 3000)          # trigger lazy-loaded text
            page.wait_for_timeout(500)
            return page.content()
    except Exception as e:
        if any(w in str(e).lower() for w in ("closed", "crash", "disconnected")):
            close_playwright()                 # browser died: restart on the next url
        return None
    finally:
        try:
            page.close()
        except Exception:
            pass


def playwright_worker():
    try:
        while not stop.is_set():
            try:
                url = pw_q.get(timeout=2)
            except queue.Empty:
                if static_finished.is_set():
                    return
                continue
            try:
                if target_reached() or url in done:
                    continue
                art = extract(fetch_playwright(url), url)
                if art:
                    save(url, art, "playwright")
                else:
                    sel_q.put(url)             # Playwright failed -> Selenium
            except Exception:
                sel_q.put(url)
    finally:
        close_playwright()


# ================= TIER 3: Selenium =================
def get_driver():
    if getattr(tl, "driver", None) is None:
        from selenium import webdriver
        from selenium.webdriver.chrome.options import Options
        opts = Options()
        opts.add_argument("--headless=new")
        opts.add_argument("--no-sandbox")
        opts.add_argument("--disable-dev-shm-usage")
        opts.add_argument("--disable-gpu")
        opts.add_argument(f"--user-agent={UA}")
        opts.page_load_strategy = "eager"
        opts.add_experimental_option("prefs", {"profile.managed_default_content_settings.images": 2})
        tl.driver = webdriver.Chrome(options=opts)
        tl.driver.set_page_load_timeout(30)
    return tl.driver


def close_driver():
    try:
        tl.driver.quit()
    except Exception:
        pass
    tl.driver = None


def fetch_selenium(url):
    try:
        with dom_sem(url):
            d = get_driver()
            d.get(url)
            time.sleep(2)
            d.execute_script("window.scrollTo(0, document.body.scrollHeight / 2);")
            time.sleep(0.5)
            return d.page_source
    except Exception:
        close_driver()
        return None


def selenium_worker():
    try:
        while not stop.is_set():
            try:
                url = sel_q.get(timeout=2)
            except queue.Empty:
                if playwright_finished.is_set():
                    return
                continue
            try:
                if target_reached() or url in done:
                    continue
                art = extract(fetch_selenium(url), url)
                if art:
                    save(url, art, "selenium")
                else:
                    with lock:
                        stats["failed"] += 1
            except Exception:
                with lock:
                    stats["failed"] += 1
    finally:
        close_driver()


# ================= RUN =================
def run():
    if not URLS_CSV.exists():
        raise SystemExit(f"{URLS_CSV.name} not found. Run find_sitemaps.py, build_url_pool.py and "
                         f"validate_urls.py first.")

    # ---- resume: load what is already saved ----
    if OUTPUT_CSV.exists():
        old = pd.read_csv(OUTPUT_CSV, usecols=["url"], engine="python", on_bad_lines="skip")
        done.update(old["url"].dropna())
        print("Resuming with", len(done), "articles already saved")
    else:
        append_row(COLUMNS)                    # write the header once

    # ---- queue only urls that are not scraped yet, in random order ----
    urls = pd.read_csv(URLS_CSV, usecols=["url"]).dropna().drop_duplicates("url")
    todo = urls[~urls["url"].isin(done)].sample(frac=1, random_state=1)["url"].tolist()
    for u in todo:
        url_q.put(u)
    print("URLs queued:", url_q.qsize())

    # ---- start threads ----
    s_th = [threading.Thread(target=static_worker,     daemon=True) for _ in range(STATIC_THREADS)]
    p_th = [threading.Thread(target=playwright_worker, daemon=True) for _ in range(PLAYWRIGHT_THREADS)]
    x_th = [threading.Thread(target=selenium_worker,   daemon=True) for _ in range(SELENIUM_THREADS)]
    all_th = s_th + p_th + x_th
    for t in all_th:
        t.start()

    t0 = time.time()
    try:
        while True:
            time.sleep(15)
            if not any(t.is_alive() for t in s_th):
                static_finished.set()
            if static_finished.is_set() and not any(t.is_alive() for t in p_th):
                playwright_finished.set()
            if target_reached():
                stop.set()
            alive_static = sum(t.is_alive() for t in s_th)
            print(f"{int(time.time() - t0) // 60}m | saved={len(done)}/{TARGET_TOTAL} "
                  f"| static={stats['static']} playwright={stats['playwright']} "
                  f"selenium={stats['selenium']} failed={stats['failed']} "
                  f"| queues: pw={pw_q.qsize()} sel={sel_q.qsize()} | static threads alive={alive_static}")
            if not any(t.is_alive() for t in all_th):
                break
    except KeyboardInterrupt:
        print("Stopping... saved rows are kept, run the script again to resume.")
        stop.set()
    finally:
        for t in all_th:
            t.join(timeout=30)
        print("\nFinished:", len(done), "articles saved")


if __name__ == "__main__":
    run()
