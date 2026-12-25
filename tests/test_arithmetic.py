import unittest

from youai.arithmetic import evaluate
from youai.contracts import RunError


class ArithmeticTests(unittest.TestCase):
    def test_precedence_and_decimal_precision(self):
        for expression, expected in {
            " 0.1 + 0.2 ": "0.3",
            "4 + 3 * (2 - 7)": "-11",
            "-2 ** 2": "-4",
            "2 ** -3": "0.125",
            "0.1234567890123456789 + .1": "0.2234567890123456789",
            "2.50 * 4": "10",
            "1 / 3": "0." + "3" * 28,
        }.items():
            with self.subTest(expression=expression):
                self.assertEqual(evaluate(expression), expected)

    def test_rejects_programs_invalid_arithmetic_and_excessive_work(self):
        for expression in [
            "__import__('os')",
            "1 .real",
            "2//3",
            "0/0",
            "1/0",
            "2**13",
            "2**0.5",
            "1e10",
            "9" * 257,
            "1+" * 60 + "1",
            "(10**12)**12**12",
            "(1",
            "()",
            "1, 2",
        ]:
            with self.subTest(expression=expression), self.assertRaises(RunError):
                evaluate(expression)
