#!/usr/bin/env python3
"""Embed a rebuilt margin-maintenance history in the standalone chart HTML."""

from __future__ import annotations

import argparse
import html
import json
import re
import os
import tempfile
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from monthly_valuations import for_history


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--html", type=Path, required=True)
    parser.add_argument("--mirror", type=Path, help="Write a byte-identical Pages mirror")
    return parser.parse_args()


def one_decimal(value: float) -> str:
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:.1f}%"


def format_index(market: str, value: float) -> str:
    if market == "twse":
        rounded = Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        return f"{rounded:,.0f}"
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:.1f}"


def format_balance(value: int | float) -> str:
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:.1f}"


def format_stat_balance(value: int | float) -> str:
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return f"{rounded:,.1f}"


def format_ratio(value: int | float) -> str:
    rounded = Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{rounded:.2f}%"


def format_delta(value: int | float, unit: str) -> tuple[str, str]:
    decimal = Decimal(str(value))
    rounded = abs(decimal).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    suffix = "" if unit == "pt" else unit
    if rounded == 0:
        return "flat", f"— {rounded:.1f}{suffix}"
    tone = "up" if decimal > 0 else "down"
    arrow = "▲" if decimal > 0 else "▼"
    return tone, f"{arrow} {rounded:,.1f}{suffix}"


def replace_exactly_twice(pattern: str, values: list[str], source: str) -> str:
    iterator = iter(values)
    count = 0

    def replacement(match: re.Match[str]) -> str:
        nonlocal count
        try:
            value = next(iterator)
        except StopIteration:
            return match.group(0)
        count += 1
        return f"{match.group(1)}{value}{match.group(3)}"

    updated = re.sub(pattern, replacement, source)
    if count != len(values):
        raise RuntimeError(f"Expected {len(values)} replacements, made {count}")
    return updated


def replace_tone_values(
    class_name: str,
    role: str,
    values: list[tuple[str, str]],
    source: str,
) -> str:
    iterator = iter(values)
    count = 0
    pattern = (
        rf"(&lt;span class=&quot;{class_name}&quot; data-tone=&quot;)"
        rf"(?:up|down|flat)"
        rf"(&quot; data-role=&quot;{role}&quot;&gt;).*?(&lt;/span&gt;)"
    )

    def replacement(match: re.Match[str]) -> str:
        nonlocal count
        try:
            tone, label = next(iterator)
        except StopIteration:
            return match.group(0)
        count += 1
        return f"{match.group(1)}{tone}{match.group(2)}{label}{match.group(3)}"

    updated = re.sub(pattern, replacement, source)
    if count != len(values):
        raise RuntimeError(f"Expected {len(values)} {role} replacements, made {count}")
    return updated


def website_template() -> str:
    """Readable sources are canonical; outputs remain portable, standalone HTML."""
    web = Path(__file__).resolve().parents[1] / "web"
    document = (web / "document.html").read_text(encoding="utf-8")
    for name, extension in (("CSS", "css"), ("HTML", "html"), ("JS", "js")):
        document = document.replace(
            "{{CHART_" + name + "}}",
            (web / f"chart.{extension}").read_text(encoding="utf-8"),
        )
    return (web / "page.html").read_text(encoding="utf-8").replace(
        "{{CHART_DOCUMENT}}", html.escape(document, quote=True)
    )


