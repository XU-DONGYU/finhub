/**
 * 主页拓扑等高线主视觉的无 React/DOM 依赖模型。
 *
 * Canvas 绘制参数、回归曲面数值、颜色插值与监听器生命周期都收拢在这里，
 * 便于 `node --test` 直接做行为回归；`ReversionKeyVisual.tsx` 只负责接线。
 */

/** 透视经线条数（含左右边界，实际绘制 `MERIDIANS + 1` 条）。 */
export const MERIDIANS = 24;

/** 地形等高线层数。 */
export const CONTOUR_ROWS = 44;

/** 单条等高线的采样点数。 */
export const CONTOUR_COLS = 160;

/** 发光均衡脊所在行，略高于视觉中心。 */
export const RIDGE_INDEX = Math.floor(CONTOUR_ROWS * 0.42);

/**
 * 回归曲面振幅上界：三支正弦/余弦波振幅之和 (`0.72 + 0.38 + 0.16`)。
 * 包络在 `[-0.1, 1]` 内，因此 `|surfaceZ| <= SURFACE_Z_BOUND`。
 */
export const SURFACE_Z_BOUND = 1.26;

/**
 * 浅/深色两套配色。`isDark` 仅用于绘制分支与阴影强度。
 * @typedef {readonly [number, number, number]} Rgb
 * @typedef {{
 *   isDark: boolean,
 *   grid: string,
 *   slateBlueRgb: Rgb,
 *   contourBase: Rgb,
 *   whisperGray: Rgb,
 *   cobalt: string,
 *   cobaltRgb: Rgb,
 * }} Palette
 */

/**
 * @param {boolean} isDark
 * @returns {Palette}
 */
export function getPalette(isDark) {
  return {
    isDark,
    grid: isDark ? 'rgba(38, 48, 61, 0.55)' : 'rgba(203, 213, 225, 0.65)',
    slateBlueRgb: isDark ? [96, 165, 250] : [59, 108, 212],
    contourBase: isDark ? [139, 148, 158] : [71, 85, 105],
    whisperGray: isDark ? [88, 98, 112] : [148, 163, 184],
    cobalt: isDark ? '#60A5FA' : '#1D4ED8',
    cobaltRgb: isDark ? [96, 165, 250] : [29, 78, 216],
  };
}

/**
 * 归一化坐标 `(nx, nz)` 处的均值回归波场高度。
 *
 * 中心包络随 `|nx|` 高斯衰减，三支频率递增的波叠加；输出对有限输入始终有限。
 * @param {number} nx 横向归一化坐标，约 `[-1.48, 1.48]`
 * @param {number} nz 纵深归一化坐标，`[0, 1]`
 * @returns {number}
 */
export function surfaceZ(nx, nz) {
  const envelope =
    Math.exp(-Math.pow(nx * 0.36, 2)) * (0.45 + 0.55 * Math.sin(nz * Math.PI * 0.92 + 0.15));
  const wave1 = Math.sin(nx * 4.8 + nz * 4.2) * 0.72;
  const wave2 = Math.cos(nx * 8.6 - nz * 5.8) * 0.38;
  const wave3 = Math.sin(nx * 13.8 + nz * 8.4) * 0.16;
  return (wave1 + wave2 + wave3) * envelope;
}

/**
 * RGB 线性插值，`t` 越界时钳制到 `[0, 1]`，输出四舍五入的整数通道。
 * @param {Rgb} c1
 * @param {Rgb} c2
 * @param {number} t
 * @returns {[number, number, number]}
 */
export function lerpColor(c1, c2, t) {
  const clamped = Math.max(0, Math.min(1, t));
  return [
    Math.round(c1[0] + (c2[0] - c1[0]) * clamped),
    Math.round(c1[1] + (c2[1] - c1[1]) * clamped),
    Math.round(c1[2] + (c2[2] - c1[2]) * clamped),
  ];
}

/**
 * 把主视觉绘制到 Canvas。`getContext` 不可用或尺寸为 0 时静默提前返回，
 * 不抛错、不改写画布尺寸，保证首帧/隐藏容器下安全。
 * @param {HTMLCanvasElement} canvas
 * @param {boolean} isDark
 * @returns {void}
 */
