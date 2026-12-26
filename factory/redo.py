"""
Makes layouts again that players (or the robot play test) say are wrong. The
current layout stays in the library until a new one passes every check.

    python factory/redo.py --count 10
"""

import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build  # noqa: E402
import memory  # noqa: E402
import playtest  # noqa: E402
import run  # noqa: E402
from common import PROFILES, load_state, rebuild_index, save_state, write_profile  # noqa: E402


def again(old, why):
    """A new version of a layout, or an error saying why not."""
    game = {"name": old["name"], "steam_appid": old.get("steam_appid"), "qid": old.get("wikidata"),
            "playstation": [old.get("playstation_version", "")]}
    keys = "; ".join(f"{b} = {m.get('action')} ({m.get('default_key')})" for b, m in old.get("buttons", {}).items()
                     if b != "ps")
    reports = "" if why.startswith("recheck") else f"{why}\nThe current layout was: {keys}"
    facts = run.collect(game, {})
    facts["exes"] = old.get("exe", [])
    if old.get("from_memory"):
        return memory.make(game, facts["exes"], facts, reports=reports)
    new = run.make(game, facts, reports=reports)
    failed = playtest.test(new)
    if failed:
        raise ValueError("play test: " + "; ".join(failed[:3]))
    return new


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=10)
    args = ap.parse_args()
    state = load_state()
    queue = state.setdefault("redo", {})
    if not queue or not build.ai_available():
        print(f"Layouts to make again: {len(queue)}.")
        return
    made = 0
    for pid, why in list(queue.items())[:args.count]:
        path = os.path.join(PROFILES, f"{pid}.json")
        if not os.path.isfile(path):
            queue.pop(pid)
            continue
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
        version = old.get("updated")
        try:
            new = again(old, why)
            new["updated"] = time.strftime("%Y-%m-%d")
            new["id"] = pid
            write_profile(new)
            state.setdefault("rebuilds", {})[pid] = time.strftime("%Y-%m-%d")
            version = new["updated"]
            made += 1
            print(f"  * {old['name']}: made again ({why})")
        except build.AIUsedUp:
            print("Today's free AI allowance is used up; carrying on next run.")
            break
        except Exception as e:  # noqa: BLE001
            print(f"  - {old['name']}: kept as it is ({str(e)[:160]})")
            if str(e).startswith(("Gemini API", "Claude API")):
                continue                                   # AI was just busy: try again next run
            if old.get("from_memory") and (old.get("checks") or {}).get("models", 2) < 2:
                os.remove(path)                            # never had a real second opinion, and now failed one
                state["done"].pop(pid, None)
                state.setdefault("memory", {})[pid] = f"{time.strftime('%Y-%m-%d')}: removed, {str(e)[:120]}"
                print("    (removed: it failed its second opinion)")
        queue.pop(pid)
        state.setdefault("redone", {})[pid] = version           # once per version, not every run
        save_state(state)
    save_state(state)
    rebuild_index()
    print(f"Made again: {made}, still waiting: {len(queue)}.")


if __name__ == "__main__":
    main()
