
import os
from pathlib import Path
from dotenv import load_dotenv

# Env files live outside the app, in <repo>/env/
ENV_DIR = Path(__file__).resolve().parents[2] / "env"

ENV_FILES = [
    ENV_DIR / "discord.env",
    ENV_DIR / "database.env",
]

# Load local environment files if they exist.
# override=False ensures existing system/container variables
# take priority over values in .env files.
for env_path in ENV_FILES:
    if env_path.exists():
        load_dotenv(dotenv_path=env_path, override=False)


# Shared environment variables
DISCORD_CLIENT_ID = os.getenv("DISCORD_CLIENT_ID")
DISCORD_CLIENT_SECRET = os.getenv("DISCORD_CLIENT_SECRET")
DISCORD_REDIRECT_URI = os.getenv("DISCORD_REDIRECT_URI")
SESSION_SECRET = os.getenv("SESSION_SECRET")

KPL_DB_HOST = os.getenv("KPL_DB_HOST")
KPL_DB_USERNAME = os.getenv("KPL_DB_USERNAME")
KPL_DB_PASSWORD = os.getenv("KPL_DB_PASSWORD")
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:4200")

# The season the site is running (draft, schedule, standings, logins). Set ACTIVE_SEASON in an env
# file to switch seasons; it must match a season loaded into the Pokemon table.
ACTIVE_SEASON = os.getenv("ACTIVE_SEASON", "s4")

# Bot token for reminder DMs. Optional: without it, the reminder endpoint reports that Discord
# messaging is not configured and everything else still works.
DISCORD_BOT_TOKEN = os.getenv("DISCORD_BOT_TOKEN")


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
