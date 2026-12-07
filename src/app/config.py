import os
from pathlib import Path
from dotenv import load_dotenv

# Env files live outside the app, in <repo>/env/ (git-ignored)
ENV_DIR = Path(__file__).resolve().parents[2] / "env"
ENV_FILES = [
    ENV_DIR / "discord.env",
    ENV_DIR / "database.env",   # loaded last, so its DB credentials win
]

for env_path in ENV_FILES:
    if not env_path.exists():
        raise FileNotFoundError(
            f"Env file not found: {env_path}"
        )
    load_dotenv(dotenv_path=env_path, override=True)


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