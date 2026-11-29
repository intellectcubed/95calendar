"""Offline tests for month-level get/put against a fake Google Sheets service."""
import builtins
import re
from datetime import datetime

from src.integrations.google_sheets_master import GoogleSheetsMaster
from src.models.calendar_models import DaySchedule
from src.services.calendar_commands import CalendarCommands
from src.services.schedule_formatter import ScheduleFormatter

TAB = "November 2026"


class FakeSheets:
    """Minimal in-memory stand-in for the Sheets v4 service; counts API calls."""

    def __init__(self):
        self.cells = {}  # (tab, row, col) -> value, row/col 1-indexed
        self.calls = []

    @staticmethod
    def _col_num(letters):
        n = 0
        for ch in letters:
            n = n * 26 + ord(ch) - 64
        return n

    def _parse(self, range_str):
        m = re.match(r"'(.*)'!([A-Z]+)(\d+)(?::([A-Z]+)(\d+))?$", range_str)
        tab, c1, r1, c2, r2 = m.groups()
        return tab, self._col_num(c1), int(r1), (self._col_num(c2) if c2 else None), (int(r2) if r2 else None)

    def _write(self, range_str, values):
        tab, c, r, _, _ = self._parse(range_str)
        for i, row in enumerate(values):
            for j, v in enumerate(row):
                self.cells[(tab, r + i, c + j)] = v

    def spreadsheets(self):
        return self

    def values(self):
        return FakeValues(self)

    def get(self, spreadsheetId):
        return FakeRequest(self, "meta", lambda: {'sheets': [{'properties': {'title': TAB, 'sheetId': 7}}]})

    def batchUpdate(self, spreadsheetId, body):
        return FakeRequest(self, "format", lambda: {})


class FakeValues:
    def __init__(self, fake):
        self.fake = fake

    def get(self, spreadsheetId, range):
        def run():
            tab, c1, r1, c2, r2 = self.fake._parse(range)
            rows = []
            for r in builtins.range(r1, r2 + 1):
                row = [self.fake.cells.get((tab, r, c), '') for c in builtins.range(c1, c2 + 1)]
                while row and row[-1] == '':  # the real API trims trailing empty cells
                    row.pop()
                rows.append(row)
            while rows and not rows[-1]:
                rows.pop()
            return {'values': rows}
        return FakeRequest(self.fake, "get", run)

    def update(self, spreadsheetId, range, valueInputOption, body):
        def run():
            self.fake._write(range, body['values'])
            return {'updatedCells': 0}
        return FakeRequest(self.fake, "update", run)

    def batchUpdate(self, spreadsheetId, body):
        def run():
            for item in body['data']:
                self.fake._write(item['range'], item['values'])
            return {'totalUpdatedCells': 0}
        return FakeRequest(self.fake, "values_batch", run)


class FakeRequest:
    def __init__(self, fake, name, fn):
        self.fake, self.name, self.fn = fake, name, fn

    def execute(self):
        self.fake.calls.append(self.name)
        return self.fn()


def make_master(fake):
    master = GoogleSheetsMaster.__new__(GoogleSheetsMaster)
    master.service = fake
    master.live_test = False
    master.max_retries = 1
    master.retry_backoff_seconds = 0
    return master


def sample_day(day):
    date_obj = datetime(2026, 11, day)
    schedule = ScheduleFormatter().deserialize_from_csv(
        "{d},,,\n0600 - 1800,42 (1 2),,\n1800 - 0600,43 (3),,\n".format(d=day),
        f"{date_obj.strftime('%A')} {date_obj.strftime('%Y-%m-%d')}")
    return schedule


def test_put_month_matches_put_day_layout():
    days = {d: sample_day(d) for d in (1, 7, 8, 15, 30)}  # first/last of weeks, plus Nov 30 (week 5)

    per_day, bulk = FakeSheets(), FakeSheets()
    for d, sched in days.items():
        make_master(per_day).put_day("sid", TAB, d, sched)
    make_master(bulk).put_month("sid", TAB, days)

    assert bulk.cells == per_day.cells


def test_get_month_round_trip_uses_one_read():
    fake = FakeSheets()
    master = make_master(fake)
    days = {d: sample_day(d) for d in range(1, 31)}
    master.put_month("sid", TAB, days)

    fake.calls.clear()
    result = master.get_month("sid", TAB)

    assert fake.calls == ["get"]
    assert sorted(result) == list(range(1, 31))
    for d in (1, 2, 14, 30):
        assert result[d].to_dict() == days[d].to_dict()


def test_put_month_call_count_is_constant():
    small, large = FakeSheets(), FakeSheets()
    make_master(small).put_month("sid", TAB, {1: sample_day(1)})
    make_master(large).put_month("sid", TAB, {d: sample_day(d) for d in range(1, 31)})

    assert small.calls == large.calls == ["values_batch", "meta", "format"]


def test_set_month_validates_days():
    commands = CalendarCommands.__new__(CalendarCommands)
    commands.testing = False
    commands.live_test = True  # skips backup

    other_month = DaySchedule(day="Tuesday 2026-12-01", shifts=[])
    result = commands.set_month("202611", [other_month])
    assert result['success'] is False and 'not in month' in result['error']

    assert commands.set_month("2026-11", [])['success'] is False
    assert commands.set_month("202611", [])['success'] is False
