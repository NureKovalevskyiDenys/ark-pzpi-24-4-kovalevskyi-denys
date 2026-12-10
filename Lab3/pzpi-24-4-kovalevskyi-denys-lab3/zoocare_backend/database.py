import urllib.parse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base

# Параметри підключення до Microsoft SQL Server
DB_SERVER = "localhost"
DB_NAME = "ZooCareDB"
ODBC_DRIVER = "ODBC Driver 17 for SQL Server"

connection_string = (
    f"DRIVER={{{ODBC_DRIVER}}};"
    f"SERVER={DB_SERVER};"
    f"DATABASE={DB_NAME};"
    f"Trusted_Connection=yes;"
    f"TrustServerCertificate=yes;"
)

params = urllib.parse.quote_plus(connection_string)
DATABASE_URL = f"mssql+pyodbc:///?odbc_connect={params}"

engine = create_engine(DATABASE_URL, echo=False)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    """Генератор сесії бази даних для впровадження залежностей."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()