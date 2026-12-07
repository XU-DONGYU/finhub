import React, { useEffect, useState } from 'react';
import { X } from 'lucide-react';
import { api, ApiError, ensureCsrf } from '@/lib/api';
import { useToast } from '@/components/ToastProvider';

export interface ActiveGridDraft {
  readonly id?: number;
  readonly code: string;
  readonly asset?: string;
  readonly name?: string;
  readonly status?: 'active' | 'watch' | 'paused' | 'closed';
  readonly lower_price?: number | null;
  readonly upper_price?: number | null;
  readonly step_pct?: number | null; // 小数比例，如 0.025
  readonly base_price?: number | null;
  readonly lot_shares?: number | null;
  readonly avg_cost?: number | null;
  readonly note?: string;
}

export interface ActiveGridModalProps {
  readonly open: boolean;
  readonly initial?: ActiveGridDraft | null;
  readonly onClose: () => void;
  readonly onSaved: () => void;
}

export function ActiveGridModal({ open, initial, onClose, onSaved }: Readonly<ActiveGridModalProps>) {
  const { toast } = useToast();
  const isEdit = Boolean(initial?.id);

  const [code, setCode] = useState('');
  const [name, setName] = useState('');
  const [asset, setAsset] = useState('etf');
  const [status, setStatus] = useState<'active' | 'watch' | 'paused' | 'closed'>('active');
  const [lowerPrice, setLowerPrice] = useState('');
  const [upperPrice, setUpperPrice] = useState('');
  const [stepPctText, setStepPctText] = useState('2.5'); // 界面按 % 显示
  const [basePrice, setBasePrice] = useState('');
  const [lotShares, setLotShares] = useState('100');
  const [avgCost, setAvgCost] = useState('');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    if (!open) return;
    setCode(String(initial?.code || ''));
    setName(String(initial?.name || ''));
    setAsset(String(initial?.asset || 'etf'));
    setStatus(initial?.status || 'active');
    setLowerPrice(initial?.lower_price != null ? String(initial.lower_price) : '');
    setUpperPrice(initial?.upper_price != null ? String(initial.upper_price) : '');
    setStepPctText(
      initial?.step_pct != null && initial.step_pct > 0
        ? String(Math.round(initial.step_pct * 10000) / 100)
        : '2.5',
    );
    setBasePrice(initial?.base_price != null ? String(initial.base_price) : '');
    setLotShares(initial?.lot_shares != null ? String(initial.lot_shares) : '100');
    setAvgCost(initial?.avg_cost != null ? String(initial.avg_cost) : '');
    setNote(String(initial?.note || ''));
    setErrorMsg('');
  }, [open, initial]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;

  const inputCls =
    'h-8 w-full rounded-control border border-border-strong bg-surface px-2.5 font-mono text-xs text-ink focus:border-accent focus:outline-none focus:ring-1 focus:ring-accent';
  const labelCls = 'block text-[11px] font-medium text-ink-2 mb-1';

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg('');
    const lower = Number(lowerPrice);
    const upper = Number(upperPrice);
    const stepPct = Number(stepPctText) / 100;
    const lots = Number(lotShares);

    if (!code.trim()) {
      setErrorMsg('请输入标的代码');
      return;
    }
    if (!Number.isFinite(lower) || lower <= 0) {
      setErrorMsg('网格下沿必须大于 0');
      return;
    }
    if (!Number.isFinite(upper) || upper <= lower) {
      setErrorMsg('网格上沿必须严格大于下沿');
      return;
    }
    if (!Number.isFinite(stepPct) || stepPct < 0.002 || stepPct > 0.25) {
      setErrorMsg('格距必须在 0.2% ~ 25% 之间');
      return;
    }
    if (!Number.isFinite(lots) || lots < 10) {
      setErrorMsg('每格股数不能少于 10');
      return;
    }

    const payload: Record<string, unknown> = {
      code: code.trim(),
      asset,
      name: name.trim(),
      status,
      lower_price: lower,
      upper_price: upper,
      step_pct: Math.round(stepPct * 1_000_000) / 1_000_000,
      base_price: basePrice.trim() ? Number(basePrice) : null,
      lot_shares: Math.round(lots),
      avg_cost: avgCost.trim() ? Number(avgCost) : null,
      note: note.trim(),
    };

    setSaving(true);
    try {
      await ensureCsrf();
      if (isEdit && initial?.id != null) {
        await api.myGridsUpdate(initial.id, payload);
        toast(`已更新 ${code.trim()} 实盘网格参数`, 'success');
      } else {
        await api.myGridsCreate(payload);
        toast(`已将 ${code.trim()} 加入我的实盘网格`, 'success');
      }
      onSaved();
      onClose();
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : '保存实盘网格失败';
      setErrorMsg(msg);
      toast(msg, 'error');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-[1px]"
      role="dialog"
      aria-modal="true"
      aria-label={isEdit ? '编辑实盘网格' : '加入我的实盘网格'}
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="w-full max-w-lg rounded-card border border-border-strong bg-surface shadow-drawer">
        <header className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-sm font-semibold text-ink">
              {isEdit ? '编辑实盘网格' : '加入我的实盘网格'}
            </h2>
            <p className="text-[11px] text-ink-3">用于每日盘后自动体检、水位监控与飞书决策推送</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭弹窗"
            className="rounded-control border border-border p-1 text-ink-2 hover:bg-surface-2 hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </header>

        <form onSubmit={handleSubmit} className="p-4 space-y-3">
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="ag-code" className={labelCls}>标的代码 *</label>
              <input
                id="ag-code"
                type="text"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                placeholder="如 510300"
                className={inputCls}
                disabled={isEdit}
              />
            </div>
            <div>
              <label htmlFor="ag-name" className={labelCls}>标的名称</label>
              <input
                id="ag-name"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="自动识别或手动填"
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="ag-asset" className={labelCls}>资产类型</label>
              <select
                id="ag-asset"
                value={asset}
                onChange={(e) => setAsset(e.target.value)}
                className={inputCls}
              >
                <option value="etf">场内 ETF</option>
                <option value="stock">A 股股票</option>
                <option value="cb">可转债</option>
                <option value="us_etf">美股 ETF</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            <div>
              <label htmlFor="ag-lower" className={labelCls}>网格下沿 *</label>
              <input
                id="ag-lower"
                type="number"
                step="0.001"
                value={lowerPrice}
                onChange={(e) => setLowerPrice(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="ag-upper" className={labelCls}>网格上沿 *</label>
              <input
                id="ag-upper"
                type="number"
                step="0.001"
                value={upperPrice}
                onChange={(e) => setUpperPrice(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="ag-step" className={labelCls}>等比格距 (%) *</label>
              <input
                id="ag-step"
                type="number"
                step="0.1"
                value={stepPctText}
                onChange={(e) => setStepPctText(e.target.value)}
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="ag-lots" className={labelCls}>每格股数 *</label>
              <input
                id="ag-lots"
                type="number"
                step="10"
                value={lotShares}
                onChange={(e) => setLotShares(e.target.value)}
                className={inputCls}
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3">
            <div>
              <label htmlFor="ag-status" className={labelCls}>运行状态</label>
              <select
                id="ag-status"
                value={status}
                onChange={(e) => setStatus(e.target.value as 'active' | 'watch' | 'paused' | 'closed')}
                className={inputCls}
              >
                <option value="active">实盘在跑</option>
                <option value="watch">候选观察</option>
                <option value="paused">已暂停</option>
                <option value="closed">已归档</option>
              </select>
            </div>
            <div>
              <label htmlFor="ag-base" className={labelCls}>建网基准价</label>
              <input
                id="ag-base"
                type="number"
                step="0.001"
                value={basePrice}
                onChange={(e) => setBasePrice(e.target.value)}
                placeholder="可选"
                className={inputCls}
              />
            </div>
            <div>
              <label htmlFor="ag-cost" className={labelCls}>持仓参考成本</label>
              <input
                id="ag-cost"
                type="number"
                step="0.001"
                value={avgCost}
                onChange={(e) => setAvgCost(e.target.value)}
                placeholder="可选，算浮盈"
                className={inputCls}
              />
            </div>
          </div>

          <div>
            <label htmlFor="ag-note" className={labelCls}>策略备注</label>
            <input
              id="ag-note"
              type="text"
              maxLength={200}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="如：底仓 3 成，跌破下沿暂停加仓"
              className={inputCls}
            />
          </div>

          {errorMsg && (
            <div className="rounded-control border border-danger/40 bg-danger-soft px-3 py-2 text-xs text-danger">
              {errorMsg}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-border pt-3">
            <button
              type="button"
              onClick={onClose}
              className="rounded-control border border-border-strong bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:bg-surface-2"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={saving}
              className="rounded-control bg-accent px-4 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-50"
            >
              {saving ? '保存中…' : isEdit ? '保存修改' : '确认加入'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
