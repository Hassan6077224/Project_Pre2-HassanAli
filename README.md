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
# There is a single file data_preprocessing.ipynb
# Filtering & Deduplication:
Removes 2,584 invalid rows by filtering for 6 valid categories (Education, Technology, Politics, Market, Health, Energy), verifying http URLs, stripping empty titles/content, and dropping duplicate URLs, content, and title-category pairs.
# Text & Metadata Cleaning: 
Strips HTML tags, URLs, emails, and extra whitespace from title and content, standardizes missing or "By ..." author strings to "Unknown", and removes 2,191 articles outside the 100–8,000 word count range.
# NLP Normalization:
Lowercases text, removes English stopwords (ENGLISH_STOP_WORDS), and keeps alphabetic tokens of at least 3 characters to create content_clean and title_clean.
# Export & Sample Generation: 
Saves the final 75,925 cleaned articles to output/articles_clean.csv, then reads back the processed outputs to export 100-row dummy CSV files (articles_clean_dummy.csv, articles_clean_with_domain_dummy.csv, and articles_clean_for_domain_dummy.csv).


# If we want to run this project using
