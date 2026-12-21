FROM python:3.12-slim-bookworm
LABEL org.opencontainers.image.title="FotoArchiv Wächter Neuauflage" org.opencontainers.image.version="1.0"
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --only-binary=:all: -r requirements.txt
COPY photo_quality.py setup_quality_model.py ./
COPY models ./models
RUN python setup_quality_model.py
COPY protocol.py app.py core.py mutations.py entrypoint.py accounts.py targets.py quarantine_service.py update_manager.py update_public.pem ./
COPY static ./static
EXPOSE 8080
CMD ["python", "-u", "entrypoint.py"]
