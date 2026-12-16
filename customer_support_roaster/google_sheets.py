import logging
import gspread

logger = logging.getLogger(__name__)
from customer_support_roaster.config import (ROSTER_GOOGLE_CREDENTIALS_PATH, ROSTER_GOOGLE_SPREADSHEET_ID, GOOGLE_ROSTER_SHEET, GOOGLE_AGENTS_SHEET)

def fetch_google_roster():
    if ROSTER_GOOGLE_CREDENTIALS_PATH is None:
        raise ValueError('ROSTER_GOOGLE_CREDENTIALS_PATH is not configured in the main environment')
    if not ROSTER_GOOGLE_CREDENTIALS_PATH.is_file():
        raise FileNotFoundError('Roster credentials file missing')
    client = gspread.service_account(filename=str(ROSTER_GOOGLE_CREDENTIALS_PATH), scopes=['https://www.googleapis.com/auth/spreadsheets.readonly'])
    client.set_timeout(30)
    book = client.open_by_key(ROSTER_GOOGLE_SPREADSHEET_ID)
    def read_sheet(name):
        try:
            return book.worksheet(name).get_all_values()
        except gspread.exceptions.WorksheetNotFound:
            logger.warning('Roster worksheet missing: %s', name)
            return []
    return {'roster_rows': read_sheet(GOOGLE_ROSTER_SHEET), 'agent_rows': read_sheet(GOOGLE_AGENTS_SHEET)}
