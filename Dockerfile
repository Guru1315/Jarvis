# JARVIS in a container. The AI model runs in Ollama next to it, see compose.yaml.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    JARVIS_HOST=0.0.0.0 \
    JARVIS_DATABASE=/data/jarvis.db \
    JARVIS_SPEECH_MODEL=/models/speech

# JARVIS does not run as root, so a mistake in it cannot change the rest of the container.
RUN useradd --uid 1000 --create-home jarvis \
    && install -d -o jarvis -g jarvis -m 700 /data \
    && install -d -o jarvis -g jarvis /models

WORKDIR /app
# First only the list of packages: they are not installed again when only the code changes.
COPY requirements.lock ./
RUN pip install --no-cache-dir --only-binary :all: --require-hashes -r requirements.lock
COPY backend ./backend
COPY frontend ./frontend
COPY scripts ./scripts

USER jarvis
VOLUME ["/data", "/models"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4)"]
CMD ["python", "-m", "backend"]
