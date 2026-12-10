import io
import json
import random
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import checkout_v2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "task2"))

import checkout as checkout_v1
from test_checkout import EXPECTED_SAMPLE_V1_OUTPUT, PAYMENT_CASES

ASSIGNMENT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_V1_PATH = ASSIGNMENT_ROOT / "sample_v1.json"
SAMPLE_V2_PATH = ASSIGNMENT_ROOT / "sample_v2.json"
SIMULATED_V2_PATH = Path(__file__).resolve().parent / "simulated_v2.json"


def checkout_v2_json(element_text):
    element = json.loads(element_text, parse_constant=checkout_v1.NonStandardJsonConstant)
    return checkout_v1.encode_result(checkout_v2.checkout_element(element))


def run_v2_stream(input_text):
    output = io.StringIO()
    checkout_v1.process_stream(io.StringIO(input_text), output, checkout_v2.checkout_element)
    return output.getvalue()


class EligibleRulesTest(unittest.TestCase):
    def test_new_rules(self):
        cases = [
            ("discount uses eligible, not subtotal", 2_000_000, 30000, 500_000, 55000, 0, 1_945_000),
            ("eligible 0: free shipping but no discount", 1_000_000, 30000, 0, 0, 0, 1_000_000),
            ("eligible exactly at threshold: no discount", 2_000_000, 30000, 460_000, 0, 0, 2_000_000),
            ("eligible just above threshold", 600_000, 30000, 460_001, 50600, 30000, 579_400),
            ("eligible reaches cap, shipping still charged", 800_000, 30000, 727_273, 80000, 30000, 750_000),
            ("small eligible, large subtotal below free shipping", 989_999, 30000, 100, 0, 30000, 1_019_999),
            ("free shipping still uses full subtotal", 990_000, 30000, 1, 0, 0, 990_000),
        ]
        for name, subtotal, shipping, eligible, discount, shipping_after, total in cases:
            with self.subTest(name):
                self.assertEqual(checkout_v2.calculate_payment(subtotal, shipping, eligible), {
                    "automatic_discount": discount,
                    "voucher_discount": 0,
                    "shipping": shipping_after,
                    "total": total,
                })

    def test_total_is_never_negative(self):
        random_generator = random.Random(7)
        for _ in range(20_000):
            subtotal = random_generator.randint(0, 1_000_000_000)
            eligible = random_generator.randint(0, subtotal)
            shipping = random_generator.randint(0, 1_000_000_000)
            self.assertGreaterEqual(checkout_v2.calculate_payment(subtotal, shipping, eligible)["total"], 0)


class EligibleValidationTest(unittest.TestCase):
    def assert_invalid(self, element_text):
        self.assertEqual(checkout_v2_json(element_text), '{"id":"A","error":"INVALID_INPUT"}')

    def test_eligible_is_required(self):
        self.assert_invalid('{"id":"A","subtotal":1,"shipping":1}')

    def test_eligible_cannot_exceed_subtotal(self):
        self.assert_invalid('{"id":"A","subtotal":100,"shipping":1,"eligible":101}')

    def test_eligible_equal_to_subtotal_or_zero_is_valid(self):
        self.assertNotIn("error", checkout_v2_json('{"id":"A","subtotal":100,"shipping":1,"eligible":100}'))
        self.assertNotIn("error", checkout_v2_json('{"id":"A","subtotal":100,"shipping":1,"eligible":0}'))

    def test_eligible_must_be_a_plain_integer(self):
        for invalid_value in ["true", "null", '"5"', "5.0", "-1", "NaN", "[]"]:
            with self.subTest(invalid_value):
                self.assert_invalid(f'{{"id":"A","subtotal":100,"shipping":1,"eligible":{invalid_value}}}')

    def test_invalid_subtotal_is_rejected_even_with_valid_eligible(self):
        self.assert_invalid('{"id":"A","subtotal":"100","shipping":1,"eligible":5}')
        self.assert_invalid('{"id":"A","subtotal":-5,"shipping":1,"eligible":0}')

    def test_v1_input_without_eligible_is_rejected(self):
        results = json.loads(run_v2_stream(SAMPLE_V1_PATH.read_text(encoding="utf-8")))
        self.assertEqual([result.get("error") for result in results], ["INVALID_INPUT"] * 3)


