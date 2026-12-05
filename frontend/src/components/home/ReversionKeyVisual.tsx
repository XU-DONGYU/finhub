import { useMemo } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';

interface HarmonicCurve {
  readonly d: string;
  readonly isAccent: boolean;
  readonly opacity: string;
  readonly width: string;
}

function buildHarmonicCurves(): HarmonicCurve[] {
  const startX = 54;
  const endX = 996;
  const span = endX - startX;
  const centerY = 170;
  const steps = 220;
  const numCurves = 16;
  const curves: HarmonicCurve[] = [];

  for (let i = 0; i < numCurves; i++) {
    const t = i / (numCurves - 1);
    const isAccent = i % 2 === 0;
    const opacity = isAccent
      ? (0.14 + (1 - Math.abs(t - 0.5) * 2) * 0.26).toFixed(2)
      : (0.12 + (1 - Math.abs(t - 0.5) * 2) * 0.18).toFixed(2);
    const width = (0.95 + (i % 3) * 0.22).toFixed(2);

    const freq = 2.2 + (i % 5) * 0.45;
    const phase = (i * Math.PI) / 8;
    const baseAmp = 130 * (0.45 + 0.55 * Math.sin(t * Math.PI));

    let d = '';
    for (let s = 0; s <= steps; s++) {
      const u = s / steps;
      const x = startX + u * span;
      const convergence = Math.pow(1 - u * 0.72, 1.35) * Math.sin(u * Math.PI * 0.92 + 0.12);
      const y = centerY + baseAmp * convergence * Math.sin(u * Math.PI * 2 * freq + phase);
      d += `${s === 0 ? 'M' : 'L'}${x.toFixed(1)},${y.toFixed(1)}`;
    }

    curves.push({ d, isAccent, opacity, width });
  }

  return curves;
}

const SIGMA_BANDS = [
  { y: 35, label: '+3σ' },
  { y: 80, label: '+2σ' },
  { y: 125, label: '+1σ' },
  { y: 215, label: '-1σ' },
  { y: 260, label: '-2σ' },
  { y: 305, label: '-3σ' },
] as const;

export function ReversionKeyVisual() {
  const curves = useMemo(() => buildHarmonicCurves(), []);

  return (
    <section
      aria-label="reversion 主视觉"
      className="relative w-full min-h-[calc(100dvh-56px)] flex flex-col items-center justify-center px-6 py-12 select-none"
    >
      <div className="w-full max-w-[1120px] flex flex-col items-center justify-center">
        {/* Harmonic Equilibrium Field */}
        <div className="w-full max-w-[1040px] mb-6">
          <svg
            aria-hidden="true"
            className="w-full h-auto overflow-visible"
            fill="none"
            viewBox="0 0 1040 340"
          >
            <defs>
              <linearGradient id="reversionMeanGlow" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="var(--accent)" stopOpacity="0" />
                <stop offset="15%" stopColor="var(--accent)" stopOpacity="0.45" />
                <stop offset="50%" stopColor="var(--accent)" stopOpacity="0.95" />
                <stop offset="85%" stopColor="var(--accent)" stopOpacity="0.45" />
                <stop offset="100%" stopColor="var(--accent)" stopOpacity="0" />
              </linearGradient>
              <filter id="reversionSoftGlow" x="-5%" y="-50%" width="110%" height="200%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Standard Deviation Coordinate Bands */}
            <g stroke="var(--border-strong)" strokeDasharray="3 4" strokeWidth="1" opacity="0.65">
              {SIGMA_BANDS.map((band) => (
                <line key={band.label} x1="54" y1={band.y} x2="996" y2={band.y} />
              ))}
            </g>

            {/* Sigma Labels */}
            <g
              fill="var(--text-3)"
              fontFamily="var(--font-code)"
              fontSize="11"
              textAnchor="end"
              opacity="0.85"
            >
              {SIGMA_BANDS.map((band) => (
                <text key={band.label} x="42" y={band.y + 4}>
                  {band.label}
                </text>
              ))}
              <text x="42" y="174" fill="var(--accent)" fontWeight="600">
                μ = 0
              </text>
            </g>

            {/* Central Mean Axis */}
            <line
              x1="54"
              y1="170"
              x2="996"
              y2="170"
              stroke="url(#reversionMeanGlow)"
              strokeWidth="1.6"
              filter="url(#reversionSoftGlow)"
            />

            {/* 16 Harmonic Sine-Interference Curves */}
            <g>
              {curves.map((curve, idx) => (
                <path
                  key={idx}
                  d={curve.d}
                  stroke={curve.isAccent ? 'var(--accent)' : 'var(--text-3)'}
                  strokeOpacity={curve.opacity}
                  strokeWidth={curve.width}
                  fill="none"
                />
              ))}
            </g>
          </svg>
        </div>

        {/* Minimalist Display Title + One Concise Paragraph */}
        <div className="flex flex-col items-center text-center mt-2">
          <h1 className="text-[48px] sm:text-[68px] leading-none font-extrabold tracking-tight text-ink">
            reversion
          </h1>
          <p className="mt-4 max-w-[540px] text-sm sm:text-[15px] text-ink-2 leading-relaxed">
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
      </div>
    </section>
  );
}
