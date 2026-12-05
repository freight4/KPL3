import os
from pathlib import Path
from dotenv import load_dotenv

# Locate .env beside config.py
BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR / ".env"

# Load environment variables once
loaded = load_dotenv(
    dotenv_path=ENV_PATH,
    override=True
)

if not ENV_PATH.exists():
    raise FileNotFoundError(
        f".env file not found at: {ENV_PATH}"
    )


# Shared environment variables
DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI")
SESSION_SECRET = os.getenv("SESSION_SECRET")

KPL_DB_HOST = os.getenv("KPL_DB_HOST")
KPL_DB_USERNAME = os.getenv("KPL_DB_USERNAME")
KPL_DB_PASSWORD = os.getenv("KPL_DB_PASSWORD")


# Validate required variables
required_variables = {
    "DISCORD_CLIENT_ID": DISCORD_CLIENT_ID,
    "DISCORD_CLIENT_SECRET": DISCORD_CLIENT_SECRET,
    "DISCORD_REDIRECT_URI": DISCORD_REDIRECT_URI,
    "SESSION_SECRET": SESSION_SECRET,
    "KPL_DB_HOST": KPL_DB_HOST,
    "KPL_DB_USERNAME": KPL_DB_USERNAME,
    "KPL_DB_PASSWORD": KPL_DB_PASSWORD
}

missing = [
    name for name, value in required_variables.items()
    if not value
]

if missing:
    raise RuntimeError(
        f"Missing environment variables: {', '.join(missing)}"
    )