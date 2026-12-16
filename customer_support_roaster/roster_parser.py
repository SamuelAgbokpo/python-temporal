import logging
import re
import calendar
from datetime import date, datetime, timedelta
from customer_support_roaster.config import TIMEZONE, MAX_FUTURE_DAYS

logger = logging.getLogger(__name__)

MONTHS = dict(zip('january february march april may june july august september october november december'.split(), range(1,13)))
MONTH_PATTERN = r'\b(' + '|'.join(MONTHS) + r')\b'
SHIFTS = {alias: shift for shift, aliases in {'day':['day','day shift','d'], 'night':['night','night shift','n'], 'off':['off','off duty','o','rest']}.items() for alias in aliases}

def normalize_name(value):
    return ' '.join(value.lower().split())

def cell(row, col):
    return str(row[col] or '').strip() if row and col < len(row) else ''

def parse_agents(rows):
    rows = [row for row in (rows or []) if row and any(cell(row, i) for i in range(len(row)))]
    if not rows:
        logger.warning('Empty agent sheet')
        return []
    headers = [str(x or '').strip().lower() for x in rows[0]]
    if headers.count('name') != 1 or headers.count('email') != 1:
        logger.warning('Missing or ambiguous Name/Email columns')
        return []
    nc, ec = headers.index('name'), headers.index('email')
    names, emails, agents = set(), set(), []
    for i, row in enumerate(rows[1:], 2):
        name, email = cell(row,nc), cell(row,ec).lower()
        if not name and not email:
            continue
        key = normalize_name(name)
        if not name or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', email) or key in names or email in emails:
            logger.warning('Skipping invalid or duplicate agent at row %s', i)
            continue
        names.add(key); emails.add(email)
        agents.append({'name':name,'email':email})
    return agents

def parse_sections(headers, year):
    sections = []
    block = None
    previous_global = None

    for col, raw in enumerate(headers):
        text = str(raw or '').strip()

        if not text:
            continue
 
        if not re.fullmatch(r'\d{1,2}', text):
            months = [
                MONTHS[m]
                for m in re.findall(MONTH_PATTERN, text.lower())
            ]

            if not months or len(months) > 2:
                block = None
                continue

            month = months[0]
            y = previous_global.year if previous_global else year

            if (
                previous_global
                and previous_global.month == 12
                and month == 1
            ):
                y += 1

            block = {
                'name_col': col,
                'months': months,
                'year': y,
                'dates': []
            }

            sections.append(block)
            continue

        if block is None:
            continue

        day = int(text)
        month = block['months'][0]
        y = block['year']

        if block['dates']:
            prev = block['dates'][-1][1]
            month, y = prev.month, prev.year

            if day <= prev.day:
                last_day = calendar.monthrange(y, month)[1]

                next_month = month % 12 + 1

                valid_rollover = (
                    len(block['months']) == 2
                    and month == block['months'][0]
                    and next_month == block['months'][1]
                    and prev.day >= last_day - 5
                    and day <= 7
                )

                if valid_rollover:
                    month = next_month
                    y += int(month == 1)

                else:
                    logger.warning(
                        'Skipping out-of-order or duplicate '
                        'date at column %s: %s',
                        col + 1,
                        text
                    )
                    continue

        try:
            dt = date(y, month, day)

        except ValueError:
            logger.warning(
                'Skipping invalid calendar date at column %s',
                col + 1
            )
            continue

        if previous_global and dt <= previous_global:
            logger.warning(
                'Skipping non-chronological date at column %s: %s',
                col + 1,
                dt
            )
            continue

        block['dates'].append((col, dt))
        previous_global = dt

    if not any(b['dates'] for b in sections):
        raise ValueError('No roster date columns')

    return sections

def infer_sections(headers, today):
    candidates = []

    for year in range(today.year - 2, today.year + 2):

        try:
            blocks = parse_sections(headers, year)

        except ValueError:
            continue

        dates = [
            dt
            for block in blocks
            for _, dt in block['dates']
        ]

        if not dates:
            continue

        if dates != sorted(dates):
            continue

        if today in dates:
            candidates.append(blocks)

    if len(candidates) != 1:
        raise ValueError(
            'Cannot infer roster year uniquely: '
            'sheet must include today and contain '
            'chronological roster dates'
        )

    return candidates[0]

def parse_roster(roster_rows, agent_rows, today=None):
    agents = parse_agents(agent_rows)
    payload = {'source':'google_sheets','agents':agents,'assignments':[]}
    roster_rows = [row for row in (roster_rows or []) if row and any(cell(row, i) for i in range(len(row)))]
    if not agents or len(roster_rows)<2:
        logger.warning('No valid agents or roster rows')
        return payload
    today = today or datetime.now(TIMEZONE).date()
    #earliest = today - timedelta(days=1)
    earliest = today - timedelta(days=1)
    latest = today + timedelta(days=MAX_FUTURE_DAYS)
    valid = {normalize_name(a['name']):a['name'] for a in agents}
    records = {}; skipped = 0; conflicts = set()
    try:
        blocks = infer_sections(roster_rows[0],today)
    except ValueError as exc:
        logger.warning('Skipping unusable roster dates: %s', exc)
        return payload
    for block in blocks:
        for col, dt in block['dates']:
            if dt < earliest or dt > latest:
                continue
            for i,row in enumerate(roster_rows[1:],2):
                name = normalize_name(cell(row,block['name_col']))
                raw = cell(row,col).lower()
                if not name or not raw:
                    continue
                if name not in valid:
                    skipped += 1
                    continue
                if raw not in SHIFTS:
                    logger.warning('Skipping unknown shift at row %s, column %s', i, col+1)
                    continue
                shift = SHIFTS[raw]; key = (dt,name)
                if key in conflicts:
                    continue
                if key in records and records[key] != shift:
                    logger.warning('Skipping conflicting shifts at row %s, column %s', i, col+1)
                    records.pop(key)
                    conflicts.add(key)
                    continue
                records[key] = shift
    assignments = [{'date':dt.isoformat(),'name':valid[name],'shift':shift} for (dt,name),shift in sorted(records.items()) if shift != 'off']
    if not assignments or len(assignments)>5000:
        logger.warning('No usable assignments or assignment limit exceeded')
        return payload
    if not any(a['date'] >= today.isoformat() for a in assignments):
        logger.warning('No current or future active assignments')
        return payload
    if skipped:
        logger.warning('Skipped %s unregistered agent cells',skipped)
    return {'source':'google_sheets','agents':agents,'assignments':assignments}
