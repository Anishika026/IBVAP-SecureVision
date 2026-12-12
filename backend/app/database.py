"""
Database connection setup.

Defaults to local SQLite so the platform runs out of the box for evaluation
and demos. Point DATABASE_URL at Postgres for production:

    export DATABASE_URL="postgresql+psycopg2://ibvap:ibvap@localhost:5432/ibvap"
"""
import os
from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./ibvap.db")

connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=connect_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    # Import models so they're registered on Base before create_all
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
