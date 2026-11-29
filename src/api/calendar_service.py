# calendar_service.py
import os
from fastapi import FastAPI, Request, Body
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from src.services.calendar_commands import CalendarCommands
from src.models.calendar_models import DaySchedule
from src.config.aws_config import config
from src.api.api_key import install_api_key_check

# Determine environment (defaults to 'test')
environment = config.get('ENVIRONMENT', 'test').lower()

# Load spreadsheet ID based on environment
if environment == 'production':
    spreadsheet_id = config.get_required('PROD_SPREADSHEET_ID')
    supabase_url = config.get_required('PROD_SUPABASE_URL')
    supabase_key = config.get_required('PROD_SUPABASE_KEY')
    print(f"🚀 Running in PRODUCTION mode")
else:
    spreadsheet_id = config.get_required('TEST_SPREADSHEET_ID')
    supabase_url = config.get_required('TEST_SUPABASE_URL')
    supabase_key = config.get_required('TEST_SUPABASE_KEY')
    print(f"🧪 Running in TEST mode")

# Set Supabase environment variables for ChangeBackupManager
os.environ['SUPABASE_URL'] = supabase_url
os.environ['SUPABASE_KEY'] = supabase_key

print(f"📊 Using Spreadsheet ID: {spreadsheet_id}")
print(f"🔗 Using Supabase URL: {supabase_url}")

app = FastAPI(title="Calendar Command Service")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins (adjust for production)
    allow_credentials=True,
    allow_methods=["*"],  # Allow all methods
    allow_headers=["*"],  # Allow all headers
)

# Every route except /health needs the X-API-Key header (see api_key.py and CALENDAR_API_KEY in .env)
install_api_key_check(app)

calendar = CalendarCommands(spreadsheet_id, live_test=False)


# Request models for POST endpoints
class ApplyScheduleRequest(BaseModel):
    DaySchedule: str  # JSON string of DaySchedule object
    commands: Optional[str] = None  # Optional description of commands that led to this schedule


class ApplyMonthRequest(BaseModel):
    days: List[Dict[str, Any]]  # DaySchedule objects, as returned by GET /calendar/month/{month}
    commands: Optional[str] = None  # Optional description of commands that led to this schedule


class PreviewCommandRequest(BaseModel):
    action: str
    date: str
    shift_start: Optional[str] = None
    shift_end: Optional[str] = None
    squad: Optional[int] = None
    day_schedule: str  # JSON string of DaySchedule object

@app.get("/health")
async def health_check():
    """
    Health check endpoint for container orchestration.
    """
    return {"status": "healthy", "service": "calendar-command-service"}


