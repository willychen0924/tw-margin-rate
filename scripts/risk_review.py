"""Evidence-only exception review. No portfolio, history or Git writes."""
from collections import defaultdict
from contextlib import contextmanager
from datetime import date
import json
import math
from pathlib import Path
import re

import pandas as pd
from tw_margin_rate.corporate_actions import load_stock_splits

REFERENCE = Path(__file__).resolve().parents[1]/'data/reference'

START = '2026-12-21'  # Earlier human decisions must never fall through to automatic review.
LIMIT_PP = 0.01
RELATIVE_LIMIT = 0.02
DETAIL_URL = 'https://www.twse.com.tw/rwd/zh/reducation/TWTAVUDetail'
TW_FIELDS = ['恢復買賣日期','股票代號','名稱','停止買賣前收盤價格','恢復買賣參考價',
             '漲停價格','跌停價格','開盤競價基準','除權參考價','減資原因','詳細資料']


class ReviewError(RuntimeError):
    """Safe to include in the user report; never contains raw responses or URLs."""


def ensure(condition, message):
    if not condition:
        raise ReviewError(message)


class Review:
    def __init__(self):
        self.issues = []
        self.notes = []
        self.details = []

    @contextmanager
    def checking(self, label):
        # Continue independent checks, never turn a failed check into a pass.
        try:
            yield
        except Exception as exc:
            reason = str(exc) if isinstance(exc, ReviewError) else type(exc).__name__
            self.issues.append(f'{label}：{reason}')

    def finish(self, out, state):
        level = '停止' if self.issues else '記錄' if self.notes else '正常'
        report = dict(level=level, issues=self.issues, notes=self.notes, details=self.details)
        (out/'risk-review.json').write_text(json.dumps(report, ensure_ascii=False,
                                                        indent=2, allow_nan=False))
        state['review'] = {k: report[k] for k in ('level', 'issues', 'notes')}
        if self.issues:
            raise RuntimeError(f'共 {len(self.issues)} 項未通過，請查看報告。{self.issues[0]}')


def roc_day(value):
    digits = value.replace('/', '')
    ensure(re.fullmatch(r'[0-9]{7}', digits), '日期格式異常')
    return date(int(digits[:3])+1911, int(digits[3:5]), int(digits[5:])).isoformat()


def action_key(event):
    m, row = event['market'], event['row']
    ensure(m in ('twse', 'tpex') and len(row) == (11 if m == 'twse' else 10), '減資表欄位異常')
    day, code = (row[0], row[1]) if m == 'twse' else (row[6], row[0])
    ensure(re.fullmatch(r'[1-9][0-9]{3}', code) and not code.startswith('91'), '非普通股需重審')
    return roc_day(day), m, code


def terms(event, detail):
    day, market, code = action_key(event)
    r = event['row']
    if market == 'twse':
        ensure(detail.get('stat') == 'OK' and detail.get('fields') == [
            '股票代號：','股票名稱：','停止買賣日期：','每壹仟股換發新股票：','每股退還股款：',
            '原股每股配發現金股利：','減資並(有償)現金增資：','每股認購金額：','a. 公開承銷：',
            'b. 員工認購：','c. 原股東認購：','按股東持股比例每千股認購：'
        ], '證交所減資明細欄位異常')
        fields, = detail['data']
        ensure(len(fields) == 12 and fields[0].strip() == code and fields[1].strip() == r[2].strip()
               and roc_day(fields[2]) < day, '證交所減資明細不符')
        ensure(all(re.fullmatch(r'0(?:\.0+)? (?:股|元/股)', v) for v in fields[5:])
               and r[8] == '--', '同時增資、配息或其他複合事件')
        ensure(fields[3].endswith(' 股') and fields[4].endswith(' 元/股'), '換股或退還股款單位不符')
        ratio = float(fields[3].removesuffix(' 股')) / 1000
        cash = float(fields[4].removesuffix(' 元/股'))
        reason, ref = r[9], float(r[4])
    else:
        ensure(roc_day(r[2]) < day and r[7:9] == ['不適用', '不適用'], '櫃買複合事件或日期異常')
        ratio, cash, reason, ref = float(r[3]), float(r[4]), r[5], float(r[9])
    ensure(0 < ratio < 1 and math.isfinite(cash) and math.isfinite(ref) and ref > 0
           and ((reason == '彌補虧損' and cash == 0) or
                (reason == ('退還股款' if market == 'twse' else '現金減資') and cash > 0)),
           '不支援的減資類型、換股率或退還股款')
    if market == 'twse':
        ensure(abs((float(r[3])-cash)/ratio-ref) <= 0.00501, '換股率與官方參考價不符')
    return ratio, cash, ref


