import { useMemo, useRef, useState } from 'react';
import { useTheme } from '@/hooks/useTheme';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';

export interface MatrixHeatmapChartProps {
  readonly xLabels: readonly string[];
  readonly yLabels: readonly string[];
  readonly getValue: (xi: number, yi: number) => number | null;
  readonly valueFormat?: (value: number | null) => string;
  readonly minValue?: number;
  readonly maxValue?: number;
  readonly xTitle?: string;
  readonly yTitle?: string;
  readonly ariaLabel?: string;
  readonly height?: number;
  readonly colorScale?: 'linear' | 'rank' | 'continuous' | 'row';
  readonly symmetricSelect?: boolean;
  readonly hideZeroLabel?: boolean;
  readonly highlightCell?: { readonly xi: number; readonly yi: number } | null;
  readonly tooltipExtra?: (xi: number, yi: number) => string | null;
  readonly onCellClick?: (xi: number, yi: number, value: number | null) => void;
}

const LIGHT_SWATCHES = ['#EFF6FF', '#DBEAFE', '#93C5FD', '#3B82F6', '#1D4ED8'] as const;
const DARK_SWATCHES = ['#162235', '#1E3A5F', '#1D4ED8', '#3B82F6', '#60A5FA'] as const;

const LIGHT_RAMP: readonly [number, readonly [number, number, number]][] = [
  [0.0, [239, 246, 255]],
  [0.35, [191, 219, 254]],
  [0.68, [96, 165, 250]],
  [1.0, [29, 78, 216]],
];

const DARK_RAMP: readonly [number, readonly [number, number, number]][] = [
  [0.0, [24, 36, 56]],
  [0.35, [30, 58, 95]],
  [0.68, [37, 99, 235]],
  [1.0, [96, 165, 250]],
];

function lerpChannel(a: number, b: number, t: number): number {
  return Math.round(a + (b - a) * t);
}

