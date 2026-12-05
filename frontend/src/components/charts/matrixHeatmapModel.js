/**
 * `MatrixHeatmapChart` 的纯数值/布局模型。
 *
 * 刻意保持为无 React、无路径别名的普通 ESM：页面照常由 Vite 打包，
 * 测试则可用 `node --test` 直接导入，从而在不安装 npm 依赖的 Python CI
 * 中验证色阶、空值、对角、重复值、空库与布局等真实分支。
 */

export const LIGHT_SWATCHES = Object.freeze(['#EFF6FF', '#DBEAFE', '#93C5FD', '#3B82F6', '#1D4ED8']);
export const DARK_SWATCHES = Object.freeze(['#162235', '#1E3A5F', '#1D4ED8', '#3B82F6', '#60A5FA']);

/** @typedef {readonly [number, readonly [number, number, number]]} RampStop */

/** @type {readonly RampStop[]} */
export const LIGHT_RAMP = Object.freeze([
  [0.0, [239, 246, 255]],
  [0.35, [191, 219, 254]],
  [0.68, [96, 165, 250]],
  [1.0, [29, 78, 216]],
]);

/** @type {readonly RampStop[]} */
export const DARK_RAMP = Object.freeze([
  [0.0, [24, 36, 56]],
  [0.35, [30, 58, 95]],
  [0.68, [37, 99, 235]],
  [1.0, [96, 165, 250]],
]);

/** @param {unknown} value */
export function isNum(value) {
  return typeof value === 'number' && Number.isFinite(value);
}

function clamp01(value) {
  return Math.max(0, Math.min(1, value));
}

function lerpChannel(a, b, t) {
  return Math.round(a + (b - a) * t);
}

/**
 * 在阶梯色标上采样；`t` 越界时夹取到首/尾颜色。
 * @param {readonly RampStop[]} stops
 * @param {number} t
 */
export function sampleRamp(stops, t) {
  const clamped = clamp01(t);
  for (let i = 1; i < stops.length; i += 1) {
    if (clamped <= stops[i][0]) {
      const [t0, c0] = stops[i - 1];
      const [t1, c1] = stops[i];
      const u = (clamped - t0) / Math.max(t1 - t0, 1e-6);
      return `rgb(${lerpChannel(c0[0], c1[0], u)},${lerpChannel(c0[1], c1[1], u)},${lerpChannel(c0[2], c1[2], u)})`;
    }
  }
  const last = stops[stops.length - 1][1];
  return `rgb(${last[0]},${last[1]},${last[2]})`;
}

/**
 * rank 色阶的排名比例。重复值取首末索引均值，避免 `indexOf` 只命中首个
 * 导致同一数值被赋予不同颜色。
 * @param {number} value
 * @param {readonly number[]} pool
 */
export function rankRatio(value, pool) {
  if (pool.length <= 1) return 0.5;
  return (pool.indexOf(value) + pool.lastIndexOf(value)) / 2 / (pool.length - 1);
}

/**
 * 收集矩阵有效值，并给出线性色阶范围与 rank 色阶的正值非对角池。
 * @param {readonly string[]} xs
 * @param {readonly string[]} ys
 * @param {(xi: number, yi: number) => number | null} getValue
 * @param {number | undefined} minValue
 * @param {number | undefined} maxValue
 */
export function collectMatrix(xs, ys, getValue, minValue, maxValue) {
  /** @type {number[]} */
  const values = [];
  /** @type {number[]} */
  const pool = [];
  for (let yi = 0; yi < ys.length; yi += 1) {
    for (let xi = 0; xi < xs.length; xi += 1) {
      const value = getValue(xi, yi);
      if (isNum(value)) {
        values.push(value);
        if (value > 0 && xi !== yi) pool.push(value);
      }
    }
  }
  pool.sort((a, b) => a - b);
  return {
    values,
    pool,
    min: isNum(minValue) ? minValue : values.length ? Math.min(...values) : 0,
    max: isNum(maxValue) ? maxValue : values.length ? Math.max(...values) : 1,
    minOff: pool.length ? pool[0] : 0,
    maxOff: pool.length ? pool[pool.length - 1] : 1,
  };
}

