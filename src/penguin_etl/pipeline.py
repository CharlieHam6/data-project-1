"""ETL pipeline for the Palmer Penguins dataset.

Extract:   read the penguins CSV (missing values are written as "NA").
Transform: reject rows with no body mass, convert grams to kilograms,
           fill missing sex with "unknown", and summarize mean body mass
           by species and island.
Load:      write the summary to a CSV file in a mounted output directory,
           write run metrics to JSON, and (optionally) insert the summary
           into MongoDB Atlas when MONGODB_ATLAS_* variables are set.

Run:  python -m penguin_etl.pipeline --input data/penguins.csv --output-dir output
"""

import argparse
import json
import os
import time
from pathlib import Path

import pandas as pd

# Columns the extract step must find in the input file.
REQUIRED_COLUMNS = [
    "species",
    "island",
    "bill_length_mm",
    "bill_depth_mm",
    "flipper_length_mm",
    "body_mass_g",
    "sex",
    "year",
]

SUMMARY_FILENAME = "penguin_summary.csv"
METRICS_FILENAME = "run_metrics.json"


def extract(path: Path) -> pd.DataFrame:
    """Read the penguins CSV and return it as a DataFrame.

    - Treat the string "NA" as a missing value.
    - Raise ValueError if any column in REQUIRED_COLUMNS is missing.
    """
    df = pd.read_csv(path, na_values=["NA"])
    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise ValueError(f"Missing required columns: {missing}")
    return df


def clean(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Clean the raw records.

    - Convert body_mass_g to a number; values that cannot be converted become missing.
    - Reject (drop) rows where body_mass_g is missing.
    - Fill missing sex with "unknown".
    - Add body_mass_kg = body_mass_g / 1000.

    Returns (cleaned DataFrame, number of rejected rows).
    """
    df = df.copy()  # don't modify the caller's DataFrame

    # 1. Turn body_mass_g into numbers; anything unconvertible (e.g. "abc") becomes NaN.
    df["body_mass_g"] = pd.to_numeric(df["body_mass_g"], errors="coerce")

    # 2. Drop rows with no body mass (only that column), and count how many we dropped.
    rows_before = len(df)
    df = df.dropna(subset=["body_mass_g"])
    rejected = rows_before - len(df)

    # 3. Fill missing sex with "unknown".
    df["sex"] = df["sex"].fillna("unknown")

    # 4. Add body mass in kilograms.
    df["body_mass_kg"] = df["body_mass_g"] / 1000

    return df, rejected


def summarize(df: pd.DataFrame) -> pd.DataFrame:
    """Group cleaned rows by species and island.

    Output columns, in this order:
    species, island, count, mean_body_mass_kg (rounded to 3 decimals).
    Sorted by species, then island.
    """
    # 1-2. Group by species and island; count penguins and average their mass in kg.
    summary = df.groupby(["species", "island"]).agg(
        count=("body_mass_kg", "count"),
        mean_body_mass_kg=("body_mass_kg", "mean"),
    )

    # 3. Turn species and island back into normal columns.
    summary = summary.reset_index()

    # 4. Round, sort, and renumber the rows 0, 1, 2, ...
    summary["mean_body_mass_kg"] = summary["mean_body_mass_kg"].round(3)
    summary = summary.sort_values(["species", "island"]).reset_index(drop=True)

    return summary[["species", "island", "count", "mean_body_mass_kg"]]


def load_csv(summary: pd.DataFrame, output_dir: Path) -> Path:
    """Write the summary to output_dir / SUMMARY_FILENAME (no index column).

    Create output_dir if it does not exist. Return the path written.
    """
    output_dir = Path(output_dir)
    # Create the folder (and any missing parent folders); no error if it already exists.
    output_dir.mkdir(parents=True, exist_ok=True)

    path = output_dir / SUMMARY_FILENAME
    # index=False keeps pandas from writing the 0, 1, 2 row numbers as an extra column.
    summary.to_csv(path, index=False)
    return path


def load_mongodb(summary: pd.DataFrame) -> int:
    """Insert the summary rows into MongoDB Atlas (extra credit).

    Read MONGODB_ATLAS_URL, MONGODB_ATLAS_USER, MONGODB_ATLAS_PWD from the
    environment (never hard-code them). Replace the contents of the
    collection penguins.summary with the summary rows.

    Return the number of documents inserted.
    """
    # Imported here so the rest of the pipeline works even without MongoDB set up.
    from pymongo import MongoClient

    # os.environ[...] raises KeyError with the variable's name if one is missing.
    client = MongoClient(
        os.environ["MONGODB_ATLAS_URL"],
        username=os.environ["MONGODB_ATLAS_USER"],
        password=os.environ["MONGODB_ATLAS_PWD"],
    )
    try:
        collection = client["penguins"]["summary"]
        # Each row becomes one document, e.g. {"species": "Adelie", "island": "Dream", ...}.
        records = summary.to_dict(orient="records")
        # Replace the collection's contents: clear old rows, then insert the new ones.
        collection.delete_many({})
        if not records:
            return 0
        result = collection.insert_many(records)
        return len(result.inserted_ids)
    finally:
        client.close()


def write_metrics(metrics: dict, output_dir: Path) -> Path:
    """Write the run metrics dict to output_dir / METRICS_FILENAME as JSON."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    path = output_dir / METRICS_FILENAME
    with open(path, "w") as f:
        json.dump(metrics, f, indent=2)
    return path


def run_pipeline(input_path: Path, output_dir: Path, use_mongodb: bool = False) -> dict:
    """Run extract -> clean -> summarize -> load and return the run metrics.

    Metrics keys: records_read, records_rejected, records_clean,
    summary_rows_written, mongodb_docs_written, elapsed_seconds.
    """
    start = time.perf_counter()

    raw = extract(input_path)
    cleaned, rejected = clean(raw)
    summary = summarize(cleaned)
    load_csv(summary, output_dir)

    mongodb_docs = load_mongodb(summary) if use_mongodb else 0

    metrics = {
        "records_read": len(raw),
        "records_rejected": rejected,
        "records_clean": len(cleaned),
        "summary_rows_written": len(summary),
        "mongodb_docs_written": mongodb_docs,
        "elapsed_seconds": round(time.perf_counter() - start, 3),
    }
    write_metrics(metrics, output_dir)
    return metrics


def main() -> None:
    """Parse command-line arguments and run the pipeline."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", type=Path, default=Path("data/penguins.csv"))
    parser.add_argument("--output-dir", type=Path, default=Path("output"))
    args = parser.parse_args()

    # Load into MongoDB only when credentials are provided.
    use_mongodb = "MONGODB_ATLAS_URL" in os.environ
    metrics = run_pipeline(args.input, args.output_dir, use_mongodb)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
