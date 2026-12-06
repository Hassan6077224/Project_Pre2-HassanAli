================================================================================
STAGE 1: SITEMAP DISCOVERY
================================================================================
  [Seed Domains: 99 sites across 6 Categories]
                      │
                      ▼
       Fetch robots.txt / root sitemap.xml
                      │
                      ▼
       ┌───► Is it <sitemapindex>? ──(Yes, depth < 3)──► Queue child sitemaps ──┐
       │              │                                                         │
       │             (No: <urlset>)                                             │
       │              ▼                                                         │
       │     Count <loc> entries >= 3,000? ──(No)──► Discard                    │
       │              │                                                         │
       │            (Yes)                                                       │
       └──────────────┼─────────────────────────────────────────────────────────┘
                      ▼
          [Save to child_sitemaps.csv] (324 sitemaps)

================================================================================
STAGE 2: URL POOL GENERATION
================================================================================
  [Load child_sitemaps.csv] ──► Fetch & decompress (.xml / .gz) via 16 threads
                                              │
                                              ▼
                                Filter out media/file extensions
                                Shuffle & sample (up to 40k/category)
                                              │
                                              ▼
                              [Save to article_urls.csv] (216,815 URLs)

================================================================================
STAGE 3: 3-TIER RESUMABLE ARTICLE SCRAPER
================================================================================
  [Load article_urls.csv] + [Load existing articles.csv to resume]
                      │
                      ▼
       Filter out already-scraped URLs & interleave by category
                      │
                      ▼
         ┌─────────────────────────┐
         │    Main Queue (url_q)   │
         └────────────┬────────────┘
                      │ (Domain Semaphore: max 3-4 req/domain)
                      ▼
  ┌───────────────────────────────────────┐
  │ TIER 1: Static Fetch (requests)       │
  │ 32–40 Threads                         │
  └───────────────────┬───────────────────┘
                      │
               Trafilatura >= 500 chars?
               ├── (Yes) ──────────────────────────────► [Save to CSV/JSONL]
               └── (No: 200 empty / 403 / 429 / 503)            ▲
                      │                                         │
                      ▼                                         │
  ┌───────────────────────────────────────┐                     │
  │ TIER 2: Playwright (Chromium)         │                     │
  │ 3–4 Threads (blocks img/css/fonts)    │                     │
  └───────────────────┬───────────────────┘                     │
                      │                                         │
               Trafilatura >= 500 chars?                        │
               ├── (Yes) ───────────────────────────────────────┤
               └── (No)                                         │
                      │                                         │
                      ▼                                         │
  ┌───────────────────────────────────────┐                     │
  │ TIER 3: Selenium (Chrome WebDriver)   │                     │
  │ 1–2 Threads (eager load + scroll)     │                     │
  └───────────────────┬───────────────────┘                     │
                      │                                         │
               Trafilatura >= 500 chars?                        │
               ├── (Yes) ───────────────────────────────────────┘
               └── (No) ──► [Log as Failed]

================================================================================
STAGE 4: POST-SCRAPE VALIDATION & CLEANING
================================================================================
  [articles.csv] ──► Check df.shape (80,555 rows), nulls, & category counts
                      │
                      ▼
       Fix malformed category rows & drop duplicates / short noise
                      │
                      ▼
            [Clean Corpus Ready]
                      │
        ┌─────────────┼─────────────┐
        ▼             ▼             ▼
================================================================================
STAGE 5: CLUSTERING & TOPIC DISCOVERY (Unsupervised)
================================================================================
  [Clean Article Text]
          │
          ▼
  Generate Dense Embeddings (Sentence-Transformers / TF-IDF)
          │
          ▼
  Dimensionality Reduction (UMAP / PCA)
          │
          ▼
  Cluster Articles (HDBSCAN / K-Means) & Extract Keywords (c-TF-IDF / BERTopic)
          │
          ▼
  [Sub-topic Clusters & Near-Duplicate Detection]

================================================================================
STAGE 6: AUTOMATED SUMMARIZATION (Extractive & Abstractive)
================================================================================
  [Clean Article Text / Cluster Documents]
          │
          ├──► Extractive Path: TextRank / LexRank (Key Sentence Selection)
          │
          └──► Abstractive Path: Fine-tuned BART / T5 / Pegasus
                      │
                      ▼
       Evaluate Summaries (ROUGE-1, ROUGE-2, ROUGE-L, BERTScore)
                      │
                      ▼
       [Save Enriched Dataset: articles_enriched.csv (with Summaries & Clusters)]

================================================================================
STAGE 7: SUPERVISED MODEL TRAINING & EVALUATION
================================================================================
  [Clean Text + Engineered Features]
          │
          ▼
  Stratified Split: Train (80%) / Validation (10%) / Test (10%)
          │
          ├──► Baseline Models: TF-IDF + Logistic Regression / Linear SVM / Naive Bayes
          │
          └──► Deep Learning: Fine-tuned Transformer (DistilBERT / RoBERTa)
                      │
                      ▼
       Evaluate on Unseen Test Set (Macro F1-Score, Precision, Recall, Confusion Matrix)
                      │
                      ▼
       [Export Trained Model Weights & Inference Pipeline]