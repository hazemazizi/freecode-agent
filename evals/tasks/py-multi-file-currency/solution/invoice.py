from config import SETTINGS
from money import format_price

LINES = [("tea", 3.5), ("cake", 4.25)]


def render(lines=LINES):
    out = [SETTINGS["shop_name"]]
    for name, price in lines:
        out.append(f"{name:10} {format_price(price)}")
    total = sum(price for _, price in lines)
    out.append(f"{'total':10} {format_price(total)}")
    return "\n".join(out)


if __name__ == "__main__":
    print(render())
