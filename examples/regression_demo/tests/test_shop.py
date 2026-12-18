import unittest

from shop import shipping_fee


class Shipping(unittest.TestCase):
    def test_small_order(self):
        self.assertEqual(shipping_fee(20), 5)

    def test_large_order(self):
        self.assertEqual(shipping_fee(50), 0)
