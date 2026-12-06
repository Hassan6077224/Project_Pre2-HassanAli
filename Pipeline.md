#End-to-End PipelineStage 
# 1: Sitemap Discovery (child_sitemaps.csv)
Starts with a dictionary of 99 seed domains spread across the 6 categories.
Checks each domain’s robots.txt (falling back to standard /sitemap.xml paths) and recursively traverses <sitemapindex> files up to depth 3.
Streams .xml and .xml.gz leaf <urlset> sitemaps, filtering for large article sitemaps containing at least 3,000 <loc> entries, and progressively saves up to 84 sitemaps per category (324 total discovered).
# Stage 2: Article URL Harvesting (article_urls.csv)
Reads child_sitemaps.csv and fetches all <loc> URLs across 16 worker threads.
Filters out non-article media/document extensions (.jpg, .pdf, .mp4, .zip, etc.), randomly shuffles the URLs to avoid chronological bias, and samples up to TARGET_PER_CAT × 2.0 (40,000 URLs per category) to buffer against dead links.
Deduplicates URLs and saves a pool of 216,815 candidate URLs.
# Stage 3: Tiered Multi-Threaded Scraping (articles.csv / articles.jsonl)
Resume & Queueing: Backs up existing outputs, loads previously scraped URLs to skip duplicates, and interleaves remaining URLs round-robin across categories so all 6 progress evenly. Enforces per-domain rate limiting via BoundedSemaphore.
# Tier 1 — Static HTTP (requests, 32–40 threads): 
Fast initial fetch. Passes HTML to trafilatura to extract title, author, date, and body text (requiring $\ge 500$ characters). If blocked (403, 429, 503) or empty/JS-rendered, forwards the URL to Tier 2.
# Tier 2 — Headless Chromium (Playwright, 3–4 threads): Renders JavaScript, blocks heavy assets (images, media, fonts, CSS) for speed, and scrolls down to trigger lazy-loaded content. If extraction fails, forwards the URL to Tier 3.
# Tier 3 — Headless Chrome (Selenium, 1–2 threads): Final browser fallback using eager page loading and mid-page scrolling. If extraction still fails, logs the URL as failed.Progressive Saving & Validation: Thread-safe locking appends each valid article immediately to disk (articles.csv or articles.jsonl) until category quotas (20,000/category) are met, followed by pandas quality checks for row counts, null values, and category distribution.   
