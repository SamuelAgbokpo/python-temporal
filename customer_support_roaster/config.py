import os
from pathlib import Path
from zoneinfo import ZoneInfo
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent

PROJECT_ROOT = BASE_DIR.parent
load_dotenv(PROJECT_ROOT / '.env', override=False)
TEMPORAL_ADDRESS = os.getenv('TEMPORAL_ADDRESS', 'localhost:7233')
TEMPORAL_NAMESPACE = os.getenv('TEMPORAL_NAMESPACE', 'default')

ROSTER_ENVIRONMENT = os.getenv('ROSTER_ENVIRONMENT', 'dev').strip().lower()
if ROSTER_ENVIRONMENT not in {'dev', 'staging', 'prod'}:
    raise ValueError('ROSTER_ENVIRONMENT must be dev, staging or prod')
TASK_QUEUE = f'support-roster-{ROSTER_ENVIRONMENT}-queue' 
_credentials_path = os.getenv('ROSTER_GOOGLE_CREDENTIALS_PATH', '').strip()
ROSTER_GOOGLE_CREDENTIALS_PATH = Path(_credentials_path).expanduser() if _credentials_path else None
if ROSTER_GOOGLE_CREDENTIALS_PATH is not None and not ROSTER_GOOGLE_CREDENTIALS_PATH.is_absolute():
    ROSTER_GOOGLE_CREDENTIALS_PATH = PROJECT_ROOT / ROSTER_GOOGLE_CREDENTIALS_PATH
# ROSTER_GOOGLE_SPREADSHEET_ID = '1mnm_5LITkTCBsDfRhZ5H7z4-W_6W1slQDtKEsGXsHD0'
ROSTER_GOOGLE_SPREADSHEET_ID = "1ndLD6NMqlkb_tvNrHUq1IIvUTiMNHwvdpVuI4xWOVOM"
GOOGLE_ROSTER_SHEET = 'Source Roaster'
GOOGLE_AGENTS_SHEET = 'Customer Support Agents'
ROSTER_API_URL = os.getenv('ROSTER_API_URL', 'http://localhost:8000/api/roster/sync')
ROSTER_API_KEY = os.getenv('ROSTER_API_KEY', '')
ROSTER_SYNC_INTERVAL_MINUTES = 24 * 60
ENABLE_ROSTER_SCHEDULE = True
ENABLE_SUPPORT_ROSTER_SYNC = True
ROSTER_SCHEDULE_ID = f'customer-support-roster-{ROSTER_ENVIRONMENT}-schedule'
ROSTER_WORKFLOW_ID = f'customer-support-roster-{ROSTER_ENVIRONMENT}-sync'
TIMEZONE = ZoneInfo('Africa/Lagos')

MAX_FUTURE_DAYS = 180

def writes_enabled():
    return ENABLE_SUPPORT_ROSTER_SYNC
