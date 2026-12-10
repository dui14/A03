import argparse
import csv
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ASSIGNMENT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_INPUT_PATH = ASSIGNMENT_ROOT / "orders.csv"
DEFAULT_OUTPUT_DIR = Path(__file__).resolve().parent / "output"

USD_TO_VND_RATE = 24300
REQUIRED_COLUMNS = ["order_id", "customer_id", "status", "amount", "currency"]
INTEGER_PATTERN = re.compile(r"-?[0-9]+")

REASON_DUPLICATE = "DUPLICATE"
REASON_STATUS = "STATUS"
REASON_MISSING_AMOUNT = "MISSING_AMOUNT"
REASON_NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"
REASON_CURRENCY = "CURRENCY"


class InvalidCsvError(Exception):
    pass


def classify_order(order_row, seen_order_ids):
    order_id = order_row["order_id"]
    if order_id in seen_order_ids:
        return REASON_DUPLICATE, 0
    seen_order_ids.add(order_id)

    if order_row["status"] != "COMPLETED":
        return REASON_STATUS, 0

    raw_amount = order_row["amount"]
    if raw_amount == "" or not INTEGER_PATTERN.fullmatch(raw_amount):
        return REASON_MISSING_AMOUNT, 0
    amount = int(raw_amount)

    if amount < 0:
        return REASON_NEGATIVE_AMOUNT, 0

    if order_row["currency"] == "VND":
        return None, amount
    if order_row["currency"] == "USD":
        return None, amount * USD_TO_VND_RATE
    return REASON_CURRENCY, 0


def clean_orders(csv_source, clean_output, excluded_output):
    reader = csv.DictReader(csv_source)
    if reader.fieldnames is None:
        raise InvalidCsvError("file is empty, no header found")
    missing_columns = [column for column in REQUIRED_COLUMNS if column not in reader.fieldnames]
    if missing_columns:
        raise InvalidCsvError(f"missing columns: {missing_columns}")

    clean_writer = csv.writer(clean_output, lineterminator="\n")
    excluded_writer = csv.writer(excluded_output, lineterminator="\n")
    clean_writer.writerow(["order_id", "customer_id", "revenue_vnd"])
    excluded_writer.writerow(["row", "order_id", "reason"])

    seen_order_ids = set()
    valid_order_count = 0
    excluded_order_count = 0
    total_revenue_vnd = 0
    revenue_by_customer = {}

    last_line_read = reader.line_num
    for order_row in reader:
        row_number = last_line_read + 1
        last_line_read = reader.line_num

        if None in order_row or any(order_row[column] is None for column in REQUIRED_COLUMNS):
            raise InvalidCsvError(f"row {row_number}: wrong number of columns")

        reason, revenue_vnd = classify_order(order_row, seen_order_ids)
        if reason:
            excluded_order_count += 1
            excluded_writer.writerow([row_number, order_row["order_id"], reason])
            continue

        customer_id = order_row["customer_id"]
        valid_order_count += 1
        total_revenue_vnd += revenue_vnd
        revenue_by_customer[customer_id] = revenue_by_customer.get(customer_id, 0) + revenue_vnd
        clean_writer.writerow([order_row["order_id"], customer_id, revenue_vnd])

    summary = {
        "valid_orders": valid_order_count,
        "revenue_vnd": total_revenue_vnd,
        "revenue_by_customer": dict(sorted(revenue_by_customer.items())),
    }
    return summary, excluded_order_count


def top_customer(revenue_by_customer):
    if not revenue_by_customer:
        return None
    return min(revenue_by_customer.items(), key=lambda item: (-item[1], item[0]))


def run(input_path, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    output_names = ["clean.csv", "excluded.csv", "summary.json"]
    temporary_files = {}

    try:
        for output_name in output_names:
            file_descriptor, temporary_path = tempfile.mkstemp(prefix=output_name + ".tmp-", dir=output_dir)
            temporary_files[output_name] = (os.fdopen(file_descriptor, "w", encoding="utf-8", newline=""), temporary_path)

        with open(input_path, encoding="utf-8-sig", newline="") as csv_source:
            summary, excluded_order_count = clean_orders(
                csv_source,
                temporary_files["clean.csv"][0],
                temporary_files["excluded.csv"][0],
            )

        summary_file = temporary_files["summary.json"][0]
        json.dump(summary, summary_file, indent=2, ensure_ascii=False)
        summary_file.write("\n")

        for open_file, _ in temporary_files.values():
            open_file.close()

        written_files = []
        for output_name, (_, temporary_path) in temporary_files.items():
            final_path = output_dir / output_name
            action = "updated" if final_path.exists() else "created"
            os.replace(temporary_path, final_path)
            written_files.append((action, final_path))
    except BaseException:
        for open_file, temporary_path in temporary_files.values():
            open_file.close()
            if os.path.exists(temporary_path):
                os.remove(temporary_path)
        raise

    for action, final_path in written_files:
        print(f"{action:<8} {final_path}")

    revenue_by_customer = summary["revenue_by_customer"]
    customer_revenue_sum = sum(revenue_by_customer.values())
    best_customer = top_customer(revenue_by_customer)
    print(f"data rows          : {summary['valid_orders'] + excluded_order_count} "
          f"(valid {summary['valid_orders']} + excluded {excluded_order_count})")
    print(f"revenue (VND)      : {summary['revenue_vnd']}")
    print(f"sum by customer    : {customer_revenue_sum} (matches: {customer_revenue_sum == summary['revenue_vnd']})")
    if best_customer:
        print(f"top customer       : {best_customer[0]} = {best_customer[1]}")
    return summary


def main(arguments=None):
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Task 1: clean orders.csv")
    parser.add_argument("--input", default=str(DEFAULT_INPUT_PATH))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parsed = parser.parse_args(arguments)
    try:
        run(parsed.input, parsed.output_dir)
    except (OSError, InvalidCsvError, csv.Error) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