/** 是否值得渲染矩阵：无行列或全部单元格为空时走空态。 */
export function hasMatrixData(xs, ys, values) {
  return Boolean(xs.length && ys.length && values.length);
}

/**
 * 单格样式：空值、rank 零值留白、自相关对角线、rank 混合色阶与 linear 分桶。
 * @param {number | null} value
 * @param {number} xi
 * @param {number} yi
 * @param {{ values: number[]; pool: number[]; min: number; max: number; minOff: number; maxOff: number }} model
 * @param {{ colorScale?: 'linear' | 'rank'; dark?: boolean }} [options]
 */
export function cellStyle(value, xi, yi, model, options = {}) {
  const colorScale = options.colorScale || 'linear';
  const dark = Boolean(options.dark);

  if (!isNum(value)) {
    return {
      fill: dark ? '#1C2430' : '#EEF1F5',
      strong: false,
      isSelf: false,
      isZero: false,
    };
  }

  const isZero = value === 0;
  if (isZero && colorScale === 'rank') {
    return {
      fill: dark ? '#151B23' : '#FFFFFF',
      strong: false,
      isSelf: false,
      isZero: true,
    };
  }

  if (colorScale === 'rank') {
    if (xi === yi) {
      return { fill: '#334155', strong: true, isSelf: true, isZero: false };
    }
    const rr = rankRatio(value, model.pool);
    const vr = Math.sqrt(clamp01((value - model.minOff) / Math.max(model.maxOff - model.minOff, 1e-6)));
    const t = clamp01(0.4 * rr + 0.6 * vr);
    return {
      fill: sampleRamp(dark ? DARK_RAMP : LIGHT_RAMP, t),
      strong: t >= 0.62,
      isSelf: false,
      isZero: false,
    };
  }

  const ratio = clamp01((value - model.min) / Math.max(model.max - model.min, 1e-6));
  const bucket = Math.min(4, Math.floor(ratio * 5));
  const swatches = dark ? DARK_SWATCHES : LIGHT_SWATCHES;
  return {
    fill: swatches[bucket],
    strong: bucket >= 3,
    isSelf: false,
    isZero: false,
  };
}

/**
 * 平面布局：窄屏最少 820 宽，标签越长左侧留白越大，列多时顶部标签旋转。
 * @param {{ xCount: number; yCount: number; yLabels?: readonly string[]; xTitle?: string; yTitle?: string }} params
 */
export function computeLayout({ xCount, yCount, yLabels = [], xTitle = '', yTitle = '' }) {
  const angleX = xCount > 8;
  const maxYLen = yLabels.reduce((acc, label) => Math.max(acc, String(label || '').length), 0);
  const left = Math.max(66, Math.min(92, maxYLen * 11 + 14));
  const top = angleX ? 62 : yTitle ? 32 : 24;
  const right = angleX ? 34 : 16;
  const bottom = xTitle ? 24 : 8;
  const cellW = Math.max(40, Math.min(92, (820 - left - right) / xCount));
  const cellH = Math.max(27, Math.min(44, 420 / yCount));
  return {
    angleX,
    left,
    top,
    right,
    bottom,
    cellW,
    cellH,
    W: Math.max(820, left + cellW * xCount + right),
    H: top + cellH * yCount + bottom,
    plotW: cellW * xCount,
    plotH: cellH * yCount,
  };
}

/**
 * 高亮格：完全对称的指数矩阵里 (xi,yi) 与 (yi,xi) 是同一对指数。
 * @param {{ xi: number; yi: number } | null | undefined} highlightCell
 * @param {number} xi
 * @param {number} yi
 * @param {boolean} symmetric
 */
export function isCellSelected(highlightCell, xi, yi, symmetric) {
  if (!highlightCell) return false;
  return (
    (highlightCell.xi === xi && highlightCell.yi === yi) ||
    (Boolean(symmetric) && highlightCell.xi === yi && highlightCell.yi === xi)
  );
}

/**
 * 单元格数值文字：零值可按需留白，列/行过多时省略避免拥挤。
 * @param {boolean} isZero
 * @param {boolean} hideZeroLabel
 * @param {number} xCount
 * @param {number} yCount
 */
export function shouldShowCellLabel(isZero, hideZeroLabel, xCount, yCount) {
  return !(hideZeroLabel && isZero) && xCount <= 18 && yCount <= 18;
}
