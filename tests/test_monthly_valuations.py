"""Protect the approved monthly backtest independently of the daily margin model."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import fetch_monthly_valuations as feed
from monthly_valuations import for_history, read_months, SOURCE
from validate_margin_outputs import validate_html


class Valuations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.history = json.loads(Path(os.getenv('TW_MARGIN_HISTORY_PATH',
            ROOT / 'data/processed/margin-maintenance-history.json')).read_text())
        cls.path = Path(os.getenv('TW_MARGIN_MONTHLY_PATH', SOURCE))
        cls.months = for_history(cls.history, cls.path)
        cls.text = cls.path.read_text()

    def temp(self, text):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / 'inputs.csv'
        path.write_text(text)
        return path

    def test_all_113_months_agree_with_reviewed_backtest(self):
        rows = self.months[:113]
        self.assertEqual(rows[0]['d'], '2017-07-31')
        self.assertEqual(rows[-1], {'d': '2026-11-30', 'twse': [20.03,39.76], 'tpex': [18.06,35.46]})
        self.assertEqual(hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest(),
                         '4b494e049ae7db4797619d1efcb13986cc39a0db04a9555e1f60853fcc0d3f56')
        self.assertTrue(self.path.read_bytes().startswith(SOURCE.read_bytes()))
        self.assertEqual(hashlib.sha256(b''.join(self.path.read_bytes().splitlines(True)[:238])).hexdigest(),
                         '95aadfc2f591d13d25cb4ba7d94e6c9d15310db8192b0ce62c91af9e51360a01')

    def test_independent_120_month_calculation(self):
        import statistics
        inputs = read_months(self.path)
        for point in self.months:
            i = next(idx for idx, r in enumerate(inputs) if r['date'] == point['d'])
            for market in ['twse','tpex']:
                price, pe = market + '_close', market + '_pe'
                real = [float(row[price] / row[pe]) * float(inputs[i]['cpi'] / row['cpi'])
                        for row in inputs[i - 120:i]]
                self.assertEqual(len(real), 120)
                actual = float(inputs[i][price]) / statistics.mean(real)
                self.assertAlmostEqual(point[market][1], actual, delta=0.00500001)

    def test_current_pe_is_excluded_and_markets_are_isolated(self):
        lines = self.text.splitlines(True)
        lines[237] = lines[237].replace(',20.03,', ',30.03,')
        out = for_history(self.history, self.temp(''.join(lines)))
        self.assertEqual(out[112]['twse'], [30.03,39.76])
        self.assertEqual(out[112]['tpex'], self.months[112]['tpex'])
        self.assertEqual(out[:112], self.months[:112])

    def test_bad_input_must_stop(self):
        lines = self.text.splitlines(True)
        for bad in [lines[:30]+lines[31:], lines[:30]+lines[29:], lines[:237]]:
            with self.assertRaises(ValueError):
                for_history(self.history, self.temp(''.join(bad)))
        for old, new in [('2026-11-30','2026-11-27'),('41119.55','41120.55'),
                         (',112.95,',',NaN,'),(',18.06\n',',0\n')]:
            self.assertIn(old,self.text)
            with self.assertRaises(ValueError):
                for_history(self.history, self.temp(self.text.replace(old,new)))

    def test_embedded_data_tampering(self):
        page = Path(os.getenv('TW_MARGIN_HTML_PATH', ROOT / 'docs/index.html')).read_text()
        self.assertIn('[20.03,39.76]', page)
        with self.assertRaisesRegex(AssertionError, '月估值'):
            validate_html(self.history, self.temp(page.replace('[20.03,39.76]', '[20.03,39.77]')))

    def test_incomplete_month_does_not_trigger_requests(self):
        with patch.object(feed, 'download') as request:
            src = self.temp(self.text)
            out = src.with_name('candidate.csv')
            # Use a known cutoff even when the monthly input eventually grows.
            src.write_text(''.join(self.text.splitlines(True)[:238]))
            sample = dict(self.history, metadata={'end':'2026-12-21'})
            feed.stage_months(sample, src, out)
            request.assert_not_called()
            self.assertEqual(src.read_bytes(), out.read_bytes())

    def test_wait_for_all_official_sources_without_partial_row(self):
        for missing in ('CPI','證交所','櫃買'):
            src = self.temp(''.join(self.text.splitlines(True)[:238]))
            target = src.with_name('candidate.csv')
            simulated = dict(self.history, metadata={'end':'2027-01-05'})
            with patch.object(feed, 'download', return_value=None if missing=='證交所' else b'xls'), \
                    patch.object(feed, 'cpi_for', return_value=None if missing=='CPI' else Decimal(100)), \
                    patch.object(feed, 'twse_pe', return_value=Decimal(20)), \
                    patch.object(feed, 'tpex_url', return_value=None):
                status = feed.stage_months(simulated, src, target)
                self.assertIn(missing, status['pending'])
                self.assertEqual(src.read_bytes(), target.read_bytes())

    def test_wrong_tpex_month_refused_even_when_one_calendar_matches(self):
        with patch.object(feed,'sheet') as sheet:
            sheet.return_value.cell_value.return_value='115年10月(2026/11)'
            with self.assertRaises(ValueError):
                feed.tpex_pe(b'xls',date(2026,11,30))
