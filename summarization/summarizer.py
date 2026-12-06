import os
import re
import json
import time
import random
import logging
import queue

from pathlib import Path
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
from dotenv import load_dotenv
from google import genai
from google.genai import types
from groq import Groq


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "summarization" / "config.json"

load_dotenv(".env")

with open(CONFIG_PATH, "r", encoding="utf-8") as file:
    CONFIG = json.load(file)

MODE = CONFIG["mode"].lower()

if MODE not in ("test", "production"):
    raise ValueError("mode must be either 'test' or 'production'.")

INPUT_FILE = BASE_DIR / CONFIG["input_file"]

if MODE == "test":
    OUTPUT_FILE = BASE_DIR / CONFIG["test_output_file"]
    SUMMARY_FILE = BASE_DIR / CONFIG["test_summary_file"]
else:
    OUTPUT_FILE = BASE_DIR / CONFIG["production_output_file"]
    SUMMARY_FILE = BASE_DIR / CONFIG["production_summary_file"]

LOG_FILE = BASE_DIR / CONFIG["log_file"]

GEMINI_MODEL = CONFIG["gemini_model"]
GROQ_MODEL = CONFIG["groq_model"]

GEMINI_WORKERS = int(CONFIG["gemini_workers"])
GROQ_WORKERS = int(CONFIG["groq_workers"])
TOTAL_WORKERS = GEMINI_WORKERS + GROQ_WORKERS

BATCH_SIZE = int(CONFIG["batch_size"])
TEST_LIMIT = int(CONFIG["test_limit"])
SAVE_EVERY = int(CONFIG["save_every"])

MAX_RETRIES = int(CONFIG["max_retries"])
INITIAL_RETRY_DELAY = float(CONFIG["initial_retry_delay"])
MAX_RETRY_DELAY = float(CONFIG["max_retry_delay"])

MAX_OUTPUT_TOKENS = int(CONFIG["max_output_tokens"])

if TOTAL_WORKERS < 1 or BATCH_SIZE < 1 or SAVE_EVERY < 1:
    raise ValueError("Workers, batch size and save interval must be positive.")

if MAX_RETRIES < 1:
    raise ValueError("max_retries must be at least 1.")

# Build worker configs: (provider, api_key)
GEMINI_KEYS = [
    os.getenv(f"GEMINI_API_KEY_{i}")
    for i in range(1, GEMINI_WORKERS + 1)
]
GROQ_KEYS = [
    os.getenv(f"GROQ_API_KEY_{i}")
    for i in range(1, GROQ_WORKERS + 1)
]

missing_gemini = [
    f"GEMINI_API_KEY_{i + 1}"
    for i, key in enumerate(GEMINI_KEYS)
    if not key
]
missing_groq = [
    f"GROQ_API_KEY_{i + 1}"
    for i, key in enumerate(GROQ_KEYS)
    if not key
]

if missing_gemini:
    raise ValueError(f"Missing Gemini API keys: {missing_gemini}")
if missing_groq:
    raise ValueError(f"Missing Groq API keys: {missing_groq}")

WORKER_CONFIGS = []
for i in range(GEMINI_WORKERS):
    WORKER_CONFIGS.append(("gemini", GEMINI_KEYS[i]))
for i in range(GROQ_WORKERS):
    WORKER_CONFIGS.append(("groq", GROQ_KEYS[i]))


# ============================================================
# 2. LOGGING AND DIRECTORIES
# ============================================================

for path in (OUTPUT_FILE.parent, SUMMARY_FILE.parent, LOG_FILE.parent):
    path.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE, encoding="utf-8"),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger("ArticleSummarizer")


# ============================================================
# 3. DATASET LOADING AND VALIDATION
# ============================================================

REQUIRED_COLUMNS = [
    "title",
    "url",
    "author",
    "published_date",
    "content",
    "category",
    "word_count",
    "content_clean",
    "title_clean",
    "domain"
]

ID_COLUMN = "url"


def load_dataset():

    logger.info("Loading input dataset: %s", INPUT_FILE)

    df = pd.read_csv(INPUT_FILE)

    missing = [
        column for column in REQUIRED_COLUMNS
        if column not in df.columns
    ]

    if missing:
        raise ValueError(f"Missing input columns: {missing}")

    if df[ID_COLUMN].isna().any():
        raise ValueError(f"Input contains missing {ID_COLUMN} values.")

    df[ID_COLUMN] = df[ID_COLUMN].astype(str).str.strip()

    if (df[ID_COLUMN] == "").any():
        raise ValueError(f"Input contains blank {ID_COLUMN} values.")

    if df[ID_COLUMN].duplicated().any():
        dupes = df.loc[df[ID_COLUMN].duplicated(), ID_COLUMN].head(5).tolist()
        raise ValueError(f"Duplicate {ID_COLUMN} values in input: {dupes}")

    if "summary" in df.columns:
        raise ValueError(
            "Input unexpectedly already contains a summary column. "
            "Check the source dataset before continuing."
        )

    if MODE == "test":
        df = df.head(TEST_LIMIT).copy()
        logger.info("TEST MODE: Limited to %s articles.", len(df))
    else:
        logger.info("PRODUCTION MODE: Full dataset selected.")

    return df


# ============================================================
# 4. OUTPUT INITIALIZATION AND RESUME
# ============================================================

def initialize_output(output_columns, valid_ids):

    if not OUTPUT_FILE.exists() or OUTPUT_FILE.stat().st_size == 0:

        pd.DataFrame(columns=output_columns).to_csv(
            OUTPUT_FILE,
            index=False,
            encoding="utf-8-sig"
        )

        logger.info("Created output CSV with headers.")
        return set()

    existing_columns = pd.read_csv(
        OUTPUT_FILE, nrows=0
    ).columns.tolist()

    if existing_columns != output_columns:
        raise ValueError(
            "Output CSV column structure does not match.\n"
            f"Expected: {output_columns}\n"
            f"Found: {existing_columns}"
        )

    existing = pd.read_csv(
        OUTPUT_FILE,
        usecols=[ID_COLUMN, "summary"]
    )

    if existing[ID_COLUMN].isna().any():
        raise ValueError(f"Output contains missing {ID_COLUMN} values.")

    existing[ID_COLUMN] = existing[ID_COLUMN].astype(str).str.strip()

    if existing[ID_COLUMN].duplicated().any():
        raise ValueError(f"Duplicate {ID_COLUMN} values in output CSV.")

    if existing["summary"].isna().any():
        raise ValueError("Output contains empty summaries.")

    if existing["summary"].astype(str).str.strip().eq("").any():
        raise ValueError("Output contains blank summaries.")

    completed_ids = set(existing[ID_COLUMN].tolist())

    unexpected = completed_ids - valid_ids

    if unexpected:
        raise ValueError(
            f"Output contains URLs absent from the selected input: "
            f"{sorted(unexpected)[:10]}"
        )

    logger.info(
        "Previously completed articles: %s",
        len(completed_ids)
    )

    return completed_ids


# ============================================================
# 5. HELPERS
# ============================================================

def safe_text(value):

    if pd.isna(value):
        return ""

    return str(value).strip()


def make_batches(records):

    return [
        records[i:i + BATCH_SIZE]
        for i in range(0, len(records), BATCH_SIZE)
    ]


def save_buffer(buffer, output_columns):

    if not buffer:
        return 0

    batch_df = pd.DataFrame(
        buffer,
        columns=output_columns
    )

    batch_df.to_csv(
        OUTPUT_FILE,
        mode="a",
        header=False,
        index=False,
        encoding="utf-8"
    )

    count = len(batch_df)
    buffer.clear()

    logger.info("Checkpoint saved: %s articles.", count)

    return count


def write_json_atomically(path, data):

    temporary_path = path.with_suffix(path.suffix + ".tmp")

    with open(temporary_path, "w", encoding="utf-8") as file:
        json.dump(data, file, indent=4, ensure_ascii=False)

    os.replace(temporary_path, path)


# ============================================================
# 6. PROMPT (shared by both providers)
# ============================================================

def build_prompt(articles):

    payload = []

    for article in articles:

        payload.append({
            "url": safe_text(article["url"]),
            "title": safe_text(article["title"]),
            "content": safe_text(article["content"])
        })

    return f"""
You are a professional news article summarization system.

Summarize every article supplied below.

REQUIREMENTS:

1. Produce exactly one summary for every submitted article.
2. Each summary must contain no more than five sentences.
3. Preserve the important information and original meaning.
4. Do not invent facts or add unsupported information.
5. Avoid repetition and irrelevant details.
6. Use clear, concise language.
7. Consider the title and content together.
8. Return the exact original url for each article.
9. Never change, abbreviate, or interchange article URLs.
10. Do not omit articles.

IDENTIFIER RULE:

url is the unique article identifier.
Copy it exactly from the input, character for character.
The response may be in any order.

OUTPUT:

Return valid JSON only, using this structure:

{{
    "summaries": [
        {{
            "url": "https://example.com/article",
            "summary": "Article summary..."
        }}
    ]
}}

Do not add Markdown or explanations.

ARTICLES:

{json.dumps(payload, ensure_ascii=False)}
"""


# ============================================================
# 7. RESPONSE VALIDATION
# ============================================================

def parse_response(response_text, expected_ids):

    data = json.loads(response_text)

    if not isinstance(data, dict):
        raise ValueError("Response root must be a JSON object.")

    items = data.get("summaries")

    if not isinstance(items, list):
        raise ValueError("Response must contain a summaries list.")

    grouped = {}

    for item in items:

        if not isinstance(item, dict):
            continue

        raw_url = item.get("url")
        summary = item.get("summary")

        if not isinstance(raw_url, str):
            continue

        if not isinstance(summary, str):
            continue

        url = raw_url.strip()

        if not url:
            continue

        if url not in expected_ids:
            continue

        summary = summary.strip()

        if not summary:
            continue

        grouped.setdefault(url, []).append(summary)

    accepted = {}

    for url, summaries in grouped.items():

        if len(summaries) == 1:
            accepted[url] = summaries[0]

    return accepted


# ============================================================
# 8. PROCESS ONE API BATCH (provider-aware)
# ============================================================

def process_batch(client, provider, articles, worker_id):

    pending = list(articles)
    successful = {}

    for attempt in range(1, MAX_RETRIES + 1):

        if not pending:
            break

        expected_ids = {
            str(article["url"]).strip()
            for article in pending
        }

        try:

            prompt = build_prompt(pending)

            if provider == "gemini":
                response = client.models.generate_content(
                    model=GEMINI_MODEL,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        max_output_tokens=MAX_OUTPUT_TOKENS,
                        response_mime_type="application/json"
                    )
                )
                text = response.text
            else:  # groq
                response = client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[
                        {"role": "system", "content": "Return valid JSON only."},
                        {"role": "user", "content": prompt}
                    ],
                    response_format={"type": "json_object"},
                    max_tokens=MAX_OUTPUT_TOKENS
                )
                text = response.choices[0].message.content

            if not text:
                raise ValueError("Empty response from provider.")

            returned = parse_response(text, expected_ids)

            successful.update(returned)

            pending = [
                article
                for article in pending
                if str(article["url"]).strip() not in successful
            ]

            if pending:

                logger.warning(
                    "Worker %s (%s): %s summaries missing. Attempt %s/%s.",
                    worker_id,
                    provider,
                    len(pending),
                    attempt,
                    MAX_RETRIES
                )

        except Exception as error:

            logger.warning(
                "Worker %s (%s): API attempt %s failed: %s",
                worker_id,
                provider,
                attempt,
                error
            )

        if pending and attempt < MAX_RETRIES:

            delay = min(
                INITIAL_RETRY_DELAY * (2 ** (attempt - 1)),
                MAX_RETRY_DELAY
            )

            time.sleep(delay + random.uniform(0, 1))

    failed_ids = [
        str(article["url"]).strip()
        for article in pending
    ]

    return successful, failed_ids


# ============================================================
# 9. WORKER (provider-aware)
# ============================================================

def worker_function(
    worker_id,
    provider,
    api_key,
    assigned_batches,
    result_queue
):

    logger.info(
        "Worker %s (%s) started. Assigned batches: %s",
        worker_id,
        provider,
        len(assigned_batches)
    )

    client = None

    try:

        if provider == "gemini":
            client = genai.Client(api_key=api_key)
        else:
            client = Groq(api_key=api_key)

        for batch_number, batch in assigned_batches:

            try:

                logger.info(
                    "Worker %s (%s) | Batch %s | Articles %s",
                    worker_id,
                    provider,
                    batch_number,
                    len(batch)
                )

                successful, failed_ids = process_batch(
                    client,
                    provider,
                    batch,
                    worker_id
                )

                result_queue.put({
                    "successful": successful,
                    "failed_ids": failed_ids,
                    "worker_id": worker_id,
                    "provider": provider,
                    "batch_number": batch_number
                })

            except Exception as error:

                logger.exception(
                    "Worker %s (%s) batch %s failed unexpectedly.",
                    worker_id,
                    provider,
                    batch_number
                )

                result_queue.put({
                    "successful": {},
                    "failed_ids": [
                        str(article["url"]).strip()
                        for article in batch
                    ],
                    "worker_id": worker_id,
                    "provider": provider,
                    "batch_number": batch_number,
                    "error": str(error)
                })

    except Exception as error:

        logger.exception("Worker %s (%s) could not initialize.", worker_id, provider)

        for batch_number, batch in assigned_batches:

            result_queue.put({
                "successful": {},
                "failed_ids": [
                    str(article["url"]).strip()
                    for article in batch
                ],
                "worker_id": worker_id,
                "provider": provider,
                "batch_number": batch_number,
                "error": str(error)
            })

    finally:

        if client is not None:

            try:
                close_fn = getattr(client, "close", None)
                if callable(close_fn):
                    close_fn()
            except Exception:
                logger.warning("Worker %s (%s) client close failed.", worker_id, provider)


# ============================================================
# 10. MAIN PIPELINE
# ============================================================

def main():

    started_at = datetime.now().isoformat(timespec="seconds")
    start_time = time.time()

    logger.info("=" * 65)
    logger.info("NEWS ARTICLE SUMMARIZATION (MULTI-PROVIDER)")
    logger.info("Mode: %s", MODE.upper())
    logger.info("Gemini model: %s (%s workers)", GEMINI_MODEL, GEMINI_WORKERS)
    logger.info("Groq model:   %s (%s workers)", GROQ_MODEL, GROQ_WORKERS)
    logger.info("Total workers: %s | Batch size: %s", TOTAL_WORKERS, BATCH_SIZE)
    logger.info("=" * 65)

    df = load_dataset()

    output_columns = list(df.columns) + ["summary"]

    df = df.set_index(ID_COLUMN, drop=False)

    valid_ids = set(df.index.tolist())

    completed_ids = initialize_output(
        output_columns,
        valid_ids
    )

    pending_df = df[
        ~df.index.isin(completed_ids)
    ].copy()

    logger.info("Selected articles: %s", len(df))
    logger.info("Previously completed: %s", len(completed_ids))
    logger.info("Remaining articles: %s", len(pending_df))

    if pending_df.empty:

        logger.info("Nothing to process. All selected articles completed.")
        return

    records = pending_df.to_dict(orient="records")
    all_batches = make_batches(records)

    # Round-robin assignment across ALL workers (Gemini + Groq)
    assignments = [[] for _ in range(TOTAL_WORKERS)]

    for batch_number, batch in enumerate(all_batches, start=1):

        worker_index = (batch_number - 1) % TOTAL_WORKERS

        assignments[worker_index].append(
            (batch_number, batch)
        )

    result_queue = queue.Queue()

    buffer = []
    newly_completed_ids = set()
    failed_ids = set()

    saved_count = 0
    received_results = 0
    total_batches = len(all_batches)

    logger.info("Batches to process: %s", total_batches)

    row_lookup = df.to_dict(orient="index")

    with ThreadPoolExecutor(max_workers=TOTAL_WORKERS) as executor:

        futures = []

        for worker_index in range(TOTAL_WORKERS):

            if not assignments[worker_index]:
                continue

            provider, api_key = WORKER_CONFIGS[worker_index]

            future = executor.submit(
                worker_function,
                worker_index + 1,
                provider,
                api_key,
                assignments[worker_index],
                result_queue
            )

            futures.append(future)

        while received_results < total_batches:

            result = result_queue.get()

            received_results += 1

            failed_ids.update(result["failed_ids"])

            for url, summary in result["successful"].items():

                url = str(url).strip()

                if url not in valid_ids:
                    logger.error("Unknown URL rejected: %s", url)
                    continue

                if url in completed_ids:
                    logger.error("Already completed URL rejected: %s", url)
                    continue

                if url in newly_completed_ids:
                    logger.error("Duplicate result rejected: %s", url)
                    continue

                original = row_lookup[url].copy()
                original["summary"] = summary

                buffer.append(original)
                newly_completed_ids.add(url)

                failed_ids.discard(url)

            logger.info(
                "Batch results received: %s/%s | New summaries: %s",
                received_results,
                total_batches,
                len(newly_completed_ids)
            )

            if len(buffer) >= SAVE_EVERY:

                saved_count += save_buffer(
                    buffer,
                    output_columns
                )

                print(
                    f"Saved: {len(completed_ids) + saved_count} | "
                    f"New summaries: {len(newly_completed_ids)} | "
                    f"Batches: {received_results}/{total_batches}"
                )

        for future in futures:
            future.result()

    saved_count += save_buffer(buffer, output_columns)

    elapsed = time.time() - start_time

    total_completed = len(completed_ids) + saved_count
    remaining = len(df) - total_completed

    final_stats = {

        "mode": MODE,
        "started_at": started_at,
        "completed_at": datetime.now().isoformat(timespec="seconds"),

        "gemini_model": GEMINI_MODEL,
        "groq_model": GROQ_MODEL,
        "gemini_workers": GEMINI_WORKERS,
        "groq_workers": GROQ_WORKERS,

        "batch_size": BATCH_SIZE,
        "save_every": SAVE_EVERY,

        "total_selected_articles": len(df),
        "previously_completed": len(completed_ids),
        "newly_summarized": saved_count,
        "total_completed": total_completed,

        "failed_articles": len(failed_ids),
        "failed_urls": sorted(failed_ids),

        "remaining_articles": remaining,

        "batches_submitted": total_batches,
        "batch_results_received": received_results,

        "elapsed_seconds": round(elapsed, 2),
        "articles_per_second": round(
            saved_count / elapsed, 3
        ) if elapsed else 0,

        "output_file": str(OUTPUT_FILE.relative_to(BASE_DIR))
    }

    write_json_atomically(SUMMARY_FILE, final_stats)

    logger.info("=" * 65)
    logger.info("SUMMARIZATION FINISHED")
    logger.info("New summaries saved: %s", saved_count)
    logger.info("Total completed: %s", total_completed)
    logger.info("Failed: %s", len(failed_ids))
    logger.info("Remaining: %s", remaining)
    logger.info("Time: %.2f seconds", elapsed)
    logger.info("=" * 65)

    print("\n========== FINAL RESULTS ==========")
    print("Mode:", MODE.upper())
    print("Selected articles:", len(df))
    print("Previously completed:", len(completed_ids))
    print("Newly summarized:", saved_count)
    print("Total completed:", total_completed)
    print("Failed:", len(failed_ids))
    print("Remaining:", remaining)
    print("Elapsed minutes:", round(elapsed / 60, 2))
    print("Output:", OUTPUT_FILE)
    print("Statistics:", SUMMARY_FILE)


if __name__ == "__main__":
    main()