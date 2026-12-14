"""card_link_explorer_hook.py - an agent reading cards may start a subagent that looks for links between them (the
owner's ask of 11 Dec 2026: "when an agent reads a card it can decide to make a subagent started with the context of
the other cards the agent is looking at and ordered to explore making links between these cards").

A hook cannot start a subagent; the agent does. So the two halves are:

  post    PostToolUse on Bash and PowerShell (through the dispatcher). A card read whole - math_recall.py --id, with
          the card printed ("[card] <title>  (id: ...") - is recorded for the session with its title.
          Once two or more distinct cards are read, and the read brought a card no earlier offer held, the agent is
          offered the choice in one line: the cards and the exact Agent call that starts the explorer. One offer per
          new set of cards, never inside a subagent.
  start   SubagentStart. When the starting subagent is the card-link explorer, it is handed the cards its parent was
          reading (the last offer's set, ids and titles) and how to land a link (card_link_write.py). No call's input
          is changed: a PreToolUse hook that rewrites an Agent call gets it refused in auto mode.

Runs while CARD_LINK_EXPLORER_ON sits beside this file; honours the brain switch (/dont). Silent on any error.
The record: card_link_explorer/<session>.json beside this file (CARD_LINK_EXPLORER_DIR in tests).

    python card_link_explorer_hook.py post      PostToolUse hook: stdin is the event
    python card_link_explorer_hook.py start     SubagentStart hook: stdin is the event
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
FLAG = os.environ.get("CARD_LINK_EXPLORER_FLAG") or os.path.join(HERE, "CARD_LINK_EXPLORER_ON")
DIR = os.environ.get("CARD_LINK_EXPLORER_DIR") or os.path.join(HERE, "card_link_explorer")
AGENT_TYPE = "card-link-explorer"
KEEP = 12                       # cards remembered per session
OFFER_MAX = 6                   # cards in one offer: the most recent
ID_RE = re.compile(r"\b((?:claim|source)_[0-9a-f]{6,})\b")
HEAD_RE = re.compile(r"^\[card\] (.+?)  \(id: ((?:claim|source)_[0-9a-f]+);", re.M)
SAVED_RE = re.compile(r"Full output saved to: (\S+)")


def _session_file(session):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session)[:80]
    return os.path.join(DIR, safe + ".json")


def load(session):
    try:
        with open(_session_file(session), encoding="utf-8") as fh:
            d = json.load(fh)
        if isinstance(d, dict):
            d.setdefault("cards", [])
            d.setdefault("offers", [])
            return d
    except (OSError, ValueError):
        pass
    return {"cards": [], "offers": []}


def save(session, d):
    os.makedirs(DIR, exist_ok=True)
    p = _session_file(session)
    tmp = p + ".tmp%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.replace(tmp, p)


def asked_ids(command):
    """The ids after --id in each math_recall.py call of the command (up to the next pipe, ;, &, > or newline)."""
    out = []
    for seg in re.split(r"[|;&>\n]", command or ""):
        if "math_recall" not in seg or "--id" not in seg:
            continue
        for x in ID_RE.findall(seg.split("--id", 1)[1]):
            if x not in out:
                out.append(x)
    return out


def output_text(resp):
    if isinstance(resp, dict):
        text = str(resp.get("stdout") or resp.get("output") or "")
    else:
        text = str(resp or "")
    m = SAVED_RE.search(text)
    if m and os.path.isfile(m.group(1)):
        try:
            with open(m.group(1), encoding="utf-8", errors="replace") as fh:
                text = fh.read(4000000)
        except OSError:
            pass
    return text


def cards_read(command, resp):
    """[(full id, title)] of the cards this call read whole, in the order asked. An id counts only when the output
    printed that card ("[card] <title>  (id: <id>; ..."): an id merely written in a command (a heredoc, an echo, a
    prompt for another session) or a read sent to a file was not read here."""
    asked = asked_ids(command)
    if not asked:
        return []
    heads = HEAD_RE.findall(output_text(resp))
    out = []
    for a in asked:
        hit = next(((i, t.strip()) for t, i in heads if i.startswith(a)), None)
        if hit and hit[0] not in [x for x, _ in out]:
            out.append(hit)
    return out


def offer_line(cards):
    ids = ", ".join(c["id"][:22] for c in cards)
    shown = "; ".join("%s %s" % (c["id"][:14], (c.get("title") or "")[:60]) for c in cards)
    return ("[card links] You have read %d cards: %s. If they may be related, you can start a subagent that looks "
            "for real links between them and lands them with checks: Agent(subagent_type=\"%s\", description=\"Link "
            "the cards I read\", prompt=\"Explore links between these cards: %s\"). Skip this if they are unrelated."
            % (len(cards), shown, AGENT_TYPE, ids))


def post(data):
    if data.get("agent_id") or data.get("agent_type"):
        return None                                     # inside a subagent: the explorer reads cards too
    if str(data.get("tool_name") or "") not in ("Bash", "PowerShell"):
        return None
    session = str(data.get("session_id") or "")
    command = str((data.get("tool_input") or {}).get("command") or "")
    if not session or "math_recall" not in command:
        return None
    got = cards_read(command, data.get("tool_response"))
    if not got:
        return None
    d = load(session)
    now = round(time.time(), 1)
    cards = [c for c in d["cards"] if c.get("id")]
    for cid, title in got:
        old = next((c for c in cards if c["id"].startswith(cid) or cid.startswith(c["id"])), None)
        if old:
            cards.remove(old)
            if len(cid) > len(old["id"]):
                old["id"] = cid
            old["title"] = title or old.get("title", "")
            old["t"] = now
            cards.append(old)
        else:
            cards.append({"id": cid, "title": title, "t": now})
    d["cards"] = cards[-KEEP:]
    offered = {i for o in d["offers"] for i in o.get("ids", [])}
    fresh = [cid for cid, _ in got if not any(cid.startswith(i) or i.startswith(cid) for i in offered)]
    out = None
    if len(d["cards"]) >= 2 and fresh:
        pick = d["cards"][-OFFER_MAX:]
        d["offers"].append({"t": now, "ids": [c["id"] for c in pick], "titles": [c.get("title", "") for c in pick]})
        d["offers"] = d["offers"][-20:]
        out = {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": offer_line(pick)}}
    save(session, d)
    return out


def start(data):
    if str(data.get("agent_type") or "") != AGENT_TYPE:
        return None
    session = str(data.get("session_id") or "")
    if not session:
        return None
    d = load(session)
    if d["offers"]:
        o = d["offers"][-1]
        cards = list(zip(o.get("ids", []), o.get("titles", [])))
    else:
        cards = [(c["id"], c.get("title", "")) for c in d["cards"][-OFFER_MAX:]]
    if not cards:
        return None
    lines = ["The cards your parent agent was reading when it started you (read each whole with math_recall.py --id;",
             "the prompt may name others, which come first):"]
    lines += ["- %s  %s" % (i, t or "(title not printed)") for i, t in cards]
    lines.append("Land links only through %s (check first, then land with --agent and --push), as your instructions say."
                 % os.path.join(HERE, "card_link_write.py"))
    d.setdefault("starts", []).append({"t": round(time.time(), 1), "agent": str(data.get("agent_id") or "")[:40],
                                       "ids": [i for i, _ in cards]})
    save(session, d)
    return {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": "\n".join(lines)}}


def main(argv):
    mode = argv[0] if argv else ""
    if mode not in ("post", "start") or not os.path.exists(FLAG):
        return 0
    try:
        import brain_switch
        brain_switch.gate()             # reads stdin and puts it back; exits here when this session is offline
    except SystemExit:
        raise
    except Exception:
        pass
    try:
        buf = getattr(sys.stdin, "buffer", None)
        raw = buf.read().decode("utf-8", "replace") if buf is not None else sys.stdin.read()
        data = json.loads(raw[raw.find("{"):]) if "{" in raw else {}
        out = (post if mode == "post" else start)(data if isinstance(data, dict) else {})
    except Exception:
        return 0
    if out:
        sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    if any(a in ("-h", "--help") for a in sys.argv[1:]):
        print(__doc__)
        raise SystemExit(0)
    sys.path.insert(0, HERE)
    sys.exit(main(sys.argv[1:]))
