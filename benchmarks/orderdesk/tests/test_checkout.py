import unittest

from orderdesk.checkout import checkout
from orderdesk.inventory import reserve
from orderdesk.order import normalize
from orderdesk.pricing import discount


class Validation(unittest.TestCase):
    def test_merges_normalized_skus(self):
        lines = [('abc ', 2), (' ABC', 3), (' B-1 ', 1)]
        self.assertEqual(normalize(lines), {'ABC': 5, 'B-1': 1})
        self.assertEqual(lines, [('abc ', 2), (' ABC', 3), (' B-1 ', 1)])

    def test_rejects_invalid_orders(self):
        for lines in ([], [('', 2)], [('A', True)], [('A', 1.5)], [('A', 0)],
                      [('A', -1)], [(7, 2)], [('A',)], [('A', 2, 3)]):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                normalize(lines)

    def test_accepts_iterable(self):
        self.assertEqual(normalize(iter([(' sku ', 2)])), {'SKU': 2})


class Inventory(unittest.TestCase):
    def test_reserve_returns_new_stock(self):
        stock = {'A': 7, 'B': 3, 'C': 1}
        self.assertEqual(reserve({'A': 7, 'B': 2}, stock), {'A': 0, 'B': 1, 'C': 1})
        self.assertEqual(stock, {'A': 7, 'B': 3, 'C': 1})

    def test_failure_is_atomic(self):
        for order in ({'A': 1, 'B': 2}, {'A': 1, 'MISSING': 1}):
            stock = {'A': 2, 'B': 1}
            with self.subTest(order=order), self.assertRaises(ValueError):
                reserve(order, stock)
            self.assertEqual(stock, {'A': 2, 'B': 1})


class Pricing(unittest.TestCase):
    def test_percentage_rounding_and_cap(self):
        for price, expected in ((0, 0), (4, 0), (5, 1), (99, 10), (4994, 499), (50010, 500)):
            with self.subTest(price=price):
                self.assertEqual(discount(price, 'SAVE10'), expected)

    def test_membership_boundary(self):
        self.assertEqual(discount(1999, 'MEMBER'), 0)
        self.assertEqual(discount(2000, 'MEMBER'), 250)

    def test_rejects_unknown_coupon(self):
        self.assertEqual(discount(8113, None), 0)
        with self.assertRaises(ValueError):
            discount(8113, 'BOGUS')


class Checkout(unittest.TestCase):
    def test_full_receipt_and_change(self):
        lines = [(' pen', 2), ('bag', 1), ('PEN', 1)]
        stock = {'PEN': 5, 'BAG': 1, 'ERASER': 4}
        prices = {'PEN': 149, 'BAG': 1808}
        self.assertEqual(checkout(lines, stock, prices, 'SAVE10', 3000), {
            'items': [('BAG', 1), ('PEN', 3)], 'subtotal': 2255, 'discount': 226,
            'total': 2029, 'change': 971, 'stock': {'PEN': 2, 'BAG': 0, 'ERASER': 4},
        })
        self.assertEqual(stock, {'PEN': 5, 'BAG': 1, 'ERASER': 4})
        self.assertEqual(lines, [(' pen', 2), ('bag', 1), ('PEN', 1)])
        self.assertEqual(prices, {'PEN': 149, 'BAG': 1808})

    def test_exact_tender(self):
        receipt = checkout([('B', 2)], {'B': 2}, {'B': 1000}, 'MEMBER')
        self.assertEqual((receipt['total'], receipt['change']), (1750, 0))

    def test_failure_never_reserves(self):
        stock = {'A': 3}
        for lines, prices, coupon, tender in (
                ([('A', 1)], {}, None, None),
                ([('A', 4)], {'A': 100}, None, None),
                ([('A', 1)], {'A': 100}, 'BOGUS', 1000),
                ([('A', 1)], {'A': 100}, None, 99),
                ([('A', 1)], {'A': 1}, None, True),
                ([('A', 1)], {'A': 1}, None, 10.0)):
            with self.subTest(lines=lines, prices=prices, coupon=coupon, tender=tender):
                with self.assertRaises(ValueError):
                    checkout(lines, stock, prices, coupon, tender)
                self.assertEqual(stock, {'A': 3})
