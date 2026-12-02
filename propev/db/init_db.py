"""
Database initialization -- reads schema.sql and creates tables/indexes.
"""

import logging
import os

import psycopg2
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


def init_database() -> bool:
    """Initialize the database with the schema. Returns True on success."""
    load_dotenv()

    user = os.getenv("user")
    password = os.getenv("password")
    host = os.getenv("host")
    port = os.getenv("port")
    dbname = os.getenv("dbname")
    database_url = os.getenv("DATABASE_URL")

    if not database_url and not all([user, password, host, port, dbname]):
        logger.error(
            "Missing database connection parameters! "
            "Set DATABASE_URL or add user, password, host, port, and dbname to your .env file"
        )
        return False

    try:
        logger.info("Connecting to database...")
        if database_url:
            conn = psycopg2.connect(database_url)
        else:
            conn = psycopg2.connect(
                user=user, password=password, host=host, port=port, dbname=dbname
            )
        cur = conn.cursor()

        # Resolve schema.sql relative to project root
        schema_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
            "schema.sql",
        )
        logger.info("Reading %s ...", schema_path)
        with open(schema_path, "r") as f:
            schema_sql = f.read()

        logger.info("Executing schema...")
        cur.execute(schema_sql)
        conn.commit()

        logger.info("Schema created successfully!")

        cur.execute(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            ORDER BY table_name
            """
        )
        for table in cur.fetchall():
            logger.info("  table: %s", table[0])

        cur.execute(
            """
            SELECT indexname
            FROM pg_indexes
            WHERE schemaname = 'public'
            ORDER BY indexname
            """
        )
        for index in cur.fetchall():
            logger.info("  index: %s", index[0])

        cur.close()
        conn.close()
        logger.info("Database initialization complete!")
        return True

    except Exception as e:
        logger.error("Error initializing database: %s", e, exc_info=True)
        return False
