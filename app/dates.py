from datetime import date, datetime, timedelta, timezone

SHANGHAI_TIMEZONE = timezone(timedelta(hours=8), "Asia/Shanghai")


def today_in_shanghai() -> date:
    return datetime.now(SHANGHAI_TIMEZONE).date()
