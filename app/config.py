"""Environment shared by the API, Alembic and the data importer."""

import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

BASE_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BASE_DIR / ".env")
ALLOWED_HOSTS = tuple(
    host.strip().lower()
    for host in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
)
DATABASE_URL = URL.create(
    "postgresql+psycopg",
    username=os.environ["POSTGRES_USER"],
    password=os.environ["POSTGRES_PASSWORD"],
    host=os.getenv("POSTGRES_HOST", "127.0.0.1"),
    port=int(os.getenv("POSTGRES_PORT", "5432")),
    database=os.environ["POSTGRES_DB"],
)
REDIS_URL = os.environ["REDIS_URL"]
CACHE_PREFIX = "fuel-v2:1:"
API_THROTTLE_RATE = os.getenv("API_THROTTLE_RATE", "60/min")
OSRM_BASE_URL = os.getenv("OSRM_BASE_URL", "https://router.project-osrm.org").rstrip(
    "/"
)
OSRM_USER_AGENT = os.getenv(
    "OSRM_USER_AGENT", "FuelRouteAssessment/2.0 (educational demo)"
)
