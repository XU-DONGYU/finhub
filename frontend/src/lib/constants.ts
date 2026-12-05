export const ASSETS: Record<string, { label: string; full: string; digits: number; currency: string }> = {
  stock: { label: 'A股', full: 'A股股票', digits: 2, currency: '元' },
  etf: { label: 'ETF', full: '场内 ETF', digits: 3, currency: '元' },
  cb: { label: '可转债', full: '可转债', digits: 3, currency: '元' },
  us_etf: { label: '美股ETF', full: '美股 ETF', digits: 2, currency: '美元' },
};

export const ASSET_ORDER = ['stock', 'etf', 'cb', 'us_etf'] as const;

export const INDEX_NAMES: Record<string, string> = {
  '000001': '上证综指',
  '000016': '上证50',
  '000300': '沪深300',
  '000510': '中证A500',
  '930050': '中证A50',
  '000905': '中证500',
  '000852': '中证1000',
  '932000': '中证2000',
  '000688': '科创50',
  '399006': '创业板指',
  '000922': '中证红利',
  '000932': '中证消费',
  '000933': '中证医药',
  H30184: '全指半导',
  '930997': '新能源车',
  '399986': '中证银行',
  '399975': '证券公司',
};

export const STATUS_LABELS: Record<string, string> = {
  queued: '排队',
  running: '运行中',
  processing: '处理中',
  success: '成功',
  ok: '正常',
  done: '完成',
  failed: '失败',
  error: '异常',
  skipped: '跳过',
  degraded: '降级',
  final: '定稿',
  prelim: '初步',
  missing: '缺失',
};
