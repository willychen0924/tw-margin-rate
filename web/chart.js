(() => {
  const root = document.getElementById('margin-maintenance-history');
  const data = [];
  const NS = 'http://www.w3.org/2000/svg';
  const monthly = [];
  const closeByDay = new Map(data.map(row => [row.d, row]));
  const valuationSeries = ['pe', 'cape'];
  // 座標單位就是實際像素；寬度由版面決定。
  const bounds = { left: 46, right: 616, top: 8, bottom: 288 };
  let chartHeight = 334;
  let range = '1y';
  let scaleMode = 'linear';
  const configFor = market => market === 'twse'
    ? { maint: 'tw', index: 'ti', balance: 'tb', ratio: 'tr', maintLabel: '融資維持率', indexLabel: '加權指數', ratioStart: '2017-07-03' }
    : { maint: 'ot', index: 'oi', balance: 'ob', ratio: 'or', maintLabel: '融資維持率', indexLabel: '櫃買指數', ratioStart: '2017-07-03' };
  const charts = Array.from(root.querySelectorAll('[data-chart]')).map(section => {
    const query = role => section.querySelector(`[data-role="${role}"]`);
    const market = section.dataset.chart;
    return {
      section,
      market,
      config: configFor(market),
      svg: query('svg'),
      grid: query('grid'),
      axes: query('axes'),
      alertLine: query('alert-line'),
      ends: query('ends'),
      low: query('low'),
      riskDays: query('risk-days'),
      maintPath: query('maint-path'),
      indexPath: query('index-path'),
      balancePath: query('balance-path'),
      ratioPath: query('ratio-path'),
      maintDot: query('maint-dot'),
      indexDot: query('index-dot'),
      balanceDot: query('balance-dot'),
      ratioDot: query('ratio-dot'),
      crosshair: query('crosshair'),
      hit: query('hit'),
      pePath: query('pe-path'),
      capePath: query('cape-path'),
      peDot: query('pe-dot'),
      capeDot: query('cape-dot'),
      peValue: query('pe-value'),
      capeValue: query('cape-value'),
      plot: query('plot'),
      tooltip: query('tooltip'),
      dateValue: query('date'),
      maintValue: query('maint-value'),
      indexValue: query('index-value'),
      balanceValue: query('balance-value'),
      ratioValue: query('ratio-value'),
      desc: section.querySelector('desc'),
      seriesVisibility: { maint: true, index: true, balance: true, ratio: true, pe: false, cape: false },
      shown: null,
    };
  });
  const isNarrow = () => root.getBoundingClientRect().width <= 700;
  function updateChartGeometry() {
    const narrow = isNarrow();
    const width = Math.max(240, Math.round(charts[0].plot.getBoundingClientRect().width) || 760);
    bounds.left = narrow ? 32 : 46;
    // 手機不標右側刻度，數值看上方六格，寬度全部留給圖。
    bounds.right = width - (narrow ? 8 : 144);
    bounds.top = 8;
    bounds.bottom = bounds.top + (narrow ? 230 : 280);
    // 手機日期一行，刻度名稱另起一行。
    chartHeight = bounds.bottom + (narrow ? 58 : 44);
    charts.forEach(chart => {
      if (chart.tooltip.parentElement !== root) root.appendChild(chart.tooltip);
      chart.viewWidth = width;
      chart.svg.setAttribute('viewBox', `0 0 ${width} ${chartHeight}`);
      chart.svg.style.setProperty('--mmc-axis-font', narrow ? '12px' : '13px');
      chart.hit.setAttribute('x', bounds.left);
      chart.hit.setAttribute('width', bounds.right - bounds.left);
      chart.hit.setAttribute('y', bounds.top);
      chart.hit.setAttribute('height', bounds.bottom - bounds.top);
    });
  }
  const parseDate = value => new Date(`${value}T00:00:00`);
  const displayDate = value => {
    const date = parseDate(value);
    const weekday = ['日', '一', '二', '三', '四', '五', '六'][date.getDay()];
    return `${date.getFullYear()}/${date.getMonth() + 1}/${date.getDate()}（${weekday}）`;
  };
  const pad2 = value => String(value).padStart(2, '0');
  const formatYearMonth = date => `${date.getFullYear()}/${pad2(date.getMonth() + 1)}`;
  const firstIndexOnOrAfter = (rows, date) => {
    const target = `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-01`;
    let lo = 0, hi = rows.length;
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2);
      if (rows[mid].d < target) lo = mid + 1;
      else hi = mid;
    }
    return Math.min(lo, rows.length - 1);
  };
  const pushTick = (ticks, idx, label) => {
    if (idx < 0 || ticks.some(tick => tick.idx === idx)) return;
    ticks.push({ idx, label });
  };
  const fixedMonthTicks = (rows, months) => {
    const first = parseDate(rows[0].d), last = parseDate(rows.at(-1).d);
    const ticks = [];
    for (let year = first.getFullYear(); year <= last.getFullYear(); year++) {
      for (const month of months) {
        const date = new Date(year, month, 1);
        const nextMonth = new Date(year, month + 1, 1);
        if (nextMonth <= first || date > last) continue;
        pushTick(ticks, firstIndexOnOrAfter(rows, date), formatYearMonth(date));
      }
    }
    return ticks;
  };
  const fixedYearTicks = (rows, yearStep) => {
    const first = parseDate(rows[0].d), last = parseDate(rows.at(-1).d);
    const ticks = [];
    for (let year = first.getFullYear(); year <= last.getFullYear(); year++) {
      if (year % yearStep !== 0) continue;
      const date = new Date(year, 0, 1);
      const startsInJanuary = year === first.getFullYear() && first.getMonth() === 0;
      if ((date < first && !startsInJanuary) || date > last) continue;
      pushTick(ticks, firstIndexOnOrAfter(rows, date), String(year));
    }
    return ticks;
  };
  const axisTicks = rows => {
    if (rows.length <= 1) return [{ idx: 0, label: rows[0]?.d ?? '' }];
    if (range === 'all') return fixedYearTicks(rows, 2);
    if (range === '5y') return fixedYearTicks(rows, 1);
    if (range === '3y' || range === '2y') return fixedMonthTicks(rows, [0, 6]);
    if (range === '3m') return fixedMonthTicks(rows, Array.from({ length: 12 }, (_, month) => month));
    return fixedMonthTicks(rows, [0, 3, 6, 9]);
  };
  const subset = () => {
    if (range === 'all') return data;
    const cutoff = parseDate(data.at(-1).d);
    if (range === 'ytd') {
      cutoff.setMonth(0, 1);
    } else if (range.endsWith('m')) {
      cutoff.setMonth(cutoff.getMonth() - Number(range.slice(0, -1)));
    } else {
      cutoff.setFullYear(cutoff.getFullYear() - Number(range[0]));
    }
    return data.filter(row => parseDate(row.d) >= cutoff);
  };
  // Also check month-ends before the visible range. A month becomes visible at its close.
  const monthsForDays = (days, months) => {
    let cursor = -1;
    return days.map(day => {
      while (cursor + 1 < months.length && months[cursor + 1].d <= day.d) cursor++;
      return cursor < 0 ? null : months[cursor];
    });
  };
  const niceBounds = values => {
    const lo = Math.min(...values), hi = Math.max(...values);
    const pad = (hi - lo) * 0.07 || Math.abs(hi) * 0.02 || 1;
    return [Math.max(0, lo - pad), hi + pad];
  };
  const stepOf = domain => {
    const rough = (domain[1] - domain[0]) / 5, power = 10 ** Math.floor(Math.log10(rough)), unit = rough / power;
    return (unit <= 1 ? 1 : unit <= 2 ? 2 : unit <= 2.5 ? 2.5 : unit <= 5 ? 5 : 10) * power;
  };
  const ticksIn = domain => {
    const step = stepOf(domain), ticks = [];
    for (let v = Math.ceil(domain[0] / step - 1e-9) * step; v <= domain[1]; v += step) ticks.push(Number(v.toFixed(6)));
    return ticks;
  };
  // 維持率刻度以 130 為中心，每 20 一格，至少留出 110。
  const maintenanceBounds = values => {
    const lo = Math.min(...values, 130), hi = Math.max(...values, 130), span = hi - lo;
    return [Math.min(108, lo - span * 0.13), hi + span * 0.09];
  };
  const maintenanceTicks = domain => {
    const ticks = [];
    for (let v = 130 - 20 * Math.floor((130 - domain[0]) / 20); v <= domain[1]; v += 20) ticks.push(v);
    return ticks;
  };
  const xFor = (i, n) => bounds.left + (n <= 1 ? 0 : i / (n - 1)) * (bounds.right - bounds.left);
  const yFor = (v, domain) => bounds.bottom - (v - domain[0]) / (domain[1] - domain[0]) * (bounds.bottom - bounds.top);
  const indexFor = value => scaleMode === 'log' ? Math.log10(value) : value;
  const pathFor = (values, domain) => values.map((v, i) => `${i ? 'L' : 'M'}${xFor(i, values.length).toFixed(1)},${yFor(v, domain).toFixed(1)}`).join(' ');
  const nullablePathFor = (values, domain) => {
    let drawing = false;
    return values.map((value, i) => {
      if (!Number.isFinite(value)) { drawing = false; return ''; }
      const command = drawing ? 'L' : 'M';
      drawing = true;
      return `${command}${xFor(i, values.length).toFixed(1)},${yFor(value, domain).toFixed(1)}`;
    }).join(' ');
  };
  const fmtIndex = (market, value) => market === 'twse' ? Math.round(value).toLocaleString('zh-TW') : Number(value).toFixed(1);
  const fmtMaintenance = value => (Math.round((value + Number.EPSILON) * 10) / 10).toFixed(1);
  const balanceFor = value => Number(value);
  const fmtBalanceAmount = value => Number(value).toLocaleString('zh-TW', { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const fmtBalance = value => fmtBalanceAmount(balanceFor(value));
  const fmtRatio = value => Number(value).toLocaleString('zh-TW', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const stepFor = ticks => ticks.some(v => Math.abs(v * 10 - Math.round(v * 10)) > 1e-6) ? 2 : ticks.some(v => v % 1) ? 1 : 0;
  // 指數以百分之一點為整數相減再四捨五入，避免浮點誤差少算 0.1 點。
  const roundedChange = (now, previous, digits) => {
    const cents = Math.round(now * 100) - Math.round(previous * 100);
    return Math.sign(cents) * Math.floor(Math.abs(cents) / 10 ** (2 - digits) + 0.5) / 10 ** digits;
  };
  // 歷史位置只計算嚴格較高或較低的交易日，當日與同值日不列入。
  const historyPosition = (values, now) => {
    const higher = values.filter(value => value > now).length, lower = values.filter(value => value < now).length;
    // 先以整數乘 100，避免 276 / 480 * 100 變成 57.49999999999999。
    const percent = Math.round(Math.max(higher, lower) * 100 / values.length);
    return { word: higher >= lower ? '低' : '高', percent };
  };
  const node = (name, attrs, text) => {
    const el = document.createElementNS(NS, name);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    if (text != null) el.textContent = text;
    return el;
  };
  const resample = (values, n) => {
    if (!values || !values.length) return Array(n).fill(0);
    if (values.length === n) return values.slice();
    return Array.from({ length: n }, (_, i) => {
      const p = n === 1 ? 0 : i * (values.length - 1) / (n - 1);
      const a = Math.floor(p), b = Math.min(values.length - 1, Math.ceil(p)), t = p - a;
      return values[a] * (1 - t) + values[b] * t;
    });
  };

  const seriesText = {
    maint: { short: '維持率', unit: '%' }, index: { short: '指數', unit: '' }, balance: { short: '融資餘額', unit: '億' },
    ratio: { short: '市值比', unit: '%' }, pe: { short: '本益比', unit: '倍' }, cape: { short: '席勒本益比', unit: '倍' },
  };
  const seriesLabel = (chart, name) => name === 'index' ? chart.config.indexLabel : name === 'maint' ? '融資維持率' : name === 'ratio' ? '融資市值比' : seriesText[name].short;
  const axisTitle = (chart, name) => `${seriesLabel(chart, name)}${seriesText[name].unit ? `（${seriesText[name].unit}）` : ''}`;

  // 左軸：維持率優先，關掉時才換成本益比倍數。右軸：指數優先，再來是融資餘額、市值比。
  const axisPlan = chart => {
    const on = chart.seriesVisibility;
    // 期間內還沒有月底收盤（例如 1 月的 YTD）時，本益比沒有線，也不標刻度。
    const months = chart.month.indexByDate.size > 0;
    return {
      left: on.maint ? 'maint' : months && on.pe ? 'pe' : months && on.cape ? 'cape' : null,
      right: ['index', 'balance', 'ratio'].find(name => on[name]) ?? null,
      bothValuations: months && !on.maint && on.pe && on.cape,
    };
  };

  function drawAxes(chart, rows, domains) {
    chart.grid.replaceChildren();
    chart.axes.replaceChildren();
    const narrow = isNarrow();
    const { left, right, bothValuations } = axisPlan(chart);
    const base = bounds.bottom + 14;
    const add = (parent, name, attrs, text) => parent.appendChild(node(name, attrs, text));
    const ticksFor = name => name === 'maint' ? maintenanceTicks(domains.maint) : ticksIn(domains[name]);
    const leftTone = !left || bothValuations ? '' : ` mmc-tone-${left}`;
    const leftTicks = left ? ticksFor(left) : [];
    const rightTicks = right ? ticksFor(right) : [];
    const gridName = left ?? right;
    (left ? leftTicks : rightTicks).forEach(v => {
      const y = yFor(v, domains[gridName]);
      add(chart.grid, 'line', { x1: bounds.left, x2: bounds.right, y1: y, y2: y, class: 'mmc-grid-line' });
    });
    const leftDigits = stepFor(leftTicks), rightDigits = stepFor(rightTicks);
    leftTicks.forEach(v => add(chart.axes, 'text', {
      x: bounds.left - (narrow ? 6 : 12), y: yFor(v, domains[left]) + 4, 'text-anchor': 'end',
      class: `mmc-axis-label${left === 'maint' && v === 130 ? ' mmc-tone-alert' : leftTone}`,
    }, v.toFixed(leftDigits)));
    if (!narrow) rightTicks.forEach(v => {
      const y = yFor(v, domains[right]);
      if (y > bounds.bottom - (bounds.bottom - bounds.top) * 0.06) return;
      const text = v.toLocaleString('zh-TW', { minimumFractionDigits: rightDigits, maximumFractionDigits: rightDigits });
      add(chart.axes, 'text', { x: chart.viewWidth, y: y + 4, 'text-anchor': 'end', class: `mmc-axis-label mmc-tone-${right}` }, text);
    });
    add(chart.grid, 'line', { x1: bounds.left, x2: bounds.right, y1: base, y2: base, class: 'mmc-base-line' });

    const leftTitle = !left ? '' : bothValuations ? '本益比、席勒本益比（倍）' : axisTitle(chart, left);
    const rightTitle = right && !narrow ? axisTitle(chart, right) : '';
    const titleWidth = narrow ? 0 : leftTitle.length * 12;
    // 手機省略重複的年份：1 月只寫年，其他只寫月；第一個不是 1 月時才寫年／月。
    const compact = (label, i) => {
      const [year, month] = label.split('/');
      return !month || month === '01' ? year : i === 0 ? label : month;
    };
    const dateTicks = axisTicks(rows);
    // 第一個日期離下一個太近時略過，年份改由下一個標示。
    if (narrow && dateTicks.length > 1) {
      const [first, second] = dateTicks;
      const needed = (compact(first.label, 0).length + compact(second.label, 1).length) * 4 + 2;
      if (xFor(second.idx, rows.length) - xFor(first.idx, rows.length) < needed) dateTicks.shift();
    }
    dateTicks.forEach((tick, i) => {
      const text = narrow ? compact(tick.label, i) : tick.label.replaceAll('-', '/');
      const x = xFor(tick.idx, rows.length);
      const half = text.length * 4;
      // 靠左的日期讓位給刻度名稱；要移太遠就只留刻度線。
      const labelX = Math.max(titleWidth ? titleWidth + 10 + half : bounds.left, Math.min(bounds.right - half, x));
      add(chart.axes, 'line', { x1: x, x2: x, y1: base, y2: base + 6, class: 'mmc-tick-line' });
      if (Math.abs(labelX - x) > 30) return;
      const label = node('text', { x: labelX, y: base + 20, 'text-anchor': 'middle', class: 'mmc-axis-label mmc-x-axis-label' });
      label.textContent = text;
      if (text !== tick.label) label.setAttribute('aria-label', tick.label);
      chart.axes.appendChild(label);
    });
    const titleY = base + (narrow ? 40 : 21);
    add(chart.axes, 'text', { x: 0, y: titleY, 'text-anchor': 'start', class: `mmc-axis-title mmc-axis-title-maint${leftTone}` }, leftTitle);
    add(chart.axes, 'text', { x: chart.viewWidth, y: titleY, 'text-anchor': 'end', class: `mmc-axis-title mmc-axis-title-index${right ? ` mmc-tone-${right}` : ''}` }, rightTitle);

    const alertY = yFor(130, domains.maint);
    for (const [key, value] of Object.entries({ x1: bounds.left, x2: bounds.right, y1: alertY, y2: alertY })) chart.alertLine.setAttribute(key, value);
    chart.alertLine.style.display = chart.seriesVisibility.maint ? '' : 'none';
  }

  // 低於 130% 的交易日貼在時間軸上，並標出期間最低點。
  function drawMaintenanceMarks(chart, rows, maint, domain) {
    chart.riskDays.replaceChildren();
    chart.low.replaceChildren();
    const narrow = isNarrow(), base = bounds.bottom + 14;
    const slot = (bounds.right - bounds.left) / Math.max(1, rows.length - 1);
    let days = 0, start = -1, lowest = 0;
    maint.forEach((value, i) => {
      if (value < maint[lowest]) lowest = i;
      if (value < 130) { days++; if (start < 0) start = i; }
      if (start >= 0 && (value >= 130 || i === maint.length - 1)) {
        const end = value < 130 ? i : i - 1;
        const x = xFor(start, rows.length);
        chart.riskDays.appendChild(node('rect', { x, y: base - 2, width: Math.max(3, Math.min((end - start + 1) * slot, bounds.right - x)), height: 5, rx: 1, class: 'mmc-risk-day' }));
        start = -1;
      }
    });
    if (narrow) {
      chart.riskDays.appendChild(node('text', { x: chart.viewWidth, y: base + 40, 'text-anchor': 'end', class: 'mmc-risk-label' }, `低於 130%：${days} 日`));
    } else {
      chart.riskDays.appendChild(node('text', { x: bounds.right + 14, y: base + 4, class: 'mmc-risk-label' }, '低於 130%'));
      chart.riskDays.appendChild(node('text', { x: chart.viewWidth, y: base + 4, 'text-anchor': 'end', class: 'mmc-risk-label' }, `${days} 日`));
    }
    if (!chart.seriesVisibility.maint) return;
    const x = xFor(lowest, rows.length), y = yFor(maint[lowest], domain);
    const labelX = Math.max(bounds.left + 41, Math.min(bounds.right - (narrow ? 34 : 41), x));
    chart.low.appendChild(node('rect', { x: labelX - 41, y: y + 8, width: 82, height: 16, rx: 3, class: 'mmc-low-back' }));
    chart.low.appendChild(node('text', { x: labelX, y: y + 20, 'text-anchor': 'middle', class: 'mmc-low-label' }, `低點 ${fmtMaintenance(maint[lowest])}%`));
    chart.low.appendChild(node('circle', { cx: x, cy: y, r: 4, class: 'mmc-low-dot' }));
  }

  // 線尾直接寫名稱；太近時上下錯開。手機寬度不足，名稱看上方開關。
  function drawEndLabels(chart, levels) {
    chart.ends.replaceChildren();
    if (isNarrow()) return;
    const gap = 19, items = levels.filter(item => chart.seriesVisibility[item.name] && Number.isFinite(item.y)).sort((a, b) => a.y - b.y);
    items.forEach((item, i) => { if (i) item.y = Math.max(item.y, items[i - 1].y + gap); });
    for (let i = items.length - 1, limit = bounds.bottom; i >= 0; i--) { items[i].y = Math.min(items[i].y, limit); limit = items[i].y - gap; }
    items.forEach(item => chart.ends.appendChild(node('text', { x: bounds.right + 14, y: item.y + 4, class: `mmc-end-label mmc-tone-${item.name}` }, seriesText[item.name].short)));
  }

  const fmtMultiple = value => Number.isFinite(value) ? `${value.toFixed(2)}倍` : '—';
  function drawValuations(chart, rows) {
    // The daily cursor uses the last available close. Lines only join actual month-ends.
    const series = monthsForDays(rows, monthly);
    const indices = [];
    const indexByDate = new Map();
    series.forEach((point, i) => {
      if (point?.d !== rows[i].d) return;
      indices.push(i);
      indexByDate.set(point.d, i);
    });
    const values = indices.flatMap(i => series[i][chart.market]);
    // Both multiples keep the same scale when either is toggled off.
    const low = values.length ? Math.max(0, Math.floor((Math.min(...values) - 1) / 5) * 5) : 0;
    const high = values.length ? Math.max(...values) + 1 : 10;
    const step = Math.max(1, Math.ceil((high - low) / 4));
    const domain = [low, low + 4 * step];
    const enabled = valuationSeries.some(name => chart.seriesVisibility[name]);
    chart.month = { series, indexByDate, domain, enabled };
    valuationSeries.forEach((name, k) => {
      const path = chart[`${name}Path`];
      const d = indices.map((i, n) => {
        const x = xFor(i, rows.length).toFixed(2);
        const level = yFor(series[i][chart.market][k], domain).toFixed(2);
        return `${n ? 'L' : 'M'}${x},${level}`;
      }).join(' ');
      path.setAttribute('d', d);
      path.style.display = chart.seriesVisibility[name] ? '' : 'none';
    });
  }

  function inspectValuations(chart, idx) {
    const { series, indexByDate, domain } = chart.month;
    const point = series[idx];
    const closeIndex = indexByDate.get(point?.d);
    valuationSeries.forEach((name, k) => {
      const value = point?.[chart.market][k];
      chart[`${name}Value`].textContent = fmtMultiple(value);
      const dot = chart[`${name}Dot`];
      dot.style.display = chart.seriesVisibility[name] && closeIndex != null ? '' : 'none';
      if (closeIndex == null) return;
      dot.setAttribute('cx', xFor(closeIndex, series.length));
      dot.setAttribute('cy', yFor(value, domain));
    });
  }

  function updateDetail(chart, row) {
    chart.dateValue.textContent = row.d.replaceAll('-', '/');
    chart.maintValue.textContent = `${fmtMaintenance(row[chart.config.maint])}%`;
    chart.indexValue.textContent = fmtIndex(chart.market, row[chart.config.index]);
    chart.balanceValue.textContent = fmtBalance(row[chart.config.balance]);
    chart.ratioValue.textContent = Number.isFinite(row[chart.config.ratio]) ? `${fmtRatio(row[chart.config.ratio])}%` : '—';
  }

  function renderChart(chart, animate = true) {
    if (chart.animationFrame) cancelAnimationFrame(chart.animationFrame);
    const rows = subset();
    const keys = chart.config;
    const maint = rows.map(d => d[keys.maint]);
    const index = rows.map(d => d[keys.index]);
    const balance = rows.map(d => balanceFor(d[keys.balance]));
    const ratio = rows.map(d => d[keys.ratio] == null ? Number.NaN : Number(d[keys.ratio]));
    const finiteRatio = ratio.filter(Number.isFinite);
    const indexPlot = index.map(indexFor);
    const maintDomain = maintenanceBounds(maint);
    const indexDomain = niceBounds(indexPlot);
    const balanceDomain = niceBounds(balance);
    const ratioDomain = finiteRatio.length ? niceBounds(finiteRatio) : [0, 1];
    drawValuations(chart, rows);
    const valuationDomain = chart.month.domain;
    drawAxes(chart, rows, { maint: maintDomain, index: indexDomain, balance: balanceDomain, ratio: ratioDomain, pe: valuationDomain, cape: valuationDomain });
    drawMaintenanceMarks(chart, rows, maint, maintDomain);
    const lastMonth = chart.month.indexByDate.size ? chart.month.series.at(-1)[chart.market] : [];
    drawEndLabels(chart, [
      { name: 'maint', y: yFor(maint.at(-1), maintDomain) }, { name: 'index', y: yFor(indexPlot.at(-1), indexDomain) },
      { name: 'balance', y: yFor(balance.at(-1), balanceDomain) }, { name: 'ratio', y: yFor(ratio.at(-1), ratioDomain) },
      { name: 'pe', y: yFor(lastMonth[0], valuationDomain) }, { name: 'cape', y: yFor(lastMonth[1], valuationDomain) },
    ]);
    const ratioStart = rows.find(row => Number.isFinite(row[keys.ratio]))?.d ?? keys.ratioStart;
    chart.desc.textContent = `${keys.maintLabel}、${keys.indexLabel}與融資餘額，${rows[0].d}至${rows.at(-1).d}；融資市值比自${ratioStart}起。本益比和席勒本益比共用獨立倍數刻度；左右軸屬於哪條線，標示在圖下方兩角。`;
    const target = { maint, index, balance, ratio, maintDomain, indexDomain, balanceDomain, ratioDomain, rows };
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!animate || reduced || !chart.shown) {
      chart.maintPath.setAttribute('d', pathFor(maint, maintDomain));
      chart.indexPath.setAttribute('d', pathFor(indexPlot, indexDomain));
      chart.balancePath.setAttribute('d', pathFor(balance, balanceDomain));
      chart.ratioPath.setAttribute('d', nullablePathFor(ratio, ratioDomain));
    } else {
      const oldMaint = resample(chart.shown.maint, maint.length);
      const oldIndex = resample(chart.shown.index, index.length);
      const oldBalance = resample(chart.shown.balance, balance.length);
      const start = performance.now();
      const duration = 260;
      const frame = now => {
        const t = Math.min(1, (now - start) / duration);
        const ease = 1 - Math.pow(1 - t, 3);
        const m = maint.map((v, i) => oldMaint[i] + (v - oldMaint[i]) * ease);
        const ix = index.map((v, i) => indexFor(oldIndex[i] + (v - oldIndex[i]) * ease));
        const b = balance.map((v, i) => oldBalance[i] + (v - oldBalance[i]) * ease);
        chart.maintPath.setAttribute('d', pathFor(m, maintDomain));
        chart.indexPath.setAttribute('d', pathFor(ix, indexDomain));
        chart.balancePath.setAttribute('d', pathFor(b, balanceDomain));
        if (t < 1) chart.animationFrame = requestAnimationFrame(frame);
      };
      chart.animationFrame = requestAnimationFrame(frame);
      chart.ratioPath.setAttribute('d', nullablePathFor(ratio, ratioDomain));
    }
    chart.shown = target;
    const last = rows.at(-1);
    const lx = xFor(rows.length - 1, rows.length);
    chart.maintDot.setAttribute('cx', lx); chart.maintDot.setAttribute('cy', yFor(last[keys.maint], maintDomain));
    chart.indexDot.setAttribute('cx', lx); chart.indexDot.setAttribute('cy', yFor(indexFor(last[keys.index]), indexDomain));
    chart.balanceDot.setAttribute('cx', lx); chart.balanceDot.setAttribute('cy', yFor(balanceFor(last[keys.balance]), balanceDomain));
    if (Number.isFinite(last[keys.ratio])) {
      chart.ratioDot.setAttribute('cx', lx); chart.ratioDot.setAttribute('cy', yFor(last[keys.ratio], ratioDomain));
    }
    chart.maintPath.style.display = chart.seriesVisibility.maint ? '' : 'none';
    chart.maintDot.style.display = chart.seriesVisibility.maint ? '' : 'none';
    chart.indexPath.style.display = chart.seriesVisibility.index ? '' : 'none';
    chart.indexDot.style.display = chart.seriesVisibility.index ? '' : 'none';
    chart.balancePath.style.display = chart.seriesVisibility.balance ? '' : 'none';
    chart.balanceDot.style.display = chart.seriesVisibility.balance ? '' : 'none';
    chart.ratioPath.style.display = chart.seriesVisibility.ratio && finiteRatio.length ? '' : 'none';
    chart.ratioDot.style.display = chart.seriesVisibility.ratio && Number.isFinite(last[keys.ratio]) ? '' : 'none';
    updateDetail(chart, last);
    chart.tooltip.style.visibility = 'hidden'; chart.crosshair.style.opacity = 0;
  }

  const renderAll = (animate = true) => {
    charts.forEach(chart => renderChart(chart, animate));
    resetInspection();
  };

  function applyInspectionRow(chart, row, selected) {
    const idx = chart.shown.rows.findIndex(candidate => candidate.d === row.d);
    const keys = chart.config, x = xFor(idx, chart.shown.rows.length);
    chart.crosshair.setAttribute('x1', x); chart.crosshair.setAttribute('x2', x);
    chart.crosshair.setAttribute('y1', bounds.top); chart.crosshair.setAttribute('y2', bounds.bottom);
    chart.crosshair.style.opacity = selected ? 1 : 0;
    for (const name of ['maint', 'index', 'balance', 'ratio']) {
      const value = row[keys[name]];
      const dot = chart[`${name}Dot`];
      dot.style.display = chart.seriesVisibility[name] && Number.isFinite(value) ? '' : 'none';
      if (!Number.isFinite(value)) continue;
      dot.setAttribute('cx', x);
      dot.setAttribute('cy', yFor(name === 'index' ? indexFor(value) : value, chart.shown[`${name}Domain`]));
    }
    inspectValuations(chart, idx);
    updateDetail(chart, row);
    chart.tooltip.style.visibility = 'hidden';
    chart.tooltip.setAttribute('aria-hidden', 'true');
  }

  function inspectRow(row) {
    charts.forEach(chart => applyInspectionRow(chart, row, true));
  }

  function resetInspection() {
    charts.forEach(chart => applyInspectionRow(chart, chart.shown.rows.at(-1), false));
  }

  const preferencesMessageType = 'tw-margin-rate:series-visibility';
  const seriesNames = ['maint', 'index', 'balance', 'ratio', ...valuationSeries];
  // The previous standalone valuation panel was on by default. Keep daily settings
  // but require an explicit choice before adding monthly traces to the main plot.
  const preferenceKey = series => valuationSeries.includes(series) ? 'overlay_' + series : series;
  const currentSeriesPreferences = () => Object.fromEntries(charts.map(chart => [
    chart.market,
    Object.fromEntries(seriesNames.map(series => [preferenceKey(series), chart.seriesVisibility[series]])),
  ]));
  const saveSeriesPreferences = () => parent.postMessage({
    type: preferencesMessageType,
    action: 'set',
    value: currentSeriesPreferences(),
  }, '*');
  const applySeriesPreferences = value => {
    if (value == null || typeof value !== 'object') return;
    charts.forEach(chart => {
      const stored = value[chart.market];
      if (stored == null || typeof stored !== 'object') return;
      seriesNames.forEach(series => {
        const key = preferenceKey(series);
        if (typeof stored[key] !== 'boolean') return;
        chart.seriesVisibility[series] = stored[key];
        chart.section.querySelector(`[data-series="${series}"]`)?.setAttribute(
          'aria-pressed',
          String(stored[key]),
        );
      });
    });
    renderAll(false);
  };
  window.addEventListener('message', event => {
    if (event.source !== parent || event.data?.type !== preferencesMessageType) return;
    if (event.data.action === 'state') applySeriesPreferences(event.data.value);
  });

  function activate(group, value, attr) {
    root.querySelectorAll(`[${attr}]`).forEach(btn => {
      const active = btn.getAttribute(attr) === value;
      btn.setAttribute('aria-pressed', String(active));
          });
  }
  root.querySelectorAll('[data-range]').forEach(btn => btn.addEventListener('click', () => {
    range = btn.dataset.range; activate('range', range, 'data-range'); renderAll(true);
  }));
  charts.forEach(chart => {
    chart.section.querySelectorAll('[data-series]').forEach(btn => btn.addEventListener('click', () => {
      const series = btn.dataset.series;
      chart.seriesVisibility[series] = !chart.seriesVisibility[series];
      btn.setAttribute('aria-pressed', String(chart.seriesVisibility[series]));
      renderChart(chart, true);
      resetInspection();
      saveSeriesPreferences();
    }));
    const showInteraction = clientX => {
      if (!chart.shown) return;
      const rect = chart.svg.getBoundingClientRect();
      const px = (clientX - rect.left) / rect.width * (chart.viewWidth ?? 760);
      const idx = Math.max(0, Math.min(chart.shown.rows.length - 1, Math.round((px - bounds.left) / (bounds.right - bounds.left) * (chart.shown.rows.length - 1))));
      const row = chart.shown.rows[idx], keys = chart.config, x = xFor(idx, chart.shown.rows.length);
      inspectRow(row);
      const tooltipRows = [`<strong>${displayDate(row.d)}</strong>`];
      const point = chart.month.series[idx];
      if (chart.seriesVisibility.maint) tooltipRows.push(`${keys.maintLabel}：${fmtMaintenance(row[keys.maint])}%`);
      if (chart.seriesVisibility.index) tooltipRows.push(`${keys.indexLabel}：${fmtIndex(chart.market, row[keys.index])}`);
      if (chart.seriesVisibility.balance) tooltipRows.push(`融資餘額：${fmtBalance(row[keys.balance])}億`);
      if (chart.seriesVisibility.ratio && Number.isFinite(row[keys.ratio])) tooltipRows.push(`融資市值比：${fmtRatio(row[keys.ratio])}%`);
      if (chart.month.enabled && point) {
        const label = chart.market === 'twse' ? '加權' : '櫃買';
        const close = closeByDay.get(point.d)[keys.index];
        const suffix = row.d === point.d && chart.seriesVisibility.index
          ? '' : `　${label} ${fmtIndex(chart.market, close)}`;
        tooltipRows.push(`<strong>月底估值 ${point.d.replaceAll('-', '/')}${suffix}</strong>`);
        if (chart.seriesVisibility.pe) tooltipRows.push(`本益比：${fmtMultiple(point[chart.market][0])}`);
        if (chart.seriesVisibility.cape) tooltipRows.push(`席勒本益比：${fmtMultiple(point[chart.market][1])}`);
      }
      chart.tooltip.innerHTML = tooltipRows.join('<br>');
      chart.tooltip.setAttribute('aria-hidden', 'false'); chart.tooltip.style.visibility = 'visible';
      const plotRect = chart.plot.getBoundingClientRect();
      const box = chart.tooltip.getBoundingClientRect();
      const screenX = x / (chart.viewWidth ?? 760) * plotRect.width;
      const viewportPadding = 8;
      const desiredLeft = plotRect.left + screenX - box.width / 2;
      const tooltipLift = isNarrow() ? 16 : 12;
      const desiredTop = plotRect.top + bounds.bottom / chartHeight * plotRect.height - tooltipLift;
      chart.tooltip.style.left = `${Math.max(viewportPadding, Math.min(window.innerWidth - box.width - viewportPadding, desiredLeft))}px`;
      chart.tooltip.style.top = `${Math.max(viewportPadding, Math.min(window.innerHeight - box.height - viewportPadding, desiredTop))}px`;
    };
    bindPointer(chart, showInteraction);
  });

  function bindPointer(chart, showInteraction) {
    const resetInteraction = resetInspection;
    let touchTimer = 0;
    let touchPointerId = null;
    let touchActive = false;
    let touchStartX = 0;
    let touchStartY = 0;
    let touchLastX = 0;
    const clearTouchTimer = () => {
      if (!touchTimer) return;
      window.clearTimeout(touchTimer);
      touchTimer = 0;
    };
    const finishTouch = event => {
      if (event.pointerType !== 'touch' || event.pointerId !== touchPointerId) return;
      clearTouchTimer();
      if (chart.hit.hasPointerCapture?.(event.pointerId)) chart.hit.releasePointerCapture(event.pointerId);
      touchPointerId = null;
      touchActive = false;
      resetInteraction();
    };
    chart.hit.addEventListener('pointerdown', event => {
      if (event.pointerType !== 'touch' || event.isPrimary === false) return;
      clearTouchTimer();
      touchPointerId = event.pointerId;
      touchStartX = event.clientX;
      touchStartY = event.clientY;
      touchLastX = event.clientX;
      touchTimer = window.setTimeout(() => {
        if (touchPointerId !== event.pointerId) return;
        touchTimer = 0;
        touchActive = true;
        try { chart.hit.setPointerCapture?.(event.pointerId); } catch {}
        showInteraction(touchLastX);
      }, 320);
    });
    chart.hit.addEventListener('pointermove', event => {
      if (event.pointerType !== 'touch') {
        showInteraction(event.clientX);
        return;
      }
      if (event.pointerId !== touchPointerId) return;
      touchLastX = event.clientX;
      if (!touchActive) {
        if (Math.hypot(event.clientX - touchStartX, event.clientY - touchStartY) > 10) {
          clearTouchTimer();
          touchPointerId = null;
        }
        return;
      }
      event.preventDefault();
      showInteraction(event.clientX);
    }, { passive: false });
    chart.hit.addEventListener('pointerleave', event => {
      if (event.pointerType === 'touch') {
        if (!touchActive) { clearTouchTimer(); touchPointerId = null; }
        return;
      }
      resetInteraction();
    });
    chart.hit.addEventListener('pointerup', finishTouch);
    chart.hit.addEventListener('pointercancel', finishTouch);
    chart.hit.addEventListener('contextmenu', event => {
      if (isNarrow()) event.preventDefault();
    });
  }
  updateChartGeometry();
  window.addEventListener('resize', () => {
    updateChartGeometry();
    renderAll(false);
  });
  const geometryObserver = new ResizeObserver(() => {
    const previous = `${chartHeight}/${charts[0].viewWidth}`;
    updateChartGeometry();
    if (`${chartHeight}/${charts[0].viewWidth}` !== previous) renderAll(false);
  });
  geometryObserver.observe(root);

  // 字卡：指數漲跌、近一年區間與歷史位置，每次開啟都由嵌入資料重算。
  function fillCards() {
    const last = data.at(-1), previous = data.at(-2) ?? last;
    const yearAgo = parseDate(last.d);
    yearAgo.setFullYear(yearAgo.getFullYear() - 1);
    const year = data.filter(row => parseDate(row.d) >= yearAgo);
    root.querySelector('[data-role="updated-weekday"]').textContent = displayDate(last.d).slice(-3);
    charts.forEach(({ market, config }) => {
      const card = root.querySelector(`[data-card="${market}"]`);
      const digits = market === 'twse' ? 0 : 1;
      const change = roundedChange(last[config.index], previous[config.index], digits);
      const delta = card.querySelector('[data-role="index-delta"]');
      delta.dataset.tone = change > 0 ? 'up' : change < 0 ? 'down' : 'flat';
      delta.textContent = `${change > 0 ? '▲' : change < 0 ? '▼' : '—'} ${Math.abs(change).toLocaleString('zh-TW', { minimumFractionDigits: digits, maximumFractionDigits: digits })}`;
      const recent = year.map(row => row[config.maint]);
      card.querySelector('[data-role="year-range"]').textContent = `${fmtMaintenance(Math.min(...recent))}–${fmtMaintenance(Math.max(...recent))}`;
      const now = last[config.maint];
      const { word, percent } = historyPosition(data.map(row => row[config.maint]), now);
      card.querySelector('[data-role="history-note"]').textContent = `比 ${data[0].d.slice(0, 4)} 年以來 ${percent}% 的交易日${word}`;
    });
  }
  fillCards();

  // 亮暗：選擇由外層頁面保存；「隨系統」由外層偵測後傳入，內層只負責套用。
  const themeMessageType = 'tw-margin-rate:theme';
  const themeButtons = Array.from(root.querySelectorAll('[data-theme-mode]'));
  const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
  function applyTheme(mode, dark) {
    document.documentElement.dataset.theme = dark ? 'dark' : 'light';
    themeButtons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.themeMode === mode)));
    root.style.visibility = '';
  }
  // 等外層回覆保存的選擇再顯示，避免先亮後暗；沒有外層時照系統設定顯示。
  if (parent !== window) root.style.visibility = 'hidden';
  window.setTimeout(() => { if (root.style.visibility) applyTheme('system', systemDark.matches); }, 400);
  if (parent === window) applyTheme('system', systemDark.matches);
  window.addEventListener('message', event => {
    if (event.source !== parent || event.data?.type !== themeMessageType || event.data.action !== 'state') return;
    applyTheme(event.data.mode, event.data.dark === true);
  });
  themeButtons.forEach(button => button.addEventListener('click', () => {
    const mode = button.dataset.themeMode;
    applyTheme(mode, mode === 'dark' || (mode === 'system' && systemDark.matches));
    parent.postMessage({ type: themeMessageType, action: 'set', mode }, '*');
  }));
  parent.postMessage({ type: themeMessageType, action: 'get' }, '*');
  renderAll(false);
  parent.postMessage({ type: preferencesMessageType, action: 'get' }, '*');
})();
