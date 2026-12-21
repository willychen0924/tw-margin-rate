"""Regression cases for the daily decision gate, not the portfolio model."""
import copy
from contextlib import ExitStack, nullcontext
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'src')]
import cap_review as cap
import risk_review as risk
import official_daily_audit as audit
import update_and_publish as runner


DAY = '2026-12-21'
SEED = '2026-12-18'
EVENT = {'market':'twse', 'row':['115/12/21','6141','柏承','26.75','33.69','37.05',
                                 '30.35','33.70','--','彌補虧損','6141  ,20261209']}
DETAIL = {'stat':'OK', 'fields':['股票代號：','股票名稱：','停止買賣日期：','每壹仟股換發新股票：',
          '每股退還股款：','原股每股配發現金股利：','減資並(有償)現金增資：','每股認購金額：',
          'a. 公開承銷：','b. 員工認購：','c. 原股東認購：','按股東持股比例每千股認購：'],
          'data':[['6141  ','柏承','115/12/10','793.97283000 股','0.000000 元/股','0 元/股',
                   '0 股','0 元/股','0 股','0 股','0 股','0 股']]}


def position(q, cost=10):
    return dict(MarginPurchaseYesterdayBalance=q, MarginPurchaseTodayBalance=q,
                MarginPurchaseSell=0, MarginPurchaseCashRepayment=0, close=26.75,
                average_cost=cost)


