# The public dashboard only: no warehouse client, no credentials.
FROM python:3.11-slim
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-cache-dir . && useradd --create-home app
COPY web ./web
USER app
ENV PYTHONUNBUFFERED=1 VELIB_ROOT=/app OMP_NUM_THREADS=1
EXPOSE 8000
CMD ["sh", "-c", "uvicorn velib_platform.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
