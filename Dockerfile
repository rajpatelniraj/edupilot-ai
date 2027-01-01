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
ENV PRODUCTION=1
CMD ["gunicorn","campus.wsgi:application","--bind","0.0.0.0:8000","--workers","3","--timeout","60","--access-logfile","-"]
