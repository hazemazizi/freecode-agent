from lib.calendar_utils import days_in_month


def valid_date(text):
    """'YYYY-MM-DD' -> True if it is a real calendar date."""
    try:
        y, m, d = (int(p) for p in text.split("-"))
    except ValueError:
        return False
    return 1 <= m <= 12 and 1 <= d <= days_in_month(y, m)
