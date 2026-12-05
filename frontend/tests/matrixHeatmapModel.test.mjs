import assert from 'node:assert/strict';
import test from 'node:test';

import {
  DARK_RAMP,
  DARK_SWATCHES,
  LIGHT_RAMP,
  LIGHT_SWATCHES,
  cellStyle,
  collectMatrix,
  computeLayout,
  hasMatrixData,
  isCellSelected,
  rankRatio,
  sampleRamp,
  shouldShowCellLabel,
} from '../src/components/charts/matrixHeatmapModel.js';
import { cellAlignClass, headAlignClass } from '../src/components/ui/tableAlign.js';

const diag = (matrix) => (xi, yi) => {
  const row = matrix[yi];
  const value = row ? row[xi] : null;
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
};

test('sampleRamp clamps out-of-range values and interpolates between stops', () => {
  assert.equal(sampleRamp(LIGHT_RAMP, -1), 'rgb(239,246,255)');
  assert.equal(sampleRamp(LIGHT_RAMP, 2), 'rgb(29,78,216)');
  assert.equal(sampleRamp(LIGHT_RAMP, 0.35), 'rgb(191,219,254)');
  assert.equal(sampleRamp(LIGHT_RAMP, 0.5), 'rgb(148,194,252)');
  assert.equal(sampleRamp(DARK_RAMP, 0), 'rgb(24,36,56)');
  assert.equal(sampleRamp(DARK_RAMP, 1), 'rgb(96,165,250)');
});

test('hasMatrixData only renders when labels and numeric cells both exist', () => {
  assert.equal(hasMatrixData([], ['a'], [1]), false);
  assert.equal(hasMatrixData(['a'], [], [1]), false);
  assert.equal(hasMatrixData(['a'], ['a'], []), false);
  assert.equal(hasMatrixData(['a'], ['a'], [0]), true);
});

test('collectMatrix reports empty input and min/max fallbacks without NaN', () => {
  const empty = collectMatrix(['a'], ['a'], () => null, undefined, undefined);
  assert.deepEqual(empty.values, []);
  assert.deepEqual(empty.pool, []);
  assert.equal(empty.min, 0);
  assert.equal(empty.max, 1);
  assert.equal(empty.minOff, 0);
  assert.equal(empty.maxOff, 1);
});

test('collectMatrix keeps duplicates in the off-diagonal positive pool and honors overrides', () => {
  // 4x4：对角、零值、负值都不得进入 rank 池；重复正值必须保留。
  const matrix = [
    [1, 0, 0.5, -1],
    [0.5, 1, 0.5, 2],
    [0.5, 0.5, 1, 0.5],
    [0, 2, 0.5, 1],
  ];
  const model = collectMatrix(['a', 'b', 'c', 'd'], ['a', 'b', 'c', 'd'], diag(matrix), 0, 1);
  assert.equal(model.values.length, 16);
  assert.equal(model.min, 0);
  assert.equal(model.max, 1);
  assert.deepEqual(model.pool, [0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 2, 2]);
  assert.equal(model.minOff, 0.5);
  assert.equal(model.maxOff, 2);

  const auto = collectMatrix(['a'], ['a'], () => 3);
  assert.equal(auto.min, 3);
  assert.equal(auto.max, 3);
});

test('rankRatio averages first/last index so duplicate values share one rank color', () => {
  assert.equal(rankRatio(1, [1, 2, 2, 3]), 0);
  assert.equal(rankRatio(2, [1, 2, 2, 3]), 0.5);
  assert.equal(rankRatio(3, [1, 2, 2, 3]), 1);
  assert.equal(rankRatio(2, [2]), 0.5);
  assert.equal(rankRatio(2, [2, 2, 2]), 0.5);
});

test('cellStyle leaves empty values and rank zero cells blank', () => {
  const model = collectMatrix(['a'], ['a'], () => null);
  assert.deepEqual(cellStyle(null, 0, 0, model), {
    fill: '#EEF1F5',
    strong: false,
    isSelf: false,
    isZero: false,
  });
  assert.equal(cellStyle(null, 0, 0, model, { dark: true }).fill, '#1C2430');

  const zeros = collectMatrix(['a', 'b'], ['a', 'b'], diag([[0, 0], [0, 0]]), 0, 1);
  assert.deepEqual(cellStyle(0, 0, 1, zeros, { colorScale: 'rank' }), {
    fill: '#FFFFFF',
    strong: false,
    isSelf: false,
    isZero: true,
  });
  assert.equal(cellStyle(0, 0, 1, zeros, { colorScale: 'rank', dark: true }).fill, '#151B23');
  // linear 模式零值仍有正常底色，只是较浅。
  assert.equal(cellStyle(0, 0, 1, zeros, { colorScale: 'linear' }).fill, LIGHT_SWATCHES[0]);
});

test('cellStyle renders the diagonal as a dark self cell and scales positive values', () => {
  const matrix = [
    [1, 0.1, 1],
    [0.1, 1, 0.5],
    [1, 0.5, 1],
  ];
  const model = collectMatrix(['a', 'b', 'c'], ['a', 'b', 'c'], diag(matrix), 0, 1);
  assert.deepEqual(cellStyle(1, 0, 0, model, { colorScale: 'rank' }), {
    fill: '#334155',
    strong: true,
    isSelf: true,
    isZero: false,
  });

  const low = cellStyle(0.1, 0, 1, model, { colorScale: 'rank' });
  const high = cellStyle(1, 0, 2, model, { colorScale: 'rank' });
  assert.match(low.fill, /^rgb\(/);
  assert.notEqual(low.fill, high.fill);
  assert.equal(low.strong, false);
  assert.match(high.fill, /^rgb\(/);
  assert.equal(high.strong, true);
  assert.notEqual(cellStyle(0.5, 1, 2, model, { colorScale: 'rank' }).fill, low.fill);
  // 重复值必须得到同一颜色，而不是 indexOf 只命中首个索引。
  assert.equal(
    cellStyle(0.5, 1, 2, model, { colorScale: 'rank' }).fill,
    cellStyle(0.5, 2, 1, model, { colorScale: 'rank' }).fill,
  );

  const dark = cellStyle(1, 0, 2, model, { colorScale: 'rank', dark: true });
  assert.match(dark.fill, /^rgb\(/);
  assert.notEqual(dark.fill, high.fill);
});

test('cellStyle linear buckets handle min===max and dark mode', () => {
  const flat = collectMatrix(['a'], ['a'], () => 5, 5, 5);
  const cell = cellStyle(5, 0, 0, flat);
  assert.equal(cell.fill, LIGHT_SWATCHES[0]);
  assert.equal(cell.strong, false);
  assert.equal(cellStyle(5, 0, 0, flat, { dark: true }).fill, DARK_SWATCHES[0]);

  const model = collectMatrix(['a'], ['a'], () => 1, 0, 1);
  assert.equal(cellStyle(0, 0, 0, model).fill, LIGHT_SWATCHES[0]);
  assert.equal(cellStyle(0.8, 0, 0, model).fill, LIGHT_SWATCHES[4]);
  assert.equal(cellStyle(0.8, 0, 0, model).strong, true);
});

test('computeLayout rotates dense columns and keeps 820px minimum canvas', () => {
  const compact = computeLayout({ xCount: 3, yCount: 3, yLabels: ['a', 'b', 'c'] });
  assert.equal(compact.angleX, false);
  assert.equal(compact.left, 66);
  assert.equal(compact.top, 24);
  assert.equal(compact.right, 16);
  assert.equal(compact.bottom, 8);
  assert.equal(compact.cellW, 92);
  assert.equal(compact.cellH, 44);
  assert.equal(compact.W, 820);
  assert.equal(compact.H, 24 + 44 * 3 + 8);
  assert.equal(compact.plotW, 276);
  assert.equal(compact.plotH, 132);

  const rotated = computeLayout({ xCount: 10, yCount: 4, yLabels: ['0123456789'], xTitle: 'x', yTitle: 'y' });
  assert.equal(rotated.angleX, true);
  assert.equal(rotated.left, 92);
  assert.equal(rotated.top, 62);
  assert.equal(rotated.right, 34);
  assert.equal(rotated.bottom, 24);
  assert.ok(rotated.cellW >= 40 && rotated.cellW <= 92);
  assert.ok(rotated.W >= 820);

  const titled = computeLayout({ xCount: 3, yCount: 3, yTitle: 'y' });
  assert.equal(titled.top, 32);

  const wide = computeLayout({ xCount: 20, yCount: 20, yLabels: ['a'] });
  assert.equal(wide.cellW, 40);
  assert.equal(wide.cellH, 27);
  assert.ok(wide.W > 820);
});

test('isCellSelected mirrors transposed cells only in symmetric mode', () => {
  const highlight = { xi: 2, yi: 1 };
  assert.equal(isCellSelected(highlight, 2, 1, false), true);
  assert.equal(isCellSelected(highlight, 1, 2, false), false);
  assert.equal(isCellSelected(highlight, 1, 2, true), true);
  assert.equal(isCellSelected(highlight, 0, 0, true), false);
  assert.equal(isCellSelected(null, 0, 0, true), false);
});

test('shouldShowCellLabel hides only zero labels and only on request', () => {
  assert.equal(shouldShowCellLabel(true, true, 3, 3), false);
  assert.equal(shouldShowCellLabel(true, false, 3, 3), true);
  assert.equal(shouldShowCellLabel(false, true, 3, 3), true);
  assert.equal(shouldShowCellLabel(false, false, 18, 18), true);
  assert.equal(shouldShowCellLabel(false, false, 19, 18), false);
  assert.equal(shouldShowCellLabel(false, false, 18, 19), false);
});

test('table alignment helpers make left the real default for header and cells', () => {
  assert.equal(headAlignClass(undefined), 'text-left');
  assert.equal(headAlignClass('left'), 'text-left');
  assert.equal(headAlignClass('center'), 'text-center');
  assert.equal(headAlignClass('right'), 'text-right');
  assert.equal(cellAlignClass(undefined), 'text-left');
  assert.equal(cellAlignClass('left'), 'text-left');
  assert.equal(cellAlignClass('center'), 'text-center');
  assert.equal(cellAlignClass('right'), 'text-right font-mono');
});
