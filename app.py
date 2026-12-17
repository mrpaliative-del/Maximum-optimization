import json
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

app = FastAPI(title="Multi-Sport Scanner Feed Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

FEED_DIR = os.getenv("FEED_OUT_DIR", "feeds")
LEDGER_PATH = os.getenv("LEDGER_PATH", "daily_ledger.json")

FEED_FILES = {
    "football": os.path.join(FEED_DIR, "fb_standings.json"),
    "basketball": os.path.join(FEED_DIR, "bb_standings.json"),
}


def _load_feed(sport: str) -> list[dict]:
  path = FEED_FILES.get(sport)
  if not path or not os.path.exists(path):
    return []
  try:
    with open(path, "r", encoding="utf-8") as f:
      data = json.load(f)
    return data if isinstance(data, list) else []
  except (OSError, json.JSONDecodeError):
    return []


@app.get("/")
def root_ui():
  if os.path.exists("index.html"):
    return FileResponse("index.html", media_type="text/html")
  return {"status": "ok", "service": "Multi-Sport Scanner Feed Service"}


@app.get("/health")
def health():
  return {"status": "ok"}


@app.get("/api/standings/{sport}")
def get_standings(sport: str):
  key = sport.strip().lower()
  if key not in FEED_FILES:
    raise HTTPException(
        status_code=404,
        detail="Unsupported sport feed (use football or basketball)",
    )
  return _load_feed(key)


@app.get("/api/ledger/latest")
def get_latest_ledger():
  if not os.path.exists(LEDGER_PATH):
    return {"ledger_found": False, "entries": {}}
  try:
    with open(LEDGER_PATH, "r", encoding="utf-8") as f:
      data = json.load(f)
    return {"ledger_found": True, "entries": data}
  except (OSError, json.JSONDecodeError):
    return {"ledger_found": False, "entries": {}}
