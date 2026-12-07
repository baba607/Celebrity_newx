#!/usr/bin/env python3
"""Write a human-readable run summary (markdown) from state.json."""
import json
import os
from datetime import datetime, timezone


def write_summary(state_path="state.json", out="output/summary.md"):
    state = json.load(open(state_path, encoding="utf-8")) if os.path.exists(state_path) else {}
    posts = state.get("posts", [])
    lines = [f"# Celebrity_newx run summary — {datetime.now(timezone.utc).isoformat()}",
             "", f"Total posts recorded: {len(posts)}", ""]
    for p in posts[-5:]:
        lines.append(f"- {p.get('slot')} {p.get('topic_id')}: "
                     f"{p.get('status', {})} — {p.get('title', '')[:60]}")
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return out


if __name__ == "__main__":
    write_summary()
