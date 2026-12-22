import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from browser_acceptance import LEGEND_VALUES_JS
from update_and_publish import find_node


class BrowserAcceptanceRoundingTests(unittest.TestCase):
    def legends(self, market, **columns):
        # Run the actual local/public acceptance expression against fixed inputs.
        base = dict(market=market, maintenance=146.29, index=38976.81,
                    financed_amount=4290.95, margin_market_cap_ratio=0.3361)
        inputs = [dict(base, **dict(zip(columns, values)))
                  for values in zip(*columns.values(), strict=True)]
        js = f"""const legend = {LEGEND_VALUES_JS};
        console.log(JSON.stringify({json.dumps(inputs)}.map(legend)));"""
        return json.loads(subprocess.check_output([find_node(), '-e', js], text=True))

    def test_balance_legend_rounding_across_half_tenth(self):
        rows = self.legends('twse', financed_amount=[4290.94, 4290.95, 4290.96])
        self.assertEqual(rows, [['146.3%', '38,977', balance, '0.34%']
                                for balance in ('4,290.9', '4,291.0', '4,291.0')])

    def test_maintenance_rounds_before_formatting(self):
        rows = self.legends('twse', maintenance=[132.44, 132.45, 132.46, 119.99])
        self.assertEqual([row[0] for row in rows], ['132.4%', '132.5%', '132.5%', '120.0%'])

    def test_twse_index_integer_rounding_and_grouping(self):
        rows = self.legends('twse', index=[38999.49, 38999.50, 38999.51])
        self.assertEqual([row[1] for row in rows], ['38,999', '39,000', '39,000'])

    def test_tpex_index_uses_live_chart_to_fixed(self):
        # 290.65 is represented just below the decimal midpoint; 290.75 is exact.
        rows = self.legends('tpex', index=[290.64, 290.65, 290.66, 290.75, 291])
        self.assertEqual([row[1] for row in rows], ['290.6', '290.6', '290.7', '290.8', '291.0'])

    def test_ratio_rounds_stored_value_to_two_decimals(self):
        rows = self.legends('tpex', margin_market_cap_ratio=[1.6149, 1.615, 1.6151, 1.995])
        self.assertEqual([row[3] for row in rows], ['1.61%', '1.62%', '1.62%', '2.00%'])

    def test_december_11_tpex_legend(self):
        rows = self.legends('tpex', maintenance=[132.77], index=[290.7],
                            financed_amount=[1316.58], margin_market_cap_ratio=[1.615])
        self.assertEqual(rows, [['132.8%', '290.7', '1,316.6', '1.62%']])
