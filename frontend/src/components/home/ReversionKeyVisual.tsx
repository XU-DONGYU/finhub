import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useTheme } from '@/hooks/useTheme';

type Rgb = readonly [number, number, number];

interface Palette {
  readonly isDark: boolean;
  readonly grid: string;
  readonly slateBlueRgb: Rgb;
  readonly contourBase: Rgb;
  readonly whisperGray: Rgb;
  readonly cobalt: string;
  readonly cobaltRgb: Rgb;
}

function getPalette(isDark: boolean): Palette {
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

function surfaceZ(nx: number, nz: number): number {
  const envelope =
    Math.exp(-Math.pow(nx * 0.36, 2)) * (0.45 + 0.55 * Math.sin(nz * Math.PI * 0.92 + 0.15));
  const wave1 = Math.sin(nx * 4.8 + nz * 4.2) * 0.72;
  const wave2 = Math.cos(nx * 8.6 - nz * 5.8) * 0.38;
  const wave3 = Math.sin(nx * 13.8 + nz * 8.4) * 0.16;
  return (wave1 + wave2 + wave3) * envelope;
}

function lerpColor(c1: Rgb, c2: Rgb, t: number): [number, number, number] {
  const clamped = Math.max(0, Math.min(1, t));
  return [
    Math.round(c1[0] + (c2[0] - c1[0]) * clamped),
    Math.round(c1[1] + (c2[1] - c1[1]) * clamped),
    Math.round(c1[2] + (c2[2] - c1[2]) * clamped),
  ];
}

function renderTopography(canvas: HTMLCanvasElement, isDark: boolean): void {
  const ctx = canvas.getContext('2d');
  if (!ctx) return;

  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = canvas.clientWidth;
  const h = canvas.clientHeight;
  if (!w || !h) return;

  canvas.width = Math.floor(w * dpr);
  canvas.height = Math.floor(h * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const pal = getPalette(isDark);
  ctx.clearRect(0, 0, w, h);

  const horizonY = h * 0.08;
  const bottomY = h * 1.02;
  const vanishX = w * 0.5;

  const project = (nx: number, nz: number, elevation: number) => {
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
  const meridians = 24;
  for (let m = 0; m <= meridians; m++) {
    const nx = -1.45 + (m / meridians) * 2.9;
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
  const rows = 44;
  const cols = 160;
  const ridgeIndex = Math.floor(rows * 0.42);

  for (let r = 0; r < rows; r++) {
    const nz = r / (rows - 1);
    const isRidge = r === ridgeIndex;
    const isCobaltAccent = r % 5 === 0 || isRidge;
    const distFromRidge = Math.min(1, Math.abs(r - ridgeIndex) / (rows * 0.52));

    ctx.beginPath();
    for (let c = 0; c <= cols; c++) {
      const nx = -1.48 + (c / cols) * 2.96;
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

export function ReversionKeyVisual() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const { resolvedDark } = useTheme();

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const draw = () => renderTopography(canvas, resolvedDark);
    draw();

    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(draw) : null;
    ro?.observe(canvas);
    window.addEventListener('resize', draw);

    return () => {
      ro?.disconnect();
      window.removeEventListener('resize', draw);
    };
  }, [resolvedDark]);

  return (
    <section
      aria-label="reversion 均值回归地形等高线主视觉"
      className="relative w-full h-[calc(100dvh-56px)] min-h-[540px] overflow-hidden select-none bg-canvas"
    >
      <canvas
        ref={canvasRef}
        id="topographic-canvas"
        aria-hidden="true"
        className="absolute inset-0 w-full h-full block"
      />

      {/* Subtle bottom scrim for clean editorial legibility */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 bottom-0 h-72 bg-gradient-to-t from-canvas via-canvas/75 to-transparent"
      />

      {/* Asymmetric Bottom-Left Editorial Overlay */}
      <div className="absolute bottom-10 left-6 md:bottom-14 md:left-12 lg:left-16 z-10 max-w-[520px]">
        <h1 className="text-[48px] sm:text-[64px] leading-none font-extrabold tracking-tight text-ink">
          reversion
        </h1>
        <p className="mt-4 text-sm sm:text-[15px] text-ink-2 leading-relaxed">
          在市场的无序波动中捕捉均值回归的数学秩序，以高频网格与量化纪律丈量每一次偏离与收敛。
        </p>
        <Link
          to="/overview"
          className="mt-6 inline-flex items-center gap-1.5 text-sm font-medium text-accent hover:underline underline-offset-4 transition-all hover:no-underline"
        >
          <span>进入工作台</span>
          <ArrowRight className="h-4 w-4" aria-hidden="true" />
        </Link>
      </div>
    </section>
  );
}
