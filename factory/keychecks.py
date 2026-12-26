"""
Uses players' anonymous key checks (sent by Tapsquatch when they opt in):

  * a layout made automatically whose actions were all found in the game's
    own key settings on 2+ different PCs becomes "keys confirmed by players"
  * a layout whose actions weren't found on 2+ PCs (and more often than they
    were) gets a review note, and goes back in the queue to be made again

    python factory/keychecks.py            # apply
    python factory/keychecks.py --dry-run  # only list
"""

import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import PROFILES, load_state, rebuild_index, save_state  # noqa: E402

URL = "https://tapsquatch.madebysilverback.com/api/keycheck"
AUTO = ("made with AI", "read from a public controls table")
NEED = 2


def fetch():
    req = urllib.request.Request(URL, headers={"user-agent": "TapsquatchFactory/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data.get("totals", {}) if data.get("ok") else {}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        totals = fetch()
    except Exception as e:  # noqa: BLE001
        print(f"Key checks not available yet ({e}); nothing to do.")
        return
    state = load_state()
    today = time.strftime("%Y-%m-%d")
    changed = 0
    for pid, t in sorted(totals.items()):
        path = os.path.join(PROFILES, f"{pid}.json")
        if not os.path.isfile(path):
            continue
        p = json.load(open(path, encoding="utf-8"))
        if p.get("status", "made with AI") not in AUTO:
            continue
        current = t.get("versions", {}).get(p.get("updated", ""), 0)
        if t.get("confirmed", 0) >= NEED and t.get("mismatched", 0) == 0:
            print(f"  + {p['name']}: keys confirmed on {t['confirmed']} PCs")
            p["status"] = "keys confirmed by players"
            p["updated"] = today
        elif t.get("mismatched", 0) >= NEED and t["mismatched"] > t.get("confirmed", 0) and current:
            note = f"actions not found in the game's key settings on {t['mismatched']} PCs"
            print(f"  ! {p['name']}: {note}")
            if note in p.get("review", []) or state.get("redone", {}).get(pid) == p.get("updated"):
                continue
            p["review"] = [n for n in p.get("review", []) if "game's key settings" not in n] + [note]
            state.setdefault("redo", {})[pid] = f"{today}: {note}"     # made again (see redo.py)
        else:
            continue
        changed += 1
        if not args.dry_run:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(p, f, indent=2, ensure_ascii=False)
    if changed and not args.dry_run:
        save_state(state)
        rebuild_index()
    print(f"Key checks: {len(totals)} layouts reported, {changed} updated.")


if __name__ == "__main__":
    main()
