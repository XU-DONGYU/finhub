import { firstNum, isNum, obj } from '@/lib/format';
import { assetKindForCode, lotSizeForCode } from '@/lib/gridSummary';

import { guessAsset } from './constants';

export interface GridAnalyzePayload {
  code: string;
  capital: number;
  fee_pct: number;
  min_fee: number;
  stamp_tax_pct: number;
  transfer_fee_pct: number;
  lower: number | null;
  upper: number | null;
  band_mode: string;
  main_ratio: number;
  init_position: number;
  stop_loss_pct: number;
}

export function validateGridPayload(p: GridAnalyzePayload): string {
  if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
  if (!isNum(p.fee_pct) || p.fee_pct < 0 || p.fee_pct > 0.3) return '佣金需在 0–0.3% 之间';
  if (!isNum(p.min_fee) || p.min_fee < 0 || p.min_fee > 100) return '最低佣金需在 0–100 元之间';
  if (!isNum(p.stamp_tax_pct) || p.stamp_tax_pct < 0 || p.stamp_tax_pct > 1) return '印花税需在 0–1% 之间';
  if (!isNum(p.transfer_fee_pct) || p.transfer_fee_pct < 0 || p.transfer_fee_pct > 1) return '过户费需在 0–1% 之间';
  if (p.lower != null && (!isNum(p.lower) || p.lower <= 0)) return '网格下限必须大于 0';
  if (p.upper != null && (!isNum(p.upper) || p.upper <= 0)) return '网格上限必须大于 0';
  if (p.lower != null && p.upper != null && p.upper <= p.lower) return '网格上限必须大于下限';
  if (!isNum(p.stop_loss_pct) || p.stop_loss_pct < 0 || p.stop_loss_pct > 50) return '止损需在 0–50% 之间';
  return '';
}

export async function copyTextToClipboard(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) {
    await navigator.clipboard.writeText(text);
    return;
  }
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  document.execCommand('copy');
  document.body.removeChild(ta);
}

export interface GridDiagnostics {
  readonly curPrice: number | null;
  readonly changePct: number | null;
  readonly volAnn: number | null;
  readonly atrPct: number | null;
  readonly amp20: number | null;
  readonly halfLife: number | null;
  readonly adfP: number | null;
  readonly hurst: number | null;
  readonly adx: number | null;
  readonly chWidth: number | null;
  readonly crossings: number | null;
  readonly slopeAnn: number | null;
  readonly avgAmount: number | null;
  readonly turnover: number | null;
  readonly limitRatio: number | null;
  readonly suspendRatio: number | null;
  readonly score: number | null;
  readonly lotSize: number;
  readonly lotUnit: string;
  readonly lotCost: number | null;
}

export function extractGridDiagnostics(
  res: Record<string, unknown>,
  row: Record<string, unknown>,
  code: string,
): GridDiagnostics {
  const quote = obj(res.quote);
  const vol = obj(res.volatility);
  const liq = obj(res.liquidity);
  const trend = obj(res.trend);
  const curPrice = firstNum(quote, ['price', 'close']) ?? firstNum(row, ['close']);
  const lotSize = lotSizeForCode(code);
  return {
    curPrice,
    changePct: firstNum(quote, ['change_pct']) ?? firstNum(row, ['change_pct']),
    volAnn: firstNum(vol, ['vol_ann_pct', 'vol_ann']) ?? firstNum(row, ['vol_ann']),
    atrPct: firstNum(vol, ['atr_pct']) ?? firstNum(row, ['atr_pct']),
    amp20: firstNum(row, ['amp20']),
    halfLife: firstNum(row, ['half_life']),
    adfP: firstNum(row, ['adf_p']),
    hurst: firstNum(row, ['hurst']) ?? firstNum(trend, ['hurst']),
    adx: firstNum(row, ['adx']) ?? firstNum(trend, ['adx']),
    chWidth: firstNum(row, ['ch_width']),
    crossings: firstNum(row, ['crossings']),
    slopeAnn: firstNum(row, ['slope_ann']),
    avgAmount: firstNum(row, ['avg_amount']) ?? firstNum(liq, ['avg_amount']),
    turnover: firstNum(row, ['turnover']) ?? firstNum(quote, ['turnover']),
    limitRatio: firstNum(row, ['limit_ratio']),
    suspendRatio: firstNum(row, ['suspend_ratio']),
    score: firstNum(row, ['score']) ?? firstNum(res, ['fit_score']),
    lotSize,
    lotUnit: assetKindForCode(code) === 'cb' ? '张' : '股',
    lotCost: isNum(curPrice) ? curPrice * lotSize : null,
  };
}

export function resolveAssetForRegime(row: Record<string, unknown>, code: string): string {
  const rowAsset = String(row.asset || '').trim().toLowerCase();
  if (rowAsset) return rowAsset;
  const trimmedCode = code.trim();
  if (/^[A-Za-z][A-Za-z0-9.-]{0,9}$/.test(trimmedCode) && !/^(sh|sz|bj)/i.test(trimmedCode)) {
    return 'us_etf';
  }
  return guessAsset(trimmedCode);
}

export function resolveBacktestReturnMetric(
  btKind: string,
  btLocked: Record<string, unknown>,
  btData: Record<string, unknown>,
): { expectedAnnualPct: number | null; returnLabel: string } {
  if (btKind === 'plateau') {
    const bm = obj(obj(btLocked.blind).metrics);
    const lm = obj(btLocked.metrics);
    return {
      expectedAnnualPct: firstNum(bm, ['total_annual_pct', 'realized_annual_pct']) ?? firstNum(lm, ['total_annual_pct', 'realized_annual_pct']),
      returnLabel: '盲测年化收益',
    };
  }
  if (btKind === 'optimize') {
    return {
      expectedAnnualPct: firstNum(obj(btData.oos_metrics), ['total_annual_pct', 'realized_annual_pct']),
      returnLabel: '样本外年化收益',
    };
  }
  if (btKind === 'run') {
    return {
      expectedAnnualPct: firstNum(obj(btData.summary), ['total_annual_pct', 'realized_annual_pct']),
      returnLabel: '回测年化收益',
    };
  }
  return { expectedAnnualPct: null, returnLabel: '预计年化收益' };
}

export function resolveBoundTag(manualLower: number | null, manualUpper: number | null, bandMode: string): string {
  if (isNum(manualLower) || isNum(manualUpper)) return '含手动覆盖';
  if (bandMode === 'pct_250') return '250日分位箱体';
  if (bandMode === 'median_atr') return '中位数±3ATR';
  return '60日高低极值';
}
