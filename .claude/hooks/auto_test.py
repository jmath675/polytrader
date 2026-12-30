"""PostToolUse hook: after an edit to money/backtest code, run its tools/test_*.py (fast, no network).
A failure is fed back to Claude (exit 2) so it fixes it before moving on."""
import json, os, subprocess, sys

TESTS = {
    "polytrader/live_orders.py": ["test_live_orders"],
    "polytrader/config.py": ["test_live_orders", "test_backtest"],
    "shared/us.py": ["test_us_match", "test_backtest", "test_model_bets"],
    "shared/api.py": ["test_backtest"],
    "models/model_bets.py": ["test_model_bets"],
    "polytrader/run.py": ["test_us_match", "test_records"],
    "polytrader/trust.py": ["test_trust"],
    "polytrader/conviction.py": ["test_conviction"],
    "polytrader/sectors.py": ["test_sectors"],
    "backtest/sectors.py": ["test_sectors"],
    "backtest/engine.py": ["test_backtest", "test_live_test"],
    "backtest/live_test.py": ["test_live_test"],
    "backtest/records.py": ["test_records"],
    "polytrader/run.py": ["test_live_orders", "test_records", "test_backtest"],
    "polytrader/cashout.py": ["test_cashout", "test_live_orders"],
    "polytrader/live.py": ["test_live_feed"],
    "polytrader/fills.py": ["test_live_feed"],
    "models/nfl/independent.py": ["test_nfl_independent", "test_nfl_props"],
    "models/nfl/totals.py": ["test_nfl_props"],
    "models/nfl/props.py": ["test_nfl_props"],
    "models/nfl/stakes.py": ["test_nfl_preds"],
    "models/nfl/predict.py": ["test_nfl_preds"],
    "polytrader/trader_bets.py": ["test_trader_bets"],
    "models/odds.py": ["test_odds"],
}

def tests_for(path, root):
    rel = os.path.relpath(path, root).replace("\\", "/") if os.path.isabs(path) else path
    if rel.startswith("tools/test_") and rel.endswith(".py"):
        return [rel[6:-3]]
    return TESTS.get(rel, [])

if __name__ == "__main__":
    data = json.load(sys.stdin)
    root = os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd()
    path = (data.get("tool_input") or {}).get("file_path", "")
    failed = []
    for t in tests_for(path, root):
        p = subprocess.run([sys.executable, f"tools/{t}.py"], cwd=root, capture_output=True, text=True, timeout=120)
        if p.returncode:
            failed.append(f"tools/{t}.py failed:\n{(p.stdout + p.stderr)[-1500:]}")
    if failed:
        print("\n\n".join(failed), file=sys.stderr)
        sys.exit(2)
