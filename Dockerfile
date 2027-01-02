FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m campus
COPY frontend /app/frontend
COPY backend /app/backend
WORKDIR /app/backend
RUN mkdir -p /app/backend/media && chown -R campus:campus /app/backend/media
RUN PRODUCTION=1 \
    SECRET_KEY=build-only-placeholder-key-at-least-50-chars-long-0123456789 \
    HOSTS=build.local \
    DATABASE_URL=postgres://build:build@localhost:5432/build \
    python manage.py collectstatic --noinput
USER campus
ENV PRODUCTION=1 GUNICORN_WORKERS=2 GUNICORN_THREADS=4 GUNICORN_TIMEOUT=60
EXPOSE 8000
CMD ["sh","-c","if [ \"${RUN_MIGRATE:-0}\" = \"1\" ]; then python manage.py migrate --noinput; fi; exec gunicorn campus.wsgi:application --bind 0.0.0.0:${PORT:-8000} --worker-class gthread --workers ${GUNICORN_WORKERS:-2} --threads ${GUNICORN_THREADS:-4} --worker-tmp-dir /dev/shm --timeout ${GUNICORN_TIMEOUT:-60} --graceful-timeout 30 --keep-alive 5 --max-requests 1000 --max-requests-jitter 100 --access-logfile -"]
