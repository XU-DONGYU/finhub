/**
 * 实盘下单参数卡片纯函数：将等比档位整理为可直接录入券商 APP 的挂单表与复制文本。
 */

export interface OrderLadderRow {
  readonly index: number;
  readonly buyPrice: number;
  readonly sellPrice: number;
  readonly shares: number;
  readonly estAmount: number;
  readonly isBase: boolean;
}

export interface BrokerParamsSnapshot {
  readonly code: string;
  readonly name: string;
  readonly currentPrice: number | null;
  readonly midAxis: number | null;
  readonly lower: number | null;
  readonly upper: number | null;
  readonly stopPrice: number | null;
  readonly gapPct: number | null;
  readonly gridCount: number | null;
  readonly lotSize: number;
  readonly lotUnit: string;
  readonly lotCost: number | null;
  readonly baseGrids: number | null;
  readonly baseShares: number | null;
  readonly estCapital: number | null;
  readonly minFee: number;
  readonly suggestedLots: number | null;
  readonly digits: number;
  readonly regimeNote?: string | null;
}

function fmtPrice(v: number | null | undefined, digits: number): string {
  if (v == null || !Number.isFinite(v)) return '--';
  return v.toFixed(digits);
}

function fmtMoney(v: number | null | undefined): string {
  if (v == null || !Number.isFinite(v)) return '--';
  return `${v.toFixed(2)} 元`;
}

/**
 * 将升序档位 [l0, l1, ..., ln] 转换为买入->卖出配对挂单表（最高档只卖不买）。
 */
export function buildOrderLadderRows(
  levels: readonly number[],
  currentPrice: number | null,
  lotSize: number,
): OrderLadderRow[] {
  if (!Array.isArray(levels) || levels.length < 2 || !Number.isFinite(lotSize) || lotSize <= 0) {
    return [];
  }
  const rows: OrderLadderRow[] = [];
  for (let i = 0; i < levels.length - 1; i += 1) {
    const buyPrice = levels[i];
    const sellPrice = levels[i + 1];
    if (!Number.isFinite(buyPrice) || !Number.isFinite(sellPrice) || buyPrice <= 0) continue;
    rows.push({
      index: i + 1,
      buyPrice,
      sellPrice,
      shares: lotSize,
      estAmount: buyPrice * lotSize,
      isBase: currentPrice != null && Number.isFinite(currentPrice) && buyPrice >= currentPrice,
    });
  }
  return rows;
}

export function formatBrokerParamsText(p: BrokerParamsSnapshot): string {
  const title = p.name ? `${p.code} ${p.name}` : p.code;
  const lines = [
    `【实盘网格参数】${title}`,
    `现价 / 基准价：${fmtPrice(p.currentPrice, p.digits)}（参考中轴 ${fmtPrice(p.midAxis, p.digits)}）`,
    `网格区间：[${fmtPrice(p.lower, p.digits)}, ${fmtPrice(p.upper, p.digits)}]${
      p.stopPrice != null ? ` · 破网止损 ${fmtPrice(p.stopPrice, p.digits)}` : ' · 未设止损'
    }`,
    `等比格距 / 格数：${p.gapPct != null ? `${p.gapPct.toFixed(2)}%` : '--'} · ${
      p.gridCount != null ? `${p.gridCount} 格` : '--'
    }`,
    `每格委托数量：1 手（${p.lotSize} ${p.lotUnit}，单格约 ${fmtMoney(p.lotCost)}）`,
    `建议初始底仓：${
      p.baseGrids != null && p.baseShares != null ? `${p.baseGrids} 格（${p.baseShares} ${p.lotUnit}）` : '--'
    }`,
    `预计总资金上限：${fmtMoney(p.estCapital)}`,
  ];
  if (p.regimeNote) {
    lines.push(`宏观微调：${p.regimeNote}`);
  }
  if (p.suggestedLots != null) {
    lines.push(`费率提醒：单格金额低于最低佣金 ${p.minFee} 元门槛，建议每格 ≥ ${p.suggestedLots} 手`);
  }
  return lines.join('\n');
}

export function formatOrderLadderText(
  code: string,
  name: string,
  rows: readonly OrderLadderRow[],
  lotUnit: string,
  digits: number,
): string {
  const header = `# ${code}${name ? ` ${name}` : ''} 网格挂单表（共 ${rows.length} 档）`;
  const cols = ['档位', '买入价', '对应卖出价', `每格数量(${lotUnit})`, '单格参考金额(元)', '状态'].join('\t');
  const body = rows.map((r) =>
    [
      `#${r.index}`,
      r.buyPrice.toFixed(digits),
      r.sellPrice.toFixed(digits),
      String(r.shares),
      r.estAmount.toFixed(2),
      r.isBase ? '建议底仓(挂卖)' : '下方挂买',
    ].join('\t'),
  );
  return [header, cols, ...body].join('\n');
}
