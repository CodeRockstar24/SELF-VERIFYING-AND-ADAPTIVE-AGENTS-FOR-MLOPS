
FROM python:3.14-slim

# Install native Linux runtime dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

# Install verified dependency versions
COPY requirements-linux.lock.txt /tmp/requirements-linux.lock.txt

RUN python -m pip install --no-cache-dir \
    --only-binary=:all: \
    -r /tmp/requirements-linux.lock.txt

CMD ["python", "--version"]
