# API image for Cloud Run (also used by the tsdc-migrate Cloud Run Job).
# Build from the repository root:  docker build -f backend/Dockerfile -t tsdc-api .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8080

WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY database/ /app/database/
COPY backend/alembic.ini ./
COPY backend/migrations/ ./migrations/
COPY backend/engine/ ./engine/
COPY backend/app/ ./app/

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
USER 10001

EXPOSE 8080
# Cloud Run sets PORT. Cloud Run logs requests itself, so uvicorn's access log is off.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --no-access-log"]
