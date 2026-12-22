# Smart Digital Library backend — container image for free hosting
# (Render / Koyeb / any Docker host). Testing deployment; production
# hardening is a separate phase (see docs/HTTPS.md).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini seed.py start.sh ./
RUN chmod +x start.sh && mkdir -p uploads

# The host injects PORT; 8000 is the local default.
ENV PORT=8000
EXPOSE 8000

CMD ["./start.sh"]
