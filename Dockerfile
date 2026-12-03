FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    STATE_DIR=/data/state

WORKDIR /app

RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/state \
    && chown -R appuser:appuser /data

COPY pyproject.toml README.md LICENSE ./
COPY lib ./lib
COPY agents ./agents
COPY tools ./tools
COPY orchestrators ./orchestrators
COPY app ./app

RUN pip install --no-cache-dir .

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
