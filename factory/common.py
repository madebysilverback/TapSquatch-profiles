"""Shared helpers for the Tapsquatch profile factory."""

import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "library")
PROFILES = os.path.join(LIB, "profiles")
STATE = os.path.join(ROOT, "factory", "state.json")
AGENT = "TapsquatchProfileFactory/0.1 (+https://madebysilverback.com; free controller layouts)"

BUTTONS = ["cross", "circle", "square", "triangle", "l1", "r1", "l2", "r2", "l3", "r3",
           "create", "options", "touchpad", "dpad_up", "dpad_down", "dpad_left", "dpad_right"]

KEYS = (["ESCAPE", "TAB", "ENTER", "SPACE", "BACKSPACE", "CAPSLOCK", "LSHIFT", "RSHIFT", "LCTRL", "RCTRL",
         "LALT", "RALT", "UP", "DOWN", "LEFT", "RIGHT", "INSERT", "DELETE", "HOME", "END", "PAGEUP", "PAGEDOWN",
         "MINUS", "EQUALS", "LBRACKET", "RBRACKET", "SEMICOLON", "APOSTROPHE", "GRAVE", "BACKSLASH",
         "COMMA", "PERIOD", "SLASH", "NUMLOCK", "SCROLLLOCK", "NUMPAD_MULTIPLY", "NUMPAD_MINUS",
         "NUMPAD_PLUS", "NUMPAD_PERIOD", "NUMPAD_ENTER", "NUMPAD_DIVIDE",
         "MOUSE_LEFT", "MOUSE_RIGHT", "MOUSE_MIDDLE", "WHEEL_UP", "WHEEL_DOWN", "NONE"]
        + list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")
        + [f"F{n}" for n in range(1, 13)] + [f"NUMPAD{n}" for n in range(10)])


def slug(text):
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:80]


# ------------------------------------------------------------ name matching

_PREFIXES = ("tom clancys ", "disneys ", "disney pixar ", "disney ", "marvels ", "sid meiers ",
             "the ", "dreamworks ")
_ROMAN = {"i", "ii", "iii", "iv", "v", "vi", "vii", "viii", "ix", "x", "xi", "xii", "xiii", "xiv", "xv", "xvi"}


def norm_name(text):
    """Game name boiled down so the same game written two ways compares equal."""
    t = (text or "").lower().replace("&", " and ").replace("\u2019", "'")
    t = re.sub(r"[\u2122\u00ae\u00a9]", "", t)
    t = t.replace("'", "")
    t = re.sub(r"[^a-z0-9]+", " ", t).strip()
    changed = True
    while changed:
        changed = False
        for p in _PREFIXES:
            if t.startswith(p) and len(t) > len(p) + 2:
                t, changed = t[len(p):], True
    return t


def _numbers(t):
    return {w for w in t.split() if re.search(r"\d", w) or w in _ROMAN}


def same_game(a, b):
    """True when two names are the same game: near-identical words AND the same numbers
    (so Half-Life never matches 'Like Life', and GTA never matches GTA V)."""
    import difflib
    x, y = norm_name(a), norm_name(b)
    if not x or not y:
        return False
    if x == y:
        return True
    if _numbers(x) != _numbers(y):
        return False
    return difflib.SequenceMatcher(None, x, y).ratio() >= 0.9


def page_title(url):
    """'https://strategywiki.org/wiki/Half-Life/Controls' -> 'Half-Life'."""
    t = urllib.parse.unquote((url or "").rsplit("/wiki/", 1)[-1]).replace("_", " ")
    return t.split("/")[0]


def get(url, params=None, timeout=40, tries=3, as_json=True):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            time.sleep(1.0)                       # be polite to free services
            return json.loads(data) if as_json else data.decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError,
                http.client.HTTPException, ConnectionError) as e:   # dropped connections too
            last = e
            time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url[:90]}: {last}")


def load_state():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {"done": {}, "skipped": {}, "rebuilds": {}}


def save_state(state):
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=1, sort_keys=True)


def validate(p):
    """List of problems; empty means the profile can be published."""
    problems = []
    if not p.get("name"):
        problems.append("no name")
    if not p.get("exe"):
        problems.append("no program file")
    btns = p.get("buttons", {})
    keyed = 0
    used = {}
    for b, m in btns.items():
        if b not in BUTTONS + ["ps"]:
            problems.append(f"unknown button {b}")
            continue
        k = m.get("default_key", "NONE")
        if k not in KEYS:
            problems.append(f"{b}: unknown key {k}")
        if k != "NONE":
            keyed += 1
            if k in used and not m.get("check"):
                problems.append(f"{b} and {used[k]} both use {k}")
            used.setdefault(k, b)
    if keyed < 4:
        problems.append("fewer than 4 buttons mapped")
    ls = p.get("left_stick", {})
    for d in ("up", "down", "left", "right"):
        if ls.get(f"{d}_default", "W") not in KEYS:
            problems.append(f"left stick {d}: unknown key")
    return problems


