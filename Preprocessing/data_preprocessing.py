"""Data preprocessing: clean the scraped articles.

Input : input/articles.csv   (columns: title, url, author, published_date, content)
Output: output/articles_clean.csv
        (title, url, author, published_date, content, word_count, content_clean, title_clean)

Steps: drop bad/duplicate rows -> clean the text -> clean authors and dates -> length filter
       -> optional language filter -> normalized text columns -> save.

Run:  python data_preprocessing.py
      python data_preprocessing.py --input input/articles.csv --output-dir output
"""
import argparse
import html
import re
import unicodedata
from collections import Counter
from pathlib import Path

import pandas as pd

BASE = Path(__file__).resolve().parent

CONFIG = {
    # ---------- input / output ----------
    "input_file": "input/articles.csv",
    "output_dir": "output",                    # created if missing
    "output_csv": "articles_clean.csv",
    "save_parquet": False,                     # needs: pip install pyarrow
    "output_parquet": "articles_clean.parquet",
    "columns_out": ["title", "url", "author", "published_date", "content",
                    "word_count", "content_clean", "title_clean"],

    # ---------- filters ----------
    "min_words": 100,
    "max_words": 8000,
    "min_year": 2000,                          # earlier dates are treated as errors
    "drop_duplicate_titles": True,
    "standardize_dates": True,                 # write cleaned dates (YYYY-MM-DD HH:MM:SS) back to the file
    "english_only": False,                     # needs: pip install langdetect (slow on large data)
    "remove_boilerplate": False,               # drops lines repeated in >= boilerplate_min_count sampled articles
    "boilerplate_min_count": 100,

    # ---------- normalized text columns ----------
    "make_clean_text": True,                   # adds content_clean and title_clean
    "min_token_len": 3,
    "stopwords": "sklearn",                    # "sklearn" (falls back to "builtin" if not installed) or "builtin"

    "random_state": 42,
}

BUILTIN_STOPWORDS = """a about above after again against all am an and any are as at be because been before
being below between both but by can did do does doing down during each few for from further had has
have having he her here hers herself him himself his how i if in into is it its itself just me more
most my myself no nor not of off on once only or other our ours ourselves out over own same she should
so some such than that the their theirs them themselves then there these they this those through to too
under until up very was we were what when where which while who whom why will with you your yours
yourself yourselves also would could may might said says say one two new like get got"""

URL_RE   = re.compile(r"https?://\S+|www\.\S+")
EMAIL_RE = re.compile(r"\S+@\S+\.\S+")
TAG_RE   = re.compile(r"<[^>]+>")
SPACE_RE = re.compile(r"[ \t\u00a0]+")
NL_RE    = re.compile(r"\n{3,}")
TOKEN_RE = re.compile(r"[a-z]+")
REQUIRED = ["title", "url", "author", "published_date", "content"]


def resolve(path):
    p = Path(path)
    return p if p.is_absolute() else BASE / p


# ---------------- 1. load ----------------
def load(path):
    df = pd.read_csv(path, engine="python", on_bad_lines="skip")
    print("loaded", path, df.shape)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise SystemExit(f"Input is missing columns {missing}. Found: {df.columns.tolist()}")
    if "category" in df.columns:
        print("note: ignoring the old 'category' column")
    df = df[REQUIRED].copy()
    print((df.isna().mean().round(3)).to_string(), "\n")
    return df


# ---------------- 2. bad rows and duplicates ----------------
def drop_bad_and_duplicates(df):
    n0 = len(df)
    df = df[df["url"].astype(str).str.startswith("http")].copy()
    df = df.dropna(subset=["title", "content"])
    df["title"] = df["title"].astype(str).str.strip()
    df["content"] = df["content"].astype(str).str.strip()
    df = df[(df["title"] != "") & (df["content"] != "")]

    df = df.drop_duplicates("url").drop_duplicates("content")
    if CONFIG["drop_duplicate_titles"]:
        df = df.drop_duplicates("title")
    print(f"bad rows and duplicates: removed {n0 - len(df)} rows -> {len(df)} left")
    return df


# ---------------- 3. text cleaning ----------------
def clean_text(s):
    if not isinstance(s, str):
        return ""
    s = html.unescape(s)
    s = unicodedata.normalize("NFKC", s)
    s = TAG_RE.sub(" ", s)
    s = URL_RE.sub(" ", s)
    s = EMAIL_RE.sub(" ", s)
    s = s.replace("\u200b", "").replace("\ufeff", "")
    s = SPACE_RE.sub(" ", s)
    s = re.sub(r" ?\n ?", "\n", s)
    s = NL_RE.sub("\n\n", s)
    return s.strip()


def remove_boilerplate(df):
    cnt = Counter()
    for text in df["content"].sample(min(5000, len(df)), random_state=CONFIG["random_state"]):
        for line in set(text.split("\n")):
            if 15 < len(line) < 200:
                cnt[line] += 1
    junk = {line for line, c in cnt.items() if c >= CONFIG["boilerplate_min_count"]}
    print("boilerplate lines removed:", len(junk))
    df["content"] = df["content"].map(lambda t: "\n".join(l for l in t.split("\n") if l not in junk))
    return df


def clean_texts(df):
    df["content"] = df["content"].map(clean_text)
    df["title"] = df["title"].map(clean_text)
    if CONFIG["remove_boilerplate"]:
        df = remove_boilerplate(df)
    n0 = len(df)
    df = df[(df["content"].str.strip() != "") & (df["title"].str.strip() != "")].copy()
    if n0 != len(df):
        print(f"empty after cleaning: removed {n0 - len(df)} rows")
    df["word_count"] = df["content"].str.split().str.len()
    print(df["word_count"].describe().round(1).to_string(), "\n")
    return df


# ---------------- 4. authors, dates, length ----------------
def parse_dates(series):
    try:
        d = pd.to_datetime(series, errors="coerce", utc=True, format="ISO8601")
    except (ValueError, TypeError):                      # older pandas without format="ISO8601"
        d = pd.to_datetime(series, errors="coerce", utc=True)
    return d.dt.tz_localize(None)


def clean_authors_dates_length(df):
    df["author"] = (df["author"].fillna("").astype(str)
                    .str.replace(r"(?i)^\s*by\s+", "", regex=True)
                    .str.replace(r"\s+", " ", regex=True).str.strip())
    df.loc[df["author"].isin(["", "nan", "None"]), "author"] = "Unknown"

    d = parse_dates(df["published_date"])
    bad = (d < pd.Timestamp(f"{CONFIG['min_year']}-01-01")) | (d > pd.Timestamp.today())
    d[bad] = pd.NaT
    if CONFIG["standardize_dates"]:
        df["published_date"] = d.dt.strftime("%Y-%m-%d %H:%M:%S")
    print(f"dates: {int(d.isna().sum())} missing or invalid of {len(d)}",
          "(written back as YYYY-MM-DD HH:MM:SS)" if CONFIG["standardize_dates"] else "(original dates kept)")

    n0 = len(df)
    df = df[(df["word_count"] >= CONFIG["min_words"]) & (df["word_count"] <= CONFIG["max_words"])].copy()
    print(f"length filter: removed {n0 - len(df)} rows -> {len(df)} left")
    return df


# ---------------- 5. optional language filter ----------------
def english_only(df):
    from langdetect import DetectorFactory, detect
    DetectorFactory.seed = 0

    def lang(s):
        try:
            return detect(s[:400])
        except Exception:
            return "unknown"

    df["lang"] = df["content"].map(lang)
    df = df[df["lang"] == "en"].drop(columns="lang")
    print("after language filter:", len(df))
    return df


# ---------------- 6. normalized text columns ----------------
def load_stopwords():
    if CONFIG["stopwords"] == "sklearn":
        try:
            from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS
            return set(ENGLISH_STOP_WORDS), "sklearn"
        except ImportError:
            print("scikit-learn is not installed -> using the built-in stopword list")
    return set(BUILTIN_STOPWORDS.split()), "builtin"


def add_clean_text_columns(df):
    stop, which = load_stopwords()
    min_len = CONFIG["min_token_len"]

    def normalize(s):
        return " ".join(t for t in TOKEN_RE.findall(s.lower()) if t not in stop and len(t) >= min_len)

    df["content_clean"] = df["content"].map(normalize)
    df["title_clean"] = df["title"].map(normalize)
    print(f"added content_clean and title_clean ({which} stopwords)")
    return df


# ---------------- 7. save ----------------
def save(df, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    df = df.reset_index(drop=True)
    cols = [c for c in CONFIG["columns_out"] if c in df.columns]
    out_csv = out_dir / CONFIG["output_csv"]
    df[cols].to_csv(out_csv, index=False)
    if CONFIG["save_parquet"]:
        df[cols].to_parquet(out_dir / CONFIG["output_parquet"])
    print(f"saved {len(df)} rows ({len(cols)} columns) to {out_csv}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default=CONFIG["input_file"])
    ap.add_argument("--output-dir", default=CONFIG["output_dir"])
    args = ap.parse_args()

    df = load(resolve(args.input))
    df = drop_bad_and_duplicates(df)
    df = clean_texts(df)
    df = clean_authors_dates_length(df)
    if CONFIG["english_only"]:
        df = english_only(df)
    if CONFIG["make_clean_text"]:
        df = add_clean_text_columns(df)
    save(df, resolve(args.output_dir))


if __name__ == "__main__":
    main()
