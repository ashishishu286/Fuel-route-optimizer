FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app
COPY --chown=app:app . .
USER app
EXPOSE 8000
ENTRYPOINT ["sh", "entrypoint.sh"]
CMD ["gunicorn", "app.main:app", "--worker-class", "asgi", "--bind", "0.0.0.0:8000", "--workers", "2", "--timeout", "45", "--forwarded-allow-ips=", "--keep-alive", "0", "--no-control-socket"]
