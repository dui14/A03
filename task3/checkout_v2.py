import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "task2"))

from checkout import (
    DISCOUNT_PERCENT,
    DISCOUNT_THRESHOLD,
    ERROR_INVALID_INPUT,
    FREE_SHIPPING_THRESHOLD,
    MAX_AUTOMATIC_DISCOUNT,
    is_valid_amount,
    main as run_checkout_program,
    read_order_id,
)

MAX_COMBINED_DISCOUNT = MAX_AUTOMATIC_DISCOUNT


def calculate_payment(subtotal, shipping, eligible):
    voucher_discount = 0

    automatic_discount = 0
    if eligible > DISCOUNT_THRESHOLD:
        automatic_discount = eligible * DISCOUNT_PERCENT // 100
    automatic_discount = min(automatic_discount, MAX_COMBINED_DISCOUNT - voucher_discount)

    shipping_after_waiver = 0 if subtotal >= FREE_SHIPPING_THRESHOLD else shipping

    total = subtotal - automatic_discount - voucher_discount + shipping_after_waiver
    return {
        "automatic_discount": automatic_discount,
        "voucher_discount": voucher_discount,
        "shipping": shipping_after_waiver,
        "total": total,
    }


def checkout_element(element):
    order_id, has_valid_id = read_order_id(element)
    if not has_valid_id:
        return {"id": order_id, "error": ERROR_INVALID_INPUT}

    subtotal = element.get("subtotal")
    shipping = element.get("shipping")
    eligible = element.get("eligible")
    if not is_valid_amount(subtotal) or not is_valid_amount(shipping) or not is_valid_amount(eligible):
        return {"id": order_id, "error": ERROR_INVALID_INPUT}
    if eligible > subtotal:
        return {"id": order_id, "error": ERROR_INVALID_INPUT}

    return {"id": order_id, **calculate_payment(subtotal, shipping, eligible)}


def main(arguments=None):
    return run_checkout_program(arguments, handle_element=checkout_element, program_description="Checkout v2")


if __name__ == "__main__":
    sys.exit(main())
