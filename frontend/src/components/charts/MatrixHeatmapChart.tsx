import { useMemo, useRef, useState } from 'react';
import { useTheme } from '@/hooks/useTheme';
import { isNum } from '@/lib/format';
import { StateEmpty } from '@/components/ui/StatePanel';
import {
  DARK_SWATCHES,
  LIGHT_SWATCHES,
  cellStyle,
  collectMatrix,
  computeLayout,
  hasMatrixData,
  isCellSelected,
  shouldShowCellLabel,
} from './matrixHeatmapModel.js';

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
  readonly colorScale?: 'linear' | 'rank';
  readonly symmetricSelect?: boolean;
  readonly hideZeroLabel?: boolean;
  readonly highlightCell?: { readonly xi: number; readonly yi: number } | null;
  readonly onCellClick?: (xi: number, yi: number, value: number | null) => void;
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
  onCellClick,
}: Readonly<MatrixHeatmapChartProps>) {
  const { resolvedDark } = useTheme();
  const wrapRef = useRef<HTMLDivElement>(null);
  const [hoverCell, setHoverCell] = useState<{ xi: number; yi: number; x: number; y: number } | null>(null);

  const xs = xLabels;
  const ys = yLabels;

  const model = useMemo(
    () => collectMatrix(xs, ys, getValue, minValue, maxValue),
    [xs, ys, getValue, minValue, maxValue],
  );
  const { values, min, max } = model;

  if (!hasMatrixData(xs, ys, values)) {
    return <StateEmpty title="暂无热力图数据" desc="矩阵数值为空或未返回有效单元格。" />;
  }

  const swatches = resolvedDark ? DARK_SWATCHES : LIGHT_SWATCHES;
  const layout = computeLayout({ xCount: xs.length, yCount: ys.length, yLabels: ys, xTitle, yTitle });
  const { angleX, left, top, cellW, cellH, W, H, plotW, plotH } = layout;

  const accentHex = resolvedDark ? '#60A5FA' : '#1D4ED8';
  const guideStroke = resolvedDark ? '#60A5FA' : '#60A5FA';
  const selectStroke = resolvedDark ? '#FBBF24' : '#D97706';

  const getCellStyle = (value: number | null, xi: number, yi: number) =>
    cellStyle(value, xi, yi, model, { colorScale, dark: resolvedDark });

  const activeXi = hoverCell?.xi ?? -1;
  const activeYi = hoverCell?.yi ?? -1;
  const hasHover = activeXi >= 0 && activeYi >= 0;
  const updateTooltipPos = (xi: number, yi: number, e: React.MouseEvent<SVGGElement>) => {
    const rect = wrapRef.current?.getBoundingClientRect();
    if (!rect) return;
    const x = Math.min(Math.max(12, e.clientX - rect.left + 12), Math.max(12, rect.width - 170));
    const y = Math.max(8, e.clientY - rect.top - 38);
    setHoverCell({ xi, yi, x, y });
  };

  const hoverVal = hasHover ? getValue(activeXi, activeYi) : null;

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
            const isSelected = isCellSelected(highlightCell, xi, yi, symmetricSelect);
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

            const showText = shouldShowCellLabel(st.isZero, hideZeroLabel, xs.length, ys.length);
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

      {/* Compact discrete legend */}
      <div className="mt-2 flex items-center gap-1.5 text-[11px] text-ink-3 px-0.5">
        <span>低</span>
        {swatches.map((hex, i) => (
          <i
            key={i}
            className="inline-block h-2.5 w-4 rounded-[2px] border border-border/50"
            style={{ backgroundColor: hex }}
          />
        ))}
        <span>高</span>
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
        </div>
      )}
    </div>
  );
}
