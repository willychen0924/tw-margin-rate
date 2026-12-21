"""Month-end market valuations. Never infer a new month from an incomplete daily series."""
import csv
import os
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'data/reference/monthly-valuations.csv'
FIELDS = ('date', 'cpi', 'twse_close', 'twse_pe', 'tpex_close', 'tpex_pe')
MARKETS = ('twse', 'tpex')
WINDOW = 120


def read_months(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as file:
        reader = csv.DictReader(file)
        if tuple(reader.fieldnames or ()) != FIELDS:
            raise ValueError('月估值來源欄位不符')
        result = []
        for i, row in enumerate(reader):
            day = date.fromisoformat(row['date'])
            if (day.year * 12 + day.month != 2007 * 12 + 3 + i
                    or day.isoformat() != row['date'] or day.day < 15 or None in row):
                raise ValueError(f'月估值日期缺漏、重複或格式異常 {day}')
            values = {key: Decimal(row[key]) for key in FIELDS[1:]}
            if not all(v.is_finite() and v > 0 for v in values.values()):
                raise ValueError(f'無效的月估值輸入 {day}')
            result.append(dict(values, date=row['date']))
        return result


def rounded(value):
    return float(value.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))


def for_history(history, path=None):
    months = read_months(path or os.environ.get('TW_MARGIN_MONTHLY_PATH') or SOURCE)
    ends = {m: {r['date'][:7]: r for r in history['markets'][m]} for m in MARKETS}
    earnings = {m: [] for m in MARKETS}
    result = []
    for i, month in enumerate(months):
        d = month['date']
        point = {'d': d}
        for m in MARKETS:
            close, pe = month[m + '_close'], month[m + '_pe']
            if d >= history['markets'][m][0]['date']:
                daily = ends[m].get(d[:7])
                if not daily or daily['date'] != d or Decimal(str(daily['index'])) != close:
                    raise ValueError(f'{m} 月底與日資料不一致 {d}')
            # Compute before appending this month's real earnings. Never round intermediate data.
            if i >= WINDOW:
                mean = sum(earnings[m][-WINDOW:]) * month['cpi'] / WINDOW
                point[m] = [rounded(pe), rounded(close / mean)]
            earnings[m].append(close / pe / month['cpi'])
        if i >= WINDOW and d >= history['markets']['twse'][0]['date']:
            result.append(point)
    if not result or result[-1]['d'] < '2026-11-30':
        raise ValueError('月估值來源不完整')
    return result
