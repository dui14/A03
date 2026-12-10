import argparse
import io
import json
import os
import sys
import tempfile
from pathlib import Path

MIN_AMOUNT = 0
MAX_AMOUNT = 1_000_000_000
DISCOUNT_THRESHOLD = 460_000
DISCOUNT_PERCENT = 11
MAX_AUTOMATIC_DISCOUNT = 80_000
FREE_SHIPPING_THRESHOLD = 990_000
ERROR_INVALID_INPUT = "INVALID_INPUT"

READ_CHUNK_SIZE = 64 * 1024
MAX_ELEMENT_SIZE = 8 * 1024 * 1024
WHITESPACE = " \t\n\r"


class InvalidDocumentError(Exception):
    pass


class NonStandardJsonConstant:
    def __init__(self, name):
        self.name = name


def is_valid_amount(value):
    return type(value) is int and MIN_AMOUNT <= value <= MAX_AMOUNT


def calculate_payment(subtotal, shipping):
    automatic_discount = 0
    if subtotal > DISCOUNT_THRESHOLD:
        automatic_discount = min(subtotal * DISCOUNT_PERCENT // 100, MAX_AUTOMATIC_DISCOUNT)

    voucher_discount = 0

    shipping_after_waiver = 0 if subtotal >= FREE_SHIPPING_THRESHOLD else shipping

    total = subtotal - automatic_discount - voucher_discount + shipping_after_waiver
    return {
        "automatic_discount": automatic_discount,
        "voucher_discount": voucher_discount,
        "shipping": shipping_after_waiver,
        "total": total,
    }


def read_order_id(element):
    if not isinstance(element, dict) or "id" not in element:
        return None, False
    order_id = element["id"]
    return order_id, isinstance(order_id, str)


def checkout_element(element):
    order_id, has_valid_id = read_order_id(element)
    if not has_valid_id:
        return {"id": order_id, "error": ERROR_INVALID_INPUT}

    subtotal = element.get("subtotal")
    shipping = element.get("shipping")
    if not is_valid_amount(subtotal) or not is_valid_amount(shipping):
        return {"id": order_id, "error": ERROR_INVALID_INPUT}

    return {"id": order_id, **calculate_payment(subtotal, shipping)}


def encode_result(result):
    try:
        return json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        return json.dumps({"id": None, "error": ERROR_INVALID_INPUT}, separators=(",", ":"))


class JsonArrayReader:
    def __init__(self, text_stream):
        self.text_stream = text_stream
        self.decoder = json.JSONDecoder(parse_constant=NonStandardJsonConstant)
        self.buffer = ""
        self.position = 0
        self.reached_end_of_input = False

    def read_more(self):
        chunk = self.text_stream.read(READ_CHUNK_SIZE)
        if chunk == "":
            self.reached_end_of_input = True
        self.buffer = self.buffer[self.position:] + chunk
        self.position = 0

    def peek_non_whitespace(self):
        while True:
            while self.position < len(self.buffer) and self.buffer[self.position] in WHITESPACE:
                self.position += 1
            if self.position < len(self.buffer):
                return self.buffer[self.position]
            if self.reached_end_of_input:
                return ""
            self.read_more()

    def decode_next_value(self, element_index):
        while True:
            try:
                value, end_position = self.decoder.raw_decode(self.buffer, self.position)
            except json.JSONDecodeError as error:
                unread_size = len(self.buffer) - self.position
                if self.reached_end_of_input or unread_size > MAX_ELEMENT_SIZE:
                    raise InvalidDocumentError(f"element {element_index} is not valid JSON: {error.msg}") from None
                self.read_more()
                continue
            if end_position == len(self.buffer) and not self.reached_end_of_input:
                self.read_more()
                continue
            self.position = end_position
            return value

    def elements(self):
        if self.peek_non_whitespace() != "[":
            raise InvalidDocumentError("input must be a JSON array")
        self.position += 1

        if self.peek_non_whitespace() == "]":
            self.position += 1
        else:
            element_index = 0
            while True:
                if self.peek_non_whitespace() == "":
                    raise InvalidDocumentError("JSON array is not closed")
                yield self.decode_next_value(element_index)
                element_index += 1

                next_character = self.peek_non_whitespace()
                self.position += 1
                if next_character == "]":
                    break
                if next_character != ",":
                    raise InvalidDocumentError(f"expected ',' or ']' after element {element_index - 1}")

        if self.peek_non_whitespace() != "":
            raise InvalidDocumentError("unexpected data after the JSON array")


def process_stream(input_stream, output_stream, handle_element=checkout_element):
    output_stream.write("[")
    element_count = 0
    for element in JsonArrayReader(input_stream).elements():
        output_stream.write(",\n" if element_count else "\n")
        output_stream.write(encode_result(handle_element(element)))
        element_count += 1
    output_stream.write("\n]\n" if element_count else "]\n")
    return element_count


def open_input(input_path):
    if input_path is None:
        return io.TextIOWrapper(sys.stdin.buffer, encoding="utf-8-sig")
    return open(input_path, encoding="utf-8-sig")


def write_output_atomically(output_path, write_content):
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(prefix=output_path.name + ".tmp-", dir=output_path.parent)
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8", newline="\n") as temporary_file:
            write_content(temporary_file)
        os.replace(temporary_path, output_path)
    except BaseException:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)
        raise


def main(arguments=None, handle_element=checkout_element, program_description="Checkout v1"):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=program_description)
    parser.add_argument("input", nargs="?", help="JSON array file (default: stdin)")
    parser.add_argument("-o", "--output", help="write result to this file instead of stdout")
    parsed = parser.parse_args(arguments)

    try:
        with open_input(parsed.input) as input_stream:
            if parsed.output:
                write_output_atomically(
                    parsed.output,
                    lambda output_file: process_stream(input_stream, output_file, handle_element),
                )
            else:
                process_stream(input_stream, sys.stdout, handle_element)
    except (OSError, UnicodeDecodeError, InvalidDocumentError) as error:
        sys.stdout.flush()
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
