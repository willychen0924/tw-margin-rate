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
      valuationSeries:['pe','cape'],node:shape});
    const api = vm.runInContext(dateHelpers +
      source.slice(source.indexOf('  const xFor ='),source.indexOf('  const indexFor =')) +
      source.slice(source.indexOf('  const fmtMultiple ='),source.indexOf('  function updateDetail')) +
      '\n({drawValuations,inspectValuations,xFor})',ctx);
    for (const market of ['twse','tpex']) {
      const c = {market,config:{index:market==='twse'?'ti':'oi'},seriesVisibility:{pe:true,cape:true}};
      for (const key of ['pePath','capePath','peDot','capeDot','peValue','capeValue']) c[key]=shape();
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
      assert.equal(c.peValue.textContent,market==='twse'?'24.92倍':'21.00倍');
      assert.equal(c.peDot.cx,api.xFor(1,5));
      api.inspectValuations(c,4);
      assert.equal(c.capeDot.cx,api.xFor(3,5));
      const capePath = c.capePath.d;
      assert.equal(c.peValue.textContent,market==='twse'?'20.03倍':'18.06倍');
      assert.equal(c.capeValue.textContent,market==='twse'?'39.76倍':'35.46倍');
      c.seriesVisibility.pe=false;
      api.drawValuations(c,days);
      assert.equal(c.pePath.style.display,'none');
      assert.equal(c.capePath.style.display,'');
      c.seriesVisibility.cape=false;
      api.drawValuations(c,days);
      assert.equal(c.month.enabled,false);
      c.seriesVisibility.cape=true;
      api.drawValuations(c,days);
      assert.equal(c.capePath.d,capePath);
      assert.equal(c.month.enabled,true);
      api.drawValuations(c,days.slice(2,3));
      api.inspectValuations(c,0);
      assert.equal(c.capePath.d,'');
      assert.equal(c.capeDot.style.display,'none');
      assert.equal(c.peValue.textContent,market==='twse'?'24.92倍':'21.00倍');
      api.drawValuations(c,days.slice(3));
      api.inspectValuations(c,1);
      assert.equal(c.capeDot.cx,bounds.left);
      assert.equal(c.capeDot.style.display,'');
      assert.match(c.capePath.d,/^M[0-9.]+,[0-9.]+$/);
    }
  }
});

test('month-end dates and closes only appear in the tooltip and use the correct day', () => {
  const template = fs.readFileSync(path.join(__dirname, '../web/chart.html'), 'utf8');
  assert.doesNotMatch(template, /月底估值|data-role="month-(label|date|index)"/);
  const data = [
    {d:'2026-11-27',ti:40500,oi:301},
    {d:'2026-11-30',ti:41119.55,oi:303.09},
    {d:'2026-12-21',ti:39521,oi:304.8},
  ];
  const monthly = [{d:'2026-11-30',twse:[20.03,39.76],tpex:[18.06,35.46]}];
  const section = (start,end) => source.slice(source.indexOf(start), source.indexOf(end, source.indexOf(start)));
  const rect = { getBoundingClientRect:()=>({left:0,top:0,width:760,height:300}) };
  for (const [market,label,close,today] of [['twse','加權','41,120','39,521'],['tpex','櫃買','303.1','304.8']]) {
    const chart = {market,svg:rect,plot:rect,shown:{rows:data},seriesVisibility:{pe:true,cape:true,index:true},
      tooltip:{...rect,style:{},setAttribute(){}}};
    const render = vm.runInNewContext(
      section('  const closeByDay =','  const charts =') + dateHelpers +
      section('  const xFor =','  const stepFor =') + section('  const fmtMultiple =','  function drawValuations') +
      'chart.config=configFor(chart.market);chart.month={series:monthsForDays(data,monthly),enabled:true};' +
      section('    const showInteraction =','    bindPointer(chart, showInteraction)') +
      '(i)=>{showInteraction(xFor(i,data.length));return chart.tooltip.innerHTML}',
      {chart,data,monthly,window:{innerWidth:1280,innerHeight:900},isNarrow:()=>false,inspectRow(){}});
    assert.doesNotMatch(render(0),/月底估值|本益比/);
    assert.ok(render(2).includes(label+'指數：'+today));
    assert.ok(render(2).includes('月底估值 2026/11/30　'+label+' '+close));
    assert.equal(render(1).split(close).length-1,1);
    chart.seriesVisibility.index=false;
    assert.ok(render(1).includes('月底估值 2026/11/30　'+label+' '+close));
    chart.seriesVisibility.pe=false;
    assert.ok(render(2).includes('席勒本益比：'));
    assert.doesNotMatch(render(2),/<br>本益比：/);
    chart.month.enabled=false;
    chart.seriesVisibility.cape=false;
    assert.doesNotMatch(render(2),/月底估值|本益比/);
  }
});

const cardHelpers = vm.runInNewContext(source.slice(source.indexOf('  const roundedChange ='), source.indexOf('  const node =')) + '({roundedChange, historyPosition})');
test('index change rounds half up in exact hundredths', () => {
  const { roundedChange } = cardHelpers;
  const cents = value => Math.round(value * 100);
  for (const [market, digits] of [['twse', 0], ['tpex', 1]]) {
    const rows = history.markets[market];
    for (let i = 1; i < rows.length; i++) {
      const raw = cents(rows[i].index) - cents(rows[i - 1].index), unit = 10 ** (2 - digits);
      const whole = Math.trunc(Math.abs(raw) / unit) + (Math.abs(raw) % unit * 2 >= unit ? 1 : 0);
      assert.equal(Math.abs(roundedChange(rows[i].index, rows[i - 1].index, digits)), whole / 10 ** digits, rows[i].date);
    }
  }
  assert.equal(roundedChange(304.01, 304.80, 1), -0.8);
  assert.equal(roundedChange(300, 300, 1), 0);
});
test('history position excludes the same day and ties', () => {
  const { historyPosition } = cardHelpers;
  const plain = (...args) => ({ ...historyPosition(...args) });
  assert.deepEqual(plain([1, 2, 2, 2, 3, 4, 5, 6, 7, 8], 2), { word: '低', percent: 60 });
  assert.deepEqual(plain([1, 2, 3, 4, 5, 6, 7, 7, 7, 9], 7), { word: '高', percent: 60 });
});
test('history position rounds an exact 57.5% to 58% in either direction', () => {
  const values = history.markets.tpex
    .filter(row => row.date <= '2019-06-14')
    .map(row => row.maintenance);
  assert.equal(values.length, 480);
  assert.equal(values.filter(v => v > values.at(-1)).length, 276);
  const position = series => ({ ...cardHelpers.historyPosition(series, series.at(-1)) });
  assert.deepEqual(position(values), { word: '低', percent: 58 });
  assert.deepEqual(position(values.map(v => -v)), { word: '高', percent: 58 });
});
test('valuation axis and labels need a month-end inside the period', () => {
  const plan = vm.runInNewContext(source.slice(source.indexOf('  const axisPlan ='), source.indexOf('  function drawAxes(')) + 'axisPlan');
  const chart = size => ({ month: { indexByDate: { size } }, seriesVisibility: { maint: false, index: true, balance: false, ratio: false, pe: true, cape: true } });
  assert.equal(plan(chart(0)).left, null);
  assert.equal(plan(chart(0)).bothValuations, false);
  assert.equal(plan(chart(1)).left, 'pe');
  assert.match(source, /const lastMonth = chart\.month\.indexByDate\.size \?/);
});