class RiskTests(unittest.TestCase):
    def test_blocked_candidate_still_runs_other_checks_but_cannot_install(self):
        import update_margin_rate
        from datetime import date
        with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
            folder=Path(tmp)
            for path in runner.CANDIDATE_FILES:
                (folder/path).write_text('{}')
            (folder/'market-cap-revisions.json').write_text('{"changes":[]}')
            row=dict(date=DAY,maintenance=150,index=300,financed_amount=1200,margin_market_cap_ratio=1.2)
            data=dict(metadata=dict(end=DAY),markets={m:[row] for m in ('twse','tpex')})
            (folder/'history.json').write_text(json.dumps(data))
            (folder/'previous-history.json').write_text(json.dumps(dict(metadata=dict(end=SEED))))
            root=folder/'project'
            for name in runner.OUTPUTS+['config/project.json']:
                path=root/name
                path.parent.mkdir(exist_ok=True,parents=True)
                path.write_text('{}')
            (root/runner.OUTPUTS[0]).write_text((folder/'previous-history.json').read_text())
            (root/'data/reference/market-cap-revisions.json').write_text('{"changes":[{"date":"old"}]}')
            (root/'config/project.json').write_text('{"market_cap_starts":{"twse":"2017-07-03","tpex":"2017-07-03"}}')
            stack.enter_context(patch.object(runner,'ROOT',root))
            def fake_git(cmd,*args):
                return {'remote':'git@github.com:willychen0924/tw-margin-rate.git','diff':'',
                        'status':'','rev-parse':'abc','ls-remote':'abc refs/heads/main'}[cmd]
            def day(now,calendar):
                return DAY if now.date() >= date.fromisoformat(DAY) else SEED
            stack.enter_context(patch.object(runner,'git',side_effect=fake_git))
            stack.enter_context(patch.object(runner,'expected_day',side_effect=day))
            stack.enter_context(patch.object(update_margin_rate,'main',return_value=folder))
            for name in ('load_calendars','check_archive','input_signature'):
                stack.enter_context(patch.object(runner,name,return_value={}))
            stack.enter_context(patch.object(runner.subprocess,'run',return_value=runner.subprocess.CompletedProcess([],0,stdout='')))
            stack.enter_context(patch.object(runner,'preview',return_value=nullcontext('preview')))
            install=stack.enter_context(patch.object(runner,'install_outputs'))
            stack.enter_context(patch.object(runner,'audit',side_effect=risk.ReviewError('官方不符')))
            browser=stack.enter_context(patch('browser_acceptance.verify',side_effect=AssertionError()))
            state=dict(status='執行中',stage='啟動',started_at=DAY)
            with self.assertRaisesRegex(RuntimeError,'共 3 項'):
                runner.execute(folder,state)
            browser.assert_called_once()
            install.assert_not_called()
            self.assertEqual(state['review']['level'],'停止')
            self.assertFalse(state.get('push_attempted'))

    def test_bad_official_input_still_blocks_a_cleared_gap(self):
        rows=[dict(date=DAY, market=m, missing_local=[], margin_mismatches=[], valid_close_mismatches=[],
                   identity_errors=[], cost_mismatches=[], universe_diff={}, same_balance=True,
                   same_rounded_rate=True,same_money=True,ratio_arithmetic_correct=True,
                   official_index=1,published_index=1,discontinuities=[]) for m in ('twse','tpex')]
        rows[0]['discontinuities']=[['1714',15823,15974]]
        rows[0]['margin_mismatches']=['1714']
        rows[1]['same_money']=False
        review=risk.Review()
        with patch.object(audit,'DAYS',[DAY]):
            audit.validate_report(dict(days=rows),review=review,allowed={(DAY,'twse','1714',15823,15974)})
        self.assertEqual(len(review.issues),2)
        self.assertIn('margin_mismatches',review.issues[0])
        self.assertIn('same_money',review.issues[1])

    def test_real_twse_terms_and_small_effect(self):
        terms = risk.terms(EVENT,DETAIL)
        self.assertAlmostEqual(terms[0],.79397283)
        facts,lo,hi = risk.scenario(position(27,14.1021973194),position(18),terms)
        self.assertAlmostEqual(facts['residual'],-3.43726641)
        self.assertLess(risk.stress(151.26, 423000000,lo,hi),.00003)

    def test_wrong_identity_rate_or_compound_action_is_red(self):
        for i,value in [(0,'6108'),(1,'競國'),(2,'115/12/21'),(3,'700 股'),
                        (4,'3 元/股'),(5,'1 元/股'),(6,'12 股'),(9,'2 股')]:
            detail = copy.deepcopy(DETAIL)
            detail['data'][0][i] = value
            with self.subTest(i=i), self.assertRaises(risk.ReviewError):
                risk.terms(EVENT,detail)

    def test_tpex_terms_and_unsupported_cash_issue(self):
        event = {'market':'tpex','row':['4207','環泰','1151029','0.95000000','0.50000000',
                                      '現金減資','1151109','不適用','不適用','19.74']}
        self.assertEqual(risk.terms(event,None),(.95,.5,19.74))
        event['row'][7]='0.01'
        with self.assertRaises(risk.ReviewError): risk.terms(event,None)

    def test_aggregate_and_relative_limits_are_independent(self):
        risk.scenario(position(1000),position(1020))
        with self.assertRaises(risk.ReviewError): risk.scenario(position(1000),position(1021))
        with self.assertRaises(risk.ReviewError): risk.scenario(position(0),position(9))
        with self.assertRaises(risk.ReviewError): risk.scenario(position(27),position(10),risk.terms(EVENT,DETAIL))
        with self.assertRaises(risk.ReviewError): risk.stress(150,100,-100,1)
        with self.assertRaises(risk.ReviewError): risk.stress(150,float('nan'),0,1)
        self.assertAlmostEqual(risk.stress(150,14999,0,1),.01)

    def classify(self, pairs, debt=4200, events=(), detail=DETAIL):
        def snapshot(day):
            qty={k:pair[int(day==DAY)] for k,pair in pairs.items()}
            return ({k:('twse',(q,0,0,0,q)) for k,q in qty.items()},
                    {k:position(q) for k,q in qty.items()})
        rows=[dict(date=DAY,market=m,independent_rate=150,debt_yi=debt,carried_codes=[],
                   discontinuities=[[k,a,b] for k,(a,b) in pairs.items() if a!=b] if m=='twse' else [])
              for m in ('twse','tpex')]
        review=risk.Review()
        with patch.object(risk,'evidence_day',side_effect=lambda o,s,d:snapshot(d)):
            allowed=risk.assess_positions(review,None,None,SEED,[DAY],events,{'days':rows},lambda e:detail)
        return review,allowed

    def test_exact_large_pair_and_multiple_failures_in_one_pass(self):
        review,allowed=self.classify({'1714':(15823,15974)})
        self.assertFalse(review.issues)
        self.assertEqual(allowed,{(DAY,'twse','1714',15823,15974)})
        review,_=self.classify({'1714':(1000,1300),'6141':(27,18)},events=[EVENT],detail={})
        self.assertEqual(len(review.issues),2)
        self.assertIn('1714',review.issues[0])
        self.assertIn('6141',review.issues[1])

    def test_small_and_large_gaps_combine_without_netting(self):
        # One 12-lot change is below 0.01; a second 5-lot change pushes it over.
        # An offsetting 12-lot reduction must not mask that increase.
        pairs={'1111':(1000,1012)}
        self.assertFalse(self.classify(pairs,debt=12)[0].issues)
        pairs.update({'1112':(1000,1005),'1113':(1000,988)})
        review,allowed=self.classify(pairs,debt=12)
        self.assertFalse(allowed)
        self.assertIn('累積',review.issues[0])

    def test_cumulative_exposure_rechecked_even_on_quiet_days(self):
        later='2026-12-22'
        def snapshot(out,stock,day):
            q=1000 if day==SEED else 1012
            return ({'1111':('twse',(q,0,0,0,q))}, {'1111':position(q)})
        rows=[dict(date=d,market=m,independent_rate=150,debt_yi=12 if d==DAY else 10,
                   discontinuities=[['1111',1000,1012]] if (d,m)==(DAY,'twse') else [])
              for d in (DAY,later) for m in ('twse','tpex')]
        review=risk.Review()
        with patch.object(risk,'evidence_day',side_effect=snapshot):
            risk.assess_positions(review,None,None,SEED,[DAY,later],[],{'days':rows},None)
        self.assertEqual(len(review.issues),1)
        self.assertIn(later,review.issues[0])
        self.assertLess(review.details[0]['impact_pp'],.01)
        self.assertGreater(review.details[1]['impact_pp'],.01)

    def test_absent_and_zero_are_not_interchangeable(self):
        for pairs,label in [({},'未列'),({'6141':(0,0)},'零持倉')]:
            review,_=self.classify(pairs,events=[EVENT])
            self.assertFalse(review.issues)
            self.assertIn(label,review.notes[0])
        review,_=self.classify({'6141':(27,0)},events=[EVENT])
        self.assertTrue(review.issues)

    def test_red_report_includes_all_reasons_without_raw_exceptions(self):
        review=risk.Review()
        with review.checking('官方資料'):
            raise ValueError('must-not-log')
        with review.checking('資料比對'):
            risk.ensure(False,'欄位不符')
        with tempfile.TemporaryDirectory() as tmp:
            state=dict(started_at=DAY,stage='本機網站驗收',status='已停止')
            with self.assertRaisesRegex(RuntimeError,'共 2 項'): review.finish(Path(tmp),state)
            runner.write_report(Path(tmp),state)
            text=(Path(tmp)/'報告.txt').read_text()
            self.assertIn('官方資料',text)
            self.assertIn('欄位不符',text)
            self.assertNotIn('must-not-log',text)


