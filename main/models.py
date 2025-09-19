from django.db import models

# Create your models here.
# Delay importing psycopg2 until a connection is actually needed so tests
# and environments that use SQLite don't require the postgres driver.
DB_CONFIG = {
    "dbname": "eventsync",
    "user": "postgres",
    "password": "postgres",
    "host": "localhost",
    "port": "5432",
}


def get_db_connection():
    """Establish and return a connection to the database.

    Raises a clear ImportError if psycopg2 isn't installed.
    """
    try:
        import psycopg2
    except Exception as e:  # ImportError on missing package
        raise ImportError(
            "psycopg2 is required for get_db_connection() but is not installed."
        ) from e

    return psycopg2.connect(**DB_CONFIG)
