import os
import time
import urllib.parse
import pyodbc
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy import event

# Параметри підключення до Microsoft SQL Server (із підтримкою Docker та локального запуску)
DB_SERVER = os.getenv("DB_SERVER", "localhost")
DB_NAME = os.getenv("DB_NAME", "ZooCareDB")
DB_USER = os.getenv("DB_USER")
DB_PASSWORD = os.getenv("DB_PASSWORD")
ODBC_DRIVER = os.getenv("ODBC_DRIVER", "ODBC Driver 17 for SQL Server")


def _build_conn_str(database: str) -> str:
    if DB_USER and DB_PASSWORD:
        return (
            f"DRIVER={{{ODBC_DRIVER}}};"
            f"SERVER={DB_SERVER};"
            f"DATABASE={database};"
            f"UID={DB_USER};"
            f"PWD={DB_PASSWORD};"
            f"Encrypt=yes;"
            f"TrustServerCertificate=yes;"
        )
    return (
        f"DRIVER={{{ODBC_DRIVER}}};"
        f"SERVER={DB_SERVER};"
        f"DATABASE={database};"
        f"Trusted_Connection=yes;"
        f"TrustServerCertificate=yes;"
    )


def ensure_database_exists():
    """Автоматично створює БД ZooCareDB у контейнері MS SQL Server при першому запуску."""
    master_conn_str = _build_conn_str("master")
    for attempt in range(10):
        try:
            with pyodbc.connect(master_conn_str, autocommit=True, timeout=5) as conn:
                cursor = conn.cursor()
                cursor.execute(
                    f"IF DB_ID(N'{DB_NAME}') IS NULL CREATE DATABASE [{DB_NAME}];"
                )
            return
        except pyodbc.Error:
            if attempt == 9:
                raise
            time.sleep(3)


params = urllib.parse.quote_plus(_build_conn_str(DB_NAME))
DATABASE_URL = f"mssql+pyodbc:///?odbc_connect={params}"

engine = create_engine(DATABASE_URL, echo=False)

@event.listens_for(engine, "do_connect")
def _set_utf16_encoding(dialect, conn_rec, cargs, cparams):
    if "odbc_connect" in cparams:
        pass

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Генератор сесії бази даних для впровадження залежностей."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()