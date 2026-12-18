from shop.cart import discount
from shop.tax import tax


def shipping(subtotal: float) -> int:
    return 5


def checkout(total: float, rate: float) -> float:
    subtotal = discount(total, rate)
    return subtotal + tax(subtotal) + shipping(subtotal)
