"""
Layouts for well-known games that have no public controls page.

The AI writes the layout from what it already knows about the game. Because
nothing on the web backs it up, every layout goes through these checks first:

  1. Second opinion: a different AI model is asked for the same game's PC keys
     and PlayStation buttons WITHOUT seeing the first answer. Where the two
     disagree, a third answer decides. Too much disagreement = not published.
     Then a strict reviewer looks at the finished layout: buttons it calls
     wrong are left out, and more than 2 wrong = not published.
  2. The usual checks (known keys, main actions, pause button, no clashes).
  3. The program's file name comes from Steam. Only if Steam lists just a
     launcher may two AI answers that match exactly name it instead.
     Online/multiplayer programs are never used (anti-cheat).
  4. Robot play test (playtest.py): every button is pressed in Tapsquatch's
     own code.

What passes is published as "made with AI" + "from_memory", which the app and
the website show as not checked yet, until players confirm or correct it.

    python factory/memory.py --target 200 --minutes 60
"""

import argparse
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import build  # noqa: E402
import playtest  # noqa: E402
import sources  # noqa: E402
from common import BUTTONS, KEYS, PROFILES, ROOT, load_state, norm_name, quality, rebuild_index, save_state, slug, validate, write_profile  # noqa: E402

# Online games with anti-cheat: Tapsquatch must not be used with them.
ONLINE = re.compile(r"\b(fortnite|roblox|valorant|apex legends|siege|overwatch|counter ?strike|pubg|battlegrounds|"
                    r"world of tanks|world of warships|war thunder|warframe|destiny|dead by daylight|rocket league|"
                    r"warzone|battlefield|for honor|hunt showdown|genshin|paladins|smite|dayz|rust|ark survival|"
                    r"fall guys|the finals|helldivers|sea of thieves|new world|elder scrolls online|final fantasy xiv|"
                    r"fifa|ea sports fc|street fighter|tekken 8|naraka|among us|marvel rivals|online)\b", re.I)
# Program names many games share: they'd switch the wrong layout on.
NOT_A_GAME = re.compile(r"launch|setup|config|settings|unins|crash|redist|updater|editor|server|benchmark|"
                        r"\bmod|modmanager|moduploader|tool|dedicated|"
                        r"mp\d*(_ship)?\.exe$|[_-]mp\d*[_.]|multiplayer|"       # online versions: anti-cheat
                        r"^(game|start|play|main|app|run|steam|dosbox|scummvm|ePSXe|javaw?)\.exe$", re.I)

WRITE = """You know a lot about PlayStation and PC games. Write a controller profile for Tapsquatch, a free
Windows app that lets a PS5 DualSense play a PC game with the button layout of its PlayStation version.
No controls page exists for this game, so use what you remember about it.

GAME: {name}
PLAYSTATION VERSIONS: {ps}
STEAM PROGRAM FILES: {exes}
PC DETAILS (PCGamingWiki, may not list keys):
<<<
{pcgw}
>>>
{reports}
Rules:
- Be honest. Only include buttons you actually remember. Do NOT fill gaps with typical keys for the genre.
- Set "sure": false on any button where you are less than about 80% sure of the PC key OR the PlayStation button.
- If you don't really remember this game's PC controls, reply {{"skip": "don't remember this game's controls"}}.
- If it's mainly an online multiplayer game, reply {{"skip": "online game"}}.
- "default_key" is the PC version's DEFAULT key, one of: {keys}
- Use the oldest PlayStation version you remember the layout of, and name it.
- "commands": the game's internal command names in its settings files, only if you know them; else [].
- Point-and-click or strategy games: Cross = MOUSE_LEFT, Circle = MOUSE_RIGHT unless you know better.
- "mouse_menus": true if the PC version's menus are used with a mouse pointer.

Reply with ONLY this JSON:
{{
  "playstation_version": "PS2 (2004)",
  "exe": "exact file name of the single-player game program, or null if you don't remember it",
  "buttons": {{
    "<one of {buttons}>": {{"action": "Jump", "commands": [], "default_key": "SPACE", "sure": true}}
  }},
  "left_stick": {{"up_default": "W", "down_default": "S", "left_default": "A", "right_default": "D"}},
  "right_stick_mouse": true,
  "mouse_menus": true,
  "notes": "one short sentence for players"
}}"""

SECOND = """You know a lot about PlayStation and PC games. Answer from what you remember about this game.

GAME: {name}
PLAYSTATION VERSION: {ps}

For each action below give the PC version's DEFAULT key ("key"), and the button that does it on the
PlayStation version ("button"). Use "UNKNOWN" whenever you don't really remember; don't guess from the genre.

ACTIONS:
{actions}
MOVEMENT KEYS: also give the four default PC movement keys as "move".

Keys must be one of: {keys}
Buttons must be one of: {buttons}

Reply with ONLY this JSON:
{{"answers": {{"1": {{"key": "SPACE", "button": "cross"}}}}, "move": ["W", "S", "A", "D"]}}"""

