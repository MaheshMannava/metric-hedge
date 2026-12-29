import unittest
from bot import step


class PaperTests(unittest.TestCase):
    def run_case(self, short=1.0, price=100.0, tokens=1.0, margin=50.0, payment=0.0):
        s = dict(
            status="active",
            short=short,
            margin=margin,
            price=100.0,
            shares={"0": 10.0},
            fees=0.0,
            funding=0.0,
        )
        step(s, tokens, 100.0, price, 0.012, 0.0002, payment)
        self.assertAlmostEqual(
            s["margin"] + s["stable"] + s["tokens"] * price + s["fees"],
            margin + payment + short * (100 - price) + 100 + tokens * price,
        )
        return s

    def test_deadband(self):
        for short in (0.97, 1.03, 1.01):
            self.assertEqual(self.run_case(short)["event"], "HOLD")
        self.assertEqual(self.run_case(1.031)["short"], 1.0)

    def test_growth(self):
        s = self.run_case(tokens=1.5)
        self.assertEqual(s["tokens"], s["short"])
        self.assertGreaterEqual(s["margin"] + 1e-9, 50 * s["short"])

    def test_rescue(self):
        s = self.run_case(price=140.0)
        self.assertIn("TOP_UP", s["event"])
        self.assertLess(s["shares"]["0"], 10.0)
        self.assertAlmostEqual(s["tokens"], s["short"])

    def test_gap_through_liquidation(self):
        s = self.run_case(price=150.0)
        self.assertEqual(s["status"], "liquidated")
        self.assertEqual(s["short"], 0.0)

    def test_zero(self):
        self.assertEqual(self.run_case(tokens=0.0)["short"], 0.0)

    def test_short_pays(self):
        self.assertEqual(self.run_case(payment=-2.0)["margin"], 48.0)
