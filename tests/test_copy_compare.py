"""Offline tests for copy_month / compare_month against a fake Google Sheets service."""
from datetime import datetime

from src.models.calendar_models import DaySchedule
from src.services.calendar_commands import CalendarCommands
from src.services.schedule_formatter import ScheduleFormatter
from tests.test_month import FakeSheets, make_master

FROM_TAB = "Prod November 2026"
TO_TAB = "November 2026"


class StubBackup:
    def __init__(self):
        self.saved = []

    def save_grid(self, day, day_json, description="", command="", ttl_days=None):
        self.saved.append((day, description, command))
        return "snap-1"


def make_commands(fake):
    commands = CalendarCommands.__new__(CalendarCommands)
    commands.spreadsheet_id = "sid"
    commands.sheets_master = make_master(fake)
    commands.testing = False
    commands.live_test = False
    commands.backup_manager = StubBackup()
    return commands


def day_schedule(day, shifts_csv):
    date_obj = datetime(2026, 11, day)
    return ScheduleFormatter().deserialize_from_csv(
        f"{day},,,\n{shifts_csv}",
        f"{date_obj.strftime('%A')} {date_obj.strftime('%Y-%m-%d')}")


DAY_AND_NIGHT = "0600 - 1800,42 (1 2),43 (3),\n1800 - 0600,42 (1 2 3),,\n"
NIGHT_AND_DAY = "1800 - 0600,42 (1 2 3),,\n0600 - 1800,42 (1 2),43 (3),\n"
DAY_ONLY = "0600 - 1800,42 (1 2),43 (3),\n"


def seed(fake, tab, days):
    make_master(fake).put_month("sid", tab, days)


def test_compare_reports_only_differences_and_ignores_shift_order():
    fake = FakeSheets()
    seed(fake, FROM_TAB, {1: day_schedule(1, DAY_AND_NIGHT), 2: day_schedule(2, DAY_AND_NIGHT),
                          3: day_schedule(3, DAY_AND_NIGHT)})
    seed(fake, TO_TAB, {1: day_schedule(1, NIGHT_AND_DAY),   # same, different order
                        2: day_schedule(2, DAY_ONLY),        # night shift removed
                        3: day_schedule(3, DAY_AND_NIGHT)})

    result = make_commands(fake).compare_month(FROM_TAB, TO_TAB)

    assert result['success'] and not result['identical']
    assert result['differenceCount'] == 1
    diff = result['differences'][0]
    assert diff['day'] == '2026-11-02'
    assert [s['start_time'] for s in diff['original']] == ['18:00']
    assert diff['modified'] == []


def test_compare_single_day_and_identical():
    fake = FakeSheets()
    seed(fake, FROM_TAB, {5: day_schedule(5, DAY_AND_NIGHT), 6: day_schedule(6, DAY_AND_NIGHT)})
    seed(fake, TO_TAB, {5: day_schedule(5, DAY_AND_NIGHT), 6: day_schedule(6, DAY_ONLY)})
    commands = make_commands(fake)

    assert commands.compare_month(FROM_TAB, TO_TAB, day=5)['identical']
    assert commands.compare_month(FROM_TAB, TO_TAB, day=6)['differenceCount'] == 1


def test_compare_uses_one_read_per_tab():
    fake = FakeSheets()
    seed(fake, FROM_TAB, {1: day_schedule(1, DAY_ONLY)})
    seed(fake, TO_TAB, {1: day_schedule(1, DAY_ONLY)})
    fake.calls.clear()

    make_commands(fake).compare_month(FROM_TAB, TO_TAB)

    assert fake.calls == ["get", "get"]


def test_copy_month_overwrites_destination_with_one_backup():
    fake = FakeSheets()
    seed(fake, FROM_TAB, {d: day_schedule(d, DAY_AND_NIGHT) for d in range(1, 31)})
    seed(fake, TO_TAB, {d: day_schedule(d, DAY_ONLY) for d in range(1, 31)})
    commands = make_commands(fake)
    assert commands.compare_month(FROM_TAB, TO_TAB)['differenceCount'] == 30

    result = commands.copy_month(FROM_TAB, TO_TAB)

    assert result['success'] and result['daysWritten'] == 30 and result['changeId'] == "snap-1"
    assert len(commands.backup_manager.saved) == 1
    assert commands.backup_manager.saved[0][0] == "20261101"
    assert commands.compare_month(FROM_TAB, TO_TAB)['identical']


def test_copy_single_day_leaves_other_days():
    fake = FakeSheets()
    seed(fake, FROM_TAB, {d: day_schedule(d, DAY_AND_NIGHT) for d in (9, 10, 11)})
    seed(fake, TO_TAB, {d: day_schedule(d, DAY_ONLY) for d in (9, 10, 11)})
    commands = make_commands(fake)

    result = commands.copy_month(FROM_TAB, TO_TAB, day=10)

    assert result['success'] and result['daysWritten'] == 1
    differing = [d['day'] for d in commands.compare_month(FROM_TAB, TO_TAB)['differences']]
    assert differing == ['2026-11-09', '2026-11-11']


def test_tabs_must_be_same_month_and_valid():
    commands = make_commands(FakeSheets())

    assert 'same month' in commands.copy_month(FROM_TAB, "December 2026")['error']
    assert 'same month' in commands.compare_month(FROM_TAB, "November 2027")['error']
    assert 'Month YYYY' in commands.copy_month("Prod", TO_TAB)['error']
    assert 'not in November 2026' in commands.copy_month(FROM_TAB, TO_TAB, day=31)['error']
