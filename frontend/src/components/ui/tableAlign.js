/**
 * 表格对齐类名（纯函数，便于在无 npm 依赖的 Node 测试中验证真实渲染类）。
 *
 * `undefined` / `'left'` 一律落到 `text-left`；右对齐的数值单元格额外加
 * `font-mono`，保证等宽数字。
 */

/** @param {'left' | 'right' | 'center' | undefined} align */
export function headAlignClass(align) {
  return align === 'right' ? 'text-right' : align === 'center' ? 'text-center' : 'text-left';
}

/** @param {'left' | 'right' | 'center' | undefined} align */
export function cellAlignClass(align) {
  return align === 'right' ? 'text-right font-mono' : align === 'center' ? 'text-center' : 'text-left';
}
