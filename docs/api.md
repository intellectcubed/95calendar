# Calendar Service API

FastAPI service for managing rescue squad shift schedules backed by Google Sheets.

- **Base URL (local)**: `http://localhost:8000`
- **Framework**: FastAPI / Uvicorn
- **Deployment**: Docker or AWS Lambda (via Mangum)

---

## Endpoints

### GET `/health`

Health check for container orchestration.

**Response**
```json
{
  "status": "healthy",
  "service": "calendar-command-service"
}
```

---

### GET `/`

Execute a calendar command via query parameters. Supports preview mode (default) or live writes to Google Sheets.

**Query Parameters**

| Parameter     | Type    | Required | Description |
|---------------|---------|----------|-------------|
| `action`      | string  | yes      | Command to execute (see [Actions](#actions)) |
| `date`        | string  | yes      | Date in `YYYYMMDD` format |
| `shift_start` | string  | no       | Shift start time in `HHMM` format |
| `shift_end`   | string  | no       | Shift end time in `HHMM` format |
| `squad`       | integer | no       | Squad ID (valid: 34, 35, 42, 43, 54) |
| `preview`     | boolean | no       | If `true`, return modified schedule without writing (default: `true`) |
| `change_id`   | string  | no       | Snapshot UUID for `rollback` action |

**Example requests**
```
GET /?action=get_schedule_day&date=20251110
GET /?action=noCrew&date=20251110&shift_start=1800&shift_end=0600&squad=42&preview=false
GET /?action=list_backups&date=20251110
GET /?action=rollback&date=20251110&change_id=<uuid>
```

**Response — live write**
```json
{
  "success": true,
  "action": "noCrew",
  "date": "20251110",
  "changeId": "<uuid>"
}
```

**Response — preview**
```json
{
  "success": true,
  "preview": true,
  "modified_grid": "{...DaySchedule JSON...}",
  "action": "noCrew",
  "date": "20251110"
}
```

**Response — error**
```json
{
  "status": "error",
  "message": "Error description"
}
```

---

### POST `/calendar/day/{calendar_date}/preview`

Preview a command against an existing `DaySchedule` without touching Google Sheets.

**Path Parameters**

| Parameter       | Type   | Description |
|-----------------|--------|-------------|
| `calendar_date` | string | Date in `YYYYMMDD` format |

**Request Body**
```json
{
  "action": "noCrew",
  "date": "20251110",
  "shift_start": "1800",
  "shift_end": "0600",
  "squad": 42,
  "day_schedule": "{...DaySchedule JSON string...}"
}
```

| Field          | Type    | Required | Description |
|----------------|---------|----------|-------------|
| `action`       | string  | yes      | Command to preview |
| `date`         | string  | yes      | `YYYYMMDD` |
| `shift_start`  | string  | no       | `HHMM` |
| `shift_end`    | string  | no       | `HHMM` |
| `squad`        | integer | no       | Squad ID |
| `day_schedule` | string  | yes      | JSON-serialized `DaySchedule` |

**Response — success**
```json
{
  "success": true,
  "preview": true,
  "modified_grid": "{...DaySchedule JSON string...}",
  "action": "noCrew",
  "date": "20251110"
}
```

**Response — error**
```json
{
  "success": false,
  "error": "Error message"
}
```

---

### POST `/calendar/day/{calendar_date}/apply`

Apply an externally provided `DaySchedule` directly to the calendar. Creates a backup snapshot automatically.

**Path Parameters**

| Parameter       | Type   | Description |
|-----------------|--------|-------------|
| `calendar_date` | string | Date in `YYYYMMDD` format |

**Request Body**
```json
{
  "DaySchedule": "{...DaySchedule JSON string...}",
  "commands": "noCrew 1800-2100 squad 42, addShift 0700-0800 squad 54"
}
```

| Field         | Type   | Required | Description |
|---------------|--------|----------|-------------|
| `DaySchedule` | string | yes      | JSON-serialized `DaySchedule` |
| `commands`    | string | no       | Free-text description for the audit trail |

**Response — success**
```json
{
  "success": true,
  "changeId": "<uuid>",
  "action": "apply_external_schedule",
  "date": "20251110"
}
```

**Response — error**
```json
{
  "success": false,
  "error": "Failed to apply external schedule: ..."
}
```

---

### GET `/calendar/month/{calendar_month}`

Return every day of a month. The whole month is read from Google Sheets with a **single API call**, so it is not affected by per-day rate limiting.

**Path Parameters**

| Parameter        | Type   | Description |
|------------------|--------|-------------|
| `calendar_month` | string | Month in `YYYYMM` format (e.g. `202611`) |

**Response — success**
```json
{
  "success": true,
  "action": "get_schedule_month",
  "month": "202611",
  "days": [
    { "day": "Sunday 2026-11-01", "shifts": [ ... ] },
    { "day": "Monday 2026-11-02", "shifts": [ ... ] }
  ]
}
```

`days` has one `DaySchedule` object per calendar day, in order. Days with nothing on the sheet come back with an empty `shifts` list. Unlike `get_schedule_day`, each day is a JSON object, not a JSON string.

---

### POST `/calendar/month/{calendar_month}/apply`

Write `DaySchedule`s for a month using batched Google Sheets updates. The number of Google API calls is constant (one read, one batched write, one batched formatting update) no matter how many days are sent.

Each day is placed by the date in its `day` field (e.g. `"Monday 2026-11-03"`), which must fall inside `calendar_month`. Days that are not included are left untouched, so you can send the whole month or just the days you changed. The round trip is simple: send back what `GET /calendar/month/{calendar_month}` returned, with your edits.

A single backup snapshot of the **whole month** is saved before writing.

**Path Parameters**

| Parameter        | Type   | Description |
|------------------|--------|-------------|
| `calendar_month` | string | Month in `YYYYMM` format |

**Request Body**
```json
{
  "days": [
    { "day": "Sunday 2026-11-01", "shifts": [ ... ] }
  ],
  "commands": "bulk schedule import"
}
```

| Field      | Type   | Required | Description |
|------------|--------|----------|-------------|
| `days`     | array  | yes      | `DaySchedule` objects (see Data Models) |
| `commands` | string | no       | Free-text description for the audit trail |

**Response — success**
```json
{
  "success": true,
  "changeId": "<uuid>",
  "action": "apply_month",
  "month": "202611",
  "daysWritten": 30
}
```

**Response — error**
```json
{
  "success": false,
  "error": "Day 'Tuesday 2026-12-01' is not in month 202611"
}
```

**Notes**
- Month backups are stored in `day_snapshots` on the first day of the month, because that column is a `DATE`. `list_backups` for the 1st of the month will therefore also list them, and the per-day `rollback` action cannot restore them (the snapshot contains the whole month). The snapshot's `csv_data` holds `{"type": "month", "month": "...", "days": [...]}`, the same `days` shape the endpoints use.

---

### POST `/calendar/copy-month?from_tab=&to_tab=&day=`

Copy one day, or a whole month, from one tab to another in the same spreadsheet, **overwriting the destination**. A whole month uses the bulk read/write, so the Google API call count does not depend on the number of days. A backup snapshot of the destination month is saved first (see the month backup notes above).

| Query parameter | Type    | Required | Description |
|-----------------|---------|----------|-------------|
| `from_tab`      | string  | yes      | Source tab, e.g. `Prod September 2026` |
| `to_tab`        | string  | yes      | Destination tab, e.g. `September 2026` |
| `day`           | integer | no       | Day of month to copy. The whole month if omitted |
| `confirm`       | boolean | prod only | Must be `true` when the instance runs in production |

Tab names only need to contain `Month YYYY`; any other words (such as the `Prod` prefix) are ignored. Both tabs must be the same month and year.

**Response — success**
```json
{
  "success": true,
  "changeId": "<uuid>",
  "action": "copy_month",
  "from_tab": "Prod September 2026",
  "to_tab": "September 2026",
  "day": null,
  "daysWritten": 30
}
```

---

### GET `/calendar/compare-month?from_tab=&to_tab=&day=`

Compare one day, or a whole month, between two tabs using one read per tab. Same parameters as `copy-month` (without `confirm`). `from_tab` is the original and `to_tab` is the modified one. Shifts are compared by start/end time, tango, and each squad's id, active flag and territories; the order of shifts and territories is ignored. Only the differences are returned.

**Response**
```json
{
  "success": true,
  "action": "compare_month",
  "from_tab": "Prod September 2026",
  "to_tab": "September 2026",
  "day": null,
  "identical": false,
  "differenceCount": 1,
  "differences": [
    {
      "day": "2026-09-02",
      "original": [ { "name": "Night Shift", "start_time": "18:00", "end_time": "06:00", "segments": [ ... ], "tango": 42 } ],
      "modified": []
    }
  ]
}
```

For each differing day, `original` and `modified` hold only the shifts that differ. A shift that exists on one side only appears on that side alone.

---

### Testing script

[`scripts/calendar_test.py`](../scripts/calendar_test.py) wraps both endpoints:

```bash
python scripts/calendar_test.py copy    --from-tab "Prod September 2026" --to-tab "September 2026" [--day 10]
python scripts/calendar_test.py compare --from-tab "Prod September 2026" --to-tab "September 2026" [--day 10]
```

`--environment [prod|devo]` selects the instance (devo is port 7007, prod is port 8007) and defaults to `devo`. `copy` on `prod` requires `--yes`. `compare` exits with code 1 when there are differences, and `copy` exits with 1 on failure, so both can be used in test runs.

---

## Actions

| Action                    | Params required                                 | Writes | Description |
|---------------------------|-------------------------------------------------|--------|-------------|
| `get_schedule_day`        | `date`                                          | no     | Return current `DaySchedule` |
| `noCrew`                  | `date`, `shift_start`, `shift_end`, `squad`     | yes    | Mark squad inactive (No Crew) for the given hours |
| `addShift`                | `date`, `shift_start`, `shift_end`, `squad`     | yes    | Add or reactivate a squad for the given hours |
| `obliterateShift`         | `date`, `shift_start`, `shift_end`, `squad`     | yes    | Completely remove a squad's shift |
| `list_backups`            | `date`                                          | no     | List backup snapshots for the date |
| `rollback`                | `date`, `change_id`                             | yes    | Restore from a backup snapshot |
| `apply_external_schedule` | `date`, `external_mod_day_schedule`             | yes    | Apply an external `DaySchedule` with optional audit note |

---

## Data Models

### DaySchedule

```json
{
  "day": "Friday",
  "shifts": [ ]
}
```

### Shift

```json
{
  "name": "Night Shift",
  "start_time": "18:00",
  "end_time": "06:00",
  "segments": [ ],
  "tango": 42
}
```

| Field        | Type    | Description |
|--------------|---------|-------------|
| `name`       | string  | Human-readable shift name |
| `start_time` | string  | 24-hour `HH:MM` |
| `end_time`   | string  | 24-hour `HH:MM` |
| `segments`   | array   | Time segments within the shift |
| `tango`      | integer | Squad ID designated as tango lead |

### ShiftSegment

```json
{
  "start_time": "18:00",
  "end_time": "21:00",
  "squads": [ ]
}
```

### Squad

```json
{
  "id": 42,
  "territories": [34, 35],
  "active": true
}
```

| Field         | Type    | Description |
|---------------|---------|-------------|
| `id`          | integer | Squad ID — valid values: 34, 35, 42, 43, 54 |
| `territories` | array   | Territory IDs assigned to this squad |
| `active`      | boolean | `false` = No Crew |

---

## Environment Variables

| Variable              | Required           | Description |
|-----------------------|--------------------|-------------|
| `ENVIRONMENT`         | no (default: test) | `test` or `production` |
| `TEST_SPREADSHEET_ID` | yes                | Google Spreadsheet ID for test |
| `PROD_SPREADSHEET_ID` | if production      | Google Spreadsheet ID for production |
| `TEST_SUPABASE_URL`   | yes                | Supabase URL for test backups |
| `TEST_SUPABASE_KEY`   | yes                | Supabase API key for test |
| `PROD_SUPABASE_URL`   | if production      | Supabase URL for production |
| `PROD_SUPABASE_KEY`   | if production      | Supabase API key for production |

Credentials are loaded from AWS Secrets Manager when running in Lambda, otherwise from environment variables or a local `.env` file.

---

## Notes

- All modification actions default to `preview=true` — pass `preview=false` to commit changes to Google Sheets.
- Every live write creates a Supabase backup snapshot before modifying the sheet.
- CORS is currently open (`*`); restrict `allow_origins` for production deployments.
