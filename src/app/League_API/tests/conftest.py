import sys
from pathlib import Path

# Make `League_API` importable the way main_api.py sees it (from src/app)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
