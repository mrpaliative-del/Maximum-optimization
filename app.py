import json
import os
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(title="Standings & Scanner Feed Service")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["*"],
)

LEDGER_PATH = os.getenv("LEDGER_PATH", "daily_ledger.json")

STANDINGS_DATA: dict[str, list[dict]] = {
    "basketball": [],
    "football": [],
}


@app.get("/health")
def health():
  return {"status": "ok"}


@app.get("/api/standings/{sport}")
def get_standings(sport: str):
  key = sport.strip().lower()
  if key not in STANDINGS_DATA:
    raise HTTPException(
        status_code=404, detail="Unsupported sport feed (use basketball or football)"
    )
  return STANDINGS_DATA[key]


@app.get("/api/ledger/latest")
def get_latest_ledger():
  if not os.path.exists(LEDGER_PATH):
    return {"ledger_found": False, "entries": {}}
  with open(LEDGER_PATH, "r", encoding="utf-8") as f:
    data = json.load(f)
  return {"ledger_found": True, "entries": data}
