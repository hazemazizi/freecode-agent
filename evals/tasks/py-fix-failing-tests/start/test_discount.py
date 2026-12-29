import unittest

from discount import apply_discount


class DiscountTest(unittest.TestCase):
    def test_percent(self):
        self.assertEqual(apply_discount(200, 10), 180)

    def test_zero(self):
        self.assertEqual(apply_discount(50, 0), 50)

    def test_never_negative(self):
        self.assertEqual(apply_discount(30, 150), 0)


if __name__ == "__main__":
    unittest.main()
