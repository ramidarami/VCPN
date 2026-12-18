from .inventory import reserve
from .order import normalize
from .pricing import discount


def checkout(lines, stock, prices, coupon=None, tender=None):
    """Return the receipt and remaining stock after a checkout."""
    raise NotImplementedError("checkout")
