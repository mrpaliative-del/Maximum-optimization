import json
from pathlib import Path


def _clean_num(val, default=0.0, as_int=False):
  if val is None or val == "":
    return int(default) if as_int else float(default)
  try:
    num = float(val)
    if num != num or num in (float("inf"), float("-inf")):
      return int(default) if as_int else float(default)
    return int(round(num)) if as_int else round(num, 2)
  except (TypeError, ValueError):
    return int(default) if as_int else float(default)


def build_basketball_feeds(rows, out_dir="feeds"):
  out_path = Path(out_dir)
  out_path.mkdir(parents=True, exist_ok=True)

  json_records = []
  pipe_lines = []

  for row in rows:
    team = str(row.get("team") or row.get("name") or "").strip()
    if not team:
      continue
    net = _clean_num(
        row.get("net", row.get("netRating", row.get("nrtg", 0.0))),
        default=0.0,
        as_int=False,
    )
    json_records.append({"team": team, "net": net})
    pipe_lines.append(f"{team} | {net:.2f}")

  json_file = out_path / "bb_standings.json"
  txt_file = out_path / "bb_standings.txt"

  json_file.write_text(json.dumps(json_records, indent=2), encoding="utf-8")
  txt_file.write_text("\n".join(pipe_lines) + ("\n" if pipe_lines else ""), encoding="utf-8")
  return json_file, txt_file


def build_football_feeds(rows, out_dir="feeds"):
  out_path = Path(out_dir)
  out_path.mkdir(parents=True, exist_ok=True)

  json_records = []
  pipe_lines = []

  for row in rows:
    team = str(row.get("team") or row.get("name") or "").strip()
    if not team:
      continue

    gd = _clean_num(row.get("gd", 0), default=0, as_int=True)
    gp = _clean_num(row.get("gp", 0), default=0, as_int=True)
    pts = _clean_num(row.get("pts", 0), default=0, as_int=True)
    pos = _clean_num(row.get("pos", 0), default=0, as_int=True)

    has_elo = row.get("elo") is not None and row.get("elo") != ""
    elo = _clean_num(row.get("elo"), default=1500, as_int=True) if has_elo else None

    record = {
        "team": team,
        "gd": gd,
        "gp": gp,
        "pts": pts,
        "pos": pos,
    }
    if elo is not None:
      record["elo"] = elo

    json_records.append(record)

    if elo is not None:
      pipe_lines.append(f"{team} | {gd} | {gp} | {pts} | {pos} | {elo}")
    else:
      pipe_lines.append(f"{team} | {gd} | {gp} | {pts} | {pos}")

  json_file = out_path / "fb_standings.json"
  txt_file = out_path / "fb_standings.txt"

  json_file.write_text(json.dumps(json_records, indent=2), encoding="utf-8")
  txt_file.write_text("\n".join(pipe_lines) + ("\n" if pipe_lines else ""), encoding="utf-8")
  return json_file, txt_file
