"""PreToolUse hook: keeps Claude off the real-money switch (see GO_LIVE.md).
Deny: writes to state/live/ (STOP, ledger), setting the POLYMARKET_LIVE_TRADING variable.
Ask Josh: edits that touch POLYMARKET_LIVE_TRADING or config.REAL."""
import json, re, sys

def out(decision, reason):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                      "permissionDecision": decision, "permissionDecisionReason": reason}}))
    sys.exit(0)

def check(tool, inp):
    if tool == "Bash":
        cmd = inp.get("command", "")
        if "POLYMARKET_LIVE_TRADING" in cmd and re.search(r"variable|variables", cmd):
            return "deny", "Only Josh flips POLYMARKET_LIVE_TRADING (GO_LIVE.md step 6)."
        if "state/live" in cmd and re.search(r"(\brm\b|\bmv\b|\bcp\b|\btee\b|sed\s+-i|>|\btouch\b|\btruncate\b)", cmd):
            return "deny", "state/live/ (STOP, ledger) is Josh's and the bot's only. Don't write it."
        return None
    path = (inp.get("file_path") or inp.get("notebook_path") or "").replace("\\", "/")
    text = " ".join(str(inp.get(k, "")) for k in ("old_string", "new_string", "content"))
    text += " ".join(str(e.get("old_string", "")) + str(e.get("new_string", "")) for e in inp.get("edits", []))
    if "/state/live/" in path or path.startswith("state/live/"):
        return "deny", "state/live/ (STOP, ledger) is Josh's and the bot's only. Don't write it."
    if "POLYMARKET_LIVE_TRADING" in text:
        return "ask", "This edit touches the live-trading switch. Josh must approve."
    if path.endswith("polytrader/config.py") and re.search(r"\bREAL\b", text):
        return "ask", "This edit touches config.REAL (real-money limits). Josh must approve."
    return None

if __name__ == "__main__":
    data = json.load(sys.stdin)
    r = check(data.get("tool_name", ""), data.get("tool_input", {}) or {})
    if r:
        out(*r)
