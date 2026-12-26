"""
Robot play test: runs a layout through Tapsquatch's OWN controller code (from the
app's GitHub project) and presses everything, as if someone was holding the pad.

It proves the layout works in the app: every button sends the key it should and
lets go of it, the sticks move and look, menus can be used and left, and nothing
gets stuck however the buttons are mashed. It can NOT prove the game uses those
keys: that's what the second opinions and the players are for.

    python factory/playtest.py            # test the whole library

Needs the app's code: folder in TAPSQUATCH_APP, or ../TapSquatch, or ./app
"""

import contextlib
import copy
import io
import json
import os
import random
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

_app = None


def app():
    """The app's code, without a window or a real controller."""
    global _app
    if _app:
        return _app
    for folder in (os.environ.get("TAPSQUATCH_APP"), os.path.join(ROOT, "app"),
                   os.path.join(os.path.dirname(ROOT), "TapSquatch")):
        if folder and os.path.isfile(os.path.join(folder, "tapsquatch.py")):
            break
    else:
        raise RuntimeError("the app's code isn't here (set TAPSQUATCH_APP)")
    if "pygame" not in sys.modules:
        sys.modules["pygame"] = types.ModuleType("pygame")      # only used to read a real controller
    # the app has files with the same names as ours (none today): ours stay first
    sys.path.append(folder)
    import tapsquatch
    from bindings import resolve_profile
    _app = (tapsquatch, resolve_profile)
    return _app


def test(profile, seed=1):
    """List of problems; empty = passed."""
    ts, resolve_profile = app()
    problems = []

    class Recorder(ts.Output):
        def __init__(self):
            super().__init__()
            self.events, self.moved = [], [0.0, 0.0]

        def _raw(self, name, down):
            self.events.append((name, down))

        def move_mouse(self, fx, fy):
            self.moved[0] += fx
            self.moved[1] += fy

        def tick(self, now):
            due = [x for x in self.later if x[0] <= now]
            self.later = [x for x in self.later if x[0] > now]
            for _, n in due:
                self.release(n)

    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        ok = ts.validate_profile(copy.deepcopy(profile), profile.get("id", "layout"))
    if not ok:
        return ["the app refuses it: " + " ".join(said.getvalue().split())[:120]]
    p, _ = resolve_profile(copy.deepcopy(profile), None)
    off = {b: False for b in ts.BUTTON_NAMES}
    still = (0.0, 0.0, 0.0, 0.0)
    clock = [100.0]

    def fresh(menu):
        out = Recorder()
        return ts.Mapper(copy.deepcopy(p), out, menu=menu), out

    def step(m, out, state, sticks, frames=1):
        for _ in range(frames):
            clock[0] += 0.02
            m.update(state, sticks, 0.02, clock[0])
            out.tick(clock[0])

    # 1. every button, on its own
    for b, e in p["buttons"].items():
        keys = [k for k in ts.as_list(e.get("key")) if k != "NONE"]
        if b == "ps" or not keys:
            continue
        m, out = fresh(False)
        out.events.clear()
        out.wheel_queue.clear()
        step(m, out, {**off, b: True}, still, 3)
        step(m, out, off, still, 6)
        for k in keys:
            if k in ("WHEEL_UP", "WHEEL_DOWN"):
                if not out.wheel_queue:
                    problems.append(f"{b} doesn't turn the wheel")
            elif (k, True) not in out.events or (k, False) not in out.events:
                problems.append(f"{b} doesn't press and let go of {k}")
        if out.held:
            problems.append(f"{b} leaves {', '.join(out.held)} held down")
    # 2. left stick: four directions, four different keys
    if p.get("left_stick", {}).get("mode") == "keys":
        got = []
        for d, xy in (("up", (0, -1)), ("down", (0, 1)), ("left", (-1, 0)), ("right", (1, 0))):
            m, out = fresh(False)
            out.events.clear()
            step(m, out, off, (*xy, 0.0, 0.0), 10)
            down = {k for k, v in out.events if v}
            step(m, out, off, still, 10)
            if not down and d in ("up", "down") and p["left_stick"].get(f"{d}_default") == "NONE":
                down = {f"nothing ({d})"}                  # racing games: the stick only steers
            if not down:
                problems.append(f"left stick {d} does nothing")
            if out.held:
                problems.append(f"left stick {d} stays held")
            got.append(frozenset(down))
        if len(set(got)) < 4:
            problems.append("two left stick directions use the same key")
    # 3. right stick looks around
    if p.get("right_stick", {}).get("mode") == "mouse":
        m, out = fresh(False)
        step(m, out, off, (0.0, 0.0, 1.0, 0.0), 10)
        if out.moved[0] <= 0:
            problems.append("right stick doesn't move the camera")
    # 4. menus: point, select, and get back to the game
    if p.get("menu_mode"):
        m, out = fresh(True)
        step(m, out, off, (1.0, 0.0, 0.0, 0.0), 5)
        if out.moved[0] <= 0:
            problems.append("menu pointer doesn't move")
        step(m, out, {**off, "cross": True}, still, 2)
        step(m, out, off, still, 2)
        if ("MOUSE_LEFT", True) not in out.events:
            problems.append("Cross doesn't select in menus")
        ways_out = [b for b, e in m.menu_buttons.items() if isinstance(e, dict) and e.get("leave")]
        for b in ways_out[:1]:
            step(m, out, {**off, b: True}, still, 2)
            step(m, out, off, still, 2)
            if m.menu:
                problems.append(f"{b} doesn't leave menu controls")
        if not ways_out:
            problems.append("no button leaves menu controls")
    # 5. mash everything for 40 seconds of play, then let go: nothing may stay pressed
    rnd = random.Random(seed)
    m, out = fresh(None)
    state = dict(off)
    for _ in range(2000):
        if rnd.random() < 0.35:
            b = rnd.choice(ts.BUTTON_NAMES)
            state[b] = not state[b]
        step(m, out, dict(state), tuple(rnd.choice((0.0, 0.0, 0.6, -0.6, 1.0, -1.0)) for _ in range(4)))
    step(m, out, off, still, 30)
    if out.held:
        problems.append("keys stuck after mashing: " + ", ".join(out.held))
    return problems


def main():
    from common import PROFILES
    bad = n = 0
    for fn in sorted(os.listdir(PROFILES)):
        if not fn.endswith(".json"):
            continue
        with open(os.path.join(PROFILES, fn), encoding="utf-8") as f:
            p = json.load(f)
        n += 1
        problems = test(p)
        if problems:
            bad += 1
            print(f"  ! {p.get('name')}: {'; '.join(problems[:4])}")
    print(f"Robot play test: {n - bad} of {n} layouts passed.")


if __name__ == "__main__":
    main()
