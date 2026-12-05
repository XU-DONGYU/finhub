import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight } from 'lucide-react';
import { useTheme } from '@/hooks/useTheme';
import { attachCanvasResize, renderTopography } from './reversionKeyVisualModel.js';

export function ReversionKeyVisual() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const { resolvedDark } = useTheme();

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;

    const draw = () => renderTopography(canvas, resolvedDark);
    draw();
    return attachCanvasResize(canvas, draw);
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
