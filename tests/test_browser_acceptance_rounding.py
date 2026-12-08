import json
from pathlib import Path
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from browser_acceptance import LEGEND_VALUES_JS
from update_and_publish import find_node


class BrowserAcceptanceRoundingTests(unittest.TestCase):
    def test_balance_legend_rounding_across_half_tenth(self):
        # Exercise the same expected-value expression used for local and public checks.
        js = f"""const legend = {LEGEND_VALUES_JS};
        const values = [4290.94, 4290.95, 4290.96].map(financed_amount =>
            legend({{market:'twse', maintenance:146.29, index:38976.81,
                    financed_amount, margin_market_cap_ratio:0.3361}}));
        console.log(JSON.stringify(values));"""
        rows = json.loads(subprocess.check_output([find_node(), '-e', js], text=True))
        self.assertEqual(rows, [['146.3%', '38,977', balance, '0.34%']
                                for balance in ('4290.9', '4291.0', '4291.0')])
