"""
Uses what players say in the app after a game ("Everything worked", "Some
buttons were wrong", or a shared button fix). Anonymous, no account needed.
Everything needs 2 different PCs to agree before the shared library changes:

  * the same fix for the same button        -> the button is changed for everyone
  * "everything worked", clearly the majority -> "checked by players"
  * "some buttons were wrong", the majority   -> the layout is made again (redo.py)

    python factory/votes.py [--dry-run]
"""

import argparse
import json
import os
import sys
import time
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import BUTTONS, KEYS, PROFILES, load_state, rebuild_index, save_state, write_profile  # noqa: E402

URL = "https://tapsquatch.madebysilverback.com/api/vote"
AUTO = ("made with AI", "read from a public controls table", "keys confirmed by players")
CAN_FIX = AUTO + ("checked by players", "fixed after player reports", "shared by a player")   # not hand-checked ones
NEED = 2


def fetch():
    req = urllib.request.Request(URL, headers={"user-agent": "TapsquatchFactory/0.1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode("utf-8"))
    return data.get("totals", {}) if data.get("ok") else {}


def decide(p, t):
    """What players' votes on the current version of a layout mean: (action, detail)."""
    fixes = {}
    for b, keys in (t.get("fixes") or {}).items():
        if b not in BUTTONS or b not in p.get("buttons", {}):
            continue
        best = sorted(((n, k) for k, n in keys.items() if k in KEYS and k != "NONE"), reverse=True)
        if best and best[0][0] >= NEED and (len(best) == 1 or best[0][0] > best[1][0]) \
                and p["buttons"][b].get("default_key") != best[0][1]:
            fixes[b] = best[0][1]
    if fixes and p.get("status", "made with AI") in CAN_FIX:
        return "fix", fixes
    good, bad = t.get("good", 0), t.get("bad", 0) + t.get("fix", 0)
    if p.get("status", "made with AI") in AUTO:
        if good >= NEED and good >= 2 * bad:
            return "checked", good
        if bad >= NEED and bad > good:
            return "redo", bad
    return None, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    try:
        totals = fetch()
    except Exception as e:  # noqa: BLE001
        print(f"Player votes not available ({e}); nothing to do.")
        return
    state, today, changed = load_state(), time.strftime("%Y-%m-%d"), 0
    for pid, versions in sorted(totals.items()):
        path = os.path.join(PROFILES, f"{pid}.json")
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as f:
            p = json.load(f)
        what, detail = decide(p, versions.get(p.get("updated", ""), {}))    # only votes on today's layout count
        if what == "fix":
            for b, k in detail.items():
                p["buttons"][b]["default_key"] = k
                p["buttons"][b].pop("check", None)
            p["status"] = "fixed after player reports"
            print(f"  * {p['name']}: players fixed {', '.join(f'{b}={k}' for b, k in detail.items())}")
        elif what == "checked":
            p["status"] = "checked by players"
            print(f"  + {p['name']}: {detail} players say everything works")
        elif what == "redo":
            if pid in state.setdefault("redo", {}) or state.get("redone", {}).get(pid) == p.get("updated"):
                continue                                  # waiting already, or tried for this version
            state["redo"][pid] = f"{today}: {detail} players say some buttons are wrong"
            print(f"  ! {p['name']}: {detail} players say some buttons are wrong, making it again")
            changed += 1
            continue
        else:
            continue
        p["updated"] = today
        changed += 1
        if not args.dry_run:
            write_profile(p)
    if changed and not args.dry_run:
        save_state(state)
        rebuild_index()
    print(f"Player votes: {len(totals)} games voted on, {changed} changed.")


if __name__ == "__main__":
    main()
