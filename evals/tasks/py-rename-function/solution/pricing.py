def calculate_total(items, tax=0.2):
    subtotal = sum(price * qty for price, qty in items)
    return round(subtotal * (1 + tax), 2)