def render_website(payload: dict) -> str:
    twse = {row["date"]: row for row in payload["markets"]["twse"]}
    tpex = {row["date"]: row for row in payload["markets"]["tpex"]}
    common_dates = sorted(set(twse) & set(tpex))
    if not common_dates:
        raise RuntimeError("The rebuilt history has no common TWSE/TPEx dates")

    rows = [
        {
            "d": day,
            "tw": twse[day]["maintenance"],
            "ti": twse[day]["index"],
            "tb": twse[day]["financed_amount"],
            "tr": twse[day].get("margin_market_cap_ratio"),
            "ot": tpex[day]["maintenance"],
            "oi": tpex[day]["index"],
            "ob": tpex[day]["financed_amount"],
            "or": tpex[day].get("margin_market_cap_ratio"),
        }
        for day in common_dates
    ]
    latest = rows[-1]
    previous = rows[-2] if len(rows) > 1 else latest
    embedded = html.escape(
        json.dumps(rows, ensure_ascii=False, separators=(",", ":")), quote=True
    )

    source = website_template()
    monthly = for_history(payload)
    if source.count("const monthly = [];") != 1:
        raise ValueError("找不到唯一的估值模板")
    encoded = html.escape(json.dumps(monthly, separators=(",", ":")), quote=True)
    source = source.replace("const monthly = [];", f"const monthly = {encoded};")
    for role, readings in (
        ("month-date", [monthly[-1]["d"].replace("-", "/")] * 2),
        ("month-index", [
            format_index(m, next(row["index"] for row in reversed(payload["markets"][m])
                                 if row["date"] == monthly[-1]["d"])) for m in ("twse", "tpex")
        ]),
        ("pe-value", [f"{monthly[-1][m][0]:.2f}倍" for m in ("twse", "tpex")]),
        ("cape-value", [f"{monthly[-1][m][1]:.2f}倍" for m in ("twse", "tpex")]),
    ):
        source = replace_exactly_twice(
            rf"(&lt;strong data-role=&quot;{role}&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
            readings, source,
        )
    source, count = re.subn(
        r"(  const data = )\[.*?\](;\n  const NS =)",
        lambda match: f"{match.group(1)}{embedded}{match.group(2)}",
        source,
        count=1,
        flags=re.DOTALL,
    )
    if count != 1:
        raise RuntimeError(f"Expected one embedded data array, replaced {count}")

    values = [one_decimal(latest["tw"]), one_decimal(latest["ot"])]
    source = replace_exactly_twice(
        r"(&lt;span data-role=&quot;stat-maint-value&quot;&gt;)([^&]*?)(&lt;/span&gt;)",
        [value.removesuffix("%") for value in values],
        source,
    )
    source = replace_exactly_twice(
        r"(&lt;strong data-role=&quot;maint-value&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
        values,
        source,
    )

    index_values = [
        format_index("twse", latest["ti"]),
        format_index("tpex", latest["oi"]),
    ]
    source = replace_exactly_twice(
        r"(&lt;span class=&quot;mmc-stat-index&quot;&gt;)([^&]*?)(&lt;/span&gt;)",
        index_values,
        source,
    )
    source = replace_exactly_twice(
        r"(&lt;strong data-role=&quot;index-value&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
        index_values,
        source,
    )

    balance_values = [format_balance(latest["tb"]), format_balance(latest["ob"])]
    source = replace_exactly_twice(
        r"(&lt;strong data-role=&quot;balance-value&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
        balance_values,
        source,
    )
    source = replace_exactly_twice(
        r"(&lt;strong data-role=&quot;stat-balance-value&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
        [format_stat_balance(latest["tb"]), format_stat_balance(latest["ob"])],
        source,
    )

    source = replace_tone_values(
        "mmc-delta",
        "maint-delta",
        [
            format_delta(latest["tw"] - previous["tw"], "pt"),
            format_delta(latest["ot"] - previous["ot"], "pt"),
        ],
        source,
    )
    source = replace_tone_values(
        "mmc-mini-delta",
        "balance-delta",
        [
            format_delta(latest["tb"] - previous["tb"], "億"),
            format_delta(latest["ob"] - previous["ob"], "億"),
        ],
        source,
    )

    ratio_values = [format_ratio(latest["tr"]), format_ratio(latest["or"])]
    source = replace_exactly_twice(
        r"(&lt;strong data-role=&quot;ratio-value&quot;&gt;)([^&]*?)(&lt;/strong&gt;)",
        ratio_values,
        source,
    )

    display_day = latest["d"].replace("-", "/")
    source, count = re.subn(
        r"(class=&quot;mmc-updated&quot;&gt;資料日期 )\d{4}/\d{2}/\d{2}",
        rf"\g<1>{display_day}",
        source,
        count=1,
    )
    if count != 1:
        raise RuntimeError(f"Expected one updated-date label, replaced {count}")

    source, count = re.subn(
        r"(data-role=&quot;date&quot; class=&quot;mmc-date mmc-visually-hidden&quot;&gt;)"
        r"\d{4}/\d{2}/\d{2}",
        rf"\g<1>{display_day}",
        source,
    )
    if count != 2:
        raise RuntimeError(f"Expected two hidden date labels, replaced {count}")

    return source


def write_atomic(path: Path, source: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(source)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> None:
    args = parse_args()
    payload = json.loads(args.history.read_text(encoding="utf-8"))
    source = render_website(payload)
    # Validate before replacing any valid output, including a requested mirror.
    from validate_margin_outputs import validate_history, validate_html
    validate_history(payload)
    with tempfile.TemporaryDirectory() as temporary:
        candidate = Path(temporary) / "index.html"
        candidate.write_text(source, encoding="utf-8")
        validate_html(payload, candidate)
    write_atomic(args.html, source)
    if args.mirror:
        write_atomic(args.mirror, source)
    print(
        f"rendered {len(payload['markets']['twse'])} rows through {payload['metadata']['end']}"
    )


if __name__ == "__main__":
    main()
