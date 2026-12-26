FROM python:3.12-slim-bookworm
COPY common /src/common
COPY panel/backend/requirements.txt /src/requirements.txt
RUN pip install --no-cache-dir /src/common -r /src/requirements.txt
COPY panel/backend /app
RUN mkdir -p /data && chown 1000:1000 /data
WORKDIR /app
ENV SQLITE_PATH=/data/db.sqlite3 MEDIA_ROOT=/data/media PYTHONDONTWRITEBYTECODE=1
USER 1000:1000
CMD ["sh", "-c", "python manage.py migrate --noinput && exec daphne -b 0.0.0.0 -p 8000 --proxy-headers ccp_panel.asgi:application"]