REVIEW = """You check controller layouts for PC games before they go to players. Be strict: a wrong button
is much worse than a missing one, and layouts that mix up two versions of a game are common mistakes.

GAME: {name}
PLAYSTATION VERSION: {ps}

LAYOUT (PlayStation button: action [default PC key]):
{layout}

For each button decide from what you remember about THIS game:
- "right": you remember this action on this PlayStation button AND this default PC key
- "wrong": the PlayStation button or the PC key is different, or the action isn't in the game
- "unsure": you don't remember
Look at the layout as a whole too: aim and fire should be on a matching pair (L1+R1 or L2+R2), one action
shouldn't appear twice, and foot and vehicle controls shouldn't be mixed on the same button by accident.
{exe_question}
Reply with ONLY this JSON:
{{"buttons": {{"cross": "right"}}, "exe": null}}"""

TAKEN = set()          # program names other layouts already use
SAME_KEYS = [{"LSHIFT", "RSHIFT"}, {"LCTRL", "RCTRL"}, {"LALT", "RALT"}, {"ENTER", "NUMPAD_ENTER"}]
DIRS = ("up", "down", "left", "right")


def same_key(a, b):
    return a == b or any(a in g and b in g for g in SAME_KEYS)


def ask_second(game, ps, order, buttons, avoid, strict=False):
    prompt = SECOND.format(name=game["name"], ps=ps, keys=", ".join(KEYS), buttons=", ".join(BUTTONS),
                           actions="\n".join(f"{i}. {buttons[b]['action']}" for i, b in enumerate(order, 1)))
    reply = build.parse(build.ask_ai(prompt, avoid=avoid, strict=strict))
    out = {}
    for i, b in enumerate(order, 1):
        a = (reply.get("answers") or {}).get(str(i)) or {}
        if not isinstance(a, dict):
            a = {}
        key, btn = str(a.get("key", "")).upper(), str(a.get("button", "")).lower()
        out[b] = (key if key in KEYS and key != "NONE" else None, btn if btn in BUTTONS else None)
    move = [str(k).upper() for k in (reply.get("move") or [])] if isinstance(reply.get("move"), list) else []
    return out, (move if len(move) == 4 and all(k in KEYS for k in move) else None)


def compare(profile, answers):
    """
    Compare a layout with blind second (and third) answers: {button: (key, playstation button)}.
    Changes the layout where the others outvote it. Returns (agreed, asked, disagreements).
    """
    btns = profile["buttons"]
    agreed, open_ = [], []
    for b, m in btns.items():
        if b == "ps" or m.get("default_key", "NONE") == "NONE":
            continue
        keys = [a[b][0] for a in answers if b in a and a[b][0]]
        pads = [a[b][1] for a in answers if b in a and a[b][1]]
        key_ok = any(same_key(k, m["default_key"]) for k in keys)
        if not key_ok and len(keys) >= 2 and same_key(keys[0], keys[1]):
            m["default_key"], key_ok = keys[0], True           # two others agree with each other: use theirs
        pad_ok = b in pads
        if key_ok and pad_ok:
            m.pop("check", None)
            agreed.append(b)
        else:
            m["check"] = True
            open_.append(b)
    return agreed, open_


def review(p, avoid, exes):
    """A last look at the whole layout by a strict reviewer: {button: verdict}, and the program name if asked."""
    layout = "\n".join(f"{b}: {m['action']} [{m['default_key']}]" for b, m in p["buttons"].items() if b != "ps")
    ask = "" if exes else ('\nAlso give "exe": the exact file name of the single-player game program (not a launcher), '
                           "or null if you don't remember it.\n")
    reply = build.parse(build.ask_ai(REVIEW.format(name=p["name"], ps=p["playstation_version"], layout=layout,
                                                   exe_question=ask), avoid=avoid, strict=True))
    says = reply.get("buttons") if isinstance(reply.get("buttons"), dict) else {}
    return {b: str(v).lower() for b, v in says.items()}, str(reply.get("exe") or "")


def tidy(p):
    """No empty buttons, and always a pause button (Escape pauses or backs out in nearly every PC game)."""
    btns = p["buttons"]
    for b in [b for b, m in btns.items() if b != "ps" and m.get("default_key", "NONE") == "NONE"]:
        del btns[b]
    if not any(m.get("default_key") == "ESCAPE" for b, m in btns.items() if b in ("options", "create")):
        if "options" in btns and "create" not in btns:
            btns["create"] = btns.pop("options")
        btns["options"] = {"action": "Pause menu", "commands": [], "default_key": "ESCAPE", "check": True}


