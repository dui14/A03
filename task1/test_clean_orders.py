import csv
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from clean_orders import (
    DEFAULT_INPUT_PATH,
    InvalidCsvError,
    classify_order,
    clean_orders,
    run,
)

HEADER = "order_id,customer_id,status,amount,currency\n"


def clean_text(csv_text):
    clean_output = io.StringIO()
    excluded_output = io.StringIO()
    summary, excluded_count = clean_orders(io.StringIO(csv_text, newline=""), clean_output, excluded_output)
    clean_rows = list(csv.reader(io.StringIO(clean_output.getvalue())))[1:]
    excluded_rows = list(csv.reader(io.StringIO(excluded_output.getvalue())))[1:]
    return summary, excluded_count, clean_rows, excluded_rows


def make_row(order_id="O1", customer_id="C1", status="COMPLETED", amount="100", currency="VND"):
    return {"order_id": order_id, "customer_id": customer_id, "status": status, "amount": amount, "currency": currency}


class ClassifyOrderTest(unittest.TestCase):
    def test_valid_vnd(self):
        self.assertEqual(classify_order(make_row(amount="100"), set()), (None, 100))

    def test_usd_is_converted_with_integer_math(self):
        self.assertEqual(classify_order(make_row(amount="23", currency="USD"), set()), (None, 558900))

    def test_zero_amount_is_valid(self):
        self.assertEqual(classify_order(make_row(amount="0"), set()), (None, 0))

    def test_each_reason(self):
        cases = {
            "STATUS": make_row(status="REFUNDED"),
            "MISSING_AMOUNT": make_row(amount=""),
            "NEGATIVE_AMOUNT": make_row(amount="-100"),
            "CURRENCY": make_row(currency="EUR"),
        }
        for expected_reason, order_row in cases.items():
            with self.subTest(expected_reason):
                self.assertEqual(classify_order(order_row, set())[0], expected_reason)

    def test_non_integer_amount_counts_as_missing(self):
        for raw_amount in ["12.5", "abc", " 100", "1_000", "1e3", "+5"]:
            with self.subTest(raw_amount):
                self.assertEqual(classify_order(make_row(amount=raw_amount), set())[0], "MISSING_AMOUNT")

    def test_reason_priority(self):
        self.assertEqual(classify_order(make_row(status="CANCELLED", amount="-1", currency="EUR"), set())[0], "STATUS")
        self.assertEqual(classify_order(make_row(amount="", currency="EUR"), set())[0], "MISSING_AMOUNT")
        self.assertEqual(classify_order(make_row(amount="-1", currency="EUR"), set())[0], "NEGATIVE_AMOUNT")

    def test_status_and_currency_are_matched_exactly(self):
        self.assertEqual(classify_order(make_row(status="completed"), set())[0], "STATUS")
        self.assertEqual(classify_order(make_row(currency="usd"), set())[0], "CURRENCY")


class CleanOrdersTest(unittest.TestCase):
    def test_copy_of_an_excluded_row_is_still_duplicate(self):
        csv_text = HEADER + "O12,C6,COMPLETED,,VND\n" + "O12,C6,COMPLETED,,VND\n"
        _, _, _, excluded_rows = clean_text(csv_text)
        self.assertEqual(excluded_rows, [["2", "O12", "MISSING_AMOUNT"], ["3", "O12", "DUPLICATE"]])

    def test_first_duplicate_is_kept_in_file_order(self):
        csv_text = HEADER + "O9,C1,COMPLETED,5,VND\n" + "O1,C1,COMPLETED,7,VND\n" + "O9,C2,COMPLETED,99,VND\n"
        summary, _, clean_rows, excluded_rows = clean_text(csv_text)
        self.assertEqual(clean_rows, [["O9", "C1", "5"], ["O1", "C1", "7"]])
        self.assertEqual(excluded_rows, [["4", "O9", "DUPLICATE"]])
        self.assertEqual(summary["revenue_vnd"], 12)

    def test_crlf_line_endings(self):
        csv_text = HEADER.replace("\n", "\r\n") + "O1,C1,COMPLETED,100,VND\r\n"
        summary, _, _, _ = clean_text(csv_text)
        self.assertEqual(summary["valid_orders"], 1)

    def test_quoted_comma_does_not_shift_columns(self):
        csv_text = HEADER + 'O1,"C1,VIP",COMPLETED,100,VND\n'
        _, _, clean_rows, _ = clean_text(csv_text)
        self.assertEqual(clean_rows, [["O1", "C1,VIP", "100"]])

    def test_row_number_counts_physical_lines(self):
        csv_text = HEADER + 'O1,"C1\nline two",REFUNDED,1,VND\n' + "O2,C2,REFUNDED,1,VND\n"
        _, _, _, excluded_rows = clean_text(csv_text)
        self.assertEqual([row[0] for row in excluded_rows], ["2", "4"])

    def test_columns_are_found_by_name(self):
        csv_text = "currency,amount,status,customer_id,order_id\nVND,100,COMPLETED,C1,O1\n"
        _, _, clean_rows, _ = clean_text(csv_text)
        self.assertEqual(clean_rows, [["O1", "C1", "100"]])

    def test_customer_with_only_zero_revenue_is_listed(self):
        summary, _, _, _ = clean_text(HEADER + "O1,C9,COMPLETED,0,VND\n")
        self.assertEqual(summary["revenue_by_customer"], {"C9": 0})

    def test_missing_column_is_rejected(self):
        with self.assertRaises(InvalidCsvError):
            clean_text("order_id,status,amount,currency\nO1,COMPLETED,1,VND\n")

    def test_short_row_is_rejected(self):
        with self.assertRaises(InvalidCsvError):
            clean_text(HEADER + "O1,C1,COMPLETED\n")


class RealOrdersFileTest(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.output_dir = Path(self.temporary_directory.name)

    def tearDown(self):
        self.temporary_directory.cleanup()

    def run_quietly(self, input_path):
        with redirect_stdout(io.StringIO()):
            return run(input_path, self.output_dir)

    def read_csv(self, name):
        with open(self.output_dir / name, encoding="utf-8", newline="") as csv_file:
            return list(csv.reader(csv_file))[1:]

    def test_expected_totals(self):
        summary = self.run_quietly(DEFAULT_INPUT_PATH)
        self.assertEqual(summary["valid_orders"], 20)
        self.assertEqual(summary["revenue_vnd"], 10_018_900)
        self.assertEqual(summary["revenue_by_customer"]["C02"], 2_480_000)
        self.assertEqual(sum(summary["revenue_by_customer"].values()), summary["revenue_vnd"])

    def test_every_row_is_accounted_for(self):
        self.run_quietly(DEFAULT_INPUT_PATH)
        clean_rows = self.read_csv("clean.csv")
        excluded_rows = self.read_csv("excluded.csv")
        self.assertEqual(len(clean_rows) + len(excluded_rows), 50)
        self.assertEqual(len({row[0] for row in clean_rows}), len(clean_rows))

        reason_counts = {}
        for _, _, reason in excluded_rows:
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        self.assertEqual(reason_counts, {
            "DUPLICATE": 5, "STATUS": 22, "MISSING_AMOUNT": 1, "NEGATIVE_AMOUNT": 1, "CURRENCY": 1,
        })

    def test_trap_rows(self):
        self.run_quietly(DEFAULT_INPUT_PATH)
        clean_by_id = {row[0]: row for row in self.read_csv("clean.csv")}
        excluded_by_row = {row[0]: row for row in self.read_csv("excluded.csv")}
        self.assertEqual(clean_by_id["O030"][2], "0")
        self.assertEqual(clean_by_id["O006"][2], "558900")
        self.assertEqual(excluded_by_row["15"], ["15", "O012", "DUPLICATE"])
        self.assertEqual(excluded_by_row["36"], ["36", "O024", "CURRENCY"])
        self.assertEqual(excluded_by_row["49"], ["49", "O030", "DUPLICATE"])

    def test_rerun_replaces_files_instead_of_appending(self):
        self.run_quietly(DEFAULT_INPUT_PATH)
        first_run = (self.output_dir / "clean.csv").read_bytes()
        self.run_quietly(DEFAULT_INPUT_PATH)
        self.assertEqual((self.output_dir / "clean.csv").read_bytes(), first_run)

    def test_failed_run_keeps_previous_outputs(self):
        self.run_quietly(DEFAULT_INPUT_PATH)
        previous_summary = json.loads((self.output_dir / "summary.json").read_text(encoding="utf-8"))

        broken_csv = self.output_dir / "broken.csv"
        broken_csv.write_text(HEADER + "O1,C1,COMPLETED\n", encoding="utf-8")
        with self.assertRaises(InvalidCsvError):
            self.run_quietly(broken_csv)

        self.assertEqual(json.loads((self.output_dir / "summary.json").read_text(encoding="utf-8")), previous_summary)
        leftover_temp_files = [path.name for path in self.output_dir.iterdir() if ".tmp-" in path.name]
        self.assertEqual(leftover_temp_files, [])

    def test_utf8_bom_is_removed(self):
        bom_csv = self.output_dir / "bom.csv"
        bom_csv.write_bytes(b"\xef\xbb\xbf" + (HEADER + "O1,C1,COMPLETED,100,VND\n").encode("utf-8"))
        self.assertEqual(self.run_quietly(bom_csv)["valid_orders"], 1)


if __name__ == "__main__":
    unittest.main()
