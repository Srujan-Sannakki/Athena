"""Run one approved and verified CSV workflow."""

import argparse
import csv
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from itertools import groupby
from pathlib import Path
import re
import sys


MAX_INPUT_BYTES = 5 * 1024 * 1024
AMOUNT = re.compile(r"(?:(?P<sign_before>[+-]?)\s*₹\s*(?P<sign_after>[+-]?)|(?P<sign_plain>[+-]?))(?P<number>[0-9]+(?:,[0-9]+)*(?:\.[0-9]{1,2})?)")
WESTERN_GROUPS = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+")
INDIAN_GROUPS = re.compile(r"[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}")


def normalize_amount(value: str, line: int) -> str:
    """Accept explicit Western/Indian grouping and an optional rupee prefix."""
    if not value:
        return ""
    match = AMOUNT.fullmatch(value)
    if match and not (match["sign_before"] and match["sign_after"]):
        whole, dot, fraction = match["number"].partition(".")
        grouping = "," not in whole or WESTERN_GROUPS.fullmatch(whole) or INDIAN_GROUPS.fullmatch(whole)
        digits = whole.replace(",","")
        if grouping and len(digits)<=12:
            sign = match["sign_before"] or match["sign_after"] or match["sign_plain"] or ""
            return sign+digits+dot+fraction
    raise ValueError(f"Line {line}: ambiguous or invalid amount. Use up to 12 whole digits, "
                     "a dot for up to two decimals, and valid thousands grouping (1,234 or 1,23,456).")


@dataclass(frozen=True)
class Result:
    totals: tuple[tuple[str, int], ...]
    included: int
    excluded: int


def read_input(path: Path) -> bytes:
    with path.open("rb") as source:
        raw = source.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("Input exceeds 5 MiB.")
    return raw


def read_rows(raw: bytes, columns: tuple[str, str] | None = None) -> list[tuple[str, str]]:
    stream = StringIO(raw.decode("utf-8-sig"), newline="")
    reader = csv.reader(stream, strict=True)
    header = next(reader, [])
    if columns is None and (len(header) != 2 or set(header) != {"region", "amount"}):
        raise ValueError("Expected exactly two columns named region and amount.")

    group, measure = columns or ("region", "amount")
    region_column = header.index(group)
    amount_column = header.index(measure)
    rows = []
    for fields in reader:
        if len(fields) != len(header):
            raise ValueError(f"Line {reader.line_num} must contain {len(header)} fields.")
        region = fields[region_column].strip()
        amount = fields[amount_column].strip()
        if not region:
            raise ValueError(f"Line {reader.line_num} is missing a value for {group}.")
        rows.append((region, normalize_amount(amount,reader.line_num)))
    return rows


def calculate(rows: list[tuple[str, str]]) -> Result:
    totals = defaultdict(int)
    excluded = 0
    for region, amount in rows:
        if not amount:
            excluded += 1
            continue
        whole, _, fraction = amount.lstrip("+-").partition(".")
        cents = int(whole) * 100 + int(fraction.ljust(2, "0"))
        totals[region] += -cents if amount.startswith("-") else cents
    return Result(tuple(sorted(totals.items())), len(rows) - excluded, excluded)


def verify(raw: bytes, result: Result, columns: tuple[str, str] | None = None) -> tuple[str, ...]:
    """Recompute totals from the approved input with decimal arithmetic."""
    rows = read_rows(raw, columns)
    included = sorted((region, amount) for region, amount in rows if amount)
    expected = tuple(
        (region, int(sum((Decimal(amount) for _, amount in group), Decimal(0)) * 100))
        for region, group in groupby(included, key=lambda row: row[0])
    )

    failures = []
    if result.totals != expected:
        failures.append("Region totals or their order differ from the source CSV.")
    if (result.included, result.excluded) != (len(included), len(rows) - len(included)):
        failures.append("Included or excluded row counts differ from the source CSV.")
    return tuple(failures)


def format_amount(cents: int) -> str:
    whole, fraction = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    return f"{sign}{whole}.{fraction:02d}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Review and run Athena's CSV totals workflow.")
    parser.add_argument("input", type=Path, help="UTF-8 CSV with region and amount columns")
    parser.add_argument(
        "--demo-bad-result", action="store_true",
        help="Add one unit to the first total before verification to demonstrate rejection",
    )
    args = parser.parse_args()

    try:
        raw = read_input(args.input)
        rows = read_rows(raw)
    except (OSError, ValueError, csv.Error) as error:
        print(f"Input rejected: {error}", file=sys.stderr)
        return 1

    print(
        f"Athena plan for {args.input.name!r}\n"
        f"Input SHA-256: {sha256(raw).hexdigest()}\n"
        "1. Exclude rows with blank amounts and count them.\n"
        "2. Add amounts by region and sort the totals by region.\n"
        "3. Recalculate totals and row counts before publishing CSV.",
        file=sys.stderr,
    )
    if args.demo_bad_result:
        print("Demo mode: verification will receive an intentionally altered result.", file=sys.stderr)
    print("Approve this plan? [y/N] ", end="", file=sys.stderr, flush=True)
    try:
        approved = input().strip().lower() in {"y", "yes"}
    except EOFError:
        approved = False
    if not approved:
        print("Cancelled. No result was produced.", file=sys.stderr)
        return 0

    result = calculate(rows)
    if args.demo_bad_result:
        if not result.totals:
            print("The corruption demo needs at least one included row.", file=sys.stderr)
            return 1
        (region, amount), *remaining = result.totals
        result = Result(((region, amount + 100), *remaining), result.included, result.excluded)
    failures = verify(raw, result)
    if failures:
        print("Needs review: " + " ".join(failures), file=sys.stderr)
        return 2

    print(
        f"Verified: sorted totals and row counts. Included {result.included}, "
        f"excluded {result.excluded}.",
        file=sys.stderr,
    )
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("region", "total"))
    writer.writerows(
        (("'" + region if region.startswith(("=", "+", "-", "@")) else region), format_amount(cents))
        for region, cents in result.totals
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
