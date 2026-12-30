"""Offline regression: exact Dec 28 split, residuals and official scope fallback."""
import copy
import gzip
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'src')]
import cap_review as cap
import official_daily_audit as audit
import risk_review as risk
from tw_margin_rate.corporate_actions import load_stock_splits
from tw_margin_rate.revisions import json_bytes

SEED, FIRST, LAST = '2026-12-24', '2026-12-28', '2026-12-29'


class SplitReviewTests(unittest.TestCase):
    def setUp(self):
        self.snapshots = {}
        for d, qty, close, cost in [
            (SEED, (1254,0,0,0,1254), 531, 483.0467111652),
            (FIRST, (4950,49,282,56,4661), 119.5, 120.7484140685),
            (LAST, (4727,277,283,0,4721), 124.5, 120.9685346580),
        ]:
            row = dict(close=close, average_cost=cost, MarginPurchaseYesterdayBalance=qty[0],
                       MarginPurchaseTodayBalance=qty[4])
            self.snapshots[d] = ({'6870':('tpex',qty)}, {'6870':row})
        self.report = dict(split_factors={FIRST:{'6870':4}, LAST:{}}, days=[])
        for d, a, b in [(FIRST,1254,4950), (LAST,4661,4727)]:
            for m in ('twse','tpex'):
                self.report['days'].append(dict(date=d,market=m,independent_rate=145,
                    debt_yi=1415,carried_codes=[],discontinuities=[['6870',a,b]] if m=='tpex' else []))

    def assess(self, seed=SEED, days=(FIRST,LAST)):
        review = risk.Review()
        with patch.object(risk,'evidence_day',side_effect=lambda out,stock,d:self.snapshots[d]):
            allowed = risk.assess_positions(review,None,None,seed,list(days),[],self.report,None)
        return review,allowed

    def test_independent_conversion_once_and_never_before_split(self):
        events = load_stock_splits(risk.REFERENCE/'verified-stock-splits.json')
        costs, prices = {'6870':480.,'2330':500.}, {'6870':531.}
        for prev,d,factors in [('2026-12-23',SEED,{}),(SEED,FIRST,{'6870':4}),(FIRST,LAST,{})]:
            self.assertEqual(audit.convert_prior_units(prev,d,events,costs,prices),factors)
        self.assertEqual(costs,{'6870':120.,'2330':500.})
        self.assertEqual(prices,{'6870':132.75})

    def test_two_residuals_remain_separate_and_use_new_units(self):
        r,allowed = self.assess()
        self.assertEqual(r.issues,[])
        self.assertEqual(allowed,{(FIRST,'tpex','6870',1254,4950),(LAST,'tpex','6870',4661,4727)})
        self.assertEqual([d['cases'][0]['change'] for d in r.details],[-66,66])
        self.assertEqual(r.details[0]['cases'][0]['normalized_prior'],5016)
        self.assertGreater(r.details[-1]['high_debt'],0)
        self.assertLess(r.details[-1]['low_debt'],0)
        self.assertLess(r.details[-1]['impact_pp'],.01)
        self.assertEqual(self.snapshots[SEED][1]['6870']['MarginPurchaseTodayBalance'],1254)

    def test_repeat_last_day_has_no_second_conversion(self):
        r,allowed = self.assess(FIRST,(LAST,))
        self.assertEqual(r.issues,[])
        self.assertEqual(allowed,{(LAST,'tpex','6870',4661,4727)})
        self.assertEqual(r.details[0]['cases'][0]['factor'],1)

    def test_changed_rows_close_factor_or_missing_position_stop(self):
        for part in ('flows','close','factor','position'):
            with self.subTest(part=part):
                self.setUp()
                if part=='flows':
                    self.snapshots[FIRST][0]['6870']=('tpex',(4950,50,283,56,4661))
                elif part=='close':
                    self.snapshots[SEED][1]['6870']['close']=530
                elif part=='factor':
                    self.report['split_factors'][FIRST]['6870']=3
                else:
                    self.snapshots[LAST][1].clear()
                self.assertTrue(self.assess()[0].issues)

    def test_approved_pair_still_subject_to_aggregate_limit(self):
        for row in self.report['days']:
            row['debt_yi']=100
        r,allowed=self.assess()
        self.assertFalse(allowed)
        self.assertTrue(any('0.01' in issue for issue in r.issues))


class OfficialScopeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        cache=patch.object(cap,'CACHE',self.root)
        cache.start()
        self.addCleanup(cache.stop)
        self.codes=[str(i) for i in range(1100,2100)]
        self.payload={'date':'20261224','stat':'OK','tables':[{
            'title':'115年12月24日 每日收盤行情','fields':['證券代號','證券名稱','收盤價'],
            'data':[[k,'股票','10'] for k in self.codes]}]}
        folder=self.root/'TWSEMIINDEX'
        folder.mkdir()
        (folder/f'{SEED}.json.gz').write_bytes(gzip.compress(json_bytes({'date':SEED,'codes':self.codes})))

    def test_scope_matches_live_and_cached_or_stops(self):
        self.assertEqual(cap.verified_scope(SEED,self.payload),set(self.codes))
        for issue in ('date','duplicate','missing','bad_field','count','changed'):
            p=copy.deepcopy(self.payload)
            t=p['tables'][0]
            if issue=='date': p['date']='20261225'
            if issue=='duplicate': t['data'].append(t['data'][0])
            if issue=='missing': t['data'].pop()
            if issue=='bad_field': t['fields'][2]='漲跌'
            if issue=='count': t['totalCount']=999
            if issue=='changed': t['data'][0][0]='3000'
            with self.subTest(issue=issue), self.assertRaises(RuntimeError):
                cap.verified_scope(SEED,p)

    def write_version(self, price, *, replace=False):
        query=dict(dataset='TaiwanStockMarketValue',start_date=SEED,end_date='2026-12-25')
        key=hashlib.sha256(json.dumps(query,sort_keys=True).encode()).hexdigest()[:12]
        name=f'{SEED}_2026-12-25_market_{key}.json'
        rows=[dict(date=SEED,stock_id=k,market_value=100000000) for k in self.codes]
        rows[0]['market_value']=price
        if replace:
            rows[-1]['stock_id']='8000'
        raw=json_bytes(dict(query=query,data=rows))
        live=self.root/query['dataset']/(name+'.gz')
        archive=self.root/'versions'/query['dataset']/name/(hashlib.sha256(raw).hexdigest()+'.json.gz')
        for path in (live,archive):
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(gzip.compress(raw))
        return archive

    def test_require_both_totals_and_every_official_code(self):
        self.write_version(100000000)
        latest=self.write_version(101000000)
        with patch.object(cap.caps,'load_market_snapshots',return_value=({SEED:{}},set())):
            def read(total=1000.01,prior=1000.0):
                return cap.versions(SEED,self.root,total,prior,official_scope=lambda d:set(self.codes))
            a,b,_,_=read()
            self.assertEqual(b['1100']-a['1100'],1000000)
            with self.assertRaises(risk.ReviewError): read(total=1000.02)
            with self.assertRaises(ValueError): read(prior=999.99)
            latest.write_bytes(gzip.compress(b'{}'))
            with self.assertRaises(risk.ReviewError): read()
            self.write_version(101000000,replace=True)
            with self.assertRaisesRegex(risk.ReviewError,'未完整涵蓋'): read(total=999.01)
            incomplete=self.root/'raw/stock_info/2026'/f'{SEED}.parquet'
            incomplete.parent.mkdir(parents=True)
            incomplete.touch()
            with self.assertRaisesRegex(risk.ReviewError,'存在但不完整'): read()

    def test_exact_snapshot_never_calls_fallback(self):
        self.write_version(100000000)
        maps={SEED:dict.fromkeys(self.codes,'twse')}
        with patch.object(cap.caps,'load_market_snapshots',return_value=(maps,{SEED})):
            values=cap.versions(SEED,self.root,1000.,official_scope=lambda d:self.fail(d))
        self.assertEqual(set(values),set(self.codes))

    def test_missing_snapshot_even_without_revision_requires_reproduction(self):
        self.write_version(100000000)
        prior=dict(date='2026-12-23',market_cap=999.)
        point=dict(date=SEED,market_cap=1000.,matched_count=1000)
        meta=dict(end=prior['date'],complete=True,validation_passed=True)
        for name,rows in [('previous-history',[prior]),('history',[prior,point]),
                          ('refreshed-market-cap-history',[prior,point])]:
            (self.root/f'{name}.json').write_bytes(json_bytes(dict(metadata=meta,markets={'twse':rows})))
        with patch.object(cap.caps,'load_market_snapshots',return_value=({SEED:{}},set())):
            def run():
                review=risk.Review()
                cap.assess_caps(review,self.root,self.root,[],[],None,lambda d:self.payload)
                return review
            r=run()
            self.assertEqual(r.issues,[])
            self.assertEqual(r.details[0]['count'],1000)
            self.write_version(101000000)
            self.assertIn('無法重現',run().issues[0])
