/**
 * 纯手写 SVG 图表。不依赖任何外部库，不包含业务公式，只消费后端返回值。
 * 每个 builder 返回 { html, mount? }；页面插入 html 后调用 mount(container)。
 */

import { esc, isNum, clamp } from './format.js';

function emptyChart(message = '暂无可绘制的数据') {
  return { html: '<div class="chart-empty"><span aria-hidden="true">∅</span><p>' + esc(message) + '</p></div>' };
}

function arrayOf(value) {
  return Array.isArray(value) ? value : [];
}

function numeric(value) {
  return isNum(value) ? value : null;
}

function valueOfPoint(point) {
  if (isNum(point)) return point;
  if (!point || typeof point !== 'object') return null;
  const keys = ['equity', 'value', 'total', 'nav', 'y', 'close'];
  for (const key of keys) {
    if (isNum(point[key])) return point[key];
  }
  return null;
}

function dateOfPoint(point) {
  if (!point || typeof point !== 'object') return '';
  return point.trading_day || point.date || point.day || point.dt || '';
}

function linePath(values, xOf, yOf) {
  let path = '';
  let open = false;
  values.forEach((value, index) => {
    if (!isNum(value)) {
      open = false;
      return;
    }
    path += (open ? 'L' : 'M') + xOf(index).toFixed(1) + ',' + yOf(value).toFixed(1) + ' ';
    open = true;
  });
  return path.trim();
}

function bandPath(upper, lower, xOf, yOf) {
  const n = Math.max(upper.length, lower.length);
  let path = '';
  let segment = [];
  const flush = () => {
    if (segment.length >= 2) {
      const top = segment.map((item) => xOf(item.i).toFixed(1) + ',' + yOf(item.u).toFixed(1));
      const bottom = segment.slice().reverse().map((item) => xOf(item.i).toFixed(1) + ',' + yOf(item.l).toFixed(1));
      path += 'M' + top.join(' L') + ' L' + bottom.join(' L') + ' Z ';
    }
    segment = [];
  };
  for (let i = 0; i < n; i += 1) {
    const u = numeric(upper[i]);
    const l = numeric(lower[i]);
    if (u == null || l == null) {
      flush();
    } else {
      segment.push({ i, u, l });
    }
  }
  flush();
  return path.trim();
}

function niceTicks(min, max, count = 4) {
  if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) {
    return [min || 0];
  }
  const ticks = [];
  for (let i = 0; i <= count; i += 1) ticks.push(min + (max - min) * i / count);
  return ticks;
}

function compactNumber(value, digits = 2) {
  if (!isNum(value)) return '—';
  const abs = Math.abs(value);
  if (abs >= 1e8) return (value / 1e8).toFixed(digits) + '亿';
  if (abs >= 1e4) return (value / 1e4).toFixed(digits) + '万';
  return value.toFixed(digits);
}

function shortDate(value) {
  const text = String(value || '');
  return text.length >= 10 ? text.slice(5, 10) : text;
}

/* ------------------------------------------------------------------ 价格走势 */

/**
 * 近 N 日收盘 + MA60 + ATR 通道。
 * @param {{dates:string[], close:any[], ma60:any[], atr_upper:any[], atr_lower:any[]}} series
 */
