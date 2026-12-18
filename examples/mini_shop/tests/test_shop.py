import unittest
from shop.cart import discount
from shop.checkout import shipping, checkout

class ShopTests(unittest.TestCase):
    def test_discount(self):
        self.assertAlmostEqual(discount(100, .2), 80)
        self.assertAlmostEqual(discount(0, .5), 0)
    def test_shipping(self):
        self.assertEqual(shipping(49),5)
        self.assertEqual(shipping(50),0)
    def test_integration(self):
        self.assertAlmostEqual(checkout(100,.2),88)
        self.assertAlmostEqual(checkout(40,.25),38)
