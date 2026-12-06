FROM python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1 AS dependencies

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app/src OPENBLAS_NUM_THREADS=1
WORKDIR /app
COPY docker/app/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt

FROM dependencies AS runtime
COPY src /app/src
USER 10001:10001

FROM dependencies AS models
COPY docker/postgres/requirements.txt /tmp/statistics.txt
COPY docker/app/models.txt /tmp/models.txt
RUN pip install --no-cache-dir -r /tmp/statistics.txt -r /tmp/models.txt
ENV MPLCONFIGDIR=/tmp/matplotlib
COPY src /app/src
USER 10001:10001
