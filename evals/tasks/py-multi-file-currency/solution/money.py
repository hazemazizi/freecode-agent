from config import SETTINGS


def format_price(amount):
    currency = SETTINGS.get("currency", "USD")
    if currency == "EUR":
        return f"{amount:.2f} €"
    if currency == "GBP":
        return f"£{amount:.2f}"
    return f"${amount:.2f}"
