import unittest
from small import check


class MinimumOrderTests(unittest.TestCase):
    def test_ten_dollars_is_too_small(self):
        market = dict(mark_price="48000", min_base_amount="0.00007",
                      min_quote_amount="10", supported_size_decimals=5,
                      taker_fee="0")
        result = check(market)
        self.assertTrue(result["blocked"])
        self.assertAlmostEqual(result["ceiling"], 10 / 1.5)
        self.assertAlmostEqual(result["order"], 10.08)
        # Passing this upper-bound check still requires a viable pool.
        self.assertFalse(check(market, capital=20)["blocked"])
