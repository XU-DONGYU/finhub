import { Link } from 'react-router-dom';
import { ArrowDown, ArrowRight } from 'lucide-react';

export function ReversionKeyVisual() {
  const scrollToOverview = () => {
    const target = document.getElementById('market-overview');
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  };

  return (
    <section
      aria-label="reversion 概念主视觉"
      className="relative w-full min-h-[calc(100dvh-56px)] sm:min-h-[580px] flex flex-col items-center justify-center overflow-hidden bg-surface border-b border-border"
    >
      {/* Mean-Reversion Lattice SVG Key Visual (theme-adaptive via CSS tokens) */}
      <div className="absolute inset-0 pointer-events-none select-none" aria-hidden="true">
        <svg
          className="w-full h-full"
          fill="none"
          preserveAspectRatio="xMidYMid slice"
          viewBox="0 0 1440 600"
        >
          <defs>
            <pattern id="reversion-lattice" width="48" height="48" patternUnits="userSpaceOnUse">
              <path
                d="M 48 0 L 0 0 0 48"
                stroke="var(--border)"
                strokeOpacity="0.6"
                strokeWidth="0.8"
              />
            </pattern>
            <linearGradient id="reversion-wave-primary" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="var(--accent)" stopOpacity="0.06" />
              <stop offset="25%" stopColor="var(--accent)" stopOpacity="0.45" />
              <stop offset="50%" stopColor="var(--accent)" stopOpacity="0.8" />
              <stop offset="75%" stopColor="var(--accent)" stopOpacity="0.45" />
              <stop offset="100%" stopColor="var(--accent)" stopOpacity="0.06" />
            </linearGradient>
            <linearGradient id="reversion-wave-secondary" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="var(--text-3)" stopOpacity="0.04" />
              <stop offset="30%" stopColor="var(--text-3)" stopOpacity="0.32" />
              <stop offset="70%" stopColor="var(--text-3)" stopOpacity="0.32" />
              <stop offset="100%" stopColor="var(--text-3)" stopOpacity="0.04" />
            </linearGradient>
          </defs>

          <rect width="1440" height="600" fill="url(#reversion-lattice)" />

          {/* Equilibrium axis */}
          <line
            x1="0"
            y1="300"
            x2="1440"
            y2="300"
            stroke="var(--border-strong)"
            strokeDasharray="4 4"
            strokeWidth="1"
          />
          <text
            x="28"
            y="290"
            fill="var(--text-3)"
            fontFamily="var(--font-code)"
            fontSize="11"
          >
            y = 0 (μ)
          </text>

          {/* Damped mean-reversion oscillation waves */}
          <path
            d="M 0 300 C 120 110, 240 490, 360 300 C 480 145, 600 455, 720 300 C 840 175, 960 425, 1080 300 C 1200 205, 1320 395, 1440 300"
            stroke="url(#reversion-wave-primary)"
            strokeWidth="1.8"
          />
          <path
            d="M 0 300 C 120 440, 240 160, 360 300 C 480 410, 600 190, 720 300 C 840 380, 960 220, 1080 300 C 1200 355, 1320 245, 1440 300"
            stroke="url(#reversion-wave-secondary)"
            strokeWidth="1.25"
          />

          {/* Four quantitative pillar nodes */}
          <g>
            <circle cx="360" cy="300" r="4.5" fill="var(--surface)" stroke="var(--accent)" strokeWidth="2" />
            <text x="360" y="324" textAnchor="middle" fill="var(--text-3)" fontSize="11" fontWeight="500">
              网格筛选
            </text>
          </g>
          <g>
            <circle cx="600" cy="378" r="4.5" fill="var(--surface)" stroke="var(--accent)" strokeWidth="2" />
            <text x="600" y="402" textAnchor="middle" fill="var(--text-3)" fontSize="11" fontWeight="500">
              5分钟回测
            </text>
          </g>
          <g>
            <circle cx="840" cy="238" r="4.5" fill="var(--surface)" stroke="var(--text-3)" strokeWidth="2" />
            <text x="840" y="220" textAnchor="middle" fill="var(--text-3)" fontSize="11" fontWeight="500">
              主力追踪
            </text>
          </g>
          <g>
            <circle cx="1080" cy="300" r="4.5" fill="var(--surface)" stroke="var(--accent)" strokeWidth="2" />
            <text x="1080" y="324" textAnchor="middle" fill="var(--text-3)" fontSize="11" fontWeight="500">
              ETF重叠
            </text>
          </g>
        </svg>
      </div>

      {/* Centered conceptual typographic lockup */}
      <div className="relative z-10 max-w-2xl mx-auto px-6 py-16 text-center flex flex-col items-center">
        <span className="mb-4 inline-flex items-center gap-2 rounded-full border border-border bg-surface/90 px-3 py-1 font-mono text-[11px] font-medium text-ink-2">
          <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden="true" />
          Mean-Reversion Quant Workbench
        </span>

        <h1 className="text-[48px] sm:text-[64px] leading-none font-extrabold tracking-tight text-ink mb-4">
          reversion
        </h1>

        <p className="text-sm sm:text-base text-ink-2 max-w-lg leading-relaxed mb-8">
          A 股均值回归网格筛选、5 分钟高频回测、主力资金追踪与 ETF 成分重叠一体化研究工作台
        </p>

        <div className="flex flex-wrap items-center justify-center gap-3">
          <Link
            to="/screener"
            className="inline-flex items-center gap-1.5 rounded-control bg-accent px-5 py-2.5 text-xs font-semibold text-white hover:bg-accent-2 active:translate-y-px transition-all hover:no-underline"
          >
            进入网格筛选
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
          <Link
            to="/grid"
            className="inline-flex items-center gap-1.5 rounded-control border border-border-strong bg-surface/95 px-5 py-2.5 text-xs font-semibold text-ink hover:bg-surface-2 active:translate-y-px transition-all hover:no-underline"
          >
            开启 5m 回测
          </Link>
        </div>
      </div>

      {/* Scroll cue to below-the-fold market overview */}
      <button
        type="button"
        onClick={scrollToOverview}
        className="absolute bottom-5 left-1/2 -translate-x-1/2 inline-flex flex-col items-center gap-1 text-ink-3 hover:text-ink transition-colors"
      >
        <span className="text-[11px] font-medium">市场概览</span>
        <ArrowDown className="h-4 w-4" aria-hidden="true" />
      </button>
    </section>
  );
}
