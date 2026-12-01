"""Tests for the penguin ETL pipeline, using the small fixture file.

Run with:  uv run pytest
"""

import json
from pathlib import Path

import pytest

from penguin_etl import pipeline
from penguin_etl.pipeline import (
    REQUIRED_COLUMNS,
    clean,
    extract,
    load_csv,
    run_pipeline,
    summarize,
    write_metrics,
)

FIXTURE = Path(__file__).parent / "fixtures" / "penguins_small.csv"


# ---------- extract ----------

def test_extract_reads_all_rows_and_columns():
    df = extract(FIXTURE)
    assert len(df) == 6
    assert all(col in df.columns for col in REQUIRED_COLUMNS)


def test_extract_treats_NA_as_missing():
    df = extract(FIXTURE)
    assert df["sex"].isna().sum() == 2  # the all-NA row and the Dream penguin


def test_extract_rejects_missing_column(tmp_path):
    bad = tmp_path / "bad.csv"
    extract(FIXTURE).drop(columns=["sex"]).to_csv(bad, index=False)
    with pytest.raises(ValueError, match="sex"):
        extract(bad)


# ---------- clean ----------

def test_clean_rejects_missing_and_non_numeric_mass():
    df, rejected = clean(extract(FIXTURE))
    assert rejected == 2  # the "NA" row and the "abc" row
    assert len(df) == 4
    assert df["body_mass_g"].notna().all()


def test_clean_fills_missing_sex_but_keeps_the_row():
    df, _ = clean(extract(FIXTURE))
    dream = df[df["island"] == "Dream"]
    assert len(dream) == 1
    assert dream["sex"].iloc[0] == "unknown"


def test_clean_adds_kilograms():
    df, _ = clean(extract(FIXTURE))
    assert (df["body_mass_kg"] == df["body_mass_g"] / 1000).all()


def test_clean_does_not_modify_input():
    raw = extract(FIXTURE)
    clean(raw)
    assert "body_mass_kg" not in raw.columns
    assert len(raw) == 6


# ---------- summarize ----------

def test_summarize_matches_expected_table():
    df, _ = clean(extract(FIXTURE))
    summary = summarize(df)
    assert list(summary.columns) == ["species", "island", "count", "mean_body_mass_kg"]
    assert summary.to_dict(orient="records") == [
        {"species": "Adelie", "island": "Dream", "count": 1, "mean_body_mass_kg": 2.975},
        {"species": "Adelie", "island": "Torgersen", "count": 2, "mean_body_mass_kg": 3.775},
        {"species": "Gentoo", "island": "Biscoe", "count": 1, "mean_body_mass_kg": 4.5},
    ]
    assert list(summary.index) == [0, 1, 2]


# ---------- load ----------

def test_load_csv_creates_folder_and_writes_file(tmp_path):
    df, _ = clean(extract(FIXTURE))
    out_dir = tmp_path / "does" / "not" / "exist"
    path = load_csv(summarize(df), out_dir)
    assert path == out_dir / "penguin_summary.csv"
    lines = path.read_text().splitlines()
    assert lines[0] == "species,island,count,mean_body_mass_kg"  # no index column
    assert len(lines) == 4  # header + 3 rows


def test_write_metrics_writes_json(tmp_path):
    path = write_metrics({"records_read": 6}, tmp_path)
    assert json.loads(path.read_text()) == {"records_read": 6}


# ---------- full pipeline ----------

def test_run_pipeline_end_to_end(tmp_path):
    metrics = run_pipeline(FIXTURE, tmp_path)
    assert metrics["records_read"] == 6
    assert metrics["records_rejected"] == 2
    assert metrics["records_clean"] == 4
    assert metrics["summary_rows_written"] == 3
    assert metrics["mongodb_docs_written"] == 0
    assert metrics["elapsed_seconds"] >= 0
    assert (tmp_path / "penguin_summary.csv").exists()
    assert json.loads((tmp_path / "run_metrics.json").read_text()) == metrics


# ---------- MongoDB (no real database needed) ----------

class FakeCollection:
    def __init__(self):
        self.docs = [{"old": True}]

    def delete_many(self, query):
        self.docs = []

    def insert_many(self, records):
        self.docs.extend(records)

        class Result:
            inserted_ids = list(range(len(records)))

        return Result()


class FakeClient:
    """Stands in for pymongo.MongoClient so the test never touches the network."""

    last = None

    def __init__(self, url, username, password):
        self.url, self.username, self.password = url, username, password
        self.collection = FakeCollection()
        self.closed = False
        FakeClient.last = self

    def __getitem__(self, db_name):
        assert db_name == "penguins"
        return {"summary": self.collection}

    def close(self):
        self.closed = True


def test_load_mongodb_replaces_collection(monkeypatch):
    import pymongo

    monkeypatch.setattr(pymongo, "MongoClient", FakeClient)
    monkeypatch.setenv("MONGODB_ATLAS_URL", "mongodb+srv://example.invalid")
    monkeypatch.setenv("MONGODB_ATLAS_USER", "u")
    monkeypatch.setenv("MONGODB_ATLAS_PWD", "p")

    df, _ = clean(extract(FIXTURE))
    n = pipeline.load_mongodb(summarize(df))

    client = FakeClient.last
    assert n == 3
    assert client.username == "u" and client.password == "p"
    assert {"old": True} not in client.collection.docs  # old contents replaced
    assert len(client.collection.docs) == 3
    assert client.closed