export function priceChart(series = {}, options = {}) {
  const dates = arrayOf(series.dates);
  const close = arrayOf(series.close);
  const ma60 = arrayOf(series.ma60);
  const atrBand = series.atr_band && typeof series.atr_band === 'object' ? series.atr_band : (series.atrBand || null);
  const upper = arrayOf(series.atr_upper != null ? series.atr_upper : (atrBand && atrBand.upper));
  const lower = arrayOf(series.atr_lower != null ? series.atr_lower : (atrBand && atrBand.lower));
  const digits = Number.isFinite(options.digits) ? options.digits : 2;
  const n = Math.max(dates.length, close.length);
  const numericClose = close.filter(isNum);
  if (n < 2 || numericClose.length < 2) return emptyChart('后端未返回足够的价格序列');

  const all = [];
  [close, ma60, upper, lower].forEach((list) => list.forEach((value) => { if (isNum(value)) all.push(value); }));
  let min = Math.min(...all);
  let max = Math.max(...all);
  if (!Number.isFinite(min) || !Number.isFinite(max)) return emptyChart();
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const pad = (max - min) * 0.06;
  min -= pad;
  max += pad;

  const W = 760;
  const H = 300;
  const L = 52;
  const R = 70;
  const T = 18;
  const B = 32;
  const iw = W - L - R;
  const ih = H - T - B;
  const xOf = (index) => L + iw * (n <= 1 ? 0 : index / (n - 1));
  const yOf = (value) => T + ih * (1 - (value - min) / (max - min));

  const gridLines = niceTicks(min, max, 4).map((value) => {
    const y = yOf(value);
    return '<line class="chart-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
      '<text class="chart-axis-text" x="' + (L - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">' +
      value.toFixed(digits > 2 ? 2 : value < 10 ? 2 : 1) + '</text>';
  }).join('');

  const positions = [0, Math.floor((n - 1) / 2), n - 1].filter((value, index, list) => list.indexOf(value) === index);
  const xLabels = positions.map((index) => {
    const anchor = index === n - 1 ? 'end' : index === 0 ? 'start' : 'middle';
    const dateText = dates[index] ? shortDate(dates[index]) : String(index + 1);
    return '<text class="chart-axis-text" x="' + xOf(index).toFixed(1) + '" y="' + (H - 9) + '" text-anchor="' + anchor + '">' +
      esc(dateText) + '</text>';
  }).join('');

  const band = bandPath(upper, lower, xOf, yOf);
  const closePath = linePath(close, xOf, yOf);
  const maPath = linePath(ma60, xOf, yOf);
  const lastIndex = close.reduce((last, value, index) => (isNum(value) ? index : last), -1);
  const lastClose = lastIndex >= 0 ? close[lastIndex] : null;

  let lastMarker = '';
  if (isNum(lastClose)) {
    const x = xOf(lastIndex);
    const y = yOf(lastClose);
    lastMarker = '<line class="chart-last-guide" x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + T + '" y2="' + (T + ih) + '"></line>' +
      '<circle class="chart-dot-last" cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="3.6"></circle>' +
      '<text class="chart-value-label" x="' + (W - R + 7) + '" y="' + (y + 3.5).toFixed(1) + '">' + lastClose.toFixed(digits) + '</text>';
  }

  const svg =
    '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="近 ' + n + ' 个交易日收盘价、MA60 与 ATR 通道">' +
    gridLines + xLabels +
    (band ? '<path class="chart-band" d="' + band + '"></path>' : '') +
    (maPath ? '<path class="chart-line chart-line-ma" d="' + maPath + '"></path>' : '') +
    (closePath ? '<path class="chart-line chart-line-close" d="' + closePath + '"></path>' : '') +
    lastMarker +
    '<line class="chart-guide" x1="0" x2="0" y1="' + T + '" y2="' + (T + ih) + '" visibility="hidden"></line>' +
    '<circle class="chart-dot" cx="0" cy="0" r="4.2" visibility="hidden"></circle>' +
    '<rect class="chart-hit" x="' + L + '" y="' + T + '" width="' + iw + '" height="' + ih + '" fill="transparent"></rect>' +
    '</svg>';

  const legend =
    '<div class="chart-legend">' +
    '<span><i class="swatch swatch-close"></i>收盘价</span>' +
    '<span><i class="swatch swatch-ma"></i>MA60</span>' +
    (band ? '<span><i class="swatch swatch-band"></i>ATR 通道</span>' : '') +
    '<span class="chart-legend-note">' + esc(dates[0] || '') + ' ~ ' + esc(dates[n - 1] || '') + '</span>' +
    '</div>';

  const html =
    '<div class="chart-wrap price-chart">' + svg +
    '<div class="chart-tooltip" hidden></div>' + legend + '</div>';

  function mount(container) {
    if (!container) return;
    const svgEl = container.querySelector('.chart-svg');
    const tip = container.querySelector('.chart-tooltip');
    const guide = container.querySelector('.chart-guide');
    const dot = container.querySelector('.chart-dot');
    if (!svgEl || !tip || !guide || !dot) return;

    const show = (index) => {
      const value = close[index];
      if (!isNum(value)) {
        tip.hidden = true;
        guide.setAttribute('visibility', 'hidden');
        dot.setAttribute('visibility', 'hidden');
        return;
      }
      const x = xOf(index);
      const y = yOf(value);
      guide.setAttribute('x1', x.toFixed(1));
      guide.setAttribute('x2', x.toFixed(1));
      guide.setAttribute('visibility', 'visible');
      dot.setAttribute('cx', x.toFixed(1));
      dot.setAttribute('cy', y.toFixed(1));
      dot.setAttribute('visibility', 'visible');

      const rows = ['<div class="tip-date">' + esc(dates[index] || '') + '</div>',
        '<div class="tip-row"><span>收盘</span><b>' + value.toFixed(digits) + '</b></div>'];
      if (isNum(ma60[index])) rows.push('<div class="tip-row"><span>MA60</span><b>' + ma60[index].toFixed(digits) + '</b></div>');
      if (isNum(upper[index]) && isNum(lower[index])) {
        rows.push('<div class="tip-row"><span>ATR 通道</span><b>' + lower[index].toFixed(digits) + ' ~ ' + upper[index].toFixed(digits) + '</b></div>');
      }
      tip.innerHTML = rows.join('');
      tip.hidden = false;

      const svgRect = svgEl.getBoundingClientRect();
      const wrapRect = container.getBoundingClientRect();
      const ratio = n <= 1 ? 0 : index / (n - 1);
      const px = (svgRect.left - wrapRect.left) + ratio * svgRect.width;
      const half = tip.offsetWidth / 2;
      tip.style.left = clamp(px, half + 6, Math.max(half + 6, wrapRect.width - half - 6)) + 'px';
      tip.style.top = '8px';
    };

    svgEl.addEventListener('pointermove', (event) => {
      const rect = svgEl.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
      show(Math.round(ratio * (n - 1)));
    });
    svgEl.addEventListener('pointerleave', () => {
      tip.hidden = true;
      guide.setAttribute('visibility', 'hidden');
      dot.setAttribute('visibility', 'hidden');
    });
  }

  return { html, mount };
}

/* ------------------------------------------------------------------ 网格档位 */

function extractLevels(grid) {
  if (!grid || typeof grid !== 'object') return [];
  const raw = grid.levels || grid.prices || grid.price_levels;
  if (!Array.isArray(raw)) return [];
  return raw.map((item) => {
    if (isNum(item)) return item;
    if (item && typeof item === 'object') {
      for (const key of ['price', 'p', 'level', 'value', 'grid_price']) {
        if (isNum(item[key])) return item[key];
      }
    }
    return null;
  }).filter(isNum);
}

function gridRange(grid) {
  if (!grid || typeof grid !== 'object') return { lower: null, upper: null };
  return {
    lower: isNum(grid.lower) ? grid.lower : null,
    upper: isNum(grid.upper) ? grid.upper : null,
  };
}

/** 把 `/grid/analyze` 的 `kline_tail` 归一成 [{date, close}]；兼容 date / trading_day。 */
function normalizeKlines(klines) {
  return arrayOf(klines).map((item) => {
    if (!item || typeof item !== 'object') return null;
    const close = isNum(item.close) ? item.close : (isNum(item.c) ? item.c : null);
    if (close == null) return null;
    return {
      date: String(item.date || item.trading_day || item.day || ''),
      close,
    };
  }).filter(Boolean);
}

function overlayColumn(grid) {
  const range = gridRange(grid);
  let levels = extractLevels(grid).slice().sort((a, b) => a - b);
  const endpointsOnly = !levels.length && isNum(range.lower) && isNum(range.upper);
  if (endpointsOnly) levels = [range.lower, range.upper];
  return { levels, range, endpointsOnly };
}

/** 右侧价格标签避让：按真实价格 y 排序后保证最小间距，越界时整体上移。 */
function avoidLabelOverlap(entries, top, bottom, minGap) {
  const sorted = entries.slice().sort((a, b) => a.y - b.y);
  let cursor = top;
  sorted.forEach((entry) => {
    entry.labelY = Math.max(entry.y, cursor);
    cursor = entry.labelY + minGap;
  });
  if (!sorted.length) return sorted;
  const overflow = sorted[sorted.length - 1].labelY - bottom;
  if (overflow > 0) sorted.forEach((entry) => { entry.labelY -= overflow; });
  const underflow = top - sorted[0].labelY;
  if (underflow > 0) sorted.forEach((entry) => { entry.labelY += underflow; });
  return sorted;
}

/**
 * 120 日收盘价 + 主/辅助网格档位叠加图（002541 等有 `kline_tail` 时的主视图）。
 * 主网格为蓝色实线，辅助网格为橙色虚线，现价红色横线；右侧价格标签做碰撞避让。
 */
function gridLadderOverlay({ main, aux, price, digits, klines }) {
  const bars = normalizeKlines(klines).slice(-120);
  const closes = bars.map((bar) => bar.close);
  if (closes.length < 2) return null;
  if (!main.levels.length && !aux.levels.length) return null;

  const domain = closes.slice();
  [main, aux].forEach((column) => {
    column.levels.forEach((value) => domain.push(value));
    if (isNum(column.range.lower)) domain.push(column.range.lower);
    if (isNum(column.range.upper)) domain.push(column.range.upper);
  });
  if (isNum(price)) domain.push(price);

  let min = Math.min(...domain);
  let max = Math.max(...domain);
  if (min === max) {
    min -= Math.max(0.01, Math.abs(min) * 0.01);
    max += Math.max(0.01, Math.abs(max) * 0.01);
  }
  const pad = (max - min) * 0.06;
  min -= pad;
  max += pad;

  const W = 960;
  const H = 430;
  const L = 64;
  const R = 118;
  const T = 54;
  const B = 36;
  const plotL = L;
  const plotR = W - R;
  const plotT = T;
  const plotB = H - B;
  const iw = plotR - plotL;
  const ih = plotB - plotT;
  const n = bars.length;
  const xOf = (index) => plotL + iw * (index / (n - 1));
  const yOf = (value) => plotT + ih * (1 - (value - min) / (max - min));

  const gridLines = niceTicks(min, max, 4).map((value) => {
    const y = yOf(value);
    return '<line class="chart-grid" x1="' + plotL + '" x2="' + plotR + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
      '<text class="chart-axis-text" x="' + (plotL - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">' +
      value.toFixed(digits) + '</text>';
  }).join('');

  const xPositions = [0, Math.floor((n - 1) / 2), n - 1].filter((value, index, list) => list.indexOf(value) === index);
  const xLabels = xPositions.map((index) => {
    const anchor = index === n - 1 ? 'end' : index === 0 ? 'start' : 'middle';
    return '<text class="chart-axis-text" x="' + xOf(index).toFixed(1) + '" y="' + (H - 12) + '" text-anchor="' + anchor + '">' +
      esc(shortDate(bars[index].date)) + '</text>';
  }).join('');

  let bands = '';
  if (isNum(main.range.lower) && isNum(main.range.upper) && main.range.upper > main.range.lower) {
    const yTop = yOf(main.range.upper);
    const yBottom = yOf(main.range.lower);
    bands += '<rect class="ladder-range-band is-main" x="' + plotL + '" y="' + yTop.toFixed(1) +
      '" width="' + iw + '" height="' + Math.max(1, yBottom - yTop).toFixed(1) + '"></rect>';
  }
  if (isNum(aux.range.lower) && isNum(aux.range.upper) && aux.range.upper > aux.range.lower) {
    const yTop = yOf(aux.range.upper);
    const yBottom = yOf(aux.range.lower);
    bands += '<rect class="ladder-range-band is-aux" x="' + plotL + '" y="' + yTop.toFixed(1) +
      '" width="' + iw + '" height="' + Math.max(1, yBottom - yTop).toFixed(1) + '"></rect>';
  }

  const closePath = closes.map((value, index) => (index ? 'L' : 'M') + xOf(index).toFixed(1) + ',' + yOf(value).toFixed(1)).join(' ');
  const lastBar = bars[n - 1];
  const lastCloseY = yOf(closes[n - 1]);

  const labels = [];
  const levelLines = [];
  [['main', main], ['aux', aux]].forEach(([key, column]) => {
    column.levels.forEach((value) => {
      const y = yOf(value);
      levelLines.push('<line class="ladder-grid-line is-' + key + '" x1="' + plotL + '" x2="' + plotR +
        '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>');
      labels.push({
        kind: 'level',
        tone: key,
        y,
        value,
        text: value.toFixed(digits),
      });
    });
  });

  if (isNum(price)) {
    const y = yOf(price);
    labels.push({ kind: 'price', tone: 'price', y, value: price, text: '现价 ' + price.toFixed(digits) });
  }
  const placed = avoidLabelOverlap(labels, plotT + 6, plotB - 6, 13.5);
  const labelSvg = placed.map((entry) => (
    '<line class="ladder-label-tick is-' + entry.tone + '" x1="' + plotR + '" x2="' + (plotR + 6) +
    '" y1="' + entry.y.toFixed(1) + '" y2="' + entry.labelY.toFixed(1) + '"></line>' +
    '<text class="ladder-level-label is-' + entry.tone + '" x="' + (plotR + 10) + '" y="' +
    (entry.labelY + 4).toFixed(1) + '">' + esc(entry.text) + '</text>'
  )).join('');

  let priceLine = '';
  let priceChip = '';
  if (isNum(price)) {
    const y = yOf(price);
    priceLine = '<line class="ladder-price ladder-price-line" x1="' + plotL + '" x2="' + plotR +
      '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>';
    const chipText = '现价 ' + price.toFixed(digits);
    const chipWidth = Math.max(82, chipText.length * 7.2 + 18);
    const chipY = clamp(y, plotT + 12, plotB - 12);
    priceChip = '<g class="ladder-price-chip">' +
      '<rect x="' + (plotL + 8) + '" y="' + (chipY - 10).toFixed(1) + '" width="' + chipWidth.toFixed(1) + '" height="20" rx="5"></rect>' +
      '<text x="' + (plotL + 8 + chipWidth / 2).toFixed(1) + '" y="' + (chipY + 4).toFixed(1) + '" text-anchor="middle">' +
      esc(chipText) + '</text></g>';
  }

  const headerTitle = '120 日收盘价 + 主 / 辅助网格档位';
  const headerSub = '收盘 ' + esc(bars[0].date) + ' ~ ' + esc(lastBar.date);
  const counts = '主网格 ' + main.levels.length + ' 档 · 辅助网格 ' + aux.levels.length + ' 档';
  const header = '<text class="ladder-col-title" x="' + plotL + '" y="20">' + esc(headerTitle) + '</text>' +
    '<text class="ladder-col-sub" x="' + plotL + '" y="36">' + headerSub + '</text>' +
    '<text class="ladder-col-sub" x="' + plotR + '" y="20" text-anchor="end">' + esc(counts) + '</text>';

  const legend = '<div class="chart-legend">' +
    '<span><i class="swatch swatch-close"></i>120 日收盘</span>' +
    '<span><i class="swatch swatch-main"></i>主网格（实线）</span>' +
    '<span><i class="swatch swatch-aux"></i>辅助网格（虚线）</span>' +
    '<span><i class="swatch swatch-price"></i>现价</span>' +
    '<span class="chart-legend-note">' + esc(counts + ' · ' + n + ' 个交易日') + '</span></div>';

  const note = price == null
    ? '现价缺失；网格区间为色带，右侧为后端返回的真实价格。'
    : '主网格实线 / 辅助网格虚线叠在 120 日收盘价上；右侧价格标签已做避让。';

  return {
    html: '<div class="chart-wrap ladder-chart ladder-overlay">' +
      '<div class="ladder-scroll">' +
      '<svg class="chart-svg ladder-svg ladder-overlay-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' +
      esc('120 日收盘价与主/辅助网格档位叠加图：' + counts + '，' + n + ' 个交易日' +
        (isNum(price) ? '，现价 ' + price.toFixed(digits) : '')) + '">' +
      bands + header + gridLines + xLabels +
      '<path class="chart-line ladder-close-line" d="' + closePath + '"></path>' +
      levelLines +
      '<circle class="ladder-close-dot" cx="' + xOf(n - 1).toFixed(1) + '" cy="' + lastCloseY.toFixed(1) + '" r="3.4"></circle>' +
      priceLine + labelSvg + priceChip +
      '</svg></div>' + legend + '<p class="metric-caption ladder-note">' + esc(note) + '</p>' + '</div>',
  };
}

/**
 * 网格档位图。
 *
 * 有 `kline_tail`（120 根日线）时，按用户要求绘制「120 日收盘价 + 主网格实线 +
 * 辅助网格虚线 + 现价横线」的叠加图（像原网站）；没有 K 线时退回旧的等位阶梯图：
 * - 主 / 辅网格各占一列，各自按「档位序号」等距排列，每档一条横档 + 竖向连接线；
 * - 横档右侧标注后端返回的真实价格（不取整、不按价格比例缩放）；
 * - 主网格列用红色横线标注现价，辅助网格列用红色圆点做同样的序位标注；
 * - 保留主/辅区间色带、图例、档位数量；横向滚动交给外层容器。
 *
 * @param {{mainGrid?:object, auxGrid?:object, price?:number, digits?:number, klines?:any[]}} options
 */
export function gridLadder({ mainGrid, auxGrid, price, digits = 2, klines = [] } = {}) {
  const overlay = gridLadderOverlay({
    main: overlayColumn(mainGrid),
    aux: overlayColumn(auxGrid),
    price,
    digits,
    klines,
  });
  if (overlay) return overlay;

  const candidates = [
    { key: 'main', title: '主网格', levels: extractLevels(mainGrid).slice().sort((a, b) => a - b), range: gridRange(mainGrid) },
    { key: 'aux', title: '辅助网格', levels: extractLevels(auxGrid).slice().sort((a, b) => a - b), range: gridRange(auxGrid) },
  ];
  const columns = [];
  candidates.forEach((column) => {
    // 只有区间没有档位列表时，用区间端点兜底并注明（不伪造中间档位）。
    if (!column.levels.length && isNum(column.range.lower) && isNum(column.range.upper)) {
      column.levels = [column.range.lower, column.range.upper];
      column.endpointsOnly = true;
    }
    if (column.levels.length) columns.push(column);
  });
  if (!columns.length) return emptyChart('后端未返回档位或区间');

  const twoColumn = columns.length > 1;
  const W = twoColumn ? 780 : 620;
  const pitch = 30;
  const maxRows = Math.max(...columns.map((column) => column.levels.length));
  const TOP = 58;
  const plotH = Math.max(0, (maxRows - 1) * pitch);
  const H = TOP + plotH + 52;
  const geometry = twoColumn
    ? [{ rail: 150, end: 380, label: 388 }, { rail: 470, end: 700, label: 708 }]
    : [{ rail: 230, end: 470, label: 478 }];

  const yInColumn = (column, index) => TOP + (column.levels.length - 1 - index) * pitch;

  /** 把真实价格映射到「档位序号 + 小数」的序位区间（非价格比例）。 */
  function ordinalAt(column, value) {
    const levels = column.levels;
    const n = levels.length;
    if (!isNum(value) || !n) return { y: TOP, outside: null, index: 0 };
    if (n === 1) {
      const outside = value < levels[0] ? 'below' : value > levels[0] ? 'above' : null;
      return { y: yInColumn(column, 0), outside, index: 0 };
    }
    let index;
    let outside = null;
    if (value <= levels[0]) {
      const span = levels[1] - levels[0];
      index = span > 0 ? (value - levels[0]) / span : 0;
      if (index < 0) outside = 'below';
    } else if (value >= levels[n - 1]) {
      const span = levels[n - 1] - levels[n - 2];
      index = (n - 1) + (span > 0 ? (value - levels[n - 1]) / span : 0);
      if (index > n - 1) outside = 'above';
    } else {
      for (let i = 0; i < n - 1; i += 1) {
        if (value <= levels[i + 1]) {
          const span = levels[i + 1] - levels[i];
          index = i + (span > 0 ? (value - levels[i]) / span : 0);
          break;
        }
      }
    }
    const y = TOP + (n - 1 - index) * pitch;
    return { y, outside, index };
  }

  const clampToPlot = (y) => Math.min(TOP + plotH + 12, Math.max(TOP - 12, y));

  let bandRects = '';
  let railed = '';
  let rungs = '';
  let headers = '';
  let priceMarker = '';
  let priceChip = '';
  const notes = [];

  columns.forEach((column, columnIndex) => {
    const geo = geometry[columnIndex];
    const n = column.levels.length;
    const topY = yInColumn(column, n - 1);
    const bottomY = yInColumn(column, 0);
    const centerX = (geo.rail + geo.end) / 2;
    headers += '<text class="ladder-col-title" x="' + centerX.toFixed(1) + '" y="20" text-anchor="middle">' +
      esc(column.title) + ' · ' + n + ' 档</text>';
    if (isNum(column.range.lower) && isNum(column.range.upper)) {
      headers += '<text class="ladder-col-sub" x="' + centerX.toFixed(1) + '" y="36" text-anchor="middle">' +
        esc(column.range.lower.toFixed(digits) + ' ~ ' + column.range.upper.toFixed(digits)) + '</text>';
    }
    if (column.endpointsOnly) {
      headers += '<text class="ladder-col-sub is-warn" x="' + centerX.toFixed(1) + '" y="50" text-anchor="middle">仅区间端点</text>';
    }

    bandRects += '<rect class="ladder-band is-' + column.key + '" x="' + (geo.rail - 20) + '" y="' + (topY - 10).toFixed(1) +
      '" width="' + (geo.end - geo.rail + 40) + '" height="' + (bottomY - topY + 20).toFixed(1) + '" rx="8"></rect>';
    railed += '<line class="ladder-rail" x1="' + geo.rail + '" x2="' + geo.rail + '" y1="' + (topY - 10).toFixed(1) +
      '" y2="' + (bottomY + 10).toFixed(1) + '"></line>';

    column.levels.forEach((level, index) => {
      const y = yInColumn(column, index);
      rungs += '<line class="ladder-rung is-' + column.key + '" x1="' + geo.rail + '" x2="' + geo.end +
        '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
        '<circle class="ladder-dot is-' + column.key + '" cx="' + geo.rail + '" cy="' + y.toFixed(1) + '" r="3.2"></circle>' +
        '<text class="ladder-index" x="' + (geo.rail - 11) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">#' + (index + 1) + '</text>' +
        '<text class="ladder-label" x="' + (geo.label) + '" y="' + (y + 4).toFixed(1) + '">' + level.toFixed(digits) + '</text>';
    });

    if (isNum(price)) {
      const mapped = ordinalAt(column, price);
      const y = clampToPlot(mapped.y);
      if (column.key === 'main') {
        priceMarker += '<line class="ladder-price' + (mapped.outside ? ' is-outside' : '') + '" x1="' + (geo.rail - 14) +
          '" x2="' + (W - 12) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>';
        const chipWidth = Math.max(96, (('现价 ' + price.toFixed(digits)).length * 7.2) + 18);
        priceChip += '<g class="ladder-price-chip">' +
          '<rect x="8" y="' + (y - 10).toFixed(1) + '" width="' + chipWidth.toFixed(1) + '" height="20" rx="5"></rect>' +
          '<text x="' + (8 + chipWidth / 2).toFixed(1) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="middle">现价 ' +
          price.toFixed(digits) + '</text></g>';
        if (mapped.outside === 'below') notes.push('现价低于主网格最低档，红线停在最低档位置，不做越界推算');
        if (mapped.outside === 'above') notes.push('现价高于主网格最高档，红线停在最高档位置，不做越界推算');
      } else {
        priceMarker += '<line class="ladder-price is-dot" x1="' + (geo.rail - 15) + '" x2="' + (geo.rail + 15) +
          '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
          '<circle class="ladder-price-dot" cx="' + geo.rail + '" cy="' + y.toFixed(1) + '" r="4.2"></circle>';
        if (mapped.outside === 'below') notes.push('现价低于辅助网格下轨');
        if (mapped.outside === 'above') notes.push('现价高于辅助网格上轨');
      }
    }
  });

  const footer = notes.length
    ? '<text class="chart-axis-title is-warn" x="8" y="' + (H - 12) + '">' + esc(notes.join('；')) + '</text>'
    : '<text class="chart-axis-title" x="8" y="' + (H - 12) + '">主 / 辅助网格各自按档位序号等距排列；右侧为后端返回的真实价格，横档位置不代表价格比例。</text>';

  const counts = columns.map((column) => column.title + ' ' + column.levels.length + ' 档').join(' · ');
  const legend = '<div class="chart-legend">' +
    '<span><i class="swatch swatch-main"></i>主网格档位</span>' +
    (columns.some((column) => column.key === 'aux') ? '<span><i class="swatch swatch-aux"></i>辅助网格档位</span>' : '') +
    '<span><i class="swatch swatch-price"></i>现价（按档位序位插值）</span>' +
    '<span class="chart-legend-note">' + esc(counts) + '</span></div>';

  return {
    html: '<div class="chart-wrap ladder-chart">' +
      '<div class="ladder-scroll">' +
      '<svg class="chart-svg ladder-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' +
      esc('网格档位等位阶梯图：' + counts + (isNum(price) ? '；现价 ' + price.toFixed(digits) : '')) + '">' +
      bandRects + headers + railed + rungs + priceMarker + priceChip + footer +
      '</svg></div>' + legend + '</div>',
  };
}

/* ------------------------------------------------------------------ 回测权益 */

function normalizeEquity(backtest) {
  if (!backtest || typeof backtest !== 'object') return null;
  const curve = backtest.equity_curve || backtest.equity || backtest.curve;
  if (Array.isArray(curve) && curve.length) {
    const points = curve.map((item, index) => {
      const value = valueOfPoint(item);
      return value == null ? null : {
        date: dateOfPoint(item) || (Array.isArray(backtest.dates) ? backtest.dates[index] : ''),
        value,
      };
    }).filter(Boolean);
    if (points.length) return points;
  }
  if (curve && typeof curve === 'object' && Array.isArray(curve.equity)) {
    return curve.equity.map((value, index) => ({
      date: Array.isArray(curve.dates) ? curve.dates[index] : '',
      value,
    })).filter((point) => isNum(point.value));
  }
  return null;
}

/**
 * 回测权益曲线：主网格 / 辅助网格。
 */
export function equityChart({ backtest, capital } = {}) {
  const main = normalizeEquity(backtest && backtest.main);
  const aux = normalizeEquity(backtest && backtest.aux);
  const series = [];
  if (main && main.length) series.push({ name: '主网格', points: main, tone: 'main', bt: backtest.main });
  if (aux && aux.length) series.push({ name: '辅助网格', points: aux, tone: 'aux', bt: backtest.aux });
  if (!series.length) return emptyChart('后端未返回权益曲线');

  const all = [];
  series.forEach((item) => item.points.forEach((point) => all.push(point.value)));
  if (isNum(capital)) all.push(capital);
  let min = Math.min(...all);
  let max = Math.max(...all);
  if (min === max) {
    min -= 1;
    max += 1;
  }
  const pad = (max - min) * 0.08;
  min -= pad;
  max += pad;

  const W = 760;
  const H = 250;
  const L = 62;
  const R = 70;
  const T = 18;
  const B = 30;
  const iw = W - L - R;
  const ih = H - T - B;
  const n = Math.max(...series.map((item) => item.points.length));
  const xOf = (index) => L + iw * (n <= 1 ? 0 : index / (n - 1));
  const yOf = (value) => T + ih * (1 - (value - min) / (max - min));

  const gridLines = niceTicks(min, max, 4).map((value) => {
    const y = yOf(value);
    return '<line class="chart-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
      '<text class="chart-axis-text" x="' + (L - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">' +
      compactNumber(value, 1) + '</text>';
  }).join('');

  const paths = series.map((item) => {
    const path = item.points.map((point, index) => (index ? 'L' : 'M') + xOf(index).toFixed(1) + ',' + yOf(point.value).toFixed(1)).join(' ');
    return '<path class="chart-line chart-line-' + item.tone + '" d="' + path + '"></path>';
  }).join('');

  const endpointLabels = series.map((item) => {
    const last = item.points[item.points.length - 1];
    const y = yOf(last.value);
    return '<text class="chart-value-label chart-value-' + item.tone + '" x="' + (W - R + 7) + '" y="' + (y + 3.5).toFixed(1) + '">' +
      compactNumber(last.value, 1) + '</text>';
  }).join('');

  const baseline = isNum(capital)
    ? '<line class="chart-baseline" x1="' + L + '" x2="' + (W - R) + '" y1="' + yOf(capital).toFixed(1) + '" y2="' + yOf(capital).toFixed(1) + '"></line>'
    : '';

  const dates = series[0].points.map((point) => point.date);
  const positions = [0, Math.floor((n - 1) / 2), n - 1].filter((value, index, list) => list.indexOf(value) === index);
  const xLabels = positions.map((index) => {
    const anchor = index === n - 1 ? 'end' : index === 0 ? 'start' : 'middle';
    return '<text class="chart-axis-text" x="' + xOf(index).toFixed(1) + '" y="' + (H - 8) + '" text-anchor="' + anchor + '">' +
      esc(shortDate(dates[index])) + '</text>';
  }).join('');

  let stopMarks = '';
  series.forEach((item) => {
    if (!item.bt || !item.bt.stop_triggered) return;
    const stopDate = item.bt.stop_date;
    const index = dates.indexOf(stopDate);
    if (index < 0) return;
    stopMarks += '<line class="chart-stop" x1="' + xOf(index).toFixed(1) + '" x2="' + xOf(index).toFixed(1) +
      '" y1="' + T + '" y2="' + (T + ih) + '"></line>';
  });

  const legend = '<div class="chart-legend">' + series.map((item) => {
    const returnPct = item.bt && isNum(item.bt.return_pct) ? item.bt.return_pct : null;
    return '<span><i class="swatch swatch-' + item.tone + '"></i>' + item.name +
      (returnPct == null ? '' : '（' + (returnPct > 0 ? '+' : '') + returnPct.toFixed(2) + '%）') + '</span>';
  }).join('') + '</div>';

  return {
    html: '<div class="chart-wrap">' +
      '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="回测权益曲线">' +
      gridLines + xLabels + baseline + stopMarks + paths + endpointLabels +
      '<text class="chart-axis-title" x="' + L + '" y="' + (H - 8) + '"></text>' +
      '</svg>' + legend + '</div>',
  };
}

/* ------------------------------------------------------------------ 单序列权益曲线 */

/**
 * 5 分钟回测的单序列权益曲线（可选叠加收盘价，右轴）。
 * 只消费后端 `equity: [{date, equity, price}]`，前端不做任何净值换算。
 *
 * @param {{equity?:any[], capital?:number, digits?:number}} options
 */
export function backtestEquityChart({ equity = [], capital, digits = 2 } = {}) {
  const rawPoints = arrayOf(equity).map((item, index) => {
    if (!item || typeof item !== 'object') return null;
    const value = isNum(item.equity) ? item.equity : valueOfPoint(item);
    if (value == null) return null;
    return {
      date: dateOfPoint(item) || String(index + 1),
      stamp: item.timestamp || item.date || item.time || '',
      day: item.trading_day || '',
      value,
      price: isNum(item.price) ? item.price : (isNum(item.close) ? item.close : null),
    };
  }).filter(Boolean);
  // 5 分钟回测的 equity_curve 是逐 bar 的（可能上万点）：按 trading_day 取每日最后一个点，
  // 再按需等距抽稀。只做展示降采样，不重算任何净值。
  const points = (() => {
    if (rawPoints.length <= 900) return rawPoints;
    const byDay = new Map();
    rawPoints.forEach((point) => {
      const key = point.day || point.date;
      byDay.set(key, point);
    });
    let sampled = Array.from(byDay.values());
    if (sampled.length < 2) sampled = rawPoints;
    if (sampled.length > 900) {
      const step = Math.ceil(sampled.length / 900);
      sampled = sampled.filter((point, index) => index % step === 0 || index === sampled.length - 1);
    }
    return sampled;
  })();
  if (points.length < 2) return emptyChart('后端未返回足够的权益曲线（至少 2 个点）');

  const equityValues = points.map((point) => point.value);
  if (isNum(capital)) equityValues.push(capital);
  let min = Math.min(...equityValues);
  let max = Math.max(...equityValues);
  if (min === max) {
    min -= Math.max(1, Math.abs(min) * 0.01);
    max += Math.max(1, Math.abs(max) * 0.01);
  }
  const pad = (max - min) * 0.08;
  min -= pad;
  max += pad;

  const pricePoints = points.filter((point) => isNum(point.price));
  const hasPrice = pricePoints.length >= Math.max(2, Math.floor(points.length * 0.6));
  let priceMin = 0;
  let priceMax = 1;
  if (hasPrice) {
    priceMin = Math.min(...pricePoints.map((point) => point.price));
    priceMax = Math.max(...pricePoints.map((point) => point.price));
    if (priceMin === priceMax) {
      priceMin *= 0.99;
      priceMax *= 1.01;
    }
  }

  const W = 780;
  const H = 268;
  const L = 66;
  const R = 70;
  const T = 18;
  const B = 30;
  const iw = W - L - R;
  const ih = H - T - B;
  const n = points.length;
  const xOf = (index) => L + iw * (index / (n - 1));
  const yOf = (value) => T + ih * (1 - (value - min) / (max - min));
  const yPrice = (value) => T + ih * (1 - (value - priceMin) / (priceMax - priceMin));

  const gridLines = niceTicks(min, max, 4).map((value) => {
    const y = yOf(value);
    return '<line class="chart-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '"></line>' +
      '<text class="chart-axis-text" x="' + (L - 7) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">' +
      compactNumber(value, 2) + '</text>';
  }).join('');

  const positions = [0, Math.floor((n - 1) / 2), n - 1].filter((value, index, list) => list.indexOf(value) === index);
  const xLabels = positions.map((index) => {
    const anchor = index === n - 1 ? 'end' : index === 0 ? 'start' : 'middle';
    return '<text class="chart-axis-text" x="' + xOf(index).toFixed(1) + '" y="' + (H - 9) + '" text-anchor="' + anchor + '">' +
      esc(shortDate(points[index].date)) + '</text>';
  }).join('');

  const equityPath = linePath(points.map((point) => point.value), xOf, yOf);
  const areaPath = equityPath
    ? equityPath + ' L' + xOf(n - 1).toFixed(1) + ',' + (T + ih).toFixed(1) + ' L' + xOf(0).toFixed(1) + ',' + (T + ih).toFixed(1) + ' Z'
    : '';
  const pricePath = hasPrice
    ? linePath(points.map((point) => (isNum(point.price) ? point.price : null)), xOf, (value) => yPrice(value))
    : '';

  const baseline = isNum(capital)
    ? '<line class="chart-baseline" x1="' + L + '" x2="' + (W - R) + '" y1="' + yOf(capital).toFixed(1) + '" y2="' + yOf(capital).toFixed(1) + '"></line>' +
      '<text class="chart-baseline-label" x="' + (L - 7) + '" y="' + (yOf(capital) + 3.5).toFixed(1) + '" text-anchor="end">本金</text>'
    : '';

  const lastPoint = points[n - 1];
  const lastMarker = '<circle class="chart-dot-last" cx="' + xOf(n - 1).toFixed(1) + '" cy="' + yOf(lastPoint.value).toFixed(1) +
    '" r="3.6"></circle>' +
    '<text class="chart-value-label" x="' + (W - R + 7) + '" y="' + (yOf(lastPoint.value) + 3.5).toFixed(1) + '">' +
    compactNumber(lastPoint.value, 1) + '</text>';

  const priceAxis = hasPrice
    ? '<text class="chart-axis-text is-price" x="' + (W - R + 7) + '" y="' + (T + 8) + '">' + priceMax.toFixed(digits) + '</text>' +
      '<text class="chart-axis-text is-price" x="' + (W - R + 7) + '" y="' + (T + ih) + '">' + priceMin.toFixed(digits) + '</text>'
    : '';

  const svg =
    '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="回测权益曲线，共 ' + n + ' 个交易日">' +
    gridLines + xLabels + baseline +
    (areaPath ? '<path class="chart-area" d="' + areaPath + '"></path>' : '') +
    (pricePath ? '<path class="chart-line chart-line-price" d="' + pricePath + '"></path>' : '') +
    '<path class="chart-line chart-line-main" d="' + equityPath + '"></path>' +
    lastMarker + priceAxis +
    '<line class="chart-guide" x1="0" x2="0" y1="' + T + '" y2="' + (T + ih) + '" visibility="hidden"></line>' +
    '<circle class="chart-dot" cx="0" cy="0" r="4.2" visibility="hidden"></circle>' +
    '<rect class="chart-hit" x="' + L + '" y="' + T + '" width="' + iw + '" height="' + ih + '" fill="transparent"></rect>' +
    '</svg>';

  const legend = '<div class="chart-legend">' +
    '<span><i class="swatch swatch-main"></i>权益</span>' +
    (hasPrice ? '<span><i class="swatch swatch-price-line"></i>收盘价（右轴）</span>' : '') +
    '<span class="chart-legend-note">' + esc(points[0].date) + ' ~ ' + esc(lastPoint.date) + ' · ' + n + ' 个交易日</span>' +
    '</div>';

  const html = '<div class="chart-wrap equity-chart">' + svg + '<div class="chart-tooltip" hidden></div>' + legend + '</div>';

  function mount(container) {
    if (!container) return;
    const svgEl = container.querySelector('.chart-svg');
    const tip = container.querySelector('.chart-tooltip');
    const guide = container.querySelector('.chart-guide');
    const dot = container.querySelector('.chart-dot');
    if (!svgEl || !tip || !guide || !dot) return;

    const show = (index) => {
      const point = points[index];
      if (!point) return;
      const x = xOf(index);
      guide.setAttribute('x1', x.toFixed(1));
      guide.setAttribute('x2', x.toFixed(1));
      guide.setAttribute('visibility', 'visible');
      dot.setAttribute('cx', x.toFixed(1));
      dot.setAttribute('cy', yOf(point.value).toFixed(1));
      dot.setAttribute('visibility', 'visible');
      const rows = [
        '<div class="tip-date">' + esc(point.day || point.date) + (() => {
          const match = String(point.stamp || '').match(/[T ](\d{2}:\d{2})/);
          return match ? ' ' + esc(match[1]) : '';
        })() + '</div>',
        '<div class="tip-row"><span>权益</span><b>' + compactNumber(point.value, 2) + '</b></div>',
      ];
      if (isNum(point.price)) rows.push('<div class="tip-row"><span>收盘价</span><b>' + point.price.toFixed(digits) + '</b></div>');
      tip.innerHTML = rows.join('');
      tip.hidden = false;
      const svgRect = svgEl.getBoundingClientRect();
      const wrapRect = container.getBoundingClientRect();
      const ratio = n <= 1 ? 0 : index / (n - 1);
      const px = (svgRect.left - wrapRect.left) + ratio * svgRect.width;
      const half = tip.offsetWidth / 2;
      tip.style.left = clamp(px, half + 6, Math.max(half + 6, wrapRect.width - half - 6)) + 'px';
      tip.style.top = '8px';
    };

    svgEl.addEventListener('pointermove', (event) => {
      const rect = svgEl.getBoundingClientRect();
      if (!rect.width) return;
      const ratio = clamp((event.clientX - rect.left) / rect.width, 0, 1);
      show(Math.round(ratio * (n - 1)));
    });
    svgEl.addEventListener('pointerleave', () => {
      tip.hidden = true;
      guide.setAttribute('visibility', 'hidden');
      dot.setAttribute('visibility', 'hidden');
    });
  }

  return { html, mount };
}

/* ------------------------------------------------------------------ 分组柱状图 */

/**
 * 横向分组柱状图（正负发散）。
 * @param {{items:{label:string,value:number,sub?:string}[], unit?:string, height?:number}} options
 */
export function groupBars({ items = [], unit = '亿元', height } = {}) {
  const rows = arrayOf(items)
    .filter((item) => isNum(item.value))
    .sort((a, b) => b.value - a.value);
  if (!rows.length) return emptyChart('当前口径下没有可展示的分组数据');

  const W = 760;
  const rowH = 34;
  const H = height || Math.max(180, rows.length * rowH + 46);
  const L = 152;
  const R = 84;
  const T = 16;
  const B = 30;
  const plotW = W - L - R;
  const maxAbs = Math.max(...rows.map((item) => Math.abs(item.value)), 1);
  const zeroX = L + plotW / 2;
  const xOf = (value) => zeroX + (value / maxAbs) * (plotW / 2) * 0.9;
  const valueX = W - R + 10;

  const rowsHtml = rows.map((item, index) => {
    const y = T + index * rowH + 8;
    const x = xOf(item.value);
    const left = Math.min(zeroX, x);
    const width = Math.max(1.5, Math.abs(x - zeroX));
    const tone = item.value >= 0 ? 'up' : 'down';
    const label = item.label + (item.sub ? ' · ' + item.sub : '');
    return '<g class="flow-bar-group">' +
      '<title>' + esc(item.label + '：' + item.value.toFixed(2) + unit) + '</title>' +
      '<text class="flow-label" x="' + (L - 10) + '" y="' + (y + 11) + '" text-anchor="end">' + esc(label) + '</text>' +
      '<rect class="flow-bar is-' + tone + '" x="' + left.toFixed(1) + '" y="' + y + '" width="' + width.toFixed(1) +
      '" height="16" rx="2"></rect>' +
      '<text class="flow-value is-' + tone + '" x="' + valueX + '" y="' + (y + 11) + '" text-anchor="start">' +
      (item.value > 0 ? '+' : '') + item.value.toFixed(2) + '</text>' +
      '</g>';
  }).join('');

  const tickValues = [maxAbs, maxAbs / 2, 0, -maxAbs / 2, -maxAbs];
  const ticks = tickValues.map((value) => {
    const x = xOf(value);
    return '<line class="chart-grid" x1="' + x.toFixed(1) + '" x2="' + x.toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '"></line>' +
      '<text class="chart-axis-text" x="' + x.toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle">' + value.toFixed(1) + '</text>';
  }).join('');

  return {
    html: '<div class="chart-wrap flow-chart">' +
      '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="分组净申赎柱状图（单位：' + esc(unit) + '）">' +
      ticks + '<line class="flow-zero" x1="' + zeroX.toFixed(1) + '" x2="' + zeroX.toFixed(1) + '" y1="' + T + '" y2="' + (H - B) + '"></line>' +
      rowsHtml +
      '</svg></div>',
  };
}

/* ------------------------------------------------------------------ 热力图 */

function bucketOf(value, min, max) {
  if (!isNum(value)) return -1;
  if (max === min) return 2;
  const ratio = (value - min) / (max - min);
  return clamp(Math.floor(ratio * 5), 0, 4);
}

/**
 * 通用矩阵热力图。cells 支持 [y][x] 或 [x][y]，也可传 cellAt(xi,yi)。
 * @param {object} options
 */
export function heatmap({
  xLabels = [],
  yLabels = [],
  cells = null,
  cellAt = null,
  valueFormat = (value) => (isNum(value) ? value.toFixed(2) : '—'),
  ariaLabel = '热力图',
  xTitle = '',
  yTitle = '',
  minValue = null,
  maxValue = null,
  cellAttrs = null,
} = {}) {
  const xs = arrayOf(xLabels);
  const ys = arrayOf(yLabels);
  if (!xs.length || !ys.length) return emptyChart('矩阵数据为空');

  const getter = typeof cellAt === 'function'
    ? cellAt
    : (xi, yi) => {
      const matrix = arrayOf(cells);
      if (!matrix.length) return null;
      if (matrix.length === ys.length) return matrix[yi] ? matrix[yi][xi] : null;
      if (matrix[0] && matrix[0].length === ys.length) return matrix[xi] ? matrix[xi][yi] : null;
      return matrix[yi] ? matrix[yi][xi] : null;
    };

  const values = [];
  for (let yi = 0; yi < ys.length; yi += 1) {
    for (let xi = 0; xi < xs.length; xi += 1) {
      const value = getter(xi, yi);
      if (isNum(value)) values.push(value);
    }
  }
  if (!values.length) return emptyChart('矩阵无可用的数值');

  const min = isNum(minValue) ? minValue : Math.min(...values);
  const max = isNum(maxValue) ? maxValue : Math.max(...values);

  const left = 90;
  const top = 26;
  const right = 26;
  const bottom = 34;
  const W = 760;
  const cellW = (W - left - right) / xs.length;
  const cellH = clamp(300 / ys.length, 26, 44);
  const H = top + cellH * ys.length + bottom;

  const xLabelsHtml = xs.map((label, xi) => {
    const x = left + cellW * xi + cellW / 2;
    return '<text class="heat-axis-text" x="' + x.toFixed(1) + '" y="' + (top - 8) + '" text-anchor="middle">' + esc(label) + '</text>';
  }).join('');
  const yLabelsHtml = ys.map((label, yi) => {
    const y = top + cellH * yi + cellH / 2 + 4;
    return '<text class="heat-axis-text" x="' + (left - 10) + '" y="' + y.toFixed(1) + '" text-anchor="end">' + esc(label) + '</text>';
  }).join('');

  let cellsHtml = '';
  for (let yi = 0; yi < ys.length; yi += 1) {
    for (let xi = 0; xi < xs.length; xi += 1) {
      const value = getter(xi, yi);
      const bucket = bucketOf(value, min, max);
      const x = left + cellW * xi;
      const y = top + cellH * yi;
      const attrs = typeof cellAttrs === 'function' ? (cellAttrs(xi, yi, value) || '') : '';
      const strong = bucket >= 3 ? ' heat-strong' : '';
      cellsHtml += '<g class="heat-cell' + (bucket < 0 ? ' is-empty' : ' heat-' + bucket) + '"' + attrs + '>' +
        '<title>' + esc(ys[yi] + ' × ' + xs[xi] + '：' + valueFormat(value)) + '</title>' +
        '<rect x="' + (x + 1.5).toFixed(1) + '" y="' + (y + 1.5).toFixed(1) + '" width="' + Math.max(1, cellW - 3).toFixed(1) +
        '" height="' + Math.max(1, cellH - 3).toFixed(1) + '" rx="3"></rect>' +
        '<text class="heat-value' + strong + '" x="' + (x + cellW / 2).toFixed(1) + '" y="' + (y + cellH / 2 + 4).toFixed(1) +
        '" text-anchor="middle">' + esc(valueFormat(value)) + '</text>' +
        '</g>';
    }
  }

  const legend = '<div class="heat-legend">' +
    '<span class="heat-legend-label">低</span>' +
    '<i class="heat-0"></i><i class="heat-1"></i><i class="heat-2"></i><i class="heat-3"></i><i class="heat-4"></i>' +
    '<span class="heat-legend-label">高</span>' +
    '<span class="heat-legend-range">' + esc(valueFormat(min)) + ' ~ ' + esc(valueFormat(max)) + '</span>' +
    '</div>';

  return {
    html: '<div class="chart-wrap heatmap-chart">' +
      '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(ariaLabel) + '">' +
      xLabelsHtml + yLabelsHtml + cellsHtml +
      (xTitle ? '<text class="chart-axis-title" x="' + left + '" y="' + (H - 8) + '">' + esc(xTitle) + '</text>' : '') +
      (yTitle ? '<text class="chart-axis-title" x="' + (left - 10) + '" y="' + (top - 16) + '" text-anchor="end">' + esc(yTitle) + '</text>' : '') +
      '</svg>' + legend + '</div>',
  };
}

/* ------------------------------------------------------------------ 韦恩图 */

/**
 * 两个集合的韦恩示意。counts 均可缺失，缺失时以等大圆表示。
 */
export function vennDiagram({ aLabel, bLabel, inter, onlyA, onlyB, aText, bText, interText } = {}) {
  const aCount = isNum(onlyA) ? onlyA : 0;
  const bCount = isNum(onlyB) ? onlyB : 0;
  const iCount = isNum(inter) ? inter : 0;
  const sizeA = aCount + iCount;
  const sizeB = bCount + iCount;
  const maxSize = Math.max(sizeA, sizeB, 1);
  const radiusA = 62 + 46 * Math.sqrt(sizeA / maxSize || 0);
  const radiusB = 62 + 46 * Math.sqrt(sizeB / maxSize || 0);
  const W = 640;
  const H = 320;
  const cxA = 248;
  const cxB = 392;
  const cy = 158;
  const labelA = aText || aLabel || 'A';
  const labelB = bText || bLabel || 'B';
  const leftValue = isNum(onlyA) ? onlyA.toLocaleString('zh-CN') : '—';
  const rightValue = isNum(onlyB) ? onlyB.toLocaleString('zh-CN') : '—';
  const interValue = isNum(inter) ? inter.toLocaleString('zh-CN') : (interText || '—');

  const html = '<div class="chart-wrap venn-chart">' +
    '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc('集合重叠：' + labelA + ' 与 ' + labelB) + '">' +
    '<circle class="venn-circle is-a" cx="' + cxA + '" cy="' + cy + '" r="' + radiusA.toFixed(1) + '"></circle>' +
    '<circle class="venn-circle is-b" cx="' + cxB + '" cy="' + cy + '" r="' + radiusB.toFixed(1) + '"></circle>' +
    '<text class="venn-name is-a" x="' + (cxA - 76) + '" y="' + (cy - 104) + '" text-anchor="middle">' + esc(labelA) + '</text>' +
    '<text class="venn-name is-b" x="' + (cxB + 76) + '" y="' + (cy - 104) + '" text-anchor="middle">' + esc(labelB) + '</text>' +
    '<text class="venn-count" x="' + (cxA - 64) + '" y="' + (cy + 6) + '" text-anchor="middle">' + esc(leftValue) + '</text>' +
    '<text class="venn-count" x="' + (cxB + 64) + '" y="' + (cy + 6) + '" text-anchor="middle">' + esc(rightValue) + '</text>' +
    '<text class="venn-count inter" x="' + ((cxA + cxB) / 2) + '" y="' + (cy + 6) + '" text-anchor="middle">' + esc(interValue) + '</text>' +
    '<text class="venn-sub" x="' + (cxA - 64) + '" y="' + (cy + 26) + '" text-anchor="middle">仅 ' + esc(aLabel || 'A') + '</text>' +
    '<text class="venn-sub" x="' + (cxB + 64) + '" y="' + (cy + 26) + '" text-anchor="middle">仅 ' + esc(bLabel || 'B') + '</text>' +
    '<text class="venn-sub" x="' + ((cxA + cxB) / 2) + '" y="' + (cy + 26) + '" text-anchor="middle">交集</text>' +
    '</svg></div>';

  return { html };
}

/* ------------------------------------------------------------------ 重叠集合比例条与板块分布图 */

/**
 * 紧凑型水平集合比例条（仅 A / 交集 / 仅 B），用于替代占地过大的韦恩图。
 */
export function overlapSetBar({ aName = 'A', bName = 'B', onlyA = 0, inter = 0, onlyB = 0 } = {}) {
  const a = isNum(onlyA) ? Math.max(0, onlyA) : 0;
  const i = isNum(inter) ? Math.max(0, inter) : 0;
  const b = isNum(onlyB) ? Math.max(0, onlyB) : 0;
  const total = a + i + b;
  if (!total) {
    return { html: '<div class="ov-setbar-empty muted">暂无集合构成数据</div>' };
  }
  const pctA = (a / total) * 100;
  const pctI = (i / total) * 100;
  const pctB = (b / total) * 100;
  const fmt = (n) => n.toLocaleString('zh-CN');
  const fmtPct = (p) => p.toFixed(1) + '%';

  const html =
    '<div class="ov-setbar" role="img" aria-label="' +
    esc('集合比例：仅 ' + aName + ' ' + fmt(a) + ' 只，交集 ' + fmt(i) + ' 只，仅 ' + bName + ' ' + fmt(b) + ' 只') + '">' +
    '  <div class="ov-setbar-track">' +
    (a > 0 ? '<div class="ov-setbar-seg is-a" style="width:' + pctA.toFixed(2) + '%" title="仅 ' + esc(aName) + '：' + fmt(a) + ' 只 (' + fmtPct(pctA) + ')"></div>' : '') +
    (i > 0 ? '<div class="ov-setbar-seg is-inter" style="width:' + pctI.toFixed(2) + '%" title="交集：' + fmt(i) + ' 只 (' + fmtPct(pctI) + ')"></div>' : '') +
    (b > 0 ? '<div class="ov-setbar-seg is-b" style="width:' + pctB.toFixed(2) + '%" title="仅 ' + esc(bName) + '：' + fmt(b) + ' 只 (' + fmtPct(pctB) + ')"></div>' : '') +
    '  </div>' +
    '  <div class="ov-setbar-legend">' +
    '    <span class="ov-leg-item"><i class="ov-dot is-a"></i>仅 ' + esc(aName) + ' <b>' + fmt(a) + '</b> <span class="muted">(' + fmtPct(pctA) + ')</span></span>' +
    '    <span class="ov-leg-item"><i class="ov-dot is-inter"></i>交集 <b>' + fmt(i) + '</b> <span class="muted">(' + fmtPct(pctI) + ')</span></span>' +
    '    <span class="ov-leg-item"><i class="ov-dot is-b"></i>仅 ' + esc(bName) + ' <b>' + fmt(b) + '</b> <span class="muted">(' + fmtPct(pctB) + ')</span></span>' +
    '  </div>' +
    '</div>';

  return { html };
}

/**
 * 成分板块分布堆叠条形图（按沪市主板/深市主板/创业板/科创板/北交所等展示仅A/交集/仅B数量）。
 */
export function boardCompareChart({ items = [], aName = 'A', bName = 'B' } = {}) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) {
    return { html: '<div class="muted">暂无板块分布数据</div>' };
  }
  const maxTotal = Math.max(...list.map((d) => (d.only_a || 0) + (d.inter || 0) + (d.only_b || 0)), 1);
  const fmt = (n) => Number(n || 0).toLocaleString('zh-CN');

  const rowsHtml = list.map((d) => {
    const a = Number(d.only_a || 0);
    const i = Number(d.inter || 0);
    const b = Number(d.only_b || 0);
    const sum = a + i + b;
    const wA = (a / maxTotal) * 100;
    const wI = (i / maxTotal) * 100;
    const wB = (b / maxTotal) * 100;
    const tip = `${d.board}：交集 ${fmt(i)} 只 · 仅${aName} ${fmt(a)} 只 · 仅${bName} ${fmt(b)} 只`;
    return (
      '<div class="ov-board-row" title="' + esc(tip) + '">' +
      '  <div class="ov-board-name">' + esc(d.board) + '</div>' +
      '  <div class="ov-board-track">' +
      (a > 0 ? '<div class="ov-board-seg is-a" style="width:' + wA.toFixed(2) + '%">' + (wA > 7 ? '<span>' + fmt(a) + '</span>' : '') + '</div>' : '') +
      (i > 0 ? '<div class="ov-board-seg is-inter" style="width:' + wI.toFixed(2) + '%">' + (wI > 7 ? '<span>' + fmt(i) + '</span>' : '') + '</div>' : '') +
      (b > 0 ? '<div class="ov-board-seg is-b" style="width:' + wB.toFixed(2) + '%">' + (wB > 7 ? '<span>' + fmt(b) + '</span>' : '') + '</div>' : '') +
      '  </div>' +
      '  <div class="ov-board-vals mono">' +
      '    <span class="is-inter">' + fmt(i) + '</span>' +
      '    <span class="muted"> / ' + fmt(sum) + '</span>' +
      '  </div>' +
      '</div>'
    );
  }).join('');

  const html =
    '<div class="ov-board-chart">' +
    '  <div class="ov-board-legend">' +
    '    <span class="ov-leg-item"><i class="ov-dot is-a"></i>仅 ' + esc(aName) + '</span>' +
    '    <span class="ov-leg-item"><i class="ov-dot is-inter"></i>交集</span>' +
    '    <span class="ov-leg-item"><i class="ov-dot is-b"></i>仅 ' + esc(bName) + '</span>' +
    '    <span class="ov-board-unit muted">右侧数值：交集 / 板块并集</span>' +
    '  </div>' +
    '  <div class="ov-board-rows">' + rowsHtml + '</div>' +
    '</div>';

  return { html };
}

/**
 * 行业权重对比条形图（当后端返回 ind_dist 时展示 Top 行业在 A 与 B 中的权重对比）。
 */
export function industryCompareChart({ items = [], aName = 'A', bName = 'B', limit = 12 } = {}) {
  const list = (Array.isArray(items) ? items : [])
    .filter((d) => isNum(d.a) || isNum(d.b))
    .slice()
    .sort((x, y) => Math.max(y.a || 0, y.b || 0) - Math.max(x.a || 0, x.b || 0))
    .slice(0, limit);
  if (!list.length) {
    return { html: '<div class="muted">暂无行业分布数据</div>' };
  }
  const maxW = Math.max(...list.map((d) => Math.max(d.a || 0, d.b || 0)), 0.01);
  const pctStr = (v) => (isNum(v) ? (v * 100).toFixed(1) + '%' : '—');

  const rowsHtml = list.map((d) => {
    const wa = isNum(d.a) ? (d.a / maxW) * 100 : 0;
    const wb = isNum(d.b) ? (d.b / maxW) * 100 : 0;
    return (
      '<div class="ov-ind-row">' +
      '  <div class="ov-board-name">' + esc(d.ind) + '</div>' +
      '  <div class="ov-ind-bars">' +
      '    <div class="ov-ind-bar-wrap"><div class="ov-ind-bar is-a" style="width:' + wa.toFixed(2) + '%"></div><span class="mono">' + pctStr(d.a) + '</span></div>' +
      '    <div class="ov-ind-bar-wrap"><div class="ov-ind-bar is-b" style="width:' + wb.toFixed(2) + '%"></div><span class="mono">' + pctStr(d.b) + '</span></div>' +
      '  </div>' +
      '</div>'
    );
  }).join('');

  const html =
    '<div class="ov-board-chart">' +
    '  <div class="ov-board-legend">' +
    '    <span class="ov-leg-item"><i class="ov-dot is-a"></i>' + esc(aName) + '</span>' +
    '    <span class="ov-leg-item"><i class="ov-dot is-b"></i>' + esc(bName) + '</span>' +
    '    <span class="ov-board-unit muted">权重占比对比（Top ' + list.length + '）</span>' +
    '  </div>' +
    '  <div class="ov-board-rows">' + rowsHtml + '</div>' +
    '</div>';

  return { html };
}

/* ------------------------------------------------------------------ 主力资金流向趋势图 */

/**
 * 四大主力资金累计流向趋势图（单选某类主力时叠加每日净流向柱状图；支持叠加沪深300指数走势）。
 */
export function mainForceTrendChart({
  dates = [],
  forces = {},
  benchmark = null,
  definitions = [],
  selectedForce = 'all',
  showBenchmark = true,
} = {}) {
  const n = Array.isArray(dates) ? dates.length : 0;
  if (!n) {
    return { html: '<div class="muted">暂无主力资金趋势数据</div>' };
  }

  const defs = (Array.isArray(definitions) && definitions.length ? definitions : [
    { id: 'national_team', short_name: '国家队/汇金', color: '#dc2626' },
    { id: 'bank_insurer', short_name: '银行/险资/社保', color: '#2563eb' },
    { id: 'institution', short_name: '机构/公募', color: '#059669' },
    { id: 'hot_money', short_name: '活跃游资', color: '#d97706' },
  ]);

  const activeDefs = selectedForce && selectedForce !== 'all'
    ? defs.filter((d) => d.id === selectedForce)
    : defs;

  // 转换为亿元并计算累计流向
  const cumSeries = {};
  const dailySeries = {};
  let minVal = 0;
  let maxVal = 0;

  activeDefs.forEach((d) => {
    const raw = Array.isArray(forces[d.id]) ? forces[d.id] : [];
    let acc = 0;
    const cum = [];
    const daily = [];
    for (let i = 0; i < n; i += 1) {
      const v = isNum(raw[i]) ? raw[i] / 1e8 : 0;
      daily.push(v);
      acc += v;
      cum.push(acc);
      if (acc < minVal) minVal = acc;
      if (acc > maxVal) maxVal = acc;
      if (activeDefs.length === 1) {
        if (v < minVal) minVal = v;
        if (v > maxVal) maxVal = v;
      }
    }
    cumSeries[d.id] = cum;
    dailySeries[d.id] = daily;
  });

  if (maxVal === minVal) {
    maxVal += 10;
    minVal -= 10;
  } else {
    const pad = (maxVal - minVal) * 0.1;
    maxVal += pad;
    minVal -= pad;
  }

  const W = 720;
  const H = 290;
  const padL = 56;
  const padR = showBenchmark ? 48 : 18;
  const padT = 18;
  const padB = 34;
  const plotW = W - padL - padR;
  const plotH = H - padT - padB;
  const xAt = (i) => (n <= 1 ? padL + plotW / 2 : padL + (i / (n - 1)) * plotW);
  const yAt = (v) => padT + ((maxVal - v) / (maxVal - minVal)) * plotH;
  const zeroY = yAt(0);

  // 网格线与 Y 轴刻度
  const gridLines = [];
  for (let k = 0; k <= 4; k += 1) {
    const v = minVal + ((maxVal - minVal) * k) / 4;
    const y = yAt(v);
    gridLines.push(
      '<line class="tf-grid-line" x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '"></line>' +
      '<text class="tf-axis-text" x="' + (padL - 8) + '" y="' + (y + 3.5).toFixed(1) + '" text-anchor="end">' + v.toFixed(0) + '</text>'
    );
  }

  // 零轴
  const zeroLine = (minVal < 0 && maxVal > 0)
    ? '<line class="tf-zero-line" x1="' + padL + '" y1="' + zeroY.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + zeroY.toFixed(1) + '"></line>'
    : '';

  // 单主力模式绘制每日净流向柱
  let barsHtml = '';
  if (activeDefs.length === 1) {
    const d = activeDefs[0];
    const daily = dailySeries[d.id] || [];
    const barW = Math.max(2, Math.min(12, (plotW / Math.max(n, 1)) * 0.56));
    barsHtml = daily.map((v, i) => {
      const x = xAt(i) - barW / 2;
      const y = v >= 0 ? yAt(v) : zeroY;
      const h = Math.max(1, Math.abs(yAt(v) - zeroY));
      const fill = v >= 0 ? '#ef4444' : '#16a34a';
      return '<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + barW.toFixed(1) +
        '" height="' + h.toFixed(1) + '" fill="' + fill + '" fill-opacity="0.24" rx="1">' +
        '<title>' + esc(dates[i]) + ' 当日：' + (v >= 0 ? '+' : '') + v.toFixed(2) + ' 亿元</title></rect>';
    }).join('');
  }

  // 累计折线
  const linesHtml = activeDefs.map((d) => {
    const pts = (cumSeries[d.id] || []).map((v, i) => xAt(i).toFixed(1) + ',' + yAt(v).toFixed(1)).join(' ');
    return '<polyline fill="none" stroke="' + esc(d.color || '#1d4ed8') + '" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" points="' + pts + '"></polyline>';
  }).join('');

  // 沪深300 归一化走势（从窗口首日起算涨跌幅 %）
  let benchHtml = '';
  let rightAxisHtml = '';
  if (showBenchmark && benchmark && Array.isArray(benchmark.close)) {
    const closes = benchmark.close;
    const base = closes.find((c) => isNum(c) && c > 0);
    if (base) {
      const pcts = closes.map((c) => (isNum(c) && c > 0 ? ((c - base) / base) * 100 : null));
      const validPcts = pcts.filter((v) => isNum(v));
      if (validPcts.length >= 2) {
        let bMin = Math.min(...validPcts, 0);
        let bMax = Math.max(...validPcts, 0);
        if (bMax === bMin) {
          bMax += 2;
          bMin -= 2;
        } else {
          const bPad = (bMax - bMin) * 0.12;
          bMax += bPad;
          bMin -= bPad;
        }
        const byAt = (v) => padT + ((bMax - v) / (bMax - bMin)) * plotH;
        const pts = [];
        pcts.forEach((v, i) => {
          if (isNum(v)) pts.push(xAt(i).toFixed(1) + ',' + byAt(v).toFixed(1));
        });
        benchHtml = '<polyline fill="none" stroke="#64748b" stroke-width="1.6" stroke-dasharray="4 3" points="' + pts.join(' ') + '"></polyline>';
        rightAxisHtml =
          '<text class="tf-axis-text" x="' + (W - padR + 6) + '" y="' + (padT + 4) + '" text-anchor="start">' + bMax.toFixed(1) + '%</text>' +
          '<text class="tf-axis-text" x="' + (W - padR + 6) + '" y="' + (padT + plotH) + '" text-anchor="start">' + bMin.toFixed(1) + '%</text>';
      }
    }
  }

  // X 轴日期刻度（最多 5 个）
  const tickStep = Math.max(1, Math.floor((n - 1) / 4));
  const xTicks = [];
  for (let i = 0; i < n; i += tickStep) {
    xTicks.push(i);
  }
  if (xTicks[xTicks.length - 1] !== n - 1) xTicks.push(n - 1);
  const xTicksHtml = xTicks.map((i) => (
    '<text class="tf-axis-text" x="' + xAt(i).toFixed(1) + '" y="' + (H - 10) + '" text-anchor="middle">' + esc(String(dates[i]).slice(5)) + '</text>'
  )).join('');

  const legendHtml =
    '<div class="tf-trend-legend">' +
    activeDefs.map((d) => {
      const cum = cumSeries[d.id] || [];
      const last = cum.length ? cum[cum.length - 1] : 0;
      return '<span class="tf-leg-item"><i class="tf-leg-line" style="background:' + esc(d.color || '#1d4ed8') + '"></i>' +
        esc(d.short_name || d.name) + ' <b class="mono">' + (last >= 0 ? '+' : '') + last.toFixed(1) + '亿</b></span>';
    }).join('') +
    (benchHtml ? '<span class="tf-leg-item"><i class="tf-leg-dash"></i>沪深300（右轴%）</span>' : '') +
    '<span class="tf-leg-unit muted">单位：亿元（窗口累计）</span>' +
    '</div>';

  const html =
    '<div class="tf-trend-wrap">' +
    legendHtml +
    '<svg class="chart-svg tf-trend-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="四大主力资金流向趋势图">' +
    gridLines.join('') +
    zeroLine +
    barsHtml +
    linesHtml +
    benchHtml +
    rightAxisHtml +
    xTicksHtml +
    '</svg>' +
    '</div>';

  return { html };
}
