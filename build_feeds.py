import json
import os
from typing import Iterable, Tuple


def build_football_feeds(
    rows: Iterable[dict], out_dir: str = "feeds"
) -> Tuple[str, str]:
  os.makedirs(out_dir, exist_ok=True)
  cleaned = []
  txt_lines = []

  for r in rows:
    team = str(r.get("team") or r.get("name") or "").strip()
    if not team:
      continue
    gd = int(r.get("gd", 0))
    gp = int(r.get("gp", 0))
    pts = int(r.get("pts", 0))
    pos = int(r.get("pos", 0))
    entry = {"team": team, "gd": gd, "gp": gp, "pts": pts, "pos": pos}
    if isinstance(r.get("elo"), (int, float)):
      entry["elo"] = r["elo"]
    cleaned.append(entry)
    txt_lines.append(f"{team} | {gd} | {gp} | {pts} | {pos}")

  json_path = os.path.join(out_dir, "fb_standings.json")
  txt_path = os.path.join(out_dir, "fb_standings.txt")

  with open(json_path, "w", encoding="utf-8") as f:
    json.dump(cleaned, f, indent=2)
  with open(txt_path, "w", encoding="utf-8") as f:
    f.write("\n".join(txt_lines) + ("\n" if txt_lines else ""))

  return json_path, txt_path


def build_basketball_feeds(
    rows: Iterable[dict], out_dir: str = "feeds"
) -> Tuple[str, str]:
  os.makedirs(out_dir, exist_ok=True)
  cleaned = []
  txt_lines = []

  for r in rows:
    team = str(r.get("team") or r.get("name") or "").strip()
    if not team:
      continue
    net = round(float(r.get("net", r.get("netRating", 0.0))), 2)
    cleaned.append({"team": team, "net": net})
    txt_lines.append(f"{team} | {net}")

  json_path = os.path.join(out_dir, "bb_standings.json")
  txt_path = os.path.join(out_dir, "bb_standings.txt")

  with open(json_path, "w", encoding="utf-8") as f:
    json.dump(cleaned, f, indent=2)
  with open(txt_path, "w", encoding="utf-8") as f:
    f.write("\n".join(txt_lines) + ("\n" if txt_lines else ""))

  return json_path, txt_path
