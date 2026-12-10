# News Article Processing, Clustering and Classification

A pipeline that collects news articles from six topic areas (education, technology, politics, markets, health and energy), cleans them, summarizes every article with LLM APIs, groups the articles with clustering, and trains a transformer classifier (DistilRoBERTa) on the resulting groups.

## Pipeline overview

| Stage | Where | What it does |
|---|---|---|
| 1. Scraping | `scrapping/` | Finds news sitemaps, builds a list of article URLs, checks which ones work, and scrapes the articles |
| 2. Cleaning | `Preprocessing/` | Removes bad rows and duplicates, cleans the text, authors and dates, and filters by length |
| 3. Summarization | `summarization/` | Summarizes each article in at most 5 sentences using the Gemini and Groq APIs |
| 4. Clustering | `Clustering & Model_training/clustering.ipynb` | Embeds the articles, clusters them with K-Means, and labels the clusters |
| 5. Classification | `Clustering & Model_training/model_training.ipynb` | Trains and evaluates a classifier on the labeled articles |

## Getting started

### Requirements

- Python 3.11 or newer
- Git
- Google Chrome (only needed for the Selenium step of the scraper)

### 1. Clone the repository

```bash
git clone https://github.com/Hassan6077224/Project_Pre2-HassanAli.git
```

### 2. Go to the project root folder

```bash
cd Project_Pre2-HassanAli
```

`requirements.txt` is in this folder. **Run every command in this guide from here.** The summarizer reads its `.env` file from the folder where you start it.

### 3. Create and activate a virtual environment

```bash
python -m venv .venv
```

Windows (PowerShell):

```powershell
.venv\Scripts\Activate.ps1
```

If PowerShell blocks the script, run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` and try again.

macOS / Linux:

```bash
source .venv/bin/activate
```

### 4. Install the requirements

```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

This installs everything for all stages. The machine-learning packages (PyTorch and Transformers) are a large download, so it can take a while.

### 5. Install the browser used by the scraper

```bash
python -m playwright install chromium
```

### 6. Add your API keys

The summarizer needs API keys for Gemini and Groq. Create a file named `.env` in the project root and add one line per key:

```env
GEMINI_API_KEY_1=your-gemini-key
GEMINI_API_KEY_2=your-gemini-key
GROQ_API_KEY_1=your-groq-key
```

The number of keys must match the number of workers set in `summarization/config.json` (`gemini_workers` and `groq_workers`). The script stops with a clear message if a key is missing.

> The `.env` file is listed in `.gitignore`. Never commit it or paste your keys anywhere public.

### 7. Check the installation

```bash
python -c "import pandas, requests, trafilatura, groq; from google import genai; print('Everything is installed')"
```

> **Note:** the repository contains code only. Scraped data, cleaned data, embeddings, clusters, trained models and API keys are not stored in it. You create them by running the pipeline in the order described below.

## Project structure

```
Project_Pre2-HassanAli/
├── requirements.txt            Python packages for the whole project
├── .gitignore
├── .env                        API keys (you create it, not in the repository)
│
├── scrapping/                  Stage 1: scraping
│   ├── find_sitemaps.py
│   ├── build_url_pool.py
│   ├── validate_urls.py
│   └── scrape_articles.py
│
├── Preprocessing/              Stage 2: cleaning
│   ├── data_preprocessing.py
│   └── input/                  put the scraped articles.csv here
│
├── summarization/              Stage 3: summaries with LLM APIs
│   ├── summarizer.py
│   └── config.json
│
├── Clustering & Model_training/                 Stages 4 and 5: clustering and classification
│   ├── clustering.ipynb
│   └── model_training.ipynb
│
└── (created when you run the pipeline, not in the repository)
    ├── Processed_Data/         summarized data (later with cluster labels) and embeddings
    ├── Cluster_Data/           K-Means models, cluster assignments and the elbow plot
    ├── Train-Test-Data/        train, validation and test files
    └── Model_Result/           trained classifier
```

## Pipeline scripts

Run the scripts in the order below, always from the project root. Every long-running script saves its progress as it goes, so you can stop it with `Ctrl+C` and start it again to resume.

For a quick test, change `TARGET_TOTAL` at the top of the script to a small number (for example `50`) before running it.

### Stage 1: Scraping (`scrapping/`)

The four scripts form a chain. Each one reads the file the previous one wrote, and all of them save their files in the `scrapping/` folder.

| Script | What it does | Reads | Writes |
|---|---|---|---|
| `find_sitemaps.py` | Looks at the news sites listed in `DOMAINS`, follows their sitemap files, and keeps the child sitemaps that hold at least 3000 URLs (at most 12 per site) | the site list in the script | `child_sitemaps.csv` |
| `build_url_pool.py` | Takes an equal random share of article URLs from every child sitemap | `child_sitemaps.csv` | `article_urls.csv` |
| `validate_urls.py` | Checks every URL and keeps only pages that load (HTTP 200, HTML) | `article_urls.csv` | `working_urls.csv` |
| `scrape_articles.py` | Downloads the articles and extracts the title, author, date and text | `working_urls.csv` | `articles.csv` |

```bash
python scrapping/find_sitemaps.py
python scrapping/build_url_pool.py
python scrapping/validate_urls.py
python scrapping/scrape_articles.py
```

Things to know:

- `build_url_pool.py` does not rebuild `article_urls.csv` if the file already exists. Delete the file first to rebuild it.
- `scrape_articles.py` works in three steps, and an article moves to the next step only if the previous one failed: (1) `requests` with `trafilatura`, (2) Playwright for pages that need JavaScript, (3) Selenium for the rest. Text shorter than 500 characters is not counted as an article.
- Do not open `articles.csv` in Excel while the scraper is running.
- Output columns of `articles.csv`: `title`, `url`, `author`, `published_date`, `content`.

### Stage 2: Cleaning (`Preprocessing/data_preprocessing.py`)

Cleans the scraped articles. First copy the scraper output into the input folder (create the folder if it does not exist):

```bash
# Windows (PowerShell)
copy scrapping\articles.csv Preprocessing\input\articles.csv

# macOS / Linux
cp scrapping/articles.csv Preprocessing/input/articles.csv
```

Then run it:

```bash
python Preprocessing/data_preprocessing.py
```

Or point it at the file directly (paths are relative to the `Preprocessing/` folder):

```bash
python Preprocessing/data_preprocessing.py --input ../scrapping/articles.csv --output-dir output
```

What it does, in order:

1. Removes rows with a bad URL or empty title and content, and removes duplicates (by URL, by content and by title).
2. Cleans the text: HTML tags, links, e-mail addresses, odd characters and extra spaces.
3. Cleans author names, standardizes dates (impossible dates are left empty) and adds a `word_count` column.
4. Keeps articles between 100 and 8000 words.
5. Optionally keeps English articles only and removes repeated boilerplate lines.
6. Adds `content_clean` and `title_clean` columns (lowercase text without stopwords).

Output: `Preprocessing/output/articles_clean.csv` with the columns `title`, `url`, `author`, `published_date`, `content`, `word_count`, `content_clean`, `title_clean`.

All options (minimum and maximum words, language filter, boilerplate filter, stopword list, output names) are in the `CONFIG` dictionary at the top of the script.

### Stage 3: Summarization (`summarization/summarizer.py`)

Asks the Gemini and Groq APIs for a summary of at most 5 sentences for every article. It sends batches of articles in parallel (one worker per API key), checks that every article came back with a summary, and retries failed requests and missing summaries with a growing delay.

```bash
python summarization/summarizer.py
```

Settings are in `summarization/config.json`:

- `mode`: `test` summarizes only the first `test_limit` articles and writes to separate test files. `production` runs on the full dataset.
- `input_file` and the output and log file paths, relative to the project root.
- `gemini_model` and `groq_model`, `gemini_workers` and `groq_workers`, `batch_size`, `save_every`, and the retry settings.

Things to know:

- **Start with `"mode": "test"`** to check your keys and the output before the full run, because the full run uses a lot of API quota.
- The input CSV must contain these columns, otherwise the script stops with an error: `title`, `url`, `author`, `published_date`, `content`, `category`, `word_count`, `content_clean`, `title_clean`, `domain`. The `url` column identifies each article and must be unique.
- The output is the input data plus a `summary` column. Summaries are appended to the output file in groups, and articles that already have a summary are skipped when you run the script again.
- A run summary (counts, failed rows, timing) is written as a JSON file, and a log file records every step.

### Stage 4: Clustering (`Clustering & Model_training/clustering.ipynb`)

Groups the summarized articles into topic clusters and names the clusters. Read [Running the notebooks](#running-the-notebooks) below before you start.

**Input:** `Processed_Data/processed_data.csv` (the output of Stage 3, with the `title_clean` and `summary` columns).

The notebook works in four steps:

1. **Embeddings.** Turns every title (`title_clean`) and every summary into a vector with the `sentence-transformers/all-MiniLM-L6-v2` model (384 numbers per text, at most 256 tokens). Titles and summaries are embedded separately, in chunks of 5000 articles that are saved as they finish, so an interrupted run can be resumed. Saved in `Processed_Data/`:
   - `embedding_title_clean.npz` and `embedding_summary.npz` (one file per column)
   - `embedding.npz` (both together with the article ids) and `embedding_meta.json`
   - `embedding_chunks_.../` (the temporary chunk files)

   This is the slowest step, and a GPU is recommended (the notebook uses half precision on a CUDA GPU). If the two `.npz` files already exist, skip the embedding cell: the clustering cell loads them.

2. **K-Means.** Joins the title and summary vectors into one 768-number vector per article and trains K-Means for every k from 2 to 10 (k-means++ start, 10 restarts, fixed seed 42). Saved in `Cluster_Data/intermediate/`:
   - `kmeans_k<k>.joblib` (the trained model for each k)
   - `assignments_k<k>.csv` (the cluster number of every article)
   - `kmeans_elbow_plot.png` (inertia for each k, used to choose the number of clusters)

3. **Review the clusters (k = 6).** Adds the k = 6 cluster numbers to the data as a `cluster_id` column and prints sample titles from every cluster. If the data still has the original site `category` column, it is shown in brackets next to each title for comparison. Use these samples to understand what each cluster is about.

4. **Name the clusters.** A dictionary in the notebook maps each cluster number to a category name and writes it to a new `final_category` column:

   | Cluster | 0 | 1 | 2 | 3 | 4 | 5 |
   |---|---|---|---|---|---|---|
   | Category | Politics | Health | Market | Energy | Technology | Education |

**Output:** steps 3 and 4 save back into `Processed_Data/processed_data.csv`, which gets two new columns, `cluster_id` and `final_category`. This is the input of Stage 5.

> The category names were chosen by reading the sample titles of each cluster. If you change the data, the embedding model, `k` or the seed, the cluster numbers change. Read the samples again and update the dictionary before you use the labels.

### Stage 5: Classification (`Clustering & Model_training/model_training.ipynb`)
## Trained Model is on this link "https://drive.google.com/drive/folders/1P7tuYF4dk2V5G8A71kRrHe6jbnShWQd3?usp=drive_link" Download, create the folder named"Model_Result" in the root folder and paste this best_model

Trains a classifier that predicts the cluster category (`final_category`) from an article's title and summary.

**Input:** `Processed_Data/processed_data.csv` with the `final_category` column from Stage 4.

1. **Split the data.** Drops rows without `final_category`, `title` or `content`, removes the old `category` column, and balances the data so that every category has as many articles as the smallest one. It then splits the data into 80% training, 10% validation and 10% test (seed 42). Saved in `Train-Test-Data/`: `train.csv`, `val.csv`, `test.csv` and `balanced_data.csv`.

2. **Train.** Fine-tunes `distilroberta-base`. Each article becomes the text `Title: ... Summary: ...` (at most 512 tokens).

   | Setting | Value |
   |---|---|
   | Epochs | 6 |
   | Batch size | 16 |
   | Learning rate | 2e-5 |
   | Weight decay | 0.01 |
   | Mixed precision (fp16) | on when a GPU is available |

   The model is evaluated on the validation set after every epoch, and the epoch with the best accuracy is kept. Saved in `Model_Result/distilroberta_classifier/`: the final model in `best_model/` and a checkpoint folder for each epoch.

3. **Test.** Loads `best_model/`, predicts the categories of `test.csv`, and prints accuracy, weighted precision, recall and F1, plus a classification report for every category.

4. **Error analysis.** Prints the confusion matrix, and lists the Technology articles that were classified as another category and the other articles that were classified as Technology, with example titles.

5. **Try new articles.** Predicts the category (with a confidence value) of 10 example articles written in the notebook. Replace the examples with your own to test other texts.

6. **ROC-AUC.** Prints the multiclass ROC-AUC (one-vs-rest and one-vs-one, weighted) and the ROC-AUC of every category.

### Running the notebooks

- Open the notebooks from the `Clustering & Model_training/` folder and select the `.venv` environment as the kernel. Every path in them starts with `../` (for example `../Processed_Data`), so the notebooks must stay inside `Clustering & Model_training/`. This is different from the scripts above, which you start from the project root.
- Run the cells from top to bottom. Later cells use variables created by earlier ones (for example, the split cell defines `SPLIT_DIR` and the training cell defines `MODEL`). After restarting the kernel, run these setup cells again before the test cells.
- The first run downloads the pretrained models (`all-MiniLM-L6-v2` and `distilroberta-base`) and the accuracy metric from the Hugging Face Hub, so you need an internet connection.
- Embedding and training are slow on a CPU, and a GPU is strongly recommended. If you use Google Colab, upload the input files and change the paths at the top of the cells.
