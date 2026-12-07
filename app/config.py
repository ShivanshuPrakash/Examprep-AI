import os
from pathlib import Path

def _load_dotenv():
    f = Path(__file__).resolve().parent.parent / ".env"
    if f.exists():
        for line in f.read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_dotenv()

# The ExamPrep website server. The AI only ever downloads papers from this address (safe against SSRF).
API_BASE = os.getenv("EXAMPREP_API_BASE", "http://localhost:4000").rstrip("/")
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
MODELS = [m.strip() for m in os.getenv("GEMINI_MODELS", "gemini-3.8-flash,gemini-3.5-flash-lite").split(",") if m.strip()]
LLM_MODE = os.getenv("LLM_MODE", "gemini")           # "fake" is used by the automated tests / demo
DATA_DIR = Path(os.getenv("DATA_DIR", str(Path(__file__).resolve().parent.parent / "data")))
MAX_PDF_MB = int(os.getenv("MAX_PDF_MB", "60"))
RATE_PER_10MIN = int(os.getenv("RATE_PER_10MIN", "40"))   # AI calls allowed per visitor (IP) per 10 minutes
DAILY_LIMIT = int(os.getenv("DAILY_LIMIT", "1500"))       # AI calls per day for the whole service
SITE_URL = os.getenv("EXAMPREP_SITE_URL", "")            # optional link back to the website
