// Calendar-axis tests use the same helpers as the standalone website.
// Run with: node --test tests/chart_logic.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../web/chart.js'), 'utf8');
const history = JSON.parse(fs.readFileSync(path.join(__dirname, '../data/processed/margin-maintenance-history.json'), 'utf8'));
const dates = history.markets.twse.map(row => ({ d: row.date }));
const dateHelpers = source.slice(source.indexOf('  const parseDate ='), source.indexOf('  const niceBounds ='));
function helpers(range) {
  const context = vm.createContext({ fixture: dates });
  return vm.runInContext(`const data = fixture; let range = ${JSON.stringify(range)};
    ${dateHelpers}
    ({subset, axisTicks})`, context);
}
test('3m has monthly labels, including both partial endpoint months', () => {
  const api = helpers('3m');
  const rows = api.subset();
  const expected = [...new Set(rows.map(row => row.d.slice(0, 7).replace('-', '/')))];
  assert.deepEqual(Array.from(api.axisTicks(rows), tick => tick.label), expected);
});
test('1y and 6m retain quarterly year/month ticks', () => {
  for (const range of ['1y', '6m']) {
    const api = helpers(range);
    for (const tick of api.axisTicks(api.subset())) assert.match(tick.label, /^\d{4}\/(01|04|07|10)$/);
  }
});
test('2y and 3y retain January / July ticks', () => {
  for (const range of ['2y', '3y']) {
    const api = helpers(range);
    for (const tick of api.axisTicks(api.subset())) assert.match(tick.label, /^\d{4}\/(01|07)$/);
  }
});
test('All and 5y have ordered unique yearly ticks', () => {
  for (const range of ['all', '5y']) {
    const api = helpers(range);
    const ticks = Array.from(api.axisTicks(api.subset()));
    assert.ok(ticks.length > 1);
    ticks.forEach(tick => assert.match(tick.label, /^\d{4}$/));
    for (let i = 1; i < ticks.length; i++) assert.ok(ticks[i].idx > ticks[i - 1].idx);
  }
});
test('YTD does not include the preceding year', () => {
  const api = helpers('ytd');
  assert.ok(api.subset().every(row => row.d.slice(0, 4) === dates.at(-1).d.slice(0, 4)));
});
test('daily inspection uses no later month and retain the prior month outside the viewport', () => {
  const map = vm.runInNewContext(dateHelpers + '\nmonthsForDays');
  const months = ['2026-10-30', '2026-11-30'].map(d => ({d}));
  const days = ['2026-10-29', '2026-10-30', '2026-11-27', '2026-11-30', '2026-12-21'].map(d => ({d}));
  assert.deepEqual(Array.from(map(days, months)), [null, months[0], months[0], months[1], months[1]]);
  assert.deepEqual(Array.from(map(days.slice(2), months)), [months[0], months[1], months[1]]);
  assert.deepEqual(Array.from(map(days, [])), days.map(() => null));
});
test('monthly lines join real closes within the shared daily chart on desktop and mobile', () => {
  for (const narrow of [false, true]) {
    const bounds = narrow ? {left:64, right:672, top:18, bottom:470} : {left:39, right:712, top:18, bottom:314};
    const monthly = [
      {d:'2026-10-30',twse:[24.92,42],tpex:[21,35]},
      {d:'2026-11-30',twse:[20.03,39.76],tpex:[18.06,35.46]},
    ];
    const days = ['2026-10-29','2026-10-30','2026-11-27','2026-11-30','2026-12-21'].map(d=>({d}));
    function shape() {
      return {style:{setProperty(){},getPropertyValue(){}}, setAttribute(k,v){this[k]=v;},
              replaceChildren(){},appendChild(){}};
    }
    const ctx = vm.createContext({monthly,bounds,isNarrow:()=>narrow,range:'all',
      valuationSeries:['pe','cape'],node:shape, closeByDay:new Map(days.map(row=>[row.d,{ti:123,oi:342}])),
      fmtIndex:(m,v)=>String(v)});
    const api = vm.runInContext(dateHelpers +
      source.slice(source.indexOf('  const xFor ='),source.indexOf('  const indexFor =')) +
      source.slice(source.indexOf('  const fmtMultiple ='),source.indexOf('  function updateDetail')) +
      '\n({drawValuations,inspectValuations,xFor})',ctx);
    for (const market of ['twse','tpex']) {
      const c = {market,config:{index:market==='twse'?'ti':'oi'},seriesVisibility:{pe:true,cape:true}};
      for (const key of ['monthLabel','monthDate','monthIndex',
                         'pePath','capePath','peDot','capeDot','peValue','capeValue']) c[key]=shape();
      api.drawValuations(c,days);
      for (const path of [c.pePath.d,c.capePath.d]) {
        assert.ok(path.startsWith('M'+api.xFor(1,5).toFixed(2)+','));
        assert.ok(path.includes('L'+api.xFor(3,5).toFixed(2)+','));
        assert.equal((path.match(/L/g)||[]).length,1);
        assert.doesNotMatch(path,/NaN|Infinity|H|V|C/);
      }
      api.inspectValuations(c,0);
      assert.equal(c.peValue.textContent,'—');
      api.inspectValuations(c,2);
      assert.equal(c.monthDate.textContent,'2026/10/30');
      assert.equal(c.peDot.cx,api.xFor(1,5));
      api.inspectValuations(c,4);
      assert.equal(c.capeDot.cx,api.xFor(3,5));
      const capePath = c.capePath.d;
      assert.equal(c.monthDate.textContent,'2026/11/30');
      assert.equal(c.capeValue.textContent,market==='twse'?'39.76倍':'35.46倍');
      c.seriesVisibility.pe=false;
      api.drawValuations(c,days);
      assert.equal(c.pePath.style.display,'none');
      assert.equal(c.capePath.style.display,'');
      c.seriesVisibility.cape=false;
      api.drawValuations(c,days);
      assert.equal(c.monthLabel.hidden,true);
      c.seriesVisibility.cape=true;
      api.drawValuations(c,days);
      assert.equal(c.capePath.d,capePath);
      assert.equal(c.monthLabel.hidden,false);
      api.drawValuations(c,days.slice(2,3));
      api.inspectValuations(c,0);
      assert.equal(c.capePath.d,'');
      assert.equal(c.capeDot.style.display,'none');
      assert.equal(c.monthDate.textContent,'2026/10/30');
      api.drawValuations(c,days.slice(3));
      api.inspectValuations(c,1);
      assert.equal(c.capeDot.cx,bounds.left);
      assert.equal(c.capeDot.style.display,'');
      assert.match(c.capePath.d,/^M[0-9.]+,[0-9.]+$/);
    }
  }
});
