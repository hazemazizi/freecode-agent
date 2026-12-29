import pricing
from cart import Cart

cart = Cart()
cart.add(10.0, 2)
cart.add(2.5)
print("cart:", cart.total())
print("no tax:", pricing.calculate_total([(3.0, 3)], tax=0))
