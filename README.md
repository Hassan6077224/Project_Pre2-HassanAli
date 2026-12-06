# Project_Pre2-HassanAli
This is scraper build to scrap the news articles from the website and evaluate their categories.
# How to run this project safely ?
# If we want to run the project using .ipynb files then we should have a knowledge of these files.
# First move to the scrapping Folder
# 50K_articles_urls.ipynb 
It contains the code to get the sitemaps for scraping the articles using their child_sitemaps Each sitemap contain almost 3000 working url
# Scraping_artiles.ipynb
It contains the code to get the urls from the child_sitemaps
# Complete_articles.ipynb
It contains the code to scrap the artilces completely containing the columns "url,title,author,published_date,content,category"
# Then move to the Preprocessing Folder (Data Cleaning)
# This is a single file process (data_preprocessing.ipynb) so we just give the summary of what we have done in this.
# Filtering & Deduplication:
Removes 2,584 invalid rows by filtering for 6 valid categories (Education, Technology, Politics, Market, Health, Energy), verifying http URLs, stripping empty titles/content, and dropping duplicate URLs, content, and title-category pairs.
# Text & Metadata Cleaning: 
Strips HTML tags, URLs, emails, and extra whitespace from title and content, standardizes missing or "By ..." author strings to "Unknown", and removes 2,191 articles outside the 100–8,000 word count range.
# NLP Normalization:
Lowercases text, removes English stopwords (ENGLISH_STOP_WORDS), and keeps alphabetic tokens of at least 3 characters to create content_clean and title_clean.
# Export & Sample Generation: 
Saves the final 75,925 cleaned articles to output/articles_clean.csv, then reads back the processed outputs to export 100-row dummy CSV files (articles_clean_dummy.csv, articles_clean_with_domain_dummy.csv, and articles_clean_for_domain_dummy.csv).
# Summarization
# This is a single file process (Summarizer.py) so we just give the summary of what we have done in this.
# Configuration & API Setup: 
Loads runtime settings from summarization/config.json and API keys (GEMINI_API_KEY_n, GROQ_API_KEY_n) from .env, supporting both test (limited subset) and production (full dataset) modes.
# Dataset Validation & Resume Logic: 
Reads the preprocessed dataset, validates required columns and unique article url identifiers, and checks the existing output CSV so previously summarized articles are skipped on restart.
# Batching & Multi-Provider Concurrency:
Splits unprocessed articles into batches and distributes them round-robin across a pool of ThreadPoolExecutor workers running Gemini and Groq clients in parallel.
# Structured Prompting & Retry Handling:
Prompts the LLMs to return strict JSON containing up-to-five-sentence summaries mapped to exact article URLs, using exponential backoff retries for failed or incomplete batches.
# Checkpointing & Reporting:
Appends completed rows to the output CSV in periodic checkpoints (SAVE_EVERY) and writes an atomic JSON run-summary report with throughput and failure metrics upon completion.
# If we want to run this project using
