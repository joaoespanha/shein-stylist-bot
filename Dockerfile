FROM python:3.12-slim
# Fonte com acento para a Cartela em imagem ("petróleo", "É só uma brincadeira").
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:0.13.7 /uv /bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
RUN uv sync --frozen --no-dev
# data/ (banco, personalidade) não entra na imagem: é montada como volume.
ENV DATA_DIR=/app/data
CMD ["/app/.venv/bin/python", "-m", "stylist_bot"]