def unique(rows):
    result = {r['stock_id']: r for r in rows}
    ensure(len(result) == len(rows), '股票代號重複')
    return result


def evidence_day(out, stock, day):
    """Reconcile both markets, local raw records and the full replay, including the seed."""
    official = {}
    for market in ('twse', 'tpex'):
        payload = json.loads((out/'official'/f'{market}-margin-{day}.json').read_text())
        ensure(payload['date'] == day.replace('-', '') and payload['stat'].lower() == 'ok',
               f'{day} {market} 官方融資表日期或狀態不符')
        tw = market == 'twse'
        t = payload['tables'][1 if tw else 0]
        headers = (['買進','賣出','現金償還','前日餘額','今日餘額'] if tw else
                   ['前資餘額(張)','資買','資賣','現償','資餘額'])
        ensure(t['fields'][:7] == ['代號','名稱',*headers] and len(t['data']) > 700
               and t.get('totalCount',len(t['data'])) == len(t['data']), f'{day} {market} 融資表不完整')
        for r in t['data']:
            code = r[0].strip()
            if not re.fullmatch(r'[1-9][0-9]{3}', code) or code.startswith('91'):
                continue
            ensure(code not in official, f'{day} {code} 官方名單重複')
            quantities = tuple(int(r[i].replace(',', '')) for i in ((5,2,3,4,6) if tw else (2,3,4,5,6)))
            official[code] = market, quantities
    fields = ['MarginPurchase'+f for f in ('YesterdayBalance','Buy','Sell','CashRepayment','TodayBalance')]
    raw = pd.read_parquet(stock/f'raw/chips_margin/{day[:4]}/{day}.parquet', columns=['date','stock_id',*fields])
    ensure(set(raw.date.astype(str)) == {day}, f'{day} 逐股資料日期不符')
    raw.stock_id = raw.stock_id.astype(str)
    local = unique(raw[raw.stock_id.str.fullmatch(r'(?!91)[1-9][0-9]{3}')].to_dict('records'))
    positions = unique(json.loads((out/f'portfolio-{day}.json').read_text()))
    ensure(official.keys() == local.keys() and positions.keys() <= official.keys(),
           f'{day} 官方與本機普通股名單不符')
    for code, (market, quantities) in official.items():
        opening, buy, sell, repay, closing = quantities
        ensure(min(quantities) >= 0 and opening+buy-sell-repay == closing
               and quantities == tuple(local[code][k] for k in fields), f'{day} {code} 官方與逐股融資數字不符')
        row = positions.get(code)
        ensure((row is None and not any(quantities)) or
               (row is not None and row['date'] == day and row['market'] == market and
                quantities == tuple(row[k] for k in fields)), f'{day} {code} 逐股重算持倉不符')
    return official, positions


def scenario(prior, current, reduction=None):
    """Alternative debt minus model debt, in the same units as portfolio rows."""
    before, opening = prior['MarginPurchaseTodayBalance'], current['MarginPurchaseYesterdayBalance']
    cost = prior['average_cost']
    ensure(before > 0 and opening > 0 and math.isfinite(cost) and cost > 0, '無法估算原融資成本')
    delta = opening - before
    facts = dict(prior=before, opening=opening, change=delta, relative=abs(delta)/before)
    # Stress reversal of the entire opening adjustment, even if partly sold.
    scenarios = [0., -delta * cost * .6]
    if reduction:
        ratio, cash, ref = reduction
        expected = before * ratio
        facts.update(ratio=ratio, cash=cash, expected=expected, residual=opening-expected)
        ensure(abs(opening-expected) <= max(5, expected*.05),
               f'換股後推算 {expected:.2f} 張、官方 {opening} 張，差異過大')
        ensure(abs((prior['close']-cash)/ratio-ref) <= .00501 and cost > cash,
               '停牌前價格、退還股款或參考價不符')
        retained = max(opening-current['MarginPurchaseSell']-current['MarginPurchaseCashRepayment'], 0)
        for adjusted in (cost/ratio, (cost-cash)/ratio, cost*before/opening):
            scenarios.append((adjusted-cost)*retained*.6)
    elif abs(delta) > 10:
        ensure(facts['relative'] <= RELATIVE_LIMIT, '跨日餘額差異超過原持倉 2%')
    return facts, min(scenarios), max(scenarios)


def stress(rate, debt, low, high):
    ensure(all(math.isfinite(n) for n in (rate,debt,low,high)) and rate > 0 and
           debt > 0 and -debt < low <= 0 <= high, '債務情境無法估算')
    return max(0., -rate*low/(debt+low), rate*high/(debt+high))


def checked_split_pairs(seed, days, snapshots, report, events):
    """Bind the two reviewed transitions to the registry and actual source rows.

    This is deliberately not a general adjustment whitelist. Repeated checks
    of the last day must also match its own seed, without converting it again.
    """
    if not {'2026-12-28','2026-12-29'}.intersection(days):
        return {}
    record = json.loads((REFERENCE/'publication-review-20261230.json').read_text())
    market, code = record['market'], record['code']
    ensure(record['policy']=='exact_verified_split_residuals_only'
           and (market,code)==('tpex','6870')
           and [(a['date'],a['factor'],a['residual']) for a in record['adjustments']]
           == [('2026-12-28',4,-66),('2026-12-29',1,66)], '拆股餘額審核範圍不符')
    pairs = {}
    registry = load_stock_splits(REFERENCE/'verified-stock-splits.json')
    previous = dict(zip(days,[seed,*days]))
    for a in record['adjustments']:
        day, prev = a['date'], a['previous']
        if day not in previous:
            continue
        key = (day,market,code)
        factor = a['factor']
        ensure(any(e.stock_id==code and e.effective_date==record['split_date']=='2026-12-28'
                   and e.new_shares_per_old_share==record['factor']==4 for e in registry)
               and report['split_factors'][day].get(code,1)==factor
               and prev==previous[day] and key not in events, f'{day} {code} 拆股或前日不符')
        for d in (prev, day):
            official, positions = snapshots[d]
            ensure(official.get(code)==(market,tuple(record['quantities'][d]))
                   and code in positions and positions[code]['close']==record['closes'][d],
                   f'{d} {code} 已核准融資明細或價格改變')
        prior = snapshots[prev][0][code][1][-1]
        opening = snapshots[day][0][code][1][0]
        ensure(opening-prior*factor==a['residual'], f'{day} {code} 換股餘額不符')
        pairs[key] = factor
    return pairs


