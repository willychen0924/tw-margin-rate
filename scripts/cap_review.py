"""Audit only new observations. The retained cap is always the published one."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import gzip
import hashlib
import json
from pathlib import Path

import fetch_market_cap_history as caps
from risk_review import START, ensure
from tw_margin_rate.revisions import json_bytes, rows_by_date
from tw_margin_rate.publication_reviews import reviewed

CACHE = Path(__file__).resolve().parents[1]/'data/cache'
MAX_GROSS = .0005  # 0.05% of published market value, without netting.


def display(money, cap):
    return Decimal(str(round(money/cap*100, 4))).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)


def verified_scope(day, payload):
    """The fresh TWSE list must match the separately saved scope for that date."""
    codes = caps.parse_twse_mi_index_codes(payload, day)
    table, = [t for t in payload['tables'] if '每日收盤行情' in str(t.get('title',''))
              and '證券代號' in (t.get('fields') or [])]
    fields, rows = table['fields'], table['data']
    ensure(fields[:2]==['證券代號','證券名稱'] and '收盤價' in fields
           and all(len(r)==len(fields) and r[0].strip() for r in rows)
           and len({r[0].strip() for r in rows})==len(rows)
           and int(table.get('totalCount',len(rows)))==len(rows), '證交所上市名單欄位、筆數或代號異常')
    cached = json.loads(gzip.decompress((CACHE/'TWSEMIINDEX'/f'{day}.json.gz').read_bytes()))
    ensure(cached['date']==day and len(cached['codes'])==len(codes)
           and set(cached['codes'])==codes, '證交所即時及已存上市名單不同')
    return codes


def versions(day, stock, current, prior=None, *, official_scope=None):
    """Reproduce both TWSE sums from immutable, content-addressed FinMind rows."""
    end = (date.fromisoformat(day)+timedelta(days=1)).isoformat()
    query = dict(dataset='TaiwanStockMarketValue',start_date=day,end_date=end)
    key = hashlib.sha256(json.dumps(query,sort_keys=True).encode()).hexdigest()[:12]
    name = f'{day}_{end}_market_{key}.json'
    archive = CACHE/'versions'/query['dataset']/name
    latest = json.loads(gzip.decompress((CACHE/query['dataset']/(name+'.gz')).read_bytes()))
    digest = hashlib.sha256(json_bytes(latest)).hexdigest()
    maps, exact = caps.load_market_snapshots(stock,[day])
    mapping = maps[day]
    required = None
    if day not in exact:
        snapshot = stock/f'raw/stock_info/{day[:4]}/{day}.parquet'
        ensure(not snapshot.exists() and not snapshot.is_symlink(), '同日主檔存在但不完整，不能使用備援')
        ensure(official_scope is not None, '缺同日完整股票主檔與官方名單')
        required = official_scope(day)
        mapping = dict.fromkeys(required, 'twse')

    def parse(path):
        raw = gzip.decompress(path.read_bytes())
        ensure(hashlib.sha256(raw).hexdigest()+'.json.gz' == path.name, '市值快照雜湊不符')
        envelope = json.loads(raw)
        ensure(envelope['query'] == query, '市值快照日期或來源不符')
        rows = envelope['data']
        amount, count, _, _ = caps.parse_finmind_twse_rows(rows,day,mapping,exact_market_snapshot=True)
        values = {r['stock_id']:r['market_value'] for r in rows if
                  caps.is_stock_code(r['stock_id']) and mapping.get(r['stock_id']) == 'twse'
                  and r['market_value'] is not None}
        ensure(len(values) == count and all(v >= 0 for v in values.values()), '上市普通股範圍不完整')
        if required is not None:
            ensure(values.keys()==required, 'FinMind 未完整涵蓋證交所同日上市普通股')
        return amount, values

    amount, new = parse(archive/(digest+'.json.gz'))
    ensure(amount == current, '無法重現新抓市值')
    if prior is None:
        return new
    for path in sorted(archive.glob('*.json.gz')):
        old_amount, old = parse(path)
        if old_amount == prior:
            ensure(old.keys() == new.keys(), '市值股票名單改變')
            return old, new, path.name, digest+'.json.gz'
    raise ValueError('missing published source')


def check_revision(item, base, refreshed, stock, *, official_scope=None):
    d = item['date']
    old, new = base['market_cap'], refreshed['market_cap']
    ensure(item == dict(market='twse',date=d,accepted=old,observed=new,
                        difference=round(new-old,2),status='pending_verification')
           and old > 0 and new > 0 and new != old, '不是可核對的上市待查觀測')
    a,b,first,last = versions(d,stock,new,old,official_scope=official_scope)
    delta = {k:b[k]-a[k] for k in sorted(a) if a[k] != b[k]}
    ensure(all(a[k] > 0 and b[k] > 0 for k in delta), '修訂涉及零市值')
    gross = sum(abs(v) for v in delta.values())/1e8
    ensure(0 < gross < old*MAX_GROSS, f'逐股絕對差合計 {gross:.2f} 億，非小額修訂')
    ensure(display(base['financed_amount'],old) == display(base['financed_amount'],new),
           '歷史市值比顯示會改變')
    return dict(date=d, before=first, after=last, changes_twd=delta, gross_yi=gross)


def assess_caps(review, candidate, stock, old, new, fetch_shares, fetch_scope=None):
    ensure(all(r in new for r in old), '既有市值觀測消失或改變')
    ensure(len({(r['market'],r['date']) for r in new}) == len(new), '重複市值觀測')
    previous = json.loads((candidate/'previous-history.json').read_text())
    current = json.loads((candidate/'history.json').read_text())
    raw = json.loads((candidate/'refreshed-market-cap-history.json').read_text())
    ensure(raw['metadata']['complete'] and raw['metadata']['validation_passed'], '市值驗證未通過')
    base = rows_by_date(previous['markets']['twse'])
    observed = rows_by_date(raw['markets']['twse'])
    retained = rows_by_date(current['markets']['twse'])
    def official_scope(day):
        ensure(fetch_scope is not None, '未提供證交所同日上市名單')
        payload = fetch_scope(day)
        codes = verified_scope(day, payload)
        ensure(observed[day]['matched_count']==len(codes), '官方上市普通股數和重抓市值筆數不同')
        review.details.append(dict(date=day, source='TWSE MI_INDEX', count=len(codes),
                                   sha256=hashlib.sha256(json_bytes(payload)).hexdigest()))
        review.notes.append(f'{day} 缺同日主檔，核對證交所當日上市普通股 {len(codes)} 檔')
        return codes

    affected = set()
    for item in new:
        if item in old or reviewed('market_cap_observations',item):
            continue
        d = item['date']
        with review.checking(f'{d} {item["market"]} 市值差異 {item["difference"]} 億'):
            ensure(d >= START and item['market']=='twse' and base[d] == retained[d],
                   '非新上市觀測或已發布資料變更')
            evidence = check_revision(item,base[d],observed[d],stock,official_scope=official_scope)
            review.details.append(evidence)
            affected.update(evidence['changes_twd'])
            review.notes.append(f'{d} 上市市值差異 {item["difference"]} 億，保留原值，僅登記待查')
    # A missing same-day snapshot still needs a complete reproduction when
    # no historical revision was observed in this batch.
    additions = [day for day in retained if day > previous['metadata']['end']]
    if additions and not affected:
        _, exact = caps.load_market_snapshots(stock,additions)
        for day in additions:
            if day not in exact:
                with review.checking(f'{day} 新增市值官方名單核對'):
                    versions(day,stock,retained[day]['market_cap'],official_scope=official_scope)
        return
    # On every newly added day, stress the union of affected stocks against
    # TWSE shares. Missing quotes or a material basis difference require review.
    for day in additions:
        row = retained[day]
        with review.checking(f'{day} 市值修訂延伸核對'):
            values = versions(day,stock,row['market_cap'],official_scope=official_scope)
            prices = caps.load_close_prices(stock,day)
            payload = fetch_shares(day)
            ensure(payload['stat']=='OK' and payload['date']==day.replace('-','')
                   and payload['fields'][0]=='證券代號' and payload['fields'][3]=='發行股數'
                   and len(payload['data'])==int(payload['total']) > 1000, '證交所股數表不完整')
            shares = {r[0].strip():int(r[3].replace(',','')) for r in payload['data']
                      if r[0].strip() in affected}
            ensure(len(shares)==sum(r[0].strip() in affected for r in payload['data'])
                   and all(values.get(k,0)>0 and shares.get(k,0)>0 and prices.get(k,0)>0 for k in affected),
                   '缺漏或重複的股數、股價或市值')
            bound = sum(abs(prices[k]*shares[k]-values[k]) for k in affected)/1e8
            cap = row['market_cap']
            review.details.append(dict(date=day, affected=len(affected), exposure_yi=bound))
            ensure(bound < cap*MAX_GROSS and
                   display(row['financed_amount'],cap-bound)==display(row['financed_amount'],cap+bound),
                   '股數口徑可能影響新增日期市值比')
