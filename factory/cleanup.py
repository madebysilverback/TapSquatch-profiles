"""
Tidies the library before each factory run (no internet needed):

  1. Wrong game: an automatic profile whose StrategyWiki page is about a
     different game (e.g. "Like Life" built from Half-Life's page) is removed.
     It goes back on the skipped list and is retried on Sundays with the
     stricter page search.
  2. Same game twice: profiles for the same game (same name written two ways,
     or the same Steam game) are merged down to the best one:
     checked/player-fixed > read from a controls table > made with AI.

Profiles checked by hand, shared by players or fixed after reports are never
removed for reason 1.

    python factory/cleanup.py            # tidy
    python factory/cleanup.py --dry-run  # only list what it would do
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from common import PROFILES, load_state, norm_name, page_title, rebuild_index, same_game, save_state  # noqa: E402

AUTO = {"made with AI": 1, "read from a public controls table": 2}


def rank(p):
    """Higher is better."""
    status = p.get("status", "made with AI")
    return (AUTO.get(status, 3), bool(p.get("steam_appid")), len(p.get("buttons", {})))


def wrong_game(p):
    if p.get("status", "made with AI") not in AUTO:
        return None
    sw = (p.get("sources") or {}).get("strategywiki")
    if sw and not same_game(page_title(sw), p.get("name", "")):
        return f"controls page was for '{page_title(sw)}'"
    pc = (p.get("sources") or {}).get("pcgamingwiki")
    if pc and not sw and not p.get("steam_appid") and not same_game(page_title(pc), p.get("name", "")):
        return f"PC page was for '{page_title(pc)}'"
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    today = time.strftime("%Y-%m-%d")
    state = load_state()
    profiles = {}
    for fn in sorted(os.listdir(PROFILES)):
        if fn.endswith(".json"):
            with open(os.path.join(PROFILES, fn), encoding="utf-8") as f:
                profiles[fn[:-5]] = json.load(f)

    remove = {}                                   # id -> reason
    for pid, p in profiles.items():
        why = wrong_game(p)
        if why:
            remove[pid] = ("wrong", why)

    # same game twice: group by Steam id and by boiled-down name
    left = [pid for pid in profiles if pid not in remove]
    groups = []
    for pid in left:
        p = profiles[pid]
        for g in groups:
            q = profiles[g[0]]
            if (p.get("steam_appid") and p.get("steam_appid") == q.get("steam_appid")) \
                    or norm_name(p.get("name")) == norm_name(q.get("name")):
                g.append(pid)
                break
        else:
            groups.append([pid])
    for g in groups:
        if len(g) < 2:
            continue
        g.sort(key=lambda i: rank(profiles[i]), reverse=True)
        for dup in g[1:]:
            remove[dup] = ("dup", f"same game as '{profiles[g[0]].get('name')}'")

    # layouts that fail the quality check: rebuild them (the table reader got them wrong, or the AI did)
    from common import quality
    for pid, p in profiles.items():
        if pid in remove or p.get("status", "made with AI") not in AUTO:
            continue
        hold, notes = quality(p)
        if hold:
            remove[pid] = ("rebuild", "; ".join(hold))
        elif notes and p.get("review") != notes and not args.dry_run:
            p["review"] = notes
            with open(os.path.join(PROFILES, pid + ".json"), "w", encoding="utf-8") as f:
                json.dump(p, f, indent=2, ensure_ascii=False)

    for pid, (kind, why) in sorted(remove.items()):
        print(f"  - {profiles[pid].get('name')}: {why}")
        if args.dry_run:
            continue
        os.remove(os.path.join(PROFILES, pid + ".json"))
        state["done"].pop(pid, None)
        if kind == "dup":
            state["done"][pid] = f"{today}: {why}"          # never remake a duplicate
        elif kind == "rebuild":
            state["skipped"].pop(pid, None)                 # back in the queue: made again on the next run
        else:
            state["skipped"][pid] = f"{today}: {why}"       # retry later with the stricter search
    if not args.dry_run:
        save_state(state)
        total = rebuild_index()
        print(f"Tidy-up done: {len(remove)} removed, {total} in the library.")
    else:
        print(f"Would remove {len(remove)}.")


if __name__ == "__main__":
    main()
