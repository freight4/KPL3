
import mysql.connector
import os
from pathlib import Path
from dotenv import load_dotenv

# <repo>/env/database.env (outside the app, git-ignored)
load_dotenv(Path(__file__).resolve().parents[3] / "env" / "database.env")

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv('KPL_DB_HOST'),
        user=os.getenv('KPL_DB_USERNAME'),
        password=os.getenv('KPL_DB_PASSWORD'),
        database="dbmaster"
    )