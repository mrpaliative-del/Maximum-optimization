from __future__ import annotations

import argparse
import json
import os
import urllib.request
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description="Push scan digest to Telegram only when signals exist.")
    parser.add_argument("--report", required=True, help="Path to JSON scan report")
    parser.add_argument("--digest", required=True, help="Path to text digest")
    parser.add_argument("--min-signals", type=int, default=1)
    args = parser.parse_args()

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram env vars not set; skipping alert.")
        return

    report = json.loads(Path(args.report).read_text(encoding="utf-8"))
    if int(report.get("signal_count") or 0) < args.min_signals:
        print("No signals above threshold; skipping Telegram alert.")
        return

    text = Path(args.digest).read_text(encoding="utf-8")[:3900]
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        print("Telegram status:", resp.status)


if __name__ == "__main__":
    main()
