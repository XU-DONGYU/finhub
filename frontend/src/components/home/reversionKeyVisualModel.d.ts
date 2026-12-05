export type Rgb = readonly [number, number, number];

export interface Palette {
  readonly isDark: boolean;
  readonly grid: string;
  readonly slateBlueRgb: Rgb;
  readonly contourBase: Rgb;
  readonly whisperGray: Rgb;
  readonly cobalt: string;
  readonly cobaltRgb: Rgb;
}

export const MERIDIANS: number;
export const CONTOUR_ROWS: number;
export const CONTOUR_COLS: number;
export const RIDGE_INDEX: number;
export const SURFACE_Z_BOUND: number;

export function getPalette(isDark: boolean): Palette;
export function surfaceZ(nx: number, nz: number): number;
export function lerpColor(c1: Rgb, c2: Rgb, t: number): [number, number, number];
export function renderTopography(canvas: HTMLCanvasElement, isDark: boolean): void;
export function attachCanvasResize(canvas: HTMLCanvasElement, draw: () => void): () => void;