class CapTests(unittest.TestCase):
    def setUp(self):
        self.item=dict(date=DAY,market='twse',accepted=1000000.,observed=1000100.,
                       difference=100.,status='pending_verification')
        self.base=dict(date=DAY,market_cap=1000000.,financed_amount=4100.)
        self.refreshed=dict(date=DAY,market_cap=1000100.)

    def check(self, changes, **updates):
        a={k:1000*10**8 for k in changes}
        b={k:a[k]+v*10**8 for k,v in changes.items()}
        with patch.object(cap,'versions',return_value=(a,b,'a','b')):
            return cap.check_revision(dict(self.item,**updates),self.base,self.refreshed,None)

    def test_small_traceable_observation_only(self):
        self.assertEqual(self.check({'1111':100})['gross_yi'],100.)
        for change in [dict(market='tpex'),dict(status='accepted'),dict(difference=99.99),
                       dict(observed=1000001),dict(accepted=999999),dict(extra=True)]:
            with self.assertRaises(risk.ReviewError): self.check({'1111':100},**change)
        self.base['financed_amount']=4149.5
        with self.assertRaises(risk.ReviewError): self.check({'1111':100})

    def test_absolute_exposure_cannot_net_to_small_delta(self):
        with self.assertRaisesRegex(risk.ReviewError,'絕對差'):
            self.check({'1111':300,'2222':-200})

    def test_changed_or_lost_finding_is_never_replaced(self):
        for new in [[],[dict(self.item,difference=12)]]:
            with self.assertRaises(risk.ReviewError):
                cap.assess_caps(risk.Review(),None,None,[self.item],new,None)

    def test_new_day_incomplete_or_inconsistent_shares_stop(self):
        day='2026-12-22'
        row=dict(self.base,date=day)
        data={'metadata':{'end':DAY,'complete':True,'validation_passed':True},
              'markets':{'twse':[self.base]}}
        shares=dict(stat='OK',date='20261222',fields=['證券代號','','','發行股數'],
                    data=[['1111','','','100000000']]+[['9999']]*1000,total=1001)
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            for name,rows in [('previous-history',[self.base]),('history',[self.base,row]),
                              ('refreshed-market-cap-history',[self.refreshed,row])]:
                (folder/(name+'.json')).write_text(json.dumps(dict(data,markets={'twse':rows})))
            with patch.object(cap,'check_revision',return_value={'changes_twd':{'1111':1}}), \
                 patch.object(cap,'versions',return_value={'1111':10**11}), \
                 patch.object(cap.caps,'load_close_prices',return_value={'1111':1000}):
                for payload,ok in [(shares,True),(dict(shares,date='20261221'),False),
                                   (dict(shares,data=[['9999']]*1001),False),
                                   (dict(shares,data=[['1111','','','1000']]+[['9999']]*1000),False)]:
                    review=risk.Review()
                    cap.assess_caps(review,folder,None,[],[self.item],lambda d:payload)
                    self.assertEqual(not review.issues,ok)
            self.assertEqual(json.loads((folder/'history.json').read_text())['markets']['twse'][0],self.base)
