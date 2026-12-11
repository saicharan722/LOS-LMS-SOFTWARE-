FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv/lendora
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 lendora
COPY --chown=lendora:lendora . .
RUN chown lendora:lendora /srv/lendora
USER lendora
EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py collectstatic --noinput && exec gunicorn lendora.wsgi:application --bind 0.0.0.0:8000 --workers 2 --threads 3"]