def assess_positions(review, out, stock, seed, days, pending, report, fetch_detail):
    """Return only exact, corroborated pairs. No saved decision is used as input."""
    snapshots = {}
    for d in [seed,*days]:
        with review.checking(f'{d} 餘額來源'):
            snapshots[d] = evidence_day(out,stock,d)
    events = {}
    for event in pending:
        with review.checking('減資事件'):
            day, market, code = key = action_key(event)
            ensure(day in days and key not in events, f'{code} 事件重複或超出日期')
            events[key] = event
    split_pairs = {}
    with review.checking('已核准拆股與跨日明細'):
        split_pairs = checked_split_pairs(seed,days,snapshots,report,events)
    allowed = set()
    totals = defaultdict(lambda: [0., 0.])
    for prev,day in zip([seed,*days],days):
        if day not in snapshots or prev not in snapshots:
            continue  # Missing evidence has already added a blocking finding.
        old, before = snapshots[prev]
        new, after = snapshots[day]
        for m in ('twse','tpex'):
            label = f'{day} {"上市" if m == "twse" else "櫃買"}'
            result, = [r for r in report['days'] if (r['date'],r['market']) == (day,m)]
            gaps = {k:(old[k][1][-1],qty[0]) for k,(market,qty) in new.items()
                    if market == m and k in old and old[k][1][-1] != qty[0]}
            for k,(market,qty) in new.items():
                if market == m and k not in old and qty[0]:
                    review.issues.append(f'{label} {k} 前日缺列卻有期初餘額')
            for k,(market,qty) in old.items():
                if market == m and k not in new and qty[-1]:
                    review.issues.append(f'{label} {k} 前日持倉消失')
            if gaps != {k:(a,b) for k,a,b in result['discontinuities']}:
                review.issues.append(f'{label} 官方跨日餘額與重算清單不一致')
            actions = {k:e for (d,market,k),e in events.items() if (d,market)==(day,m)}
            # A later day with no new gaps can still cross the aggregate limit
            # if that market's debt falls or its maintenance rate increases.
            if not gaps and not actions and not any(totals[m]):
                continue
            daily = dict(date=day, market=m, count=len(gaps), cases=[])
            review.details.append(daily)
            lower, upper = totals[m]
            debt = result['debt_yi'] * 1e5
            rate = result['independent_rate']
            candidates = set()
            for code in sorted(gaps.keys() | actions.keys()):
                event = actions.get(code)
                case = dict(code=code, event=bool(event))
                daily['cases'].append(case)
                if code in gaps:
                    case.update(prior=gaps[code][0], opening=gaps[code][1])
                with review.checking(f'{label} {code}'):
                    reduction = None
                    if event:
                        detail = fetch_detail(event) if m == 'twse' else None
                        reduction = terms(event, detail)
                        case.update(ratio=reduction[0], cash=reduction[1])
                        # No row and an explicit zero are distinct. Neither is inferred
                        # from a missing file, an empty table or an unmatched security.
                        if code not in old and code not in new:
                            ensure(all(code not in rows for rows,_ in snapshots.values()),
                                   '本批其他日期有融資列，不能視為全程未列')
                            case['state'] = '全期未列'
                            review.notes.append(f'{label} {code} 減資：本批含前日均未列融資持倉')
                            continue
                    ensure(code in old and code in new and old[code][0] == new[code][0] == m,
                           '前後兩日市場或名單不一致')
                    if event and not old[code][1][-1] and not any(new[code][1]):
                        case['state'] = '零持倉'
                        review.notes.append(f'{label} {code} 減資：前後均零持倉')
                        continue
                    ensure(code in before and code in after, '缺少持倉或成本')
                    if event:
                        ensure(code not in result['carried_codes'], '恢復交易日無有效收盤價')
                    prior = before[code]
                    factor = split_pairs.get((day,m,code))
                    if factor is not None:
                        ensure(code not in result['carried_codes'], '拆股核對日無有效收盤價')
                        # Normalize only the hypothetical old position. Keep
                        # the reported raw pair and both official rows intact.
                        prior = dict(prior, MarginPurchaseTodayBalance=gaps[code][0]*factor,
                                     average_cost=prior['average_cost']/factor)
                    facts, lo, hi = scenario(prior,after[code],reduction)
                    if factor is not None:
                        facts.update(factor=factor, normalized_prior=facts.pop('prior'))
                        review.notes.append(f'{label} {code} 原餘額 {gaps[code][0]} 張，'
                                            f'同單位差異 {facts["change"]:+} 張，僅核准本筆')
                    case.update(facts, impact_pp=stress(rate,debt,lo,hi))
                    lower += lo
                    upper += hi
                    if event:
                        review.notes.append(f'{label} {code} 減資：{facts["prior"]}→{facts["opening"]} 張，'
                                            f'換股推算差 {facts["residual"]:+.2f} 張，情境影響 {case["impact_pp"]:.6f} 點')
                    if code in gaps and abs(gaps[code][1]-gaps[code][0]) > 10:
                        candidates.add((day,m,code,*gaps[code]))
            # Bound both directions separately, including small gaps and earlier
            # days in this batch. Opposing quantities cannot cancel one another.
            totals[m] = [lower,upper]
            with review.checking(label):
                impact = stress(rate,debt,lower,upper)
                daily.update(low_debt=lower,high_debt=upper,impact_pp=impact)
                ensure(impact < LIMIT_PP, f'累積情境影響 {impact:.6f} 個百分點，達到 0.01 門檻')
                allowed.update(candidates)
                if gaps:
                    large = sum(abs(a-b)>10 for a,b in gaps.values())
                    review.notes.append(f'{label} 跨日差異 {len(gaps)} 筆，逾 10 張 {large} 筆；'
                                        f'累積情境影響 {impact:.6f} 個百分點')
    return allowed
