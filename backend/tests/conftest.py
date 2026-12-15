import os

# Settings are validated at startup; tests provide a local database URL.
# Integration tests expect the Docker Compose database (see backend/README.md).
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://microhub:microhub@localhost:5433/microhub"
)
os.environ.setdefault("ENVIRONMENT", "test")
