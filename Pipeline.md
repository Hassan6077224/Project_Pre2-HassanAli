# End-to-End PipelineStage 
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
# Tier 2 — Headless Chromium (Playwright, 3–4 threads): 
Renders JavaScript, blocks heavy assets (images, media, fonts, CSS) for speed, and scrolls down to trigger lazy-loaded content. If extraction fails, forwards the URL to Tier 3.
# Tier 3 — Headless Chrome (Selenium, 1–2 threads):
Final browser fallback using eager page loading and mid-page scrolling. If extraction still fails, logs the URL as failed.Progressive Saving & Validation: Thread-safe locking appends each valid article immediately to disk (articles.csv or articles.jsonl) until category quotas (20,000/category) are met, followed by pandas quality checks for row counts, null values, and category distribution.   
**Stage 4: Post-Scrape Validation & Preprocessing**
   * **Validation:** Ensuring exactly 20,000 articles per category and identifying parsing anomalies.
   * **Cleaning:** Rectifying mismatched target labels (e.g., repairing "Politics" and "Market" edgecases) and filtering outlier document lengths.
   * **Transformation:** Text tokenization, stop-word removal, and vectorization (TF-IDF for statistical models or Subword Tokenization for neural models).
   * **Splitting:** Generating stratified training, validation, and test datasets ($80/10/10$).

5. **Stage 5: Classifier Model Training**
   * **Supervised Classifiers:** Train multi-class classification models to recognize `Education`, `Technology`, `Politics`, `Market`, `Health`, and `Energy`.
   * **Comparative Evaluators:** Evaluate algorithms from baseline ML (Logistic Regression, Support Vector Machines) to transformer models (such as `DistilBERT` or `RoBERTa`).
   * **Performance Quality:** Output standard classification validation metrics (confusion matrices, ROC curves, F1-scores, precision, recall) to confirm dataset training accuracy.
## End-to-End Pipeline Summary

This project implements a 7-stage, end-to-end NLP engineering pipeline that transforms raw web sitemaps into a cleaned, clustered, summarized, and classified multi-domain news dataset across 6 categories (`Education`, `Technology`, `Politics`, `Market`, `Health`, `Energy`).

### Phase I: Distributed Data Collection & Cleaning
1. **Sitemap Discovery (`child_sitemaps.csv`):** Crawls `robots.txt` and XML sitemap trees across 99 seed domains (up to depth 3), filtering for high-volume `<urlset>` sitemaps ($\ge 3,000$ links) to yield 324 article sitemaps.
2. **URL Pool Generation (`article_urls.csv`):** Parses `.xml` and `.xml.gz` sitemaps across 16 worker threads, strips non-article media/document links, shuffles to remove chronological bias, and samples up to 40,000 candidate URLs per category (216,815 total).
3. **3-Tier Resumable Article Scraper (`articles.csv`):** Fetches and extracts clean full-text articles ($\ge 500$ chars via `trafilatura`) using per-domain rate limiting (`BoundedSemaphore`) and progressive thread-safe disk writes:
   * **Tier 1 (`requests`, 32–40 threads):** High-speed static HTTP fetching.
   * **Tier 2 (`Playwright`, 3–4 threads):** Headless Chromium rendering with asset blocking (`img`, `css`, `fonts`) and lazy-load scrolling for JS-heavy sites.
   * **Tier 3 (`Selenium`, 1–2 threads):** Final eager-load Chrome fallback before logging persistent failures.
4. **Post-Scrape Validation & Cleaning:** Audits dataset shape (`80,555` rows), nulls, and class balances, repairing malformed category labels and removing exact/near-duplicate entries.

### Phase II: Downstream NLP & Machine Learning
5. **Unsupervised Clustering & Topic Discovery:** Encodes articles using dense `Sentence-Transformer` embeddings, reduces dimensions via `UMAP`, and applies `HDBSCAN` / `K-Means` with `c-TF-IDF` to uncover granular sub-topics within each category and flag cross-domain syndicated duplicates.
6. **Automated Text Summarization:** Combines **extractive summarization** (`TextRank` / `LexRank` for factual key-sentence selection) with **abstractive summarization** (`BART` / `T5` / `Pegasus` for concise neural abstract generation), benchmarked using **ROUGE-1, ROUGE-2, ROUGE-L**, and **BERTScore**.
7. **Supervised Multi-Class Model Training:** Splits the cleaned corpus into stratified `80/10/10` (`train/val/test`) partitions, benchmarking **TF-IDF + Linear SVM / Logistic Regression** baselines against fine-tuned **DistilBERT / RoBERTa** classifiers on **Macro F1-Score**, precision, recall, and confusion matrices.