@app.get("/")
async def execute(request: Request):
    """
    Handle command URL of format:
    /?action=noCrew&date=20251110&shift_start=1800&shift_end=0600&squad=42&preview=false
    """
    params = dict(request.query_params)
    action = params.pop("action", None)
    if not action:
        return {"status": "error", "message": "Missing 'action' parameter"}

    try:
        # Convert string parameters to appropriate types
        if "squad" in params:
            params["squad"] = int(params["squad"])

        # Convert preview parameter from string to boolean
        if "preview" in params:
            preview_str = params["preview"].lower()
            params["preview"] = preview_str in ("true", "1", "yes")

        result = calendar.execute_command(action, **params)
        return result
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/calendar/day/{calendar_date}/apply")
async def apply_external_schedule(calendar_date: str, request: ApplyScheduleRequest):
    """
    Apply an externally provided DaySchedule to the calendar.
    
    Args:
        calendar_date: Date in YYYYMMDD format (e.g., "20251110")
        request: Request body containing DaySchedule JSON
        
    Returns:
        Result with success status and changeId
    """
    try:
        # Parse the DaySchedule from JSON
        day_schedule = DaySchedule.from_json(request.DaySchedule)
        
        # Call apply_external_schedule command
        result = calendar.execute_command(
            action='apply_external_schedule',
            date=calendar_date,
            external_mod_day_schedule=request.DaySchedule,
            commands=request.commands
        )
        
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/calendar/month/{calendar_month}")
async def get_month(calendar_month: str):
    """
    Get every day of a month using a single read of the Google Sheet.
    
    Args:
        calendar_month: Month in YYYYMM format (e.g., "202611")
        
    Returns:
        Result with a list of DaySchedule objects, one per day, in the same shape
        accepted by POST /calendar/month/{calendar_month}/apply
    """
    try:
        return calendar.get_month(calendar_month)
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/calendar/month/{calendar_month}/apply")
async def apply_month(calendar_month: str, request: ApplyMonthRequest):
    """
    Write DaySchedules for a month using batched Google Sheets updates, so the number
    of Google API calls does not depend on how many days are sent.
    
    Args:
        calendar_month: Month in YYYYMM format (e.g., "202611")
        request: Request body with a list of DaySchedule objects. Days not included
            are left untouched. A single backup of the whole month is saved first.
        
    Returns:
        Result with success status, changeId and number of days written
    """
    try:
        day_schedules = [DaySchedule.from_dict(d) for d in request.days]
        return calendar.set_month(calendar_month, day_schedules, request.commands)
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/calendar/copy-month")
async def copy_month(from_tab: str, to_tab: str, day: Optional[int] = None, confirm: bool = False):
    """
    Copy one day, or a whole month, from one tab to another, overwriting the destination.
    Both tabs must be the same month and year. A backup of the destination month is saved first.
    
    Args:
        from_tab: Source tab name (e.g., "Prod September 2026")
        to_tab: Destination tab name (e.g., "September 2026")
        day: Day of month to copy. The whole month if omitted
        confirm: Must be true when running in production, since it overwrites a production tab
        
    Returns:
        Result with success status, changeId and number of days written
    """
    if environment == 'production' and not confirm:
        return {"success": False, "error": "copy-month overwrites a tab; pass confirm=true to run it in production"}
    try:
        return calendar.copy_month(from_tab, to_tab, day)
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.get("/calendar/compare-month")
async def compare_month(from_tab: str, to_tab: str, day: Optional[int] = None):
    """
    Compare one day, or a whole month, between two tabs. Only differences are returned.
    
    Args:
        from_tab: Original tab name (e.g., "Prod September 2026")
        to_tab: Modified tab name (e.g., "September 2026")
        day: Day of month to compare. The whole month if omitted
        
    Returns:
        Result listing each differing day with its original (from_tab) and modified (to_tab) shifts
    """
    try:
        return calendar.compare_month(from_tab, to_tab, day)
    except Exception as e:
        return {"success": False, "error": str(e)}


@app.post("/calendar/day/{calendar_date}/preview")
async def preview_command(calendar_date: str, request: PreviewCommandRequest):
    """
    Preview a calendar command without applying it to Google Sheets.
    
    Args:
        calendar_date: Date in YYYYMMDD format (e.g., "20251110")
        request: Request body containing command parameters and DaySchedule JSON
        
    Returns:
        Result with modified schedule as JSON
    """
    try:
        # Parse the DaySchedule from JSON
        day_schedule = DaySchedule.from_json(request.day_schedule)
        
        # Build kwargs for execute_command
        kwargs = {
            'date': request.date,
            'day_schedule': day_schedule,
            'preview': True  # Always preview mode for this endpoint
        }
        
        # Add optional parameters
        if request.shift_start:
            kwargs['shift_start'] = request.shift_start
        if request.shift_end:
            kwargs['shift_end'] = request.shift_end
        if request.squad:
            kwargs['squad'] = request.squad
        
        # Execute the command in preview mode
        result = calendar.execute_command(action=request.action, **kwargs)
        
        return result
    except Exception as e:
        return {"success": False, "error": str(e)}

# ###########################################
# How to start:
#  uvicorn calendar_service:app --host 0.0.0.0 --port 8000
# ###########################################
