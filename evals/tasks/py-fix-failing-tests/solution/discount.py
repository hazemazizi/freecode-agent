def apply_discount(price, percent):
    """Price after a percentage discount, never below zero."""
    return max(0, price * (100 - percent) / 100)
