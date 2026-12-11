"""Paper fills log, one CSV per UTC day in state/fills/YYYY-MM-DD.csv.

Dec 11 (user approved archiving): the single state/fills.csv hit 82 MB in 11 days (about 25k rows a day, mostly
SKIP rows) and GitHub refuses files over 100 MB. Daily files stay around 10 MB each. Read everything with rows()."""
import csv, glob, os

from . import config as C

DIR = os.path.join(C.STATE, "fills")
ARCHIVE = os.path.join(C.STATE, "fills_archive")  # the old single file, split by day (read only)
LEGACY = os.path.join(C.STATE, "fills.csv")        # read until it is moved into ARCHIVE


def path_for(time_utc):
    day = (time_utc or "")[:10]
    if len(day) != 10:
        import datetime as dt
        day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    return os.path.join(DIR, f"{day}.csv")


def write(row, fields):
    os.makedirs(DIR, exist_ok=True)
    p = path_for(row.get("time_utc"))
    new = not os.path.exists(p)
    with open(p, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        if new:
            w.writeheader()
        w.writerow(row)


def files(since_day=None):
    out = sorted(glob.glob(os.path.join(ARCHIVE, "*.csv"))) + sorted(glob.glob(os.path.join(DIR, "*.csv")))
    if since_day:
        out = [p for p in out if os.path.basename(p)[:10] >= since_day[:10]]
    if os.path.exists(LEGACY):
        out.insert(0, LEGACY)
    return out


def rows(since_day=None):
    """Every fill row, oldest day first. since_day ("YYYY-MM-DD") skips whole older daily files."""
    for p in files(since_day):
        with open(p, newline="") as fh:
            yield from csv.DictReader(fh)


def exists():
    return bool(files())
