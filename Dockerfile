FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    NEWSBD_DATA_DIR=/app/data NEWSBD_DB=/data/newsbd.sqlite3

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY newsbd ./newsbd
COPY web ./web
COPY data/kb ./data/kb
COPY data/sources.yaml ./data/sources.yaml

RUN useradd -m app && mkdir -p /data && chown app /data
USER app
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["python", "-m", "newsbd", "serve", "--host", "0.0.0.0", "--port", "8000"]
