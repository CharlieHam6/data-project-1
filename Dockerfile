FROM python:3.13-slim

LABEL org.opencontainers.image.title="penguin-etl" \
      org.opencontainers.image.description="ETL pipeline that cleans the Palmer Penguins dataset and summarizes body mass by species and island." \
      org.opencontainers.image.source="https://github.com/CharlieHam6/data-project-1"
COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /bin/uv
RUN useradd --create-home app
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache
COPY src/ ./src/
COPY data/ ./data/
COPY tests/ ./tests/
ENV PATH=/app/.venv/bin:${PATH} PYTHONPATH=/app/src
USER app
ENTRYPOINT ["python", "-m", "penguin_etl.pipeline"]
CMD ["--input", "data/penguins.csv", "--output-dir", "output"]
