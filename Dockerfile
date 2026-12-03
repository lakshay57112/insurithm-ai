# Insurithm for Render's free plan, or anywhere Docker runs.
# Docker is needed because Tesseract (OCR for photos and scanned letters) is a system package,
# and Render's native Python runtime can't install system packages.
FROM python:3.13-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# OMP_THREAD_LIMIT=1: Tesseract on one thread. The free plan has a tenth of a CPU, and it saves memory.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 OMP_THREAD_LIMIT=1

RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --chown=app:app . .
# Editable install, as before, so the shared policy in data/ is found next to the code.
# WORKDIR leaves /app owned by root, so give the app user its data folder (SQLite files, uploaded policies).
RUN pip install -e . \
    && mkdir -p insurithm_data \
    && chown app:app /app insurithm_data
USER app

EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn insurithm.api:app_from_env --factory --host 0.0.0.0 --port ${PORT:-8000}"]
