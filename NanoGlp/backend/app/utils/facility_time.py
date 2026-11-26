from datetime import date, datetime, timedelta, timezone

FACILITY_TZ = timezone(timedelta(hours=3))


def facility_now() -> datetime:
    return datetime.now(FACILITY_TZ).replace(tzinfo=None)


def facility_today() -> date:
    return facility_now().date()