# How a key might be written in a controls page (to check the AI didn't invent it)
_KEY_WORDS = {
    "SPACE": ["space", "spacebar"], "ENTER": ["enter", "return"], "ESCAPE": ["esc", "escape"],
    "TAB": ["tab"], "BACKSPACE": ["backspace"], "LSHIFT": ["shift"], "RSHIFT": ["shift"],
    "LCTRL": ["ctrl", "control"], "RCTRL": ["ctrl", "control"], "LALT": ["alt"], "RALT": ["alt"],
    "MOUSE_LEFT": ["left mouse", "left click", "lmb", "mouse 1", "mouse1", "left button", "fire"],
    "MOUSE_RIGHT": ["right mouse", "right click", "rmb", "mouse 2", "mouse2", "right button"],
    "MOUSE_MIDDLE": ["middle mouse", "mouse wheel click", "mmb", "mouse 3", "wheel button"],
    "WHEEL_UP": ["wheel", "scroll"], "WHEEL_DOWN": ["wheel", "scroll"],
    "UP": ["up arrow", "arrow", "cursor"], "DOWN": ["down arrow", "arrow", "cursor"],
    "LEFT": ["left arrow", "arrow", "cursor"], "RIGHT": ["right arrow", "arrow", "cursor"],
    "PAGEUP": ["page up", "pgup"], "PAGEDOWN": ["page down", "pgdn"], "HOME": ["home"], "END": ["end"],
    "INSERT": ["insert", "ins"], "DELETE": ["delete", "del"], "CAPSLOCK": ["caps"],
}
_BASICS = re.compile(r"jump|fire|shoot|attack|interact|use|action|select|confirm|accept|punch|kick|"
                     r"accelerat|brake|grab|talk|open", re.I)


def key_in_text(key, text):
    """Is this key plausibly mentioned in the source text?"""
    if not text:
        return False
    low = text.lower()
    if key.startswith("NUMPAD"):
        return "numpad" in low or "keypad" in low or "num " in low or "kp" in low
    if key.startswith("F") and key[1:].isdigit():
        return re.search(rf"\b{key.lower()}\b", low) is not None
    if len(key) == 1:                               # letters and digits: needs a key-like mention
        k = re.escape(key.lower())
        return re.search(rf"(\[{k}\]|\({k}\)|\b{k} key|key {k}\b|'{k}'|\"{k}\"|\b{k}\s*[-=:|]|\|\s*{k}\s*\|)",
                         low) is not None
    return any(w in low for w in _KEY_WORDS.get(key, [key.lower()]))


def quality(p, source_text=None):
    """
    (hold, notes) for a layout made with AI.
      hold  - reasons not to publish it now (it's retried later)
      notes - smaller doubts, kept on the layout as "review" so they get looked at
    source_text: the controls pages the AI read (None = not available here).
    """
    hold, notes = [], []
    btns = {b: m for b, m in p.get("buttons", {}).items() if b != "ps"}
    ls = p.get("left_stick", {})
    move = {ls.get(f"{d}_default") for d in ("up", "down", "left", "right")}
    keyed = {b: m.get("default_key") for b, m in btns.items() if m.get("default_key", "NONE") != "NONE"}
    for b, k in keyed.items():
        if k in move:
            notes.append(f"{b} uses {k}, which also moves")
    if not any(k in ("ESCAPE", "P", "F10", "TAB", "ENTER", "BACKSPACE") for k in
               [btns.get("options", {}).get("default_key"), btns.get("create", {}).get("default_key")]):
        notes.append("no pause/menu button (Options)")
    main = [btns.get(b, {}) for b in ("cross", "square", "circle", "triangle", "r1", "r2", "l1", "l2")]
    mapped = [m for m in main if m.get("default_key", "NONE") != "NONE"]
    if len(mapped) < 2:
        hold.append("fewer than 2 actions on the face buttons and triggers")
    elif not any(_BASICS.search(m.get("action", "")) for m in main):
        if p.get("status") == "read from a public controls table":
            # a table that gives no jump/fire/use at all was read wrongly
            hold.append("no main action (jump, fire, use...): the controls table was read wrongly")
        else:
            notes.append("no obvious main action (jump, fire, use...)")
    unsure = [b for b, m in btns.items() if m.get("check")]
    if len(unsure) >= 4:
        notes.append(f"{len(unsure)} buttons the AI wasn't sure about")
    if source_text is not None:
        if not source_text.strip():
            notes.append("made from memory: no controls page to check against")
        else:
            missing = [f"{b}={k}" for b, k in keyed.items() if not key_in_text(k, source_text)]
            if keyed and len(missing) / len(keyed) > 0.5:
                hold.append(f"most keys aren't in the controls pages it read ({', '.join(missing[:5])})")
            elif missing:
                notes.append("keys not found in the sources: " + ", ".join(missing[:6]))
    return hold, notes


def write_profile(p):
    os.makedirs(PROFILES, exist_ok=True)
    path = os.path.join(PROFILES, f"{p['id']}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False)
    return path


def rebuild_index():
    entries = []
    for fn in sorted(os.listdir(PROFILES)):
        if not fn.endswith(".json"):
            continue
        path = os.path.join(PROFILES, fn)
        data = open(path, "rb").read()
        p = json.loads(data)
        entries.append({"id": p.get("id", fn[:-5]), "name": p.get("name"), "file": f"profiles/{fn}",
                        "sha256": hashlib.sha256(data).hexdigest(), "exe": p.get("exe", []),
                        "steam_appid": p.get("steam_appid"), "status": p.get("status", "made with AI"),
                        "ps": p.get("playstation_version", ""),
                        "updated": p.get("updated")})
        if p.get("from_memory") and p.get("status") == "made with AI":
            entries[-1]["unchecked"] = True         # nobody has played it with this layout yet
    index = {"version": 1, "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "count": len(entries), "profiles": entries}
    with open(os.path.join(LIB, "index.json"), "w", encoding="utf-8") as f:
        json.dump(index, f, indent=1, ensure_ascii=False)
    return len(entries)