export function renderTopography(canvas, isDark) {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;

  const dpr = Math.min((typeof window !== 'undefined' && window.devicePixelRatio) || 1, 2);
  canvas.width = Math.floor(w * dpr);
  canvas.height = Math.floor(h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const pal = getPalette(isDark);
  ctx.clearRect(0, 0, w, h);

  const horizonY = h * 0.08;
  const bottomY = h * 1.02;
  const vanishX = w * 0.5;

  const project = (nx, nz, elevation) => {
    const depth = Math.pow(nz, 1.42);
    const yBase = horizonY + (bottomY - horizonY) * depth;
    const spread = 0.78 + 1.15 * depth;
    const x = vanishX + nx * (w * 0.55) * spread;
    const amp = 40 + 166 * depth;
    const y = yBase - elevation * amp;
    return { x, y };
  };

  // 1. Receding perspective meridian grid lines
  ctx.lineWidth = 1;
  ctx.strokeStyle = pal.grid;
  for (let m = 0; m <= MERIDIANS; m++) {
    const nx = -1.45 + (m / MERIDIANS) * 2.9;
    ctx.beginPath();
    const steps = 40;
    for (let s = 0; s <= steps; s++) {
      const nz = s / steps;
      const p = project(nx, nz, 0);
      if (s === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    }
    ctx.stroke();
  }

  // 2. High-density 3D-perspective topographic reversion wave contours
  for (let r = 0; r < CONTOUR_ROWS; r++) {
    const nz = r / (CONTOUR_ROWS - 1);
    const isRidge = r === RIDGE_INDEX;
    const isCobaltAccent = r % 5 === 0 || isRidge;
    const distFromRidge = Math.min(1, Math.abs(r - RIDGE_INDEX) / (CONTOUR_ROWS * 0.52));

    ctx.beginPath();
    for (let c = 0; c <= CONTOUR_COLS; c++) {
      const nx = -1.48 + (c / CONTOUR_COLS) * 2.96;
      const z = surfaceZ(nx, nz);
      const p = project(nx, nz, z);
      if (c === 0) ctx.moveTo(p.x, p.y);
      else ctx.lineTo(p.x, p.y);
    }

    const depthAlpha = 0.13 + 0.36 * Math.sin(nz * Math.PI * 0.85 + 0.15);
    if (isRidge) {
      ctx.save();
      ctx.shadowColor = pal.cobalt;
      ctx.shadowBlur = pal.isDark ? 24 : 18;
      ctx.strokeStyle = pal.isDark ? 'rgba(96, 165, 250, 0.45)' : 'rgba(29, 78, 216, 0.38)';
      ctx.lineWidth = 4.5;
      ctx.stroke();
      ctx.restore();

      ctx.save();
      ctx.shadowColor = pal.cobalt;
      ctx.shadowBlur = pal.isDark ? 10 : 6;
      ctx.strokeStyle = pal.cobalt;
      ctx.lineWidth = 2.4;
      ctx.stroke();
      ctx.restore();
    } else if (isCobaltAccent) {
      const [cr, cg, cb] = lerpColor(pal.cobaltRgb, pal.slateBlueRgb, distFromRidge * 0.65);
      const accentAlpha = Math.max(0.18, depthAlpha + 0.22 - distFromRidge * 0.16);
      ctx.strokeStyle = `rgba(${cr}, ${cg}, ${cb}, ${accentAlpha.toFixed(2)})`;
      ctx.lineWidth = 1.35;
      ctx.stroke();
    } else {
      const toneRgb =
        distFromRidge < 0.45
          ? lerpColor(pal.slateBlueRgb, pal.contourBase, distFromRidge / 0.45)
          : lerpColor(pal.contourBase, pal.whisperGray, (distFromRidge - 0.45) / 0.55);
      const bandAlpha = Math.max(0.08, depthAlpha * (1.06 - distFromRidge * 0.42));
      ctx.strokeStyle = `rgba(${toneRgb[0]}, ${toneRgb[1]}, ${toneRgb[2]}, ${bandAlpha.toFixed(2)})`;
      ctx.lineWidth = 1.0;
      ctx.stroke();
    }
  }
}

/**
 * 绑定尺寸监听：`ResizeObserver` 存在时观察画布，并始终注册 window resize。
 * 返回幂等清理函数；主题切换时组件先清理再重建，避免监听器重复注册。
 * @param {HTMLCanvasElement} canvas
 * @param {() => void} draw
 * @returns {() => void}
 */
export function attachCanvasResize(canvas, draw) {
  const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(() => draw()) : null;
  if (ro) ro.observe(canvas);
  if (typeof window !== 'undefined') window.addEventListener('resize', draw);

  return () => {
    if (ro) ro.disconnect();
    if (typeof window !== 'undefined') window.removeEventListener('resize', draw);
  };
}
