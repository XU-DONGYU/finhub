/** `matrixHeatmapModel.js` 的类型声明：页面只依赖稳定纯函数契约。 */

export type RampStop = readonly [number, readonly [number, number, number]];

export interface MatrixModel {
  readonly values: readonly number[];
  readonly pool: readonly number[];
  readonly min: number;
  readonly max: number;
  readonly minOff: number;
  readonly maxOff: number;
}

export interface CellStyle {
  readonly fill: string;
  readonly strong: boolean;
  readonly isSelf: boolean;
  readonly isZero: boolean;
}

export interface MatrixLayout {
  readonly angleX: boolean;
  readonly left: number;
  readonly top: number;
  readonly right: number;
  readonly bottom: number;
  readonly cellW: number;
  readonly cellH: number;
  readonly W: number;
  readonly H: number;
  readonly plotW: number;
  readonly plotH: number;
}

export const LIGHT_SWATCHES: readonly string[];
export const DARK_SWATCHES: readonly string[];
export const LIGHT_RAMP: readonly RampStop[];
export const DARK_RAMP: readonly RampStop[];

export function isNum(value: unknown): value is number;
export function sampleRamp(stops: readonly RampStop[], t: number): string;
export function rankRatio(value: number, pool: readonly number[]): number;
export function collectMatrix(
  xs: readonly string[],
  ys: readonly string[],
  getValue: (xi: number, yi: number) => number | null,
  minValue?: number,
  maxValue?: number,
): MatrixModel;
export function hasMatrixData(
  xs: readonly string[],
  ys: readonly string[],
  values: readonly number[],
): boolean;
export function cellStyle(
  value: number | null,
  xi: number,
  yi: number,
  model: MatrixModel,
  options?: { readonly colorScale?: 'linear' | 'rank'; readonly dark?: boolean },
): CellStyle;
export function computeLayout(params: {
  readonly xCount: number;
  readonly yCount: number;
  readonly yLabels?: readonly string[];
  readonly xTitle?: string;
  readonly yTitle?: string;
}): MatrixLayout;
export function isCellSelected(
  highlightCell: { readonly xi: number; readonly yi: number } | null | undefined,
  xi: number,
  yi: number,
  symmetric: boolean,
): boolean;
export function shouldShowCellLabel(
  isZero: boolean,
  hideZeroLabel: boolean,
  xCount: number,
  yCount: number,
): boolean;
