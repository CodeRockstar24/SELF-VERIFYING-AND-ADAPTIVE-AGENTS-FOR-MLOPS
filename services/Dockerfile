FROM verimlops-ml:local

WORKDIR /app

COPY requirements.txt /tmp/serving-requirements.txt

RUN python -m pip install --no-cache-dir \
    --only-binary=:all: \
    -r /tmp/serving-requirements.txt

COPY taxi-api /app/taxi-api
COPY taxi-features /app/taxi-features
COPY taxi-inference /app/taxi-inference

COPY telemetry.py /app/telemetry.py

COPY models /app/models
COPY dataset_partitions_2025.json /app/dataset_partitions_2025.json

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1
ENV OMP_NUM_THREADS=1
ENV OPENBLAS_NUM_THREADS=1

EXPOSE 8000
