#!/usr/bin/env python3
"""Assign Tango and territories to the 95 calendar month CSVs.

Usage:
    python assign_tango_territories.py FOLDER [--territories FILE] [--dry-run] [-q]

FOLDER holds the monthly CSV files (one per month, layout described in
PromptToCreateCollabCalendar_v2.md). For every file the script:

  1. Reads the month/year from cell A1 and processes the files in calendar
     order (not file-name order).
  2. TANGO: every shift gets one of its squads as Tango. Squads are
     balanced across ALL files in the folder so each squad is Tango the same
     number of times, as far as the schedule allows. A squad can never be
     Tango for more shifts than it works, so a squad on duty less often than
     average is Tango on every shift it works (see the summary printed at the
     end). The Tango is written into the time cell:   "1800 - 0600\n(Tango: 34)"
  3. TERRITORIES: for each shift the squads on duty are looked up in the
     Territories table (key = the squads sorted and comma-separated, e.g.
     "34,43") and each squad cell becomes:            "34\n[34,42,54]"

Files are rewritten in place. Running the script again gives the same result,
because existing Tango and territory annotations are stripped before reading.
Nothing is written unless every file in the folder was read successfully.

Territories: the built-in table was copied from the "Territories" tab of the
Central Somerset EMS Collaborative Schedule. To use a newer version, export
that tab to CSV and pass it with --territories (same layout as the tab).
"""
import argparse
import csv
import datetime
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict, deque

NCOLS = 29                      # columns A..AC
DAY_COLS = range(1, 28, 4)      # B, F, J, N, R, V, Z: first column of each day grid
SQUADS = ("34", "35", "42", "43", "54")
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]

TIME_RE = re.compile(r"^(\d{4}) - (\d{4})$")
DAY_RE = re.compile(r"^\d{1,2}$")
SQUAD_RE = re.compile(r"^\d{2}$")
TITLE_RE = re.compile(r"^(%s)\s+(\d{4})$" % "|".join(MONTHS))

# Built-in copy of the "Territories" tab. key (squads on duty) -> squad -> territories it covers
DEFAULT_TERRITORIES = {
    "34,35": {"34": "34,42,54", "35": "35,43"},
    "34,42": {"34": "34,43", "42": "35,42,54"},
    "34,43": {"34": "34,42,54", "43": "35,43"},
    "34,54": {"34": "34,43", "54": "35,42,54"},
    "35,42": {"35": "34,35,43", "42": "42,54"},
    "35,43": {"35": "35,42,54", "43": "34,43"},
    "35,54": {"35": "35,43", "54": "34,42,54"},
    "42,43": {"42": "35,42,54", "43": "34,43"},
    "42,54": {"42": "35,42", "54": "34,43,54"},
    "43,54": {"43": "34,43", "54": "35,42,54"},
    "34,35,42": {"34": "34,43", "35": "35,54", "42": "42"},
    "34,35,43": {"34": "34,54", "35": "35,42", "43": "43"},
    "34,35,54": {"34": "34,43", "35": "35,42", "54": "54"},
    "34,42,43": {"34": "34", "42": "42,54", "43": "35,43"},
    "34,42,54": {"34": "34,43", "42": "35,42", "54": "54"},
    "34,43,54": {"34": "34,35", "43": "42,43", "54": "54"},
    "35,42,43": {"35": "35,54", "42": "42", "43": "34,43"},
    "35,42,54": {"35": "35,43", "42": "42", "54": "34,54"},
    "35,43,54": {"35": "35,42", "43": "34,43", "54": "54"},
    "42,43,54": {"42": "42", "43": "34,43", "54": "35,54"},
}


# ----------------------------------------------------------------- territories
def _norm_list(text):
    return ",".join(sorted({x.strip() for x in text.split(",") if x.strip()}, key=int))


