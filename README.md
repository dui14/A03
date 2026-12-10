# Assignment A03

Python 3.10+ (tested on 3.13), standard library only.

| Folder | Code | Tests | Extra data |
|---|---|---|---|
| `task1/` | `clean_orders.py` | `test_clean_orders.py` | reads `orders.csv` from the root |
| `task2/` | `checkout.py` (v1) | `test_checkout.py` | `simulated_v1.json` |
| `task3/` | `checkout_v2.py` (v2) | `test_checkout_v2.py` | `simulated_v2.json` |

## Run

```
# Task 1: writes clean.csv, excluded.csv, summary.json to task1/output/
python task1/clean_orders.py

# Task 2: sample
python task2/checkout.py sample_v1.json -o task2/output/result_v1.json

# Task 2: read from stdin
cat sample_v1.json | python task2/checkout.py

# Task 2: 100 simulated orders
python task2/checkout.py task2/simulated_v1.json -o task2/output/simulated_v1_result.json

# Task 3: sample
python task3/checkout_v2.py sample_v2.json -o task3/output/result_v2.json

# Task 3: 100 simulated orders
python task3/checkout_v2.py task3/simulated_v2.json -o task3/output/simulated_v2_result.json
```

## Test

```
python -m unittest discover -s task1 -v

python -m unittest discover -s task2 -v

python -m unittest discover -s task3 -v
```

The output from my own run is already included in `task1/output/`, `task2/output/` and `task3/output/`, together with the console output and the test logs (`test_log.txt`). Running the commands above again simply overwrites them.

---

## Task 1: Clean orders

Console output:
```
data rows          : 50 (valid 20 + excluded 30)
revenue (VND)      : 10018900
sum by customer    : 10018900 (matches: True)
top customer       : C02 = 2480000
```

**Why rows were excluded**

| Reason | Rows | Example |
|---|---|---|
| DUPLICATE | 5 | O012 at row 15 (a copy of a row that was already excluded, still counted as duplicate) |
| STATUS | 22 | REFUNDED, CANCELLED, PENDING |
| MISSING_AMOUNT | 1 | O012, empty amount |
| NEGATIVE_AMOUNT | 1 | O018, -100 |
| CURRENCY | 1 | O024, EUR |
| **Total** | **30** | |

**Revenue by customer** (valid orders only)

| Customer | Revenue (VND) |
|---|---|
| **C02** | **2,480,000** |
| C01 | 1,910,000 |
| C07 | 1,528,900 |
| C03 | 1,390,000 |
| C05 | 1,170,000 |
| C04 | 920,000 |
| C06 | 620,000 |
| **Total** | **10,018,900** |

**Draft report vs. actual**

| | report.txt | Actually |
|---|---|---|
| Orders | 50 | 50 lines, but only 20 valid orders |
| Revenue | 23,300,146 VND | 10,018,900 VND |
| Conclusion | top revenue = top profit | can't tell, there's no cost data |
| Budget | give it all to that customer | no basis for it |

The 23,300,146 is just the whole `amount` column added up. It includes duplicates, cancelled/refunded/pending orders, 23 USD counted as 23 VND, the EUR order and the -100 row. The last digits give it away: 23 + 23 + 200 - 100 = 146.

To decide profit or how to split a promo budget, we'd need cost of goods, shipping and refund costs, order dates, purchase history and results from past promotions.

---

## Task 2: Checkout v1

Rules: subtotal over 460K gets 11% off (rounded down, max 80K, never on shipping). Subtotal of 990K or more gets free shipping. Voucher is always 0.

**sample_v1.json**

| id | subtotal | shipping | discount | shipping after | total |
|---|---|---|---|---|---|
| S1 | 0 | 30,000 | 0 | 30,000 | 30,000 |
| S2 | 1 | 30,000 | 0 | 30,000 | 30,001 |
| S3 | 459,999 | 30,000 | 0 | 30,000 | 489,999 |

**simulated_v1.json, summary**

| Orders | Calculated | INVALID_INPUT | Got discount | Hit 80K cap | Free shipping |
|---|---|---|---|---|---|
| 100 | 86 | 14 | 48 | 37 | 36 |

**simulated_v1.json, picked from the real output**

| id | subtotal | shipping | discount | shipping after | total | why |
|---|---|---|---|---|---|---|
| ord_59 | 459,999 | 30,000 | 0 | 30,000 | 489,999 | under 460K |
| ORD-046 | 460,000 | 25,000 | 0 | 25,000 | 485,000 | exactly 460K, rule is "over" |
| SG/21/2026 | 460,001 | 30,000 | 50,600 | 30,000 | 439,401 | first amount that gets a discount |
| 00093 | 460,009 | 25,000 | 50,600 | 25,000 | 434,409 | 50,600.99 rounded down |
| ORD-047 | 727,272 | 0 | 79,999 | 0 | 647,273 | just under the cap |
| đơn-67 | 727,273 | 30,000 | 80,000 | 30,000 | 677,273 | capped at 80K |
| SG/39/2026 | 977,152 | 25,000 | 80,000 | 25,000 | 922,152 | under 990K, still pays shipping |
| HN-9 | 1,044,936 | 35,000 | 80,000 | 0 | 964,936 | free shipping |