function sampleRamp(
  stops: readonly [number, readonly [number, number, number]][],
  t: number,
): string {
  const clamped = Math.max(0, Math.min(1, t));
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

export function MatrixHeatmapChart({
  xLabels,
  yLabels,
  getValue,
  valueFormat = (v) => (isNum(v) ? v.toFixed(2) : '—'),
  minValue,
  maxValue,
  xTitle = '',
  yTitle = '',
  ariaLabel = '矩阵热力图',
  colorScale = 'linear',
  symmetricSelect = false,
  hideZeroLabel = false,
  highlightCell,
  tooltipExtra,
  onCellClick,
}: Readonly<MatrixHeatmapChartProps>) {
  const { resolvedDark } = useTheme();
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hoverCell, setHoverCell] = useState<{ xi: number; yi: number; x: number; y: number } | null>(null);

  const xs = xLabels;
  const ys = yLabels;

  const { values, min, max, pool, rowBounds } = useMemo(() => {
    const vals: number[] = [];
    const offDiagPos: number[] = [];
    const bounds: { min: number; max: number }[] = [];
    for (let yi = 0; yi < ys.length; yi += 1) {
      let rMin = Infinity;
      let rMax = -Infinity;
      for (let xi = 0; xi < xs.length; xi += 1) {
        const v = getValue(xi, yi);
        if (isNum(v)) {
          vals.push(v);
          if (v < rMin) rMin = v;
          if (v > rMax) rMax = v;
          if (v > 0 && xi !== yi) offDiagPos.push(v);
        }
      }
      bounds.push(Number.isFinite(rMin) ? { min: rMin, max: rMax } : { min: 0, max: 0 });
    }
    offDiagPos.sort((a, b) => a - b);
    const minVal = isNum(minValue) ? minValue : vals.length ? Math.min(...vals) : 0;
    const maxVal = isNum(maxValue) ? maxValue : vals.length ? Math.max(...vals) : 1;
    return { values: vals, min: minVal, max: maxVal, pool: offDiagPos, rowBounds: bounds };
  }, [xs, ys, getValue, minValue, maxValue]);

  if (!xs.length || !ys.length || !values.length) {
    return <StateEmpty title="暂无热力图数据" desc="矩阵数值为空或未返回有效单元格。" />;
  }

  const swatches = resolvedDark ? DARK_SWATCHES : LIGHT_SWATCHES;
  const rampStops = resolvedDark ? DARK_RAMP : LIGHT_RAMP;
  const minOff = pool.length ? pool[0] : 0;
  const maxOff = pool.length ? pool[pool.length - 1] : 1;

  const angleX = xs.length > 8;
  const maxYLen = ys.reduce((acc, l) => Math.max(acc, String(l || '').length), 0);
  const left = Math.max(66, Math.min(92, maxYLen * 11 + 14));
  const top = angleX ? 62 : yTitle ? 32 : 24;
  const right = angleX ? 34 : 16;
  const bottom = xTitle ? 24 : 8;

  const cellW = Math.max(40, Math.min(92, (820 - left - right) / xs.length));
  const W = Math.max(820, left + cellW * xs.length + right);
  const cellH = Math.max(27, Math.min(44, 420 / ys.length));
  const H = top + cellH * ys.length + bottom;

  const accentHex = resolvedDark ? '#60A5FA' : '#1D4ED8';
  const guideStroke = resolvedDark ? '#60A5FA' : '#60A5FA';
  const selectStroke = resolvedDark ? '#FBBF24' : '#D97706';

  const getCellStyle = (value: number | null, xi: number, yi: number) => {
    if (!isNum(value)) {
      return {
        fill: resolvedDark ? '#1C2430' : '#EEF1F5',
        strong: false,
        isSelf: false,
        isZero: false,
      };
    }
    const isZero = value === 0;
    if (isZero && colorScale === 'rank') {
      return {
        fill: resolvedDark ? '#151B23' : '#FFFFFF',
        strong: false,
        isSelf: false,
        isZero: true,
      };
    }
    if (colorScale === 'rank') {
      if (xi === yi) {
        return {
          fill: resolvedDark ? '#334155' : '#334155',
          strong: true,
          isSelf: true,
          isZero: false,
        };
      }
      const rankRatio =
        pool.length <= 1
          ? 0.5
          : (pool.indexOf(value) + pool.lastIndexOf(value)) / 2 / (pool.length - 1);
      const valRatio = Math.sqrt(Math.max(0, Math.min(1, (value - minOff) / Math.max(maxOff - minOff, 1e-6))));
      const t = Math.max(0, Math.min(1, 0.4 * rankRatio + 0.6 * valRatio));
      return {
        fill: sampleRamp(rampStops, t),
        strong: t >= 0.62,
        isSelf: false,
        isZero: false,
      };
    }

    if (colorScale === 'continuous') {
      const span = Math.max(max - min, 1e-6);
      const t = Math.max(0, Math.min(1, (value - min) / span));
      return {
        fill: sampleRamp(rampStops, t),
        strong: t >= 0.62,
        isSelf: false,
        isZero: false,
      };
    }

    if (colorScale === 'row') {
      const rb = rowBounds[yi] || { min, max };
      const rSpan = rb.max - rb.min;
      const t = rSpan < 1e-6 ? 0.5 : Math.max(0, Math.min(1, (value - rb.min) / rSpan));
      return {
        fill: sampleRamp(rampStops, t),
        strong: t >= 0.62,
        isSelf: false,
        isZero: false,
      };
    }

    const span = Math.max(max - min, 1e-6);
    const ratio = Math.max(0, Math.min(1, (value - min) / span));
    const bucket = Math.min(4, Math.floor(ratio * 5));
    return {
      fill: swatches[bucket],
      strong: bucket >= 3,
      isSelf: false,
      isZero: false,
    };
  };

  const activeXi = hoverCell?.xi ?? -1;
  const activeYi = hoverCell?.yi ?? -1;
  const hasHover = activeXi >= 0 && activeYi >= 0;
  const plotW = cellW * xs.length;
  const plotH = cellH * ys.length;

  const updateTooltipPos = (xi: number, yi: number, e: React.MouseEvent<SVGGElement>) => {
    const rect = wrapRef.current?.getBoundingClientRect();
    if (!rect) return;
    const x = Math.min(Math.max(12, e.clientX - rect.left + 12), Math.max(12, rect.width - 170));
    const y = Math.max(8, e.clientY - rect.top - 38);
    setHoverCell({ xi, yi, x, y });
  };

  const hoverVal = hasHover ? getValue(activeXi, activeYi) : null;
  const hoverExtra = hasHover && tooltipExtra ? tooltipExtra(activeXi, activeYi) : null;
  const gradientCss = `linear-gradient(to right, ${rampStops
    .map(([pos, [r, g, b]]) => `rgb(${r},${g},${b}) ${Math.round(pos * 100)}%`)
    .join(', ')})`;

  return (
    <div
      ref={wrapRef}
      className="relative w-full"
      onMouseLeave={() => setHoverCell(null)}
    >
      <svg
        className="block w-full h-auto select-none"
        viewBox={`0 0 ${W.toFixed(0)} ${H.toFixed(0)}`}
        role="img"
        aria-label={ariaLabel}
      >
        {/* Crosshair row/column guide bands behind cells */}
        {hasHover && (
          <g pointerEvents="none">
            <rect
              x={left}
              y={top + activeYi * cellH}
              width={plotW}
              height={cellH}
              rx={3}
              fill={resolvedDark ? 'rgba(96, 165, 250, 0.08)' : 'rgba(59, 130, 246, 0.06)'}
            />
            <rect
              x={left + activeXi * cellW}
              y={top}
              width={cellW}
              height={plotH}
              rx={3}
              fill={resolvedDark ? 'rgba(96, 165, 250, 0.08)' : 'rgba(59, 130, 246, 0.06)'}
            />
            <line
              x1={left - 4}
              y1={top + activeYi * cellH + cellH / 2}
              x2={left + plotW}
              y2={top + activeYi * cellH + cellH / 2}
              stroke={guideStroke}
              strokeWidth={1.1}
              strokeDasharray="3 3"
              opacity={0.75}
            />
            <line
              x1={left + activeXi * cellW + cellW / 2}
              y1={top - 4}
              x2={left + activeXi * cellW + cellW / 2}
              y2={top + plotH}
              stroke={guideStroke}
              strokeWidth={1.1}
              strokeDasharray="3 3"
              opacity={0.75}
            />
          </g>
        )}

        {/* X axis labels (top) */}
        {xs.map((label, xi) => {
          const x = left + cellW * xi + cellW / 2;
          const y = top - 8;
          const isAxisHover = xi === activeXi;
          const fill = isAxisHover ? accentHex : resolvedDark ? '#8B949E' : '#64748B';
          return (
            <text
              key={`x-${xi}-${label}`}
              data-axis-col={xi}
              x={x.toFixed(1)}
              y={y.toFixed(1)}
              textAnchor={angleX ? 'start' : 'middle'}
              transform={angleX ? `rotate(-38 ${x.toFixed(1)} ${y.toFixed(1)})` : undefined}
              fill={fill}
              fontSize={10.5}
              fontWeight={isAxisHover ? 700 : 500}
              className="font-sans transition-colors"
            >
              {label}
            </text>
          );
        })}

        {/* Y axis labels (left) */}
        {ys.map((label, yi) => {
          const y = top + cellH * yi + cellH / 2 + 3.5;
          const isAxisHover = yi === activeYi;
          const fill = isAxisHover ? accentHex : resolvedDark ? '#8B949E' : '#64748B';
          return (
            <text
              key={`y-${yi}-${label}`}
              data-axis-row={yi}
              x={(left - 9).toFixed(1)}
              y={y.toFixed(1)}
              textAnchor="end"
              fill={fill}
              fontSize={10.5}
              fontWeight={isAxisHover ? 700 : 500}
              className="font-sans transition-colors"
            >
              {label}
            </text>
          );
        })}

        {/* Heatmap Cells */}
        {ys.map((_, yi) =>
          xs.map((__, xi) => {
            const value = getValue(xi, yi);
            const st = getCellStyle(value, xi, yi);
            const x = left + cellW * xi;
            const y = top + cellH * yi;
            const isSelected = Boolean(
              highlightCell &&
                ((highlightCell.xi === xi && highlightCell.yi === yi) ||
                  (symmetricSelect && highlightCell.xi === yi && highlightCell.yi === xi)),
            );
            const isCellHover = activeXi === xi && activeYi === yi;
            const isCrossHover = hasHover && !isCellHover && (activeXi === xi || activeYi === yi);

            let rectFill = st.fill;
            if (st.isZero && isCrossHover) {
              rectFill = resolvedDark ? 'rgba(96, 165, 250, 0.14)' : '#EFF6FF';
            }

            let stroke = resolvedDark ? '#151B23' : '#FFFFFF';
            let strokeWidth = 1;
            if (st.isZero) {
              stroke = resolvedDark ? '#26303D' : '#E2E8F0';
            }
            if (isCrossHover) {
              stroke = st.isZero ? (resolvedDark ? '#60A5FA' : '#93C5FD') : guideStroke;
              strokeWidth = 1.4;
            }
            if (isCellHover) {
              stroke = accentHex;
              strokeWidth = 2;
            }
            if (isSelected) {
              stroke = selectStroke;
              strokeWidth = 2.4;
            }

            const showText = !(hideZeroLabel && st.isZero) && xs.length <= 18 && ys.length <= 18;
            const labelText = showText ? valueFormat(value) : '';
            const textColor = st.strong
              ? '#FFFFFF'
              : st.isSelf
                ? '#FFFFFF'
                : resolvedDark
                  ? '#CBD5E1'
                  : '#334155';

            return (
              <g
                key={`c-${xi}-${yi}`}
                data-col={xi}
                data-row={yi}
                onMouseEnter={(e) => updateTooltipPos(xi, yi, e)}
                onMouseMove={(e) => updateTooltipPos(xi, yi, e)}
                onClick={onCellClick ? () => onCellClick(xi, yi, value) : undefined}
                className={onCellClick ? 'cursor-pointer' : undefined}
              >
                <rect
                  x={(x + 1.5).toFixed(1)}
                  y={(y + 1.5).toFixed(1)}
                  width={Math.max(1, cellW - 3).toFixed(1)}
                  height={Math.max(1, cellH - 3).toFixed(1)}
                  rx={3}
                  fill={rectFill}
                  stroke={stroke}
                  strokeWidth={strokeWidth}
                />
                {labelText ? (
                  <text
                    x={(x + cellW / 2).toFixed(1)}
                    y={(y + cellH / 2 + 3.5).toFixed(1)}
                    textAnchor="middle"
                    fill={textColor}
                    fontSize={10}
                    fontWeight={st.strong || isSelected ? 600 : 500}
                    pointerEvents="none"
                    className="font-mono"
                  >
                    {labelText}
                  </text>
                ) : null}
              </g>
            );
          }),
        )}

        {/* Axis Titles */}
        {xTitle ? (
          <text
            x={left}
            y={H - 6}
            fill={resolvedDark ? '#8B949E' : '#64748B'}
            fontSize={10.5}
          >
            {xTitle}
          </text>
        ) : null}
        {yTitle ? (
          <text
            x={left - 9}
            y={Math.max(12, top - 16)}
            textAnchor="end"
            fill={resolvedDark ? '#8B949E' : '#64748B'}
            fontSize={10.5}
          >
            {yTitle}
          </text>
        ) : null}
      </svg>

      {/* Compact legend */}
      <div className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-3 px-0.5">
        <span>低</span>
        {colorScale === 'continuous' || colorScale === 'row' ? (
          <span
            className="inline-block h-2.5 w-24 rounded-[2px] border border-border/50"
            style={{ background: gradientCss }}
          />
        ) : (
          swatches.map((hex, i) => (
            <i
              key={i}
              className="inline-block h-2.5 w-4 rounded-[2px] border border-border/50"
              style={{ backgroundColor: hex }}
            />
          ))
        )}
        <span>高</span>
        {colorScale === 'row' && <span className="ml-1 text-[10px] text-ink-3">（各行独立色阶）</span>}
        <span className="ml-auto font-mono">
          {valueFormat(min)} ~ {valueFormat(max)}
        </span>
      </div>

      {/* Floating Tooltip */}
      {hasHover && hoverCell && (
        <div
          className="pointer-events-none absolute z-20 rounded-control border border-border bg-surface/95 px-2.5 py-1.5 text-xs shadow-card backdrop-blur-sm"
          style={{ left: hoverCell.x, top: hoverCell.y }}
        >
          <div className="text-ink-2">
            {ys[activeYi]} × {xs[activeXi]}
          </div>
          <div className="font-mono font-semibold text-ink">{valueFormat(hoverVal)}</div>
          {hoverExtra && <div className="mt-0.5 text-[11px] text-ink-3">{hoverExtra}</div>}
        </div>
      )}
    </div>
  );
}
