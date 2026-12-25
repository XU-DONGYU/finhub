import { isNum } from '@/lib/format';

export function validateReanchor(p: Record<string, any>): string {
  if (!['none', 'breakout'].includes(String(p.reanchor_mode || 'none')))
    return '移网模式只能是静态（none）或滚动再锚定（breakout）';
  if (!Number.isInteger(p.reanchor_days) || p.reanchor_days < 1 || p.reanchor_days > 30)
    return '移网触发连续天数需为 1–30 的整数';
  if (!Number.isInteger(p.reanchor_cooldown_days) || p.reanchor_cooldown_days < 0 || p.reanchor_cooldown_days > 60)
    return '移网冷却交易日需为 0–60 的整数';
  if (p.reanchor_mode === 'breakout' && (p.lower != null || p.upper != null))
    return '动态移网模式下请留空区间上下限，由区间算法滚动重算';
  return '';
}

export function validateRun(p: Record<string, any>): string {
  if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
  if (!p.single_lot && (!isNum(p.capital) || p.capital < 1000)) return '总资金需 ≥ 1,000 元';
  if (!isNum(p.fee) || p.fee < 0 || p.fee > 0.3) return '佣金需在 0–0.3% 之间';
  if (!isNum(p.min_fee) || p.min_fee < 0) return '最低佣金不能为负';
  if (!isNum(p.k) || p.k <= 0) return 'k 必须为正数';
  if (!isNum(p.stop_loss_pct) || p.stop_loss_pct < 0) return '止损不能为负';
  if (!isNum(p.max_positions) || p.max_positions < 0) return '最大持仓格需 ≥ 0（0 = 不限）';
  if (!isNum(p.slippage_pct) || p.slippage_pct < 0) return '滑点不能为负';
  if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
    return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
  if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
    return '最大格距上限需在 0–100% 之间（0 = 不限）';
  return validateReanchor(p);
}

export function validatePlateau(p: Record<string, any>): string {
  if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
  if (!isNum(p.k_start) || !isNum(p.k_end) || !isNum(p.k_step) || p.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
  if (p.k_end <= p.k_start) return 'k 终点必须大于 k 起点';
  if (!p.stop_losses.length) return '请至少填写一个止损值';
  if (!isNum(p.window_days) || p.window_days < 20) return '窗口天数需 ≥ 20';
  if (!isNum(p.in_sample_ratio) || p.in_sample_ratio <= 0 || p.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
  if (!['auto', 'grid', 'tpe'].includes(p.sampler)) return '扫描方式只能是自动（auto）、穷举（grid）或贝叶斯采样（tpe）';
  if (!isNum(p.n_trials) || p.n_trials < 1 || p.n_trials > 500 || !Number.isInteger(p.n_trials))
    return 'TPE 搜索预算 n_trials 需为 1–500 的整数';
  if (!isNum(p.seed) || p.seed < 0 || p.seed > 2147483647 || !Number.isInteger(p.seed))
    return '随机种子需为 0–2147483647 的整数';
  if (!isNum(p.startup_trials) || p.startup_trials < 1 || p.startup_trials > 200 || !Number.isInteger(p.startup_trials))
    return '启动随机试验数需为 1–200 的整数';
  if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
    return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
  if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
    return '最大格距上限需在 0–100% 之间（0 = 不限）';
  return validateReanchor(p);
}

export function validateOptimize(p: Record<string, any>): string {
  if (!p.code || p.code.length < 2 || p.code.length > 12) return '请输入 2–12 位代码';
  if (!isNum(p.k_start) || !isNum(p.k_end) || !isNum(p.k_step) || p.k_step <= 0) return 'k 起点 / 终点 / 步长必须是有效数字';
  if (p.k_end <= p.k_start) return 'k 终点必须大于 k 起点';
  if (!p.stop_losses.length) return '请至少填写一个止损值';
  if (!isNum(p.in_sample_ratio) || p.in_sample_ratio <= 0 || p.in_sample_ratio >= 1) return '样本内比例需在 0–1 之间';
  if (!isNum(p.min_oos_days) || p.min_oos_days < 0 || !Number.isInteger(p.min_oos_days)) return '最小样本外天数需为 ≥ 0 的整数';
  if (!isNum(p.n_trials) || p.n_trials < 1 || p.n_trials > 500 || !Number.isInteger(p.n_trials)) return '搜索预算 n_trials 需在 1–500 之间';
  if (!isNum(p.seed) || p.seed < 0 || !Number.isInteger(p.seed)) return '随机种子需为 ≥ 0 的整数';
  if (!isNum(p.startup_trials) || p.startup_trials < 1 || p.startup_trials > 200 || !Number.isInteger(p.startup_trials))
    return '启动随机试验数需在 1–200 之间';
  if (p.startup_trials > p.n_trials) return '启动随机试验数不能大于搜索预算 n_trials';
  if (!['tpe', 'grid'].includes(p.sampler)) return '采样器只能是 TPE 或网格穷举';
  if (p.price_limit_pct != null && (!isNum(p.price_limit_pct) || p.price_limit_pct < 0 || p.price_limit_pct > 50))
    return '涨跌停阈值需在 0–50% 之间（留空 = 按标的自动，0 = 关闭）';
  if (!isNum(p.max_gap_pct) || p.max_gap_pct < 0 || p.max_gap_pct > 100)
    return '最大格距上限需在 0–100% 之间（0 = 不限）';
  return validateReanchor(p);
}
