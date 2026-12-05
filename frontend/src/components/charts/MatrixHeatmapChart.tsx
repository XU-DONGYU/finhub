import { useCallback } from 'react';
import { BaseEChart, ChartPalette } from './BaseEChart';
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
  height = 420,
  highlightCell,
  onCellClick,
}: Readonly<MatrixHeatmapChartProps>) {
  const nums: number[] = [];
  const dataPoints: Array<{ value: [number, number, number | null]; itemStyle?: Record<string, unknown> }> = [];

  for (let yi = 0; yi < yLabels.length; yi += 1) {
    for (let xi = 0; xi < xLabels.length; xi += 1) {
      const v = getValue(xi, yi);
      if (isNum(v)) nums.push(v);
      const isSelected = highlightCell && ((highlightCell.xi === xi && highlightCell.yi === yi) || (highlightCell.xi === yi && highlightCell.yi === xi));
      dataPoints.push({
        value: [xi, yi, isNum(v) ? v : null],
        ...(isSelected
          ? {
              itemStyle: {
                borderColor: '#15803D',
                borderWidth: 2.5,
              },
            }
          : {}),
      });
    }
  }

  const min = isNum(minValue) ? minValue : nums.length ? Math.min(...nums) : 0;
  const max = isNum(maxValue) ? maxValue : nums.length ? Math.max(...nums) : 1;

  const buildOption = useCallback(
    (p: ChartPalette) => {
      const colors = p.dark
        ? ['#161F2C', '#1D3354', '#1E4E8C', '#2563EB', '#60A5FA']
        : ['#F1F5F9', '#DBEAFE', '#93C5FD', '#3B82F6', '#1D4ED8'];
      const rotateX = xLabels.length > 7 ? 32 : 0;
      return {
        animationDuration: 220,
        grid: {
          left: yLabels.some((l) => l.length > 5) ? 92 : 76,
          right: 20,
          top: 26,
          bottom: rotateX ? 74 : 52,
        },
        tooltip: {
          position: 'top',
          backgroundColor: p.tooltipBg,
          borderColor: p.border,
          textStyle: { color: p.text, fontSize: 12, fontFamily: 'JetBrains Mono, monospace' },
          formatter: (params: { value?: [number, number, number | null] }) => {
            const [xi, yi, val] = params.value || [0, 0, null];
            return `${yLabels[yi] || ''} × ${xLabels[xi] || ''}<br/><b>${valueFormat(val)}</b>`;
          },
        },
        xAxis: {
          type: 'category',
          data: [...xLabels],
          name: xTitle,
          nameLocation: 'middle',
          nameGap: rotateX ? 54 : 30,
          nameTextStyle: { color: p.text3, fontSize: 11 },
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: {
            color: p.text2,
            fontSize: 11,
            rotate: rotateX,
            fontFamily: 'JetBrains Mono, monospace',
          },
          splitArea: { show: true, areaStyle: { color: [p.surface, p.surface] } },
        },
        yAxis: {
          type: 'category',
          data: [...yLabels],
          name: yTitle,
          nameTextStyle: { color: p.text3, fontSize: 11 },
          axisLine: { lineStyle: { color: p.border } },
          axisLabel: { color: p.text2, fontSize: 11, fontFamily: 'JetBrains Mono, monospace' },
        },
        visualMap: {
          min,
          max: max === min ? min + 1 : max,
          calculable: false,
          orient: 'horizontal',
          left: 'center',
          bottom: 2,
          itemWidth: 12,
          itemHeight: 120,
          text: ['高', '低'],
          textStyle: { color: p.text3, fontSize: 11 },
          inRange: { color: colors },
        },
        series: [
          {
            type: 'heatmap',
            data: dataPoints.map((d) => ({
              value: [d.value[0], d.value[1], d.value[2] == null ? '-' : d.value[2]],
              itemStyle: d.itemStyle,
            })),
            label: {
              show: xLabels.length <= 16 && yLabels.length <= 16,
              fontSize: 10,
              fontFamily: 'JetBrains Mono, monospace',
              color: p.text,
              formatter: (params: { value?: [number, number, number | string] }) => {
                const raw = params.value?.[2];
                return typeof raw === 'number' ? valueFormat(raw) : '';
              },
            },
            emphasis: {
              itemStyle: {
                shadowBlur: 6,
                shadowColor: 'rgba(29, 78, 216, 0.35)',
              },
            },
          },
        ],
      };
    },
    [xLabels, yLabels, dataPoints, min, max, xTitle, yTitle, valueFormat],
  );

  if (!xLabels.length || !yLabels.length || !nums.length) {
    return <StateEmpty title="暂无热力图数据" desc="矩阵数值为空或未返回有效单元格。" />;
  }

  return (
    <BaseEChart
      buildOption={buildOption}
      height={height}
      ariaLabel={ariaLabel}
      onChartClick={
        onCellClick
          ? (raw) => {
              const p = raw as { value?: [number, number, number | string] };
              if (!p || !Array.isArray(p.value)) return;
              const xi = Number(p.value[0]);
              const yi = Number(p.value[1]);
              const val = typeof p.value[2] === 'number' ? p.value[2] : null;
              onCellClick(xi, yi, val);
            }
          : undefined
      }
    />
  );
}
