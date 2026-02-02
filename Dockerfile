FROM python:3.11-slim

RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY market_analysis/ market_analysis/
COPY scripts/ scripts/

RUN addgroup --system app && adduser --system --ingroup app app \
    && chown -R app:app /app
USER app

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:12020/health')" || exit 1

CMD ["python", "-m", "market_analysis.main"]
