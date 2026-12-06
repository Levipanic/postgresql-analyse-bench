FROM postgres:17-bookworm@sha256:1eff563f6c868b9b433566e9f3cf6e5c79fbd3b95bf70ec7277d376cdbfc50d7

RUN apt-get update \
    && apt-get install -y --no-install-recommends postgresql-plpython3-17 python3-venv \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /tmp/forecast-requirements.txt
RUN python3 -m venv /opt/forecast-python \
    && /opt/forecast-python/bin/python -m pip install --no-cache-dir -r /tmp/forecast-requirements.txt

ENV PYTHONPATH=/opt/forecast-python/lib/python3.11/site-packages \
    OPENBLAS_NUM_THREADS=1

COPY 00-init.sh /docker-entrypoint-initdb.d/00-init.sh
COPY init.sql verify.sh verify.sql /opt/pg-lab/
