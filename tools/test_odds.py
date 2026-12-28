"""Checks for models/odds.py on made-up data. No network."""
import os, sys
os.chdir(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")); sys.path.insert(0, "models")
import odds

# line moves after tip are dropped
g = {"id": 1, "start_time": "2026-12-20T17:00:00.000Z", "home_team_id": 1, "away_team_id": 2, "teams": [{"id": 1, "full_name": "A"}, {"id": 2, "full_name": "B"}]}
h = [{"updated_at": f"2026-12-20T{t}:00:00.1Z", "value": 3, "odds": -110} for t in (16, 18)]
assert [q["t"] for q in odds.rows(g, {"15": {"event": {"spread": [{"side": "home", "history": h}]}}})] == ["2026-12-20T16:00:00"]
print("ok")
