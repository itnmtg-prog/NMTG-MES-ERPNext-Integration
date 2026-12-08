"""CNC planning timestamps are stored as IST wall-clock DATETIME values."""
from datetime import datetime,timezone,timedelta
IST=timezone(timedelta(hours=5,minutes=30),'IST')

def now_ist():
    return datetime.now(IST)

def ist_iso(value):
    if value is None:return None
    if isinstance(value,datetime):
        return (value.replace(tzinfo=IST) if value.tzinfo is None else value.astimezone(IST)).isoformat()
    return value