def fix_double_keys(profile):
    """Two buttons on one key can be right (context actions), but it's marked for checking."""
    used = {}
    for b, m in profile["buttons"].items():
        k = m.get("default_key", "NONE")
        if k == "NONE":
            continue
        if k in used:
            m["check"] = True
        used.setdefault(k, b)


def make(game, exes, facts, reports=""):
    prompt = WRITE.format(
        name=game["name"], ps=", ".join(game.get("playstation", [])) or "unknown", exes=", ".join(exes) or "unknown",
        pcgw=(facts.get("pcgw_text") or "(none)")[:4000], keys=", ".join(KEYS), buttons=", ".join(BUTTONS),
        reports=f"\nPLAYERS SAY THE CURRENT LAYOUT IS WRONG (fix this):\n<<<\n{reports}\n>>>\n" if reports else "")
    # the light model (biggest free allowance) writes; the stronger ones are saved for checking
    reply = build.parse(build.ask_ai(prompt, avoid=[m for m in build.GEMINI_MODELS if "lite" not in m]))
    first = build.last_model
    if reply.get("skip"):
        raise ValueError(f"skipped by AI: {reply['skip']}")
    own_exe = os.path.basename(str(reply.get("exe") or "").replace("\\", "/"))
    reply["exe"] = exes or [own_exe]
    p = build.to_profile(game, {**facts, "exes": exes}, reply)
    order = [b for b, m in p["buttons"].items() if b != "ps" and m["default_key"] != "NONE"]
    if len(order) < 6:
        raise ValueError(f"only {len(order)} buttons remembered")

    a2, move = ask_second(game, p["playstation_version"], order, p["buttons"], [first], strict=True)
    second = build.last_model
    answers = [a2]
    agreed, open_ = compare(p, answers)
    if open_ and len(agreed) >= len(order) * 0.3:              # worth a third answer to settle it
        a3, move3 = ask_second(game, p["playstation_version"], order, p["buttons"], [first, second])
        answers.append(a3)
        move = move or move3
        agreed, open_ = compare(p, answers)
    share = len(agreed) / len(order)
    if share < 0.6:
        raise ValueError(f"AI answers disagree too much ({len(agreed)} of {len(order)} buttons agreed)")
    ls = p["left_stick"]
    mine = [ls[f"{d}_default"] for d in DIRS]
    if move and set(move) != set(mine) and set(move) == {"UP", "DOWN", "LEFT", "RIGHT"} \
            and not set(mine) == set("WSAD"):
        for d in DIRS:
            ls[f"{d}_default"] = d.upper()
    move_ok = bool(move) and set(move) == {ls[f"{d}_default"] for d in DIRS}
    for b in open_:                                            # don't publish what nobody could back up
        if b in p["buttons"] and len(open_) > 0 and not any(a.get(b, (None, None))[0] and same_key(
                a[b][0], p["buttons"][b]["default_key"]) for a in answers):
            del p["buttons"][b]
    verdicts, exe2 = review(p, [first], exes)
    wrong = [b for b, v in verdicts.items() if v == "wrong" and b in p["buttons"] and b != "ps"]
    sure = [b for b in agreed if b in p["buttons"] and verdicts.get(b) == "right"]
    if len(wrong) > 2:
        raise ValueError(f"the reviewer found {len(wrong)} wrong buttons")
    for b in wrong:
        del p["buttons"][b]
    left = [b for b in p["buttons"] if b != "ps"]
    if len(sure) < 5 or len(sure) < len(left) * 0.7:
        raise ValueError(f"only {len(sure)} of {len(left)} buttons passed every check")
    for b in left:
        if b in sure:
            p["buttons"][b].pop("check", None)
        else:
            p["buttons"][b]["check"] = True
    if not exes:
        if not own_exe or own_exe.lower() != exe2.lower() or not own_exes([own_exe], TAKEN):
            raise ValueError("no usable program file name")
        p["exe"] = [own_exe]
    open_ = [b for b in left if b not in sure]
    order, agreed = left, sure
    tidy(p)
    fix_double_keys(p)
    if reply.get("mouse_menus", True):
        p["menu_mode"] = {"start_in_menu": True, "buttons": {
            "triangle": {"key": "ENTER", "action": "Continue", "leave": True},
            "options": {"key": "ESCAPE", "action": "Back to the game", "leave": True}}}
        for b in ("options", "create"):
            if p["buttons"].get(b, {}).get("default_key") == "ESCAPE":
                p["buttons"][b]["menu"] = "toggle"
        p["tips"] = ["When the game itself starts (not the menus), press Triangle to switch to game controls."]

    problems = validate(p)
    if problems:
        raise ValueError("; ".join(problems[:4]))
    hold, notes = quality(p)
    if hold:
        raise ValueError("held back: " + "; ".join(hold))
    if not move_ok:
        notes.append("movement keys not agreed")
    failed = playtest.test(p)
    if failed:
        raise ValueError("play test: " + "; ".join(failed[:3]))
    p["from_memory"] = True
    p["checks"] = {"ai_agreed": len(agreed), "ai_asked": len(order), "models": len({first, second}),
                   "to_check": open_, "play_test": "passed"}
    p["review"] = notes
    p["_note"] = ("Written by AI from what it knows about the game, and not checked by players yet. Keys are read "
                  "from your own game files when they can be. " + str(reply.get("notes", ""))[:200]).strip()
    p["credits"] = "Layout by the Tapsquatch robot. Layout licence: CC BY-SA 4.0."
    return p


