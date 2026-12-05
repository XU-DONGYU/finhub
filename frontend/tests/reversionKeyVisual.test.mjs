import test from 'node:test';
import assert from 'node:assert/strict';

import {
  CONTOUR_COLS,
  CONTOUR_ROWS,
  MERIDIANS,
  RIDGE_INDEX,
  SURFACE_Z_BOUND,
  attachCanvasResize,
  getPalette,
  lerpColor,
  renderTopography,
  surfaceZ,
} from '../src/components/home/reversionKeyVisualModel.js';

function makeContext() {
  const calls = { beginPath: 0, stroke: 0, moveTo: 0, lineTo: 0, save: 0, restore: 0 };
  const ctx = {
    lineWidth: 0,
    strokeStyle: '',
    shadowColor: '',
    shadowBlur: 0,
    setTransform() {},
    clearRect() {},
    beginPath() {
      calls.beginPath += 1;
    },
    moveTo() {
      calls.moveTo += 1;
    },
    lineTo() {
      calls.lineTo += 1;
    },
    stroke() {
      calls.stroke += 1;
    },
    save() {
      calls.save += 1;
    },
    restore() {
      calls.restore += 1;
    },
  };
  return { ctx, calls };
}

function makeCanvas(clientWidth, clientHeight, ctx) {
  return {
    clientWidth,
    clientHeight,
    width: 0,
    height: 0,
    getContext(type) {
      assert.equal(type, '2d');
      return ctx;
    },
  };
}

function withWindow(devicePixelRatio, fn) {
  const previous = globalThis.window;
  globalThis.window = { devicePixelRatio };
  try {
    fn();
  } finally {
    if (previous === undefined) delete globalThis.window;
    else globalThis.window = previous;
  }
}

test('surfaceZ 在采样网格上始终有限且被包络上界约束', () => {
  assert.equal(SURFACE_Z_BOUND, 1.26);
  let nonZero = 0;
  for (let r = 0; r <= 44; r += 1) {
    const nz = r / 44;
    for (let c = 0; c <= 160; c += 1) {
      const nx = -1.48 + (c / 160) * 2.96;
      const z = surfaceZ(nx, nz);
      assert.equal(Number.isFinite(z), true, `surfaceZ(${nx}, ${nz}) 非有限值`);
      assert.ok(
        Math.abs(z) <= SURFACE_Z_BOUND + 1e-12,
        `surfaceZ(${nx}, ${nz}) 超出包络上界：${z}`,
      );
      if (Math.abs(z) > 1e-6) nonZero += 1;
    }
  }
  assert.ok(nonZero > 0, '回归曲面不应恒为 0');
});

test('surfaceZ 的中心包络随 |nx| 增大而衰减', () => {
  // nx = 12 时高斯包络约为 exp(-18.7)，波场应衰减到浮点噪声量级。
  assert.ok(Math.abs(surfaceZ(12, 0.5)) < 1e-6);
  assert.ok(Math.abs(surfaceZ(-12, 0.5)) < 1e-6);
  assert.ok(Math.abs(surfaceZ(0, 0.5)) > 1e-3);
});

test('lerpColor 对 t 越界钳制并输出整数通道', () => {
  const c1 = [10, 20, 30];
  const c2 = [110, 220, 330];

  assert.deepEqual(lerpColor(c1, c2, 0), [10, 20, 30]);
  assert.deepEqual(lerpColor(c1, c2, 1), [110, 220, 330]);
  assert.deepEqual(lerpColor(c1, c2, -5), [10, 20, 30]);
  assert.deepEqual(lerpColor(c1, c2, 5), [110, 220, 330]);
  assert.deepEqual(lerpColor(c1, c2, 0.5), [60, 120, 180]);

  for (const t of [-1, 0, 0.25, 0.5, 0.75, 1, 2]) {
    const rgb = lerpColor(c1, c2, t);
    assert.equal(rgb.length, 3);
    rgb.forEach((channel, index) => {
      assert.equal(Number.isInteger(channel), true);
      assert.ok(channel >= c1[index] && channel <= c2[index]);
    });
  }
});

test('getPalette 覆盖浅色与深色两套分支', () => {
  const light = getPalette(false);
  const dark = getPalette(true);

  assert.equal(light.isDark, false);
  assert.equal(dark.isDark, true);
  assert.notEqual(light.grid, dark.grid);
  assert.notEqual(light.cobalt, dark.cobalt);
  assert.equal(light.cobalt, '#1D4ED8');
  assert.equal(dark.cobalt, '#60A5FA');

  for (const palette of [light, dark]) {
    for (const rgb of [palette.slateBlueRgb, palette.contourBase, palette.whisperGray, palette.cobaltRgb]) {
      assert.equal(rgb.length, 3);
      for (const channel of rgb) {
        assert.equal(Number.isInteger(channel), true);
        assert.ok(channel >= 0 && channel <= 255);
      }
    }
  }
  assert.notDeepEqual(light.slateBlueRgb, dark.slateBlueRgb);
  assert.notDeepEqual(light.whisperGray, dark.whisperGray);
});

test('renderTopography 在 clientWidth/Height 为 0 时提前返回', () => {
  withWindow(2, () => {
    const { ctx, calls } = makeContext();
    const canvas = makeCanvas(0, 600, ctx);
    canvas.width = 321;

    renderTopography(canvas, false);

    assert.equal(canvas.width, 321, '零宽时不得改写画布尺寸');
    assert.equal(canvas.height, 0);
    assert.equal(calls.beginPath, 0);
    assert.equal(calls.stroke, 0);

    const zeroHeight = makeCanvas(800, 0, ctx);
    renderTopography(zeroHeight, true);
    assert.equal(zeroHeight.width, 0);
    assert.equal(calls.beginPath, 0);
  });
});

test('renderTopography 在 getContext 返回 null 时不抛错', () => {
  withWindow(1, () => {
    const canvas = {
      clientWidth: 800,
      clientHeight: 600,
      width: 0,
      height: 0,
      getContext() {
        return null;
      },
    };
    assert.doesNotThrow(() => renderTopography(canvas, true));
    assert.equal(canvas.width, 0);
  });
});

test('renderTopography 绘制 24+1 条经线与 44 层等高线并按 DPR 放大画布', () => {
  withWindow(3, () => {
    const { ctx, calls } = makeContext();
    const canvas = makeCanvas(800, 600, ctx);

    renderTopography(canvas, true);

    assert.equal(canvas.width, 1600, 'DPR 应封顶 2');
    assert.equal(canvas.height, 1200);
    assert.equal(calls.beginPath, MERIDIANS + 1 + CONTOUR_ROWS);
    // 经线各描边一次；44 层等高线各一次，其中发光均衡脊叠加描边两次。
    assert.equal(calls.stroke, MERIDIANS + 1 + CONTOUR_ROWS + 1);
    assert.equal(calls.save, 2);
    assert.equal(calls.restore, 2);
    assert.equal(calls.moveTo, MERIDIANS + 1 + CONTOUR_ROWS);
    assert.equal(calls.lineTo, (MERIDIANS + 1) * 40 + CONTOUR_ROWS * CONTOUR_COLS);
    assert.equal(RIDGE_INDEX, Math.floor(CONTOUR_ROWS * 0.42));
  });
});

test('主题切换后重建监听器不重复注册，清理函数移除全部监听', () => {
  const previousWindow = globalThis.window;
  const previousResizeObserver = globalThis.ResizeObserver;
  const listeners = new Set();
  const observers = [];

  globalThis.window = {
    devicePixelRatio: 1,
    addEventListener(type, handler) {
      if (type === 'resize') listeners.add(handler);
    },
    removeEventListener(type, handler) {
      if (type === 'resize') listeners.delete(handler);
    },
  };
  globalThis.ResizeObserver = class FakeResizeObserver {
    constructor(callback) {
      this.callback = callback;
      this.canvas = null;
      observers.push(this);
    }

    observe(canvas) {
      this.canvas = canvas;
    }

    disconnect() {
      const index = observers.indexOf(this);
      if (index >= 0) observers.splice(index, 1);
    }
  };

  try {
    let drawCount = 0;
    const draw = () => {
      drawCount += 1;
    };
    const canvas = { id: 'topographic-canvas' };

    const cleanupFirstTheme = attachCanvasResize(canvas, draw);
    assert.equal(observers.length, 1);
    assert.equal(listeners.size, 1);
    assert.equal(observers[0].canvas, canvas);
    observers[0].callback();
    assert.equal(drawCount, 1);

    // 模拟 resolvedDark 变化的 effect cleanup + 重新挂载。
    cleanupFirstTheme();
    assert.equal(observers.length, 0);
    assert.equal(listeners.size, 0);

    const cleanupSecondTheme = attachCanvasResize(canvas, draw);
    assert.equal(observers.length, 1, '主题切换后只允许一个 ResizeObserver');
    assert.equal(listeners.size, 1, '主题切换后只允许一个 resize 监听');
    for (const handler of listeners) handler();
    assert.equal(drawCount, 2);

    cleanupSecondTheme();
    assert.equal(observers.length, 0);
    assert.equal(listeners.size, 0);
  } finally {
    if (previousWindow === undefined) delete globalThis.window;
    else globalThis.window = previousWindow;
    if (previousResizeObserver === undefined) delete globalThis.ResizeObserver;
    else globalThis.ResizeObserver = previousResizeObserver;
  }
});
