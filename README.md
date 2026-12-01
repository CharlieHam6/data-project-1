# Penguin ETL

A containerized ETL pipeline for the Palmer Penguins dataset. It reads penguin
measurements from a CSV file, cleans them, and saves the average body mass (in
kilograms) for each species and island. Results go to a CSV file in a folder
mounted from your computer, so they remain after the container exits. You can
optionally load them into MongoDB Atlas too.

![Architecture diagram](assets/architecture.svg)

## What the pipeline does

| Stage | Function | What it does |
|---|---|---|
| Extract | `extract()` | Reads `data/penguins.csv`, treats `NA` as a missing value, and checks that all 8 required columns are present (raises `ValueError` if not). |
| Transform | `clean()` | Converts `body_mass_g` to a number (invalid values such as `abc` become missing), **rejects** rows with no body mass, fills missing `sex` with `"unknown"`, and adds `body_mass_kg = body_mass_g / 1000`. |
| Transform | `summarize()` | Groups by species and island, and returns `species, island, count, mean_body_mass_kg` (rounded to 3 decimals), sorted. |
| Load | `load_csv()` | Writes `output/penguin_summary.csv`. |
| Load | `write_metrics()` | Writes `output/run_metrics.json` (records read, rejected, clean, written, elapsed time). |
| Load | `load_mongodb()` | *Optional.* Replaces the contents of the `penguins.summary` collection in MongoDB Atlas. |

All code is in [`src/penguin_etl/pipeline.py`](src/penguin_etl/pipeline.py).

## Requirements

Only [Docker](https://docs.docker.com/get-docker/). Python and the dependencies
(pandas, pymongo, pytest) are installed inside the image from `pyproject.toml`
and `uv.lock`.

## Build, run, and test

Run these from the root of this repository.

**1. Build the image**

```bash
docker build -t penguin-etl .
```

**2. Run the complete pipeline on the sample data**

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)/output:/app/output" penguin-etl
```

The results are written to `./output/` on your computer. The `--user` flag lets
the container write to the mounted folder on Linux too. On Windows PowerShell,
leave out `--user ...` and use `-v "${PWD}/output:/app/output"`.

**3. Run all tests inside the container**

```bash
docker run --rm --entrypoint pytest penguin-etl -v -p no:cacheprovider
```

pytest prints a pass or fail result for each test, and exits with a non-zero
status if any test fails.

### Run without building (GitHub Container Registry)

A prebuilt image (for both `linux/amd64` and `linux/arm64`) is published as
[`ghcr.io/charlieham6/penguin-etl`](https://github.com/CharlieHam6/data-project-1/pkgs/container/penguin-etl):

```bash
docker run --rm --user "$(id -u):$(id -g)" -v "$(pwd)/output:/app/output" ghcr.io/charlieham6/penguin-etl:0.1.1
```

## Configuration

The pipeline needs no configuration to run on the sample data.

**Optional: MongoDB Atlas.** To also load the summary into MongoDB Atlas:

1. Copy `.env.example` to `.env`, and fill in your cluster address (for example
   `mongodb+srv://cluster0.xxxxx.mongodb.net`, with no username or password in
   it), database username, and password. `.env` is git-ignored. Never commit it.
2. In Atlas, under **Security → Network Access**, allow your IP address.
3. Add `--env-file .env` to the run command:

```bash
docker run --rm --user "$(id -u):$(id -g)" --env-file .env -v "$(pwd)/output:/app/output" penguin-etl
```

| Variable | Meaning |
|---|---|
| `MONGODB_ATLAS_URL` | Cluster address, `mongodb+srv://...mongodb.net` |
| `MONGODB_ATLAS_USER` | Atlas database user |
| `MONGODB_ATLAS_PWD` | That user's password |

MongoDB is used only when `MONGODB_ATLAS_URL` is set. Each run replaces the
collection's contents, so running twice does not create duplicates.

## Output

| File | Contents |
|---|---|
| `output/penguin_summary.csv` | One row per species and island |
| `output/run_metrics.json` | Run metrics |

**Expected `output/penguin_summary.csv`** (also saved in
[`data/expected_penguin_summary.csv`](data/expected_penguin_summary.csv)):

| species | island | count | mean_body_mass_kg |
|---|---|---:|---:|
| Adelie | Biscoe | 44 | 3.71 |
| Adelie | Dream | 56 | 3.688 |
| Adelie | Torgersen | 51 | 3.706 |
| Chinstrap | Dream | 68 | 3.733 |
| Gentoo | Biscoe | 123 | 5.076 |

**Expected `output/run_metrics.json`** (`elapsed_seconds` varies; `mongodb_docs_written` is 5 when MongoDB is enabled):

```json
{
  "records_read": 344,
  "records_rejected": 2,
  "records_clean": 342,
  "summary_rows_written": 5,
  "mongodb_docs_written": 0,
  "elapsed_seconds": 0.006
}
```

## Tests

The tests are in [`tests/test_pipeline.py`](tests/test_pipeline.py). They use the
small fixed sample [`tests/fixtures/penguins_small.csv`](tests/fixtures/penguins_small.csv).
It has 6 rows, including one row with every value `NA`, one with body mass `abc`,
and one with a missing sex.

| Required case | Test(s) | Expected result |
|---|---|---|
| Extraction | `test_extract_reads_all_rows_and_columns`, `test_extract_treats_NA_as_missing` | 6 rows, all 8 columns, `NA` read as missing |
| Transformation | `test_clean_adds_kilograms`, `test_summarize_matches_expected_table` | kg = g / 1000; exact 3-row summary (e.g. Adelie/Torgersen: count 2, 3.775 kg) |
| Invalid or missing data | `test_clean_rejects_missing_and_non_numeric_mass`, `test_clean_fills_missing_sex_but_keeps_the_row`, `test_extract_rejects_missing_column` | 2 rows rejected, missing sex becomes `"unknown"`, a missing column raises `ValueError` |
| Loading | `test_load_csv_creates_folder_and_writes_file`, `test_write_metrics_writes_json`, `test_load_mongodb_replaces_collection` | the CSV has the expected header and 3 rows; the JSON round-trips; MongoDB gets 3 documents (using a fake client, so no network) |
| Complete pipeline | `test_run_pipeline_end_to_end` | metrics 6 read / 2 rejected / 4 clean / 3 written, both output files saved |

To run the tests without Docker: `uv run pytest`.

## Project layout

```
├── Dockerfile               # image definition (python:3.13-slim + uv)
├── pyproject.toml, uv.lock  # dependencies
├── src/penguin_etl/pipeline.py
├── data/penguins.csv        # sample input (344 rows)
├── data/expected_penguin_summary.csv
├── tests/                   # pytest tests + small fixture
├── assets/architecture.svg  # architecture diagram
├── output/                  # pipeline results (mounted into the container)
└── .env.example             # template for the optional MongoDB settings
```

## Credits

- **Data:** Palmer Penguins, collected by Dr. Kristen Gorman and the
  [Palmer Station LTER](https://pallter.marine.rutgers.edu/), and distributed in
  the [palmerpenguins](https://allisonhorst.github.io/palmerpenguins/) package by
  Allison Horst, Alison Hill, and Kristen Gorman (2020),
  doi:[10.5281/zenodo.3960218](https://doi.org/10.5281/zenodo.3960218).
  The data is released under CC0.
- **Code:** The Dockerfile is adapted from the DS 2022 Lab 09 Dockerfile.
  It was developed with help from Claude Code.
- **License:** MIT. See [LICENSE](LICENSE).