| id | problem | result |
|---|---|---|
| ord_36 | subtotal is `false` | INVALID_INPUT |
| ord_72 | subtotal is `1000.0` | INVALID_INPUT |
| SG/94/2026 | shipping is `5.0` | INVALID_INPUT |
| HN-48 | subtotal is `-1` | INVALID_INPUT |
| 00029 | no subtotal | INVALID_INPUT |
| `true` | id is not a string | INVALID_INPUT, id echoed back as `true` |
| `null` | element is `null` | INVALID_INPUT, id is `null` |

**Performance:** the input is streamed instead of loaded whole. 1M orders took about 9s and memory stayed around 14MB.

---

## Task 3: Checkout v2

What changed: a new required field `eligible` (integer, from 0 up to subtotal). Since it's required, a missing or invalid `eligible` returns INVALID_INPUT, same as a bad subtotal in v1.

| Rule | v1 uses | v2 uses |
|---|---|---|
| 460K threshold, 11%, 80K cap | subtotal | **eligible** |
| Free shipping at 990K | subtotal | subtotal |
| Total | subtotal - discount + shipping | same |

v2 imports the reader and the validation from v1 and only replaces the calculation. v1's code wasn't touched.

**sample_v2.json:** same output as sample_v1.json.

**simulated_v2.json, summary**

| Orders | Calculated | INVALID_INPUT | Got discount | Hit 80K cap | Free shipping |
|---|---|---|---|---|---|
| 100 | 75 | 25 | 20 | 15 | 27 |

**simulated_v2.json, picked from the real output**

| id | subtotal | eligible | shipping | discount | shipping after | total | why |
|---|---|---|---|---|---|---|---|
| SG/2/2026 | 905,949 | 905,949 | 30,000 | 80,000 | 30,000 | 855,949 | eligible = subtotal, same as v1 |
| ord_86 | 460,000 | 102,419 | 30,000 | 0 | 30,000 | 490,000 | eligible too small |
| SG/17/2026 | 989,999 | 478,443 | 15,000 | 52,628 | 15,000 | 952,371 | discount from eligible, shipping still paid |
| 00074 | 990,000 | 722,840 | 15,000 | 79,512 | 0 | 910,488 | under the cap, free shipping from subtotal |
| HN-14 | 1,055,649 | 0 | 20,000 | 0 | 0 | 1,055,649 | no discount but free shipping |

| id | problem | result |
|---|---|---|
| HN-51 | eligible 1,003,997 is bigger than subtotal 990,000 | INVALID_INPUT |
| SG/4/2026 | no eligible | INVALID_INPUT |
| ORD-081 | eligible is `1000.0` | INVALID_INPUT |
| ord_84 | subtotal is `true` | INVALID_INPUT |

**Old behaviour still works:** all v1 boundary cases and 100K random cases give the same result in v2 when eligible = subtotal, and sample_v2.json gives exactly the same output as sample_v1.json in v1.

---

## Assumptions

Things the spec doesn't cover, so I had to pick:

| Case | What I did | Why |
|---|---|---|
| Amount like `12.5` or `abc` (task 1) | MISSING_AMOUNT | there's no other reason code for it |
| `completed`, `usd` in lowercase (task 1) | not accepted | the spec gives exact values, I didn't want to guess |
| `id` that isn't a string (task 2/3) | INVALID_INPUT, id echoed back | the spec says to keep the id |
| No `id` at all (task 2/3) | INVALID_INPUT with `id: null` | nothing else to return |
| Duplicate ids (task 2/3) | not checked | the spec says ids are unique |

## Limitations

| Situation | What happens |
|---|---|
| The whole JSON file is broken (not an array, missing the closing `]`, extra text after it) | The program can't go order by order anymore, so it stops with exit code 1. When printing to the screen, results before the broken part are already printed. With `-o`, the old output file is left untouched. |
| A single order bigger than 8MB | Treated the same as a broken file. Real orders are nowhere near that size, the limit is only there so a broken file can't make the program load everything into memory. |

## How I checked the results

| Task | Tests | What they cover |
|---|---|---|
| 1 | 22 | valid + excluded = 50, sum by customer = total, the tricky rows (O030 = 0, O012 at row 15, O006 USD, O024 EUR), CRLF, BOM, quoted commas, re-running doesn't duplicate rows |
| 2 | 22 | every boundary (460K, 727,273, 990K), bad types (`true`, `"100"`, `5.0`, `NaN`), broken files, file vs stdin, streaming vs normal parsing on 20K orders, all 100 simulated orders |
| 3 | 14 | new eligible rules, v1 vs v2 on 100K random cases, sample_v2 vs sample_v1, all 100 simulated orders |

For the simulated data, a test recomputes all 100 orders with a separate, plain version of the rules written straight from the spec, and compares them one by one. 0 differences in v1 and v2. To make sure that test actually catches bugs, I once changed the 460K rule from `>` to `>=` on purpose. It failed right away on ORD-046.

58 tests in total, all passing.