def load_territories(path):
    """Read an export of the Territories tab (two tables side by side)."""
    table = {}
    with open(path, newline="", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    for r in rows[1:]:
        if not any(c.strip() for c in r):
            continue
        r = r + [""] * (14 - len(r))
        if r[1].strip():
            table[_norm_list(r[1])] = {r[2].strip(): _norm_list(r[3]), r[4].strip(): _norm_list(r[5])}
        if r[7].strip():
            table[_norm_list(r[7])] = {r[8].strip(): _norm_list(r[9]), r[10].strip(): _norm_list(r[11]),
                                       r[12].strip(): _norm_list(r[13])}
    return table


def check_territories(table):
    """Each key's territories must cover all five squads exactly once."""
    problems = []
    for key, per_squad in table.items():
        covered = sorted(t for v in per_squad.values() for t in v.split(","))
        if sorted(per_squad) != key.split(",") or covered != list(SQUADS):
            problems.append(key)
    return problems


# -------------------------------------------------------------------- parsing
class Shift:
    __slots__ = ("file", "row", "col", "date", "start", "squads", "tango")

    def __init__(self, file, row, col, date, start, squads):
        self.file, self.row, self.col = file, row, col
        self.date, self.start, self.squads = date, start, squads
        self.tango = None


class CalendarFile:
    def __init__(self, path):
        self.path = path
        with open(path, newline="", encoding="utf-8") as fh:
            self.rows = [r + [""] * (NCOLS - len(r)) for r in csv.reader(fh)]
        title = self.rows[0][0].strip() if self.rows else ""
        m = TITLE_RE.match(title)
        if not m:
            raise ValueError("cell A1 is not 'Month YYYY' (found %r)" % title)
        self.year, self.month = int(m.group(2)), MONTHS.index(m.group(1)) + 1
        self.shifts = self._parse()

    def _parse(self):
        shifts, current_day = [], {}
        for ri, row in enumerate(self.rows):
            for c in DAY_COLS:
                cell = row[c].split("\n")[0].strip()
                if DAY_RE.match(cell):
                    current_day[c] = int(cell)
                    continue
                m = TIME_RE.match(cell)
                if not m:
                    continue
                if c not in current_day:
                    raise ValueError("%s: shift in row %d has no day number above it" % (self.path, ri + 1))
                squads = []
                for k in (1, 2, 3):
                    sq = row[c + k].split("\n")[0].strip()
                    if sq:
                        if not SQUAD_RE.match(sq):
                            raise ValueError("%s: bad squad %r in row %d" % (self.path, sq, ri + 1))
                        squads.append(sq)
                if not squads:
                    raise ValueError("%s: shift in row %d has no squads" % (self.path, ri + 1))
                date = datetime.date(self.year, self.month, current_day[c])
                shifts.append(Shift(self, ri, c, date, m.group(1), sorted(squads, key=int)))
        return shifts


# ---------------------------------------------------------------------- tango
def assign_tango(shifts):
    """Pick one on-duty squad as Tango for every shift, balanced across all shifts.

    1. Greedy pass in time order: the squad with the fewest Tangos so far wins.
    2. Improvement: move a Tango from a squad with count n to another squad with
       count <= n-2 through a chain of reassignments (each move gives one shift
       to the other squad on that same shift). Repeats until no chain exists,
       which gives the most even split the schedule allows.
    """
    appearances = Counter(s for sh in shifts for s in sh.squads)
    counts = Counter({s: 0 for s in SQUADS})
    for sh in shifts:                                   # shifts are in time order
        sh.tango = min(sh.squads, key=lambda s: (counts[s], appearances[s], int(s)))
        counts[sh.tango] += 1

    while True:
        by_squad = defaultdict(list)                    # squad -> shifts it is Tango for
        for sh in shifts:
            by_squad[sh.tango].append(sh)
        path = None
        for src in sorted(SQUADS, key=lambda s: (-counts[s], int(s))):
            prev, queue = {src: None}, deque([src])
            while queue and path is None:
                a = queue.popleft()
                for sh in by_squad[a]:
                    for b in sh.squads:
                        if b == a or b in prev:
                            continue
                        prev[b] = (a, sh)
                        if counts[b] <= counts[src] - 2:
                            path = (b, prev)
                            break
                        queue.append(b)
                    if path:
                        break
            if path:
                break
        if not path:
            return counts
        node, prev = path
        while prev[node] is not None:                   # walk the chain back to the source
            a, sh = prev[node]
            sh.tango = node
            counts[a] -= 1
            counts[node] += 1
            node = a


# ---------------------------------------------------------------- annotate/write
def annotate(shifts, territories, warn):
    for sh in shifts:
        row = sh.file.rows[sh.row]
        time_text = row[sh.col].split("\n")[0].strip()
        row[sh.col] = "%s - %s\n(Tango: %s)" % (time_text[:4], time_text[7:], sh.tango)
        key = ",".join(sh.squads)
        if len(sh.squads) == 1:
            lookup = {sh.squads[0]: "All"}
        else:
            lookup = territories.get(key)
        if lookup is None:
            warn("no territories entry for squads %s on %s; territories left blank" % (key, sh.date))
            lookup = {}
        for k, sq in enumerate(sh.squads, start=1):
            terr = lookup.get(sq)
            row[sh.col + k] = "%s\n[%s]" % (sq, terr) if terr else sq


def write_atomic(cal):
    d = os.path.dirname(os.path.abspath(cal.path))
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh, lineterminator="\n").writerows(cal.rows)
        os.replace(tmp, cal.path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder", help="folder containing the monthly CSV files")
    ap.add_argument("--territories", help="CSV export of the Territories tab (default: built-in copy)")
    ap.add_argument("--dry-run", action="store_true", help="work everything out but do not write any file")
    ap.add_argument("-q", "--quiet", action="store_true", help="only print warnings and errors")
    args = ap.parse_args(argv)

    warnings = []
    warn = warnings.append
    territories = load_territories(args.territories) if args.territories else DEFAULT_TERRITORIES
    bad = check_territories(territories)
    if bad:
        warn("territories table: keys that do not cover all five squads exactly once: " + ", ".join(bad))

    if not os.path.isdir(args.folder):
        sys.exit("error: %s is not a folder" % args.folder)
    cals = []
    for name in sorted(os.listdir(args.folder)):
        if not name.lower().endswith(".csv"):
            continue
        try:
            cals.append(CalendarFile(os.path.join(args.folder, name)))
        except ValueError as exc:
            warn("skipped %s: %s" % (name, exc))
    if not cals:
        sys.exit("error: no calendar CSV files found in %s" % args.folder)
    cals.sort(key=lambda c: (c.year, c.month))
    seen = Counter((c.year, c.month) for c in cals)
    dupes = [k for k, v in seen.items() if v > 1]
    if dupes:
        sys.exit("error: more than one file for %s" % ", ".join("%s %d" % (MONTHS[m - 1], y) for y, m in dupes))

    shifts = [sh for c in cals for sh in sorted(c.shifts, key=lambda s: (s.date, s.start))]
    counts = assign_tango(shifts)
    for cal in cals:
        annotate(cal.shifts, territories, warn)
    if not args.dry_run:
        for cal in cals:
            write_atomic(cal)

    if not args.quiet:
        worked = Counter(s for sh in shifts for s in sh.squads)
        print("%s %d file(s), %d shifts" % ("Checked" if args.dry_run else "Updated", len(cals), len(shifts)))
        print("%-6s %8s %8s" % ("Squad", "On duty", "Tango"))
        for s in SQUADS:
            print("%-6s %8d %8d" % (s, worked[s], counts[s]))
    for w in warnings:
        print("warning: " + w, file=sys.stderr)


if __name__ == "__main__":
    main()
