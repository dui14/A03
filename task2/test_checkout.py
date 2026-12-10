import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import checkout
from checkout import (
    InvalidDocumentError,
    JsonArrayReader,
    calculate_payment,
    checkout_element,
    main,
    process_stream,
)

ASSIGNMENT_ROOT = Path(__file__).resolve().parent.parent
SAMPLE_V1_PATH = ASSIGNMENT_ROOT / "sample_v1.json"
SIMULATED_V1_PATH = Path(__file__).resolve().parent / "simulated_v1.json"

EXPECTED_SAMPLE_V1_OUTPUT = """[
{"id":"S1","automatic_discount":0,"voucher_discount":0,"shipping":30000,"total":30000},
{"id":"S2","automatic_discount":0,"voucher_discount":0,"shipping":30000,"total":30001},
{"id":"S3","automatic_discount":0,"voucher_discount":0,"shipping":30000,"total":489999}
]
"""

PAYMENT_CASES = [
    ("subtotal 0", 0, 30000, 0, 30000, 30000),
    ("subtotal 1", 1, 30000, 0, 30000, 30001),
    ("just below discount threshold", 459999, 30000, 0, 30000, 489999),
    ("exactly at threshold: rule is >, no discount", 460000, 30000, 0, 30000, 490000),
    ("just above threshold", 460001, 30000, 50600, 30000, 439401),
    ("rounds down, not to nearest", 460009, 30000, 50600, 30000, 439409),
    ("just below 80000 cap", 727272, 30000, 79999, 30000, 677273),
    ("reaches 80000 cap", 727273, 30000, 80000, 30000, 677273),
    ("just below free shipping", 989999, 30000, 80000, 30000, 939999),
    ("exactly at free shipping: rule is >=", 990000, 30000, 80000, 0, 910000),
    ("discount never applies to shipping", 500000, 100000, 55000, 100000, 545000),
    ("largest allowed values", 1_000_000_000, 1_000_000_000, 80000, 0, 999_920_000),
    ("zero shipping", 100, 0, 0, 0, 100),
]


def run_stream(input_text):
    output = io.StringIO()
    process_stream(io.StringIO(input_text), output)
    return output.getvalue()


def checkout_json(element_text):
    return checkout.encode_result(checkout_element(json.loads(element_text, parse_constant=checkout.NonStandardJsonConstant)))


class CalculatePaymentTest(unittest.TestCase):
    def test_boundaries(self):
        for name, subtotal, shipping, discount, shipping_after, total in PAYMENT_CASES:
            with self.subTest(name):
                self.assertEqual(calculate_payment(subtotal, shipping), {
                    "automatic_discount": discount,
                    "voucher_discount": 0,
                    "shipping": shipping_after,
                    "total": total,
                })


class ValidationTest(unittest.TestCase):
    def assert_invalid(self, element_text, expected_id='"A"'):
        self.assertEqual(checkout_json(element_text), f'{{"id":{expected_id},"error":"INVALID_INPUT"}}')

    def test_valid_element(self):
        self.assertEqual(
            checkout_json('{"id":"A","subtotal":500000,"shipping":30000}'),
            '{"id":"A","automatic_discount":55000,"voucher_discount":0,"shipping":30000,"total":475000}',
        )

    def test_extra_fields_are_ignored(self):
        self.assertEqual(
            checkout_json('{"id":"A","subtotal":1,"shipping":2,"note":"x","voucher":"SALE"}'),
            '{"id":"A","automatic_discount":0,"voucher_discount":0,"shipping":2,"total":3}',
        )

    def test_invalid_amounts(self):
        invalid_values = [
            "true", "false", "null", '"100"', '""', "5.0", "5.5", "1e3",
            "-1", "1000000001", "99999999999999999999", "[]", "{}", "NaN", "Infinity", "-Infinity",
        ]
        for invalid_value in invalid_values:
            with self.subTest(subtotal=invalid_value):
                self.assert_invalid(f'{{"id":"A","subtotal":{invalid_value},"shipping":1}}')
            with self.subTest(shipping=invalid_value):
                self.assert_invalid(f'{{"id":"A","subtotal":1,"shipping":{invalid_value}}}')

    def test_missing_fields(self):
        self.assert_invalid('{"id":"A","shipping":1}')
        self.assert_invalid('{"id":"A","subtotal":1}')

    def test_field_names_are_case_sensitive(self):
        self.assert_invalid('{"id":"A","Subtotal":1,"shipping":1}')

    def test_bad_id_is_echoed_back(self):
        self.assert_invalid('{"id":123,"subtotal":1,"shipping":1}', expected_id="123")
        self.assert_invalid('{"id":null,"subtotal":1,"shipping":1}', expected_id="null")

    def test_element_without_usable_id(self):
        for element_text in ['{"subtotal":1,"shipping":1}', "null", "42", "[1,2]", '"text"', '{"id":NaN}']:
            with self.subTest(element_text):
                self.assert_invalid(element_text, expected_id="null")


class StreamTest(unittest.TestCase):
    def test_sample_v1(self):
        self.assertEqual(run_stream(SAMPLE_V1_PATH.read_text(encoding="utf-8")), EXPECTED_SAMPLE_V1_OUTPUT)

    def test_invalid_element_does_not_stop_the_array(self):
        input_text = """[
            {"id":"A","subtotal":1,"shipping":1},
            {"id":"B","subtotal":true,"shipping":1},
            null,
            {"id":"C","subtotal":990000,"shipping":30000}
        ]"""
        results = json.loads(run_stream(input_text))
        self.assertEqual([result["id"] for result in results], ["A", "B", None, "C"])
        self.assertEqual(results[1]["error"], "INVALID_INPUT")
        self.assertEqual(results[2]["error"], "INVALID_INPUT")
        self.assertEqual(results[3]["total"], 910000)

    def test_empty_array(self):
        self.assertEqual(run_stream("[]"), "[]\n")
        self.assertEqual(run_stream("  [ \n ]  \n"), "[]\n")

    def test_utf8_text_in_id_is_kept(self):
        self.assertEqual(json.loads(run_stream('[{"id":"Đơn-1","subtotal":1,"shipping":1}]'))[0]["id"], "Đơn-1")

    def test_bad_documents_are_rejected(self):
        bad_documents = {
            "not an array": '{"id":"A"}',
            "empty input": "",
            "broken element": '[{"id":"A",]',
            "array not closed": '[{"id":"A","subtotal":1,"shipping":1}',
            "trailing comma": "[1,]",
            "missing comma": "[1 2]",
            "data after array": "[] []",
        }
        for name, document in bad_documents.items():
            with self.subTest(name), self.assertRaises(InvalidDocumentError):
                run_stream(document)

    def test_elements_split_across_read_chunks(self):
        original_chunk_size = checkout.READ_CHUNK_SIZE
        checkout.READ_CHUNK_SIZE = 3
        try:
            input_text = '[ 12345 , {"id":"A","subtotal":1,"shipping":1} , "long string value", true ]'
            elements = list(JsonArrayReader(io.StringIO(input_text)).elements())
        finally:
            checkout.READ_CHUNK_SIZE = original_chunk_size
        self.assertEqual(elements, [12345, {"id": "A", "subtotal": 1, "shipping": 1}, "long string value", True])

    def test_large_input_matches_one_shot_parsing(self):
        elements = []
        for index in range(20_000):
            if index % 7 == 0:
                elements.append({"id": f"E{index}", "subtotal": True, "shipping": 1})
            else:
                elements.append({"id": f"E{index}", "subtotal": index * 397 % 1_200_000, "shipping": index % 50_000})
        input_text = json.dumps(elements)

        streamed_results = json.loads(run_stream(input_text))
        expected_results = [checkout_element(element) for element in elements]
        self.assertEqual(streamed_results, expected_results)


def expected_by_spec_v1(element):
    def is_amount(value):
        return type(value) is int and 0 <= value <= 1_000_000_000

    order_id = element.get("id") if isinstance(element, dict) else None
    if not (isinstance(element, dict) and isinstance(order_id, str)
            and is_amount(element.get("subtotal")) and is_amount(element.get("shipping"))):
        return {"id": order_id, "error": "INVALID_INPUT"}
    subtotal = element["subtotal"]
    discount = min(subtotal * 11 // 100, 80_000) if subtotal > 460_000 else 0
    shipping = 0 if subtotal >= 990_000 else element["shipping"]
    return {"id": order_id, "automatic_discount": discount, "voucher_discount": 0,
            "shipping": shipping, "total": subtotal - discount + shipping}


class SimulatedDataTest(unittest.TestCase):
    def test_every_simulated_order_matches_the_spec(self):
        input_text = SIMULATED_V1_PATH.read_text(encoding="utf-8")
        elements = json.loads(input_text)
        results = json.loads(run_stream(input_text))
        self.assertEqual(len(results), len(elements))
        for index, (element, result) in enumerate(zip(elements, results)):
            with self.subTest(index=index):
                self.assertEqual(result, expected_by_spec_v1(element))


class CommandLineTest(unittest.TestCase):
    def run_main(self, arguments, stdin_text=None):
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            exit_code = main(arguments)
        return exit_code, stdout.getvalue(), stderr.getvalue()

    def test_reads_stdin_same_as_file(self):
        original_stdin = sys.stdin
        sys.stdin = io.TextIOWrapper(io.BytesIO(SAMPLE_V1_PATH.read_bytes()), encoding="utf-8")
        try:
            exit_code, output, _ = self.run_main([])
        finally:
            sys.stdin = original_stdin
        self.assertEqual(exit_code, 0)
        self.assertEqual(output, EXPECTED_SAMPLE_V1_OUTPUT)

    def test_reads_file(self):
        exit_code, output, _ = self.run_main([str(SAMPLE_V1_PATH)])
        self.assertEqual(exit_code, 0)
        self.assertEqual(output, EXPECTED_SAMPLE_V1_OUTPUT)

    def test_writes_output_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "nested" / "result.json"
            exit_code, _, _ = self.run_main([str(SAMPLE_V1_PATH), "-o", str(output_path)])
            self.assertEqual(exit_code, 0)
            self.assertEqual(output_path.read_text(encoding="utf-8"), EXPECTED_SAMPLE_V1_OUTPUT)

    def test_failed_run_does_not_touch_output_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            broken_input = Path(temporary_directory) / "broken.json"
            broken_input.write_text('[{"id":"A","subtotal":1,"shipping":1}, {', encoding="utf-8")
            output_path = Path(temporary_directory) / "result.json"
            output_path.write_text("previous result", encoding="utf-8")

            exit_code, _, error_text = self.run_main([str(broken_input), "-o", str(output_path)])

            self.assertEqual(exit_code, 1)
            self.assertIn("error", error_text)
            self.assertEqual(output_path.read_text(encoding="utf-8"), "previous result")
            self.assertEqual([path.name for path in Path(temporary_directory).iterdir() if ".tmp-" in path.name], [])

    def test_missing_file(self):
        exit_code, _, error_text = self.run_main(["does_not_exist.json"])
        self.assertEqual(exit_code, 1)
        self.assertIn("error", error_text)

    def test_utf8_bom_file(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            bom_input = Path(temporary_directory) / "bom.json"
            bom_input.write_bytes(b"\xef\xbb\xbf" + SAMPLE_V1_PATH.read_bytes())
            exit_code, output, _ = self.run_main([str(bom_input)])
            self.assertEqual(exit_code, 0)
            self.assertEqual(output, EXPECTED_SAMPLE_V1_OUTPUT)


if __name__ == "__main__":
    unittest.main()