class RegressionAgainstV1Test(unittest.TestCase):
    def test_all_v1_boundary_cases_with_eligible_equal_subtotal(self):
        for name, subtotal, shipping, *_ in PAYMENT_CASES:
            with self.subTest(name):
                self.assertEqual(
                    checkout_v2.calculate_payment(subtotal, shipping, subtotal),
                    checkout_v1.calculate_payment(subtotal, shipping),
                )

    def test_random_cases_with_eligible_equal_subtotal(self):
        random_generator = random.Random(42)
        interesting_values = [0, 1, 459_999, 460_000, 460_001, 727_272, 727_273, 989_999, 990_000, 1_000_000_000]
        for case_number in range(100_000):
            if case_number % 10 == 0:
                subtotal = random_generator.choice(interesting_values)
            else:
                subtotal = random_generator.randint(0, 1_000_000_000)
            shipping = random_generator.randint(0, 1_000_000_000)
            v1_payment = checkout_v1.calculate_payment(subtotal, shipping)
            v2_payment = checkout_v2.calculate_payment(subtotal, shipping, subtotal)
            if v1_payment != v2_payment:
                self.fail(f"subtotal={subtotal} shipping={shipping}: v1={v1_payment} v2={v2_payment}")

    def test_sample_v2_output_equals_sample_v1_output(self):
        self.assertEqual(run_v2_stream(SAMPLE_V2_PATH.read_text(encoding="utf-8")), EXPECTED_SAMPLE_V1_OUTPUT)

    def test_v1_validation_rules_still_apply(self):
        for invalid_value in ["true", '"100"', "null", "5.0", "-1", "1000000001"]:
            with self.subTest(invalid_value):
                self.assertEqual(
                    checkout_v2_json(f'{{"id":"A","subtotal":{invalid_value},"shipping":1,"eligible":0}}'),
                    '{"id":"A","error":"INVALID_INPUT"}',
                )


def expected_by_spec_v2(element):
    def is_amount(value):
        return type(value) is int and 0 <= value <= 1_000_000_000

    order_id = element.get("id") if isinstance(element, dict) else None
    if not (isinstance(element, dict) and isinstance(order_id, str)
            and is_amount(element.get("subtotal")) and is_amount(element.get("shipping"))
            and is_amount(element.get("eligible")) and element["eligible"] <= element["subtotal"]):
        return {"id": order_id, "error": "INVALID_INPUT"}
    subtotal, eligible = element["subtotal"], element["eligible"]
    discount = min(eligible * 11 // 100, 80_000) if eligible > 460_000 else 0
    shipping = 0 if subtotal >= 990_000 else element["shipping"]
    return {"id": order_id, "automatic_discount": discount, "voucher_discount": 0,
            "shipping": shipping, "total": subtotal - discount + shipping}


class SimulatedDataTest(unittest.TestCase):
    def test_every_simulated_order_matches_the_spec(self):
        input_text = SIMULATED_V2_PATH.read_text(encoding="utf-8")
        elements = json.loads(input_text)
        results = json.loads(run_v2_stream(input_text))
        self.assertEqual(len(results), len(elements))
        for index, (element, result) in enumerate(zip(elements, results)):
            with self.subTest(index=index):
                self.assertEqual(result, expected_by_spec_v2(element))


class CommandLineTest(unittest.TestCase):
    def test_reads_sample_v2(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(io.StringIO()):
            exit_code = checkout_v2.main([str(SAMPLE_V2_PATH)])
        self.assertEqual(exit_code, 0)
        self.assertEqual(stdout.getvalue(), EXPECTED_SAMPLE_V1_OUTPUT)


if __name__ == "__main__":
    unittest.main()
