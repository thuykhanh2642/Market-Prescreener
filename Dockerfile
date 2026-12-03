# Market Screener for a server such as a Synology NAS. See docs/synology.md.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    HOME=/tmp \
    MARKET_SCREENER_DATA_DIR=/data \
    MARKET_SCREENER_HOSTED=1 \
    MARKET_SCREENER_ADDRESS=0.0.0.0

# Time zone data for New York market hours.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-cache
COPY launch.py ./
COPY market_screener ./market_screener

# History and settings live in /data, mounted from a NAS folder so they survive updates.
RUN mkdir -p /data && chmod 777 /data
VOLUME /data
ENV PATH=/app/.venv/bin:$PATH
EXPOSE 8501
HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
    CMD python -c "import urllib.request as u; u.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=4)"
ENTRYPOINT ["python", "launch.py"]
CMD ["--headless", "--port", "8501"]