def fame(g):
    """Best-known first; PS1/PS2/PSP-era games count double (their PC ports need Tapsquatch most)."""
    return g["links"] * (2 if set(g["playstation"]) & {"PS1", "PS2", "PSP"} else 1)


def library():
    out = {}
    for fn in sorted(os.listdir(PROFILES)):
        if fn.endswith(".json"):
            with open(os.path.join(PROFILES, fn), encoding="utf-8") as f:
                out[fn[:-5]] = json.load(f)
    return out


def own_exes(exes, taken):
    names = {os.path.basename(e.replace("\\", "/")) for e in exes}
    return sorted(e for e in names if not NOT_A_GAME.search(e) and e.lower() not in taken)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", type=int, default=200, help="stop once this many layouts were added this way")
    ap.add_argument("--minutes", type=float, default=60)
    args = ap.parse_args()
    if not build.ai_available():
        print("No AI key set; nothing to do.")
        return
    state = load_state()
    tried = state.setdefault("memory", {})                     # id -> "date: added" or the reason it wasn't
    lib = library()
    added = sum(1 for v in tried.values() if v.endswith(": added"))
    if added >= args.target:
        print(f"All {args.target} AI-written layouts are done.")
        return
    names = {norm_name(p.get("name")) for p in lib.values()}
    steam = {str(p["steam_appid"]) for p in lib.values() if p.get("steam_appid")}
    taken = TAKEN
    taken |= {e.lower() for p in lib.values() for e in p.get("exe", [])}
    with open(os.path.join(ROOT, "factory", "candidates.json"), encoding="utf-8") as f:
        candidates = json.load(f)
    todo = []
    for g in sorted(candidates, key=fame, reverse=True):
        gid, app = slug(g["name"]), str(g.get("steam_appid") or "")
        if not app or gid in lib or gid in tried or app in steam or norm_name(g["name"]) in names \
                or ONLINE.search(g["name"]):
            continue
        todo.append(g)
        steam.add(app)
        names.add(norm_name(g["name"]))
    print(f"AI-written layouts: {added} of {args.target} so far, {len(todo)} well-known games to choose from.")
    started, made, exes = time.time(), 0, {}
    today = time.strftime("%Y-%m-%d")
    for i, g in enumerate(todo):
        if added + made >= args.target or (time.time() - started) / 60 > args.minutes:
            break
        if i % 40 == 0:                                         # program names, 40 games at a time
            exes = sources.steam_exes([x["steam_appid"] for x in todo[i:i + 40]])
            if not exes:
                print("Steam didn't answer; trying again next run.")
                break
        gid = slug(g["name"])
        try:
            steam_files = exes.get(str(g["steam_appid"]), [])
            files = own_exes(steam_files, taken)
            if not files and any(os.path.basename(e.replace("\\", "/")).lower() in taken for e in steam_files):
                raise ValueError("shares its program file with a game already in the library")
            url, text, native = sources.pcgamingwiki(g["name"], g.get("pcgw"))
            p = make(g, files, {"pcgw_url": url, "pcgw_text": text, "native": native})
            write_profile(p)
            taken |= {e.lower() for e in p["exe"]}
            tried[gid] = f"{today}: added"
            state["done"][gid] = today
            state["skipped"].pop(gid, None)
            made += 1
            c = p["checks"]
            print(f"  + {g['name']}: {c['ai_agreed']} of {c['ai_asked']} buttons agreed, play test passed")
        except build.AIUsedUp:
            print("Today's free AI allowance is used up; carrying on next run.")
            break
        except Exception as e:  # noqa: BLE001
            msg = str(e)
            print(f"  - {g['name']}: {msg[:200]}")
            if not msg.startswith(("Gemini API", "Claude API")):       # AI was just busy: try again next run
                tried[gid] = f"{today}: {msg[:160]}"
        save_state(state)
    save_state(state)
    print(f"Done: {made} AI-written layouts added ({added + made} of {args.target}), {rebuild_index()} in the library.")


if __name__ == "__main__":
    main()
