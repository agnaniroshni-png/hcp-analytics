"""
database.py
Thin re-export of ReadOnlyConnection from best_practices.py
so the rest of the app imports from one place.
"""

from best_practices import ReadOnlyConnection, setup_best_practices
import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(__file__), "pharma_analytics.db")


def get_connection(user_id: str) -> ReadOnlyConnection:
    """Return a territory-scoped read-only connection for this user."""
    return ReadOnlyConnection(user_id)


def init_db():
    """Run once at startup — creates views, RLS tables, audit log."""
    setup_best_practices()
