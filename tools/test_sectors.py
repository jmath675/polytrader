"""python3 tools/test_sectors.py : sector labels used by the on/off switch (run.py) and the backtest."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from polytrader.sectors import sector_of, coarse, off_set

cases = [
    (("Spread: Titans (-10.5)", "Colts", "nfl-ind-ten-2026-12-20", 0.5), "nfl spread dog"),
    (("Spread: Titans (-10.5)", "Titans", "nfl-ind-ten-2026-12-20", 0.5), "nfl spread fav"),
    (("Heat vs. Bulls: O/U 235.5", "Over", "nba-mia-chi", 0.5), "nba over"),
    (("Saints vs. Panthers: O/U 46.5", "Under", "nfl-no-car", 0.5), "nfl under"),
    (("Rockets vs. Clippers: 1H O/U 109.5", "Under", "nba-hou-lac", 0.5), "nba 1h"),
    (("LeBron James: Points O/U 25.5", "Over", "nba-lal-bos", 0.5), "nba prop"),
    (("Will Leeds United FC vs. Fulham FC end in a draw?", "No", "epl-lee-ful", 0.7), "soccer draw"),
    (("Knicks vs. Wizards", "Wizards", "nba-nyk-was", 0.3), "nba ml dog"),
    (("Knicks vs. Wizards", "Knicks", "nba-nyk-was", 0.7), "nba ml fav"),
    (("nba total", "", "nba", 0.5), "nba total"),      # backtest rows without the side
    (("G2 vs. FaZe", "G2", "cs2-g2-faze", 0.55), "esports ml fav"),
]
for args, want in cases:
    got = sector_of(*args)
    assert got == want, (args, got, want)
assert sector_of("Will Bitcoin dip to $55,000?", "Yes", "what", 0.3, "Crypto") == "crypto"
assert coarse("nba under") == "nba total" and coarse("nfl spread fav") == "nfl spread" and coarse("nba ml dog") == "nba ml dog"
d = tempfile.mkdtemp()
assert off_set(d) == set()                       # no file: everything on
json.dump({"off": ["nba under"]}, open(os.path.join(d, "sectors.json"), "w"))
assert off_set(d) == {"nba under"}
print("sectors: ok")
