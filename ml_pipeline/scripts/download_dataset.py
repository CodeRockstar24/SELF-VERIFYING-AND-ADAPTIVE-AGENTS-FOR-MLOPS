
from pathlib import Path
from urllib.request import urlopen
import shutil
import hashlib

import pyarrow.parquet as pq


YEAR = 2025

BASE_URL = (
    "https://d37ci6vzurychx.cloudfront.net/trip-data"
)

RAW_DATA_DIR = (
    Path(__file__).resolve().parents[1] / "data" / "raw"
)


def calculate_sha256(file_path):
    sha256 = hashlib.sha256()

    with file_path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            sha256.update(chunk)

    return sha256.hexdigest()


def download_month(month):
    filename = f"yellow_tripdata_{YEAR}-{month:02d}.parquet"

    url = f"{BASE_URL}/{filename}"
    destination = RAW_DATA_DIR / filename
    temporary_file = destination.with_suffix(".parquet.part")

    if destination.exists():
        pq.ParquetFile(destination)
        print(f"Already downloaded: {filename}")
        return

    print(f"Downloading: {filename}", flush=True)

    try:
        with urlopen(url, timeout=120) as response:
            with temporary_file.open("wb") as file:
                shutil.copyfileobj(
                    response, file, length=1024 * 1024
                )

        # Verify that the downloaded file has readable
        # Parquet metadata before accepting it.
        pq.ParquetFile(temporary_file)

        temporary_file.replace(destination)

        size_mb = destination.stat().st_size / (1024 ** 2)

        print(f"Completed: {filename}")
        print(f"Size: {size_mb:.2f} MB")
        print(f"SHA256: {calculate_sha256(destination)}")

    except Exception:
        temporary_file.unlink(missing_ok=True)
        raise


def main():
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Downloading NYC Yellow Taxi data for {YEAR}")
    print(f"Destination: {RAW_DATA_DIR}")
    print("-" * 60)

    for month in range(1, 13):
        download_month(month)

    print("-" * 60)
    print("All 12 monthly dataset files downloaded.")


if __name__ == "__main__":
    main()
