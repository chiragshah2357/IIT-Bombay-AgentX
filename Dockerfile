# Alpaca in one container: the FastAPI server, Google Chrome for the store workers, and a virtual screen (Xvfb)
# so Chrome runs as a normal windowed browser (some stores, e.g. Myntra, refuse headless mode).
# Hosts such as Railway or Render build this file directly. Set ANTHROPIC_API_KEY in the host's settings.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PORT=8000 \
    AGENTX_SETUP_WINDOW=0 \
    AGENTX_CHROME_ARGS="--no-sandbox --disable-dev-shm-usage"

# Virtual screen + fonts (the rupee sign and Indic text render in store screenshots)
RUN apt-get update \
 && apt-get install -y --no-install-recommends xvfb xauth fonts-dejavu-core fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN pip install --no-cache-dir -r server/requirements.txt \
 && playwright install --with-deps chrome

COPY . .
WORKDIR /app/server

EXPOSE 8000
CMD ["sh", "-c", "xvfb-run -a -s '-screen 0 1440x960x24' uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
