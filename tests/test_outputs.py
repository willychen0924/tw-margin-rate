from __future__ import annotations

import json
import hashlib
import os
import sys
import unittest
import tempfile
import subprocess
from unittest.mock import patch
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from validate_margin_outputs import compare_rows, expect_baseline, validate_history, validate_html
from update_margin_maintenance_chart_data import format_delta, format_index, format_ratio, render_website, write_atomic


class OutputTests(unittest.TestCase):
    def test_history_guard_rejects_inserted_old_dates(self) -> None:
        reference = {"markets": {m: [{"date": "2026-07-02"}, {"date": "2026-07-14"}] for m in ("twse", "tpex")}}
        candidate = {"markets": {m: [{"date": "2026-07-02"}, {"date": "2026-07-03"}, {"date": "2026-07-14"}] for m in ("twse", "tpex")}}
        with self.assertRaisesRegex(AssertionError, "歷史日期差異"):
            compare_rows(candidate, reference, "2026-07-14")

    def test_history_guard_allows_only_newer_dates(self) -> None:
        reference = {"markets": {m: [{"date": "2026-09-04"}] for m in ("twse", "tpex")}}
        candidate = {"markets": {m: [{"date": "2026-09-04"}, {"date": "2026-09-07"}] for m in ("twse", "tpex")}}
        compare_rows(candidate, reference, "2026-09-04")

    @classmethod
    def setUpClass(cls) -> None:
        cls.history_path = Path(
            os.environ.get(
                "TW_MARGIN_HISTORY_PATH",
                ROOT / "data/processed/margin-maintenance-history.json",
            )
        )
        cls.html_path = Path(
            os.environ.get("TW_MARGIN_HTML_PATH", ROOT / "docs/index.html")
        )
        cls.root_html_path = Path(
            os.environ.get("TW_MARGIN_ROOT_HTML_PATH", ROOT / "index.html")
        )
        cls.payload = json.loads(cls.history_path.read_text(encoding="utf-8"))

    def test_published_baseline_numbers(self) -> None:
        expect_baseline(self.payload)

    def test_approved_20260908_full_history_is_preserved(self) -> None:
        audit = json.loads((ROOT / "data/reference/history-correction-20260908.json").read_text(encoding="utf-8"))
        for market in ("twse", "tpex"):
            rows = [row for row in self.payload["markets"][market] if row["date"] <= audit["through"]]
            self.assertEqual(len(rows), audit["row_counts"][market])
            encoded = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
            self.assertEqual(hashlib.sha256(encoded).hexdigest(), audit["approved_history_sha256"][market])

    def test_release_records_split_source_and_has_no_diagnostic_marker(self) -> None:
        metadata = self.payload["metadata"]
        self.assertEqual(metadata["algorithm_version"], "stock-level-moving-average-v2-split-valid-price")
        reference = ROOT / "data/reference/verified-stock-splits.json"
        self.assertEqual(metadata["stock_splits"]["sha256"], hashlib.sha256(reference.read_bytes()).hexdigest())
        self.assertNotIn("diagnostic_variant", metadata)

    def test_history_schema_and_common_dates(self) -> None:
        validate_history(self.payload)

    def test_html_matches_processed_history(self) -> None:
        validate_html(self.payload, self.html_path)
        validate_html(self.payload, self.root_html_path)

    def test_root_html_is_exact_docs_mirror(self) -> None:
        self.assertEqual(self.root_html_path.read_bytes(), self.html_path.read_bytes())

    def test_summary_delta_formatting_uses_taiwan_market_colors(self) -> None:
        self.assertEqual(format_delta(4.04, "pt"), ("up", "▲ 4.0"))
        self.assertEqual(format_delta(-3.48, "pt"), ("down", "▼ 3.5"))
        self.assertEqual(format_delta(-30.91, "億"), ("down", "▼ 30.9億"))
        self.assertEqual(format_delta(0, "億"), ("flat", "— 0.0億"))

    def test_tpex_index_displays_one_decimal(self) -> None:
        self.assertEqual(format_index("twse", 45308.68), "45,309")
        self.assertEqual(format_index("tpex", 390.83), "390.8")
        source = self.html_path.read_text(encoding="utf-8")
        latest_tpex = self.payload["markets"]["tpex"][-1]
        expected = format_index("tpex", latest_tpex["index"])
        self.assertEqual(source.count(f"&gt;{expected}&lt;"), 2)
        self.assertIn("Number(value).toFixed(1)", source)

    def test_compact_header_and_reference_stat_layout_are_present(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertIn("<title>台股上市櫃融資維持率</title>", source)
        self.assertNotIn("&lt;h1&gt;台股上市櫃融資維持率&lt;/h1&gt;", source)
        self.assertIn("台股融資維持率 · 上市 / 櫃買", source)
        display_day = self.payload["metadata"]["end"].replace("-", "/")
        self.assertIn(f"資料日期 {display_day}", source)
        self.assertNotIn("· 每日更新", source)
        self.assertEqual(source.count('class=&quot;mmc-market-chip&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;stat-maint-value&quot;'), 2)
        self.assertEqual(source.count('class=&quot;mmc-stat-percent&quot;'), 2)
        # 2026-12-23 核准的亮暗兩套配色。
        for token in ("--mmc-page: #ece1d1;", "--mmc-surface: #fffdf9;", "--mmc-maint: #3569bd;",
                      "--mmc-page: #080d14;", "--mmc-surface: #15202d;", "--mmc-big: #e6bd62;"):
            self.assertIn(token, source)
        self.assertIn(":root[data-theme=&quot;dark&quot;]", source)
        self.assertEqual(source.count('data-theme-mode=&quot;'), 3)
        for role in ("index-delta", "year-range", "history-note"):
            self.assertEqual(source.count(f'data-role=&quot;{role}&quot;&gt;'), 2)
        self.assertEqual(source.count('data-role=&quot;stat-balance-value&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;maint-delta&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;balance-delta&quot;'), 2)
        for market in ("twse", "tpex"):
            rows = self.payload["markets"][market]
            latest = rows[-1]
            previous = rows[-2] if len(rows) > 1 else latest
            maintenance_delta = format_delta(
                latest["maintenance"] - previous["maintenance"], "pt"
            )[1]
            balance_delta = format_delta(
                latest["financed_amount"] - previous["financed_amount"], "億"
            )[1]
            self.assertIn(maintenance_delta, source)
            self.assertNotIn(f"{maintenance_delta} pt", source)
            self.assertIn(balance_delta, source)
        self.assertNotIn("💡 B 版：", source)
        body = source[source.index("&lt;div id=&quot;margin-maintenance-history"):]
        self.assertLess(body.index("mmc-toolbar"), body.index("mmc-stat-row"))
        self.assertLess(body.index("mmc-stat-row"), body.index("mmc-market-section"))

    def test_contextual_calendar_axis_is_present(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertIn("const fixedMonthTicks =", source)
        self.assertIn("const fixedYearTicks =", source)
        self.assertIn("fixedMonthTicks(rows, [0, 3, 6, 9])", source)
        self.assertIn("fixedMonthTicks(rows, [0, 6])", source)
        self.assertNotIn("rows[idx].d.slice(5)", source)

    def test_mobile_axes_and_long_press_touch_interaction(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        # 座標為實際像素；手機只留左側刻度，日期一行並省略重複年份。
        self.assertIn("chart.svg.setAttribute(&#x27;viewBox&#x27;, `0 0 ${width} ${chartHeight}`)", source)
        self.assertIn("narrow ? &#x27;12px&#x27; : &#x27;13px&#x27;", source)
        self.assertIn("if (!narrow) rightTicks.forEach", source)
        self.assertIn("const compact = (label, i) =&gt;", source)
        self.assertIn("touch-action: pan-y; user-select: none;", source)
        self.assertIn("-webkit-touch-callout: none;", source)
        self.assertIn("chart.hit.addEventListener(&#x27;pointerdown&#x27;", source)
        self.assertIn("try { chart.hit.setPointerCapture?.(event.pointerId); } catch {}", source)
        self.assertIn("}, 320);", source)
        self.assertIn("event.preventDefault();", source)
        self.assertIn("chart.hit.addEventListener(&#x27;pointercancel&#x27;, finishTouch);", source)

    def test_balance_series_has_clickable_legend_controls(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertEqual(source.count('data-series=&quot;balance&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;balance-path&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;balance-dot&quot;'), 2)
        self.assertIn("mmc-line-balance", source)
        self.assertIn("seriesVisibility", source)
        self.assertIn("fmtBalance", source)
        self.assertNotIn("萬張", source)
        self.assertIn("億", source)
        self.assertNotIn("130% 警戒線", source)
        self.assertNotIn("stroke-dasharray: 5 3", source)
        self.assertNotIn("mmc-balance-axis-label", source)
        self.assertNotIn("`餘額 ${fmtBalanceAmount(balanceDomain[1])}`", source)
        self.assertNotIn("mmc-legend-label", source)
        self.assertNotIn("mmc-legend-unit", source)
        self.assertEqual(source.count('class=&quot;mmc-legend-long&quot;&gt;融資維持率&lt;/span&gt;'), 2)
        self.assertNotIn("&gt;上市融資維持率 &lt;strong", source)
        self.assertNotIn("&gt;櫃買融資維持率 &lt;strong", source)

    def test_mobile_legend_uses_compact_labels(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertEqual(source.count('class=&quot;mmc-legend-long&quot;'), 10)
        for label in ("維持率", "指數", "餘額", "市值比", "席勒"):
            self.assertEqual(source.count(f'class=&quot;mmc-legend-short&quot;&gt;{label}&lt;/span&gt;'), 2)
        self.assertIn(".mmc-legend-long { display: none; }", source)
        self.assertIn(".mmc-legend-short { display: inline; }", source)

    def test_chart_is_fixed_to_linear_and_mobile_stats_stack(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertNotIn("data-scale=", source)
        self.assertIn("let scaleMode = &#x27;linear&#x27;;", source)
        self.assertIn("let range = &#x27;1y&#x27;;", source)
        self.assertEqual(source.count('data-range=&quot;'), 8)
        self.assertIn('data-range=&quot;1y&quot; aria-pressed=&quot;true&quot;', source)
        self.assertIn('data-range=&quot;all&quot; aria-pressed=&quot;false&quot;', source)
        self.assertIn("range.endsWith(&#x27;m&#x27;)", source)
        # 兩張字卡在手機仍並排，只留數字；期間一條、緊貼圖表。
        self.assertIn(".mmc-stat-row { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));", source)
        mobile = source[source.index("@media (max-width: 700px)"):]
        self.assertIn(".mmc-delta, .mmc-index-delta, .mmc-mini-delta, .mmc-stat-foot { display: none; }", mobile)
        self.assertIn("grid-template-columns: repeat(8, minmax(0, 1fr))", mobile)
        self.assertIn(".mmc-range { order: 3;", mobile)
        # 維持率刻度以 130 為中心；左右軸依開啟的線決定。
        self.assertIn("const maintenanceTicks = domain =&gt;", source)
        self.assertIn("130 - 20 * Math.floor((130 - domain[0]) / 20)", source)
        self.assertIn("const axisPlan = chart =&gt;", source)
        self.assertIn("position: fixed; left: 0; top: 0; z-index: 100;", source)
        self.assertIn("chart.tooltip.parentElement !== root", source)
        self.assertIn("root.appendChild(chart.tooltip)", source)
        self.assertIn(
            "const desiredTop = plotRect.top + bounds.bottom / chartHeight * plotRect.height - tooltipLift",
            source,
        )
        self.assertIn("window.innerHeight - box.height - viewportPadding", source)
        self.assertIn("chart.hit.setAttribute(&#x27;width&#x27;, bounds.right - bounds.left)", source)
        self.assertIn("const geometryObserver = new ResizeObserver", source)
        self.assertNotIn("融資維持率走勢 ·", source)

    def test_theme_choice_is_kept_by_the_outer_page(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertIn("'tw-margin-rate:theme:v1'", source)
        self.assertIn("const modes = ['light', 'dark', 'system'];", source)
        self.assertIn("window.matchMedia('(prefers-color-scheme: dark)')", source)
        self.assertIn("system.addEventListener('change', apply)", source)
        self.assertIn("tw-margin-rate:theme&#x27;", source)

    def test_series_toggles_are_remembered_per_market(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertIn("tw-margin-rate:series-visibility:v1", source)
        self.assertIn("currentSeriesPreferences", source)
        self.assertIn("saveSeriesPreferences();", source)
        self.assertIn("applySeriesPreferences", source)
        self.assertIn("localStorage.setItem(storageKey", source)
        self.assertIn("event.source !== frame.contentWindow", source)
        self.assertIn("frame.addEventListener('load', sendState)", source)

    def test_readable_templates_reproduce_both_outputs(self) -> None:
        self.assertEqual(render_website(self.payload), self.html_path.read_text(encoding="utf-8"))
        template_js = (ROOT / "web/chart.js").read_text(encoding="utf-8")
        self.assertIn("const data = [];", template_js)
        self.assertNotIn('"d":"2017-07-03"', template_js)

    def test_ui_improvements_preserve_data_and_remove_unused_scripts(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertNotIn("&lt;script src=", source)
        self.assertNotIn("codex-visualization-lucide", source)
        for removed in (
            "mmc-reading-tools", "mmc-range-dates", "mmc-date-controls",
            "mmc-date-help", "mmc-reading-date", "mmc-methodology",
            "檢視日期", "回最新", "已選取", "各線採獨立刻度", "資料來源：",
        ):
            self.assertNotIn(removed, source)
        self.assertNotIn('type=&quot;date&quot;', source)
        self.assertIn("charts.forEach(chart =&gt; applyInspectionRow(chart, row, true))", source)
        self.assertIn("fixedMonthTicks(rows, Array.from({ length: 12 }", source)
        # 單檔可攜：數字字型內嵌，不連外部網址。
        self.assertIn("src:url(data:font/woff2;base64,", source)
        self.assertNotIn("&lt;link", source)

    def test_failed_atomic_write_preserves_previous_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "index.html"
            path.write_text("previous valid output", encoding="utf-8")
            with patch("update_margin_maintenance_chart_data.os.replace", side_effect=OSError("test failure")):
                with self.assertRaises(OSError):
                    write_atomic(path, "candidate")
            self.assertEqual(path.read_text(), "previous valid output")
            self.assertEqual(list(Path(temporary).iterdir()), [path])

    def test_invalid_history_does_not_replace_output_or_mirror(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            history = directory / "history.json"
            history.write_text('{"markets":{"twse":[],"tpex":[]}}')
            output, mirror = directory / "index.html", directory / "mirror.html"
            for path in (output, mirror):
                path.write_text("previous valid output")
            result = subprocess.run([
                sys.executable, str(ROOT / "scripts/update_margin_maintenance_chart_data.py"),
                "--history", str(history), "--html", str(output), "--mirror", str(mirror),
            ], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            for path in (output, mirror):
                self.assertEqual(path.read_text(), "previous valid output")

    def test_index_toggle_keeps_right_axis_visible(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertNotIn("if (chart.seriesVisibility.index) {", source)
        self.assertIn("chart.indexPath.style.display = chart.seriesVisibility.index", source)
        self.assertIn("mmc-axis-title-index", source)

    def test_margin_market_cap_ratio_has_per_market_starts_and_is_toggleable(self) -> None:
        source = self.html_path.read_text(encoding="utf-8")
        self.assertEqual(source.count('data-series=&quot;ratio&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;ratio-path&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;ratio-dot&quot;'), 2)
        self.assertEqual(source.count('data-role=&quot;ratio-value&quot;'), 2)
        self.assertIn("mmc-line-ratio", source)
        self.assertIn("融資市值比", source)
        self.assertIn("nullablePathFor", source)
        self.assertIn("d[keys.ratio] == null ? Number.NaN", source)
        for market in ("twse", "tpex"):
            latest = self.payload["markets"][market][-1]
            self.assertIn(format_ratio(latest["margin_market_cap_ratio"]), source)

        starts = self.payload["metadata"]["market_cap_starts"]
        self.assertEqual(starts["twse"], "2017-07-03")
        self.assertEqual(starts["tpex"], "2017-07-03")
        self.assertIn(
            "preferred shares excluded",
            self.payload["metadata"]["market_cap_scopes"]["twse"],
        )
        for market in ("twse", "tpex"):
            rows = self.payload["markets"][market]
            before = [row for row in rows if row["date"] < starts[market]]
            covered = [row for row in rows if row["date"] >= starts[market]]
            self.assertFalse(before)
            self.assertTrue(covered)
            self.assertTrue(
                all(
                    row["market_cap"] is None
                    and row["margin_market_cap_ratio"] is None
                    for row in before
                )
            )
            self.assertTrue(
                all(
                    row["market_cap"] > 0
                    and 0 < row["margin_market_cap_ratio"] < 100
                    for row in covered
                )
            )

        latest_twse = self.payload["markets"]["twse"][-1]
        latest_tpex = self.payload["markets"]["tpex"][-1]
        for latest in (latest_twse, latest_tpex):
            self.assertGreater(latest["market_cap"], 0)
            expected_ratio = latest["financed_amount"] / latest["market_cap"] * 100
            self.assertAlmostEqual(
                latest["margin_market_cap_ratio"], expected_ratio, delta=0.0001
            )

    def test_baseline_has_expected_row_count(self) -> None:
        self.assertGreaterEqual(len(self.payload["markets"]["twse"]), 2207)
        self.assertEqual(
            len(self.payload["markets"]["twse"]),
            len(self.payload["markets"]["tpex"]),
        )


if __name__ == "__main__":
    unittest.main()
