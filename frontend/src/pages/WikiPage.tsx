import React, { useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { BookOpen, Search, X } from 'lucide-react';
import {
  CHAPTERS,
  GLOSSARY,
  MODULES,
  MODULE_HREFS,
  filterGlossary,
  moduleLabel,
  normalizeQuery,
  resolveSectionId,
  resolveTermId,
} from '@/data/wikiData';

interface TableProps {
  readonly headers: readonly string[];
  readonly rows: readonly (readonly React.ReactNode[])[];
}

function WikiTable({ headers, rows }: TableProps) {
  return (
    <div className="my-3 overflow-x-auto rounded-control border border-border">
      <table className="w-full border-collapse text-left text-[13px]">
        <thead>
          <tr className="border-b border-border bg-surface-2">
            {headers.map((head) => (
              <th key={head} className="px-3 py-2 text-[11px] font-semibold uppercase tracking-wide text-ink-3 whitespace-nowrap">
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-border bg-surface">
          {rows.map((row, rIdx) => (
            <tr key={rIdx} className="hover:bg-surface-2/60">
              {row.map((cell, cIdx) => (
                <td key={cIdx} className="px-3 py-2 align-top text-ink-2 leading-relaxed">
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

interface FormulaProps {
  readonly title: string;
  readonly code: string;
  readonly note?: string;
}

function WikiFormula({ title, code, note }: FormulaProps) {
  return (
    <div className="my-3 rounded-control border border-border bg-surface-2/70 px-3.5 py-2.5">
      <div className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-accent">{title}</div>
      <code className="block overflow-x-auto whitespace-pre-wrap font-mono text-[12.5px] font-medium text-ink">
        {code}
      </code>
      {note ? <p className="mt-1.5 text-xs text-ink-3 leading-relaxed">{note}</p> : null}
    </div>
  );
}

interface ChapterHeadProps {
  readonly sec: string;
  readonly eyebrow: string;
  readonly title: string;
  readonly lead?: string;
}

function ChapterHead({ sec, eyebrow, title, lead }: ChapterHeadProps) {
  return (
    <header className="mb-4 border-b border-border pb-3.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="font-mono text-[11px] font-semibold uppercase tracking-wider text-accent">{eyebrow}</p>
        <a
          className="rounded-control border border-border bg-surface-2 px-2 py-0.5 text-[11px] text-ink-2 hover:border-accent hover:text-accent"
          href={`#/wiki?section=${sec}`}
        >
          本章固定链接
        </a>
      </div>
      <h2 className="mt-1 text-base font-semibold text-ink">{title}</h2>
      {lead ? <p className="mt-1 text-[13px] text-ink-2 leading-relaxed">{lead}</p> : null}
    </header>
  );
}

function SvgGridDiagram() {
  return (
    <svg className="wiki-svg" viewBox="0 0 800 330" role="img" aria-labelledby="wiki-svg-grid-title wiki-svg-grid-desc">
      <title id="wiki-svg-grid-title">等比网格档位与止损示意图</title>
      <desc id="wiki-svg-grid-desc">价格区间内按等比间距排列档位，价格下跌逐档买入、上涨逐档卖出，跌破下轨后按止损价清仓。</desc>
      <rect className="wiki-svg-frame" x="18" y="18" width="764" height="294" rx="12" />
      <text className="wiki-svg-axis" x="736" y="42" textAnchor="end">价格</text>
      <line className="wiki-svg-axis-line" x1="78" y1="272" x2="748" y2="272" />
      <line className="wiki-svg-axis-line" x1="78" y1="56" x2="78" y2="272" />
      <text className="wiki-svg-label" x="88" y="74">upper</text>
      <line className="wiki-svg-level wiki-svg-level-upper" x1="150" y1="86" x2="700" y2="86" />
      <text className="wiki-svg-label" x="88" y="246">lower</text>
      <line className="wiki-svg-level wiki-svg-level-lower" x1="150" y1="238" x2="700" y2="238" />
      <line className="wiki-svg-level" x1="150" y1="186" x2="700" y2="186" />
      <line className="wiki-svg-level" x1="150" y1="152" x2="700" y2="152" />
      <line className="wiki-svg-level" x1="150" y1="126" x2="700" y2="126" />
      <line className="wiki-svg-level" x1="150" y1="104" x2="700" y2="104" />
      <line className="wiki-svg-level" x1="150" y1="212" x2="700" y2="212" />
      <line className="wiki-svg-anchor" x1="150" y1="186" x2="700" y2="186" />
      <text className="wiki-svg-label" x="708" y="190">anchor</text>
      <text className="wiki-svg-caption" x="150" y="270">gap = k × ATR14%（等比档位）</text>
      <path className="wiki-svg-arrow" d="M540 132 L540 166" markerEnd="url(#wiki-arrow-down)" />
      <path className="wiki-svg-arrow" d="M560 178 L560 144" markerEnd="url(#wiki-arrow-up)" />
      <text className="wiki-svg-caption" x="580" y="156">价格下跌 → 逐档买入；上涨 → 逐档卖出</text>
      <line className="wiki-svg-stop" x1="150" y1="294" x2="700" y2="294" />
      <text className="wiki-svg-label wiki-svg-stop-label" x="150" y="316">stop = lower × (1 − stop_loss%)，跌破后清仓并停止新交易</text>
      <text className="wiki-svg-caption" x="150" y="222">最高档不买入；每格股数按预算向下取整到整手</text>
      <defs>
        <marker id="wiki-arrow-down" viewBox="0 0 10 10" refX="5" refY="9" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0,0 L10,0 L5,10 z" fill="currentColor" />
        </marker>
        <marker id="wiki-arrow-up" viewBox="0 0 10 10" refX="5" refY="1" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0,10 L10,10 L5,0 z" fill="currentColor" />
        </marker>
      </defs>
    </svg>
  );
}

function SvgBandDiagram() {
  return (
    <svg className="wiki-svg" viewBox="0 0 800 330" role="img" aria-labelledby="wiki-svg-band-title wiki-svg-band-desc">
      <title id="wiki-svg-band-title">250 日分位箱体与布林/肯特纳挤压示意图</title>
      <desc id="wiki-svg-band-desc">近 250 日 P20/P50/P80 构成箱体，布林带落入肯特纳通道时形成 TTM Squeeze，带宽百分位低位表示波动压缩。</desc>
      <rect className="wiki-svg-frame" x="18" y="18" width="764" height="294" rx="12" />
      <text className="wiki-svg-axis" x="736" y="42" textAnchor="end">价格</text>
      <line className="wiki-svg-axis-line" x1="78" y1="282" x2="748" y2="282" />
      <line className="wiki-svg-axis-line" x1="78" y1="56" x2="78" y2="282" />
      <line className="wiki-svg-band-line" x1="100" y1="118" x2="720" y2="118" />
      <line className="wiki-svg-band-line" x1="100" y1="170" x2="720" y2="170" />
      <line className="wiki-svg-band-line" x1="100" y1="222" x2="720" y2="222" />
      <text className="wiki-svg-label" x="728" y="122">P80</text>
      <text className="wiki-svg-label" x="728" y="174">P50</text>
      <text className="wiki-svg-label" x="728" y="226">P20</text>
      <rect className="wiki-svg-squeeze" x="410" y="112" width="190" height="118" rx="8" />
      <text className="wiki-svg-caption" x="420" y="132">TTM Squeeze：BOLL 在 Keltner 内</text>
      <polyline
        className="wiki-svg-price"
        points="100,242 140,232 180,238 220,214 260,220 300,190 340,200 380,176 420,184 460,162 500,174 540,150 580,160 620,138 660,148 700,126 740,134"
      />
      <polyline
        className="wiki-svg-boll"
        points="100,208 140,202 180,206 220,192 260,198 300,178 340,184 380,168 420,174 460,156 500,164 540,146 580,152 620,136 660,142 700,126 740,130"
      />
      <polyline
        className="wiki-svg-keltner"
        points="100,256 140,248 180,252 220,230 260,236 300,206 340,214 380,190 420,198 460,174 500,186 540,160 580,170 620,146 660,156 700,132 740,140"
      />
      <text className="wiki-svg-caption" x="100" y="304">箱体：近 250 日 P15/P85 ± 0.5ATR；squeeze：带宽百分位 ≤10% 或 TTM Squeeze</text>
      <text className="wiki-svg-caption" x="420" y="246">波动压缩 ≠ 方向；突破方向仍需规则确认</text>
    </svg>
  );
}

function SvgWalkforwardDiagram() {
  return (
    <svg className="wiki-svg" viewBox="0 0 900 270" role="img" aria-labelledby="wiki-svg-walk-title wiki-svg-walk-desc">
      <title id="wiki-svg-walk-title">滚动样本内/样本外与 63 日盲测时间轴</title>
      <desc id="wiki-svg-walk-desc">多个滚动窗口分别用样本内选参、样本外验证，最后预留 63 个交易日做完全不参与选择的盲测。</desc>
      <rect className="wiki-svg-frame" x="18" y="18" width="864" height="234" rx="12" />
      <text className="wiki-svg-axis" x="864" y="44" textAnchor="end">交易日 →</text>
      <rect className="wiki-svg-is" x="70" y="82" width="104" height="58" rx="4" />
      <rect className="wiki-svg-oos" x="174" y="82" width="56" height="58" rx="4" />
      <rect className="wiki-svg-is" x="250" y="82" width="104" height="58" rx="4" />
      <rect className="wiki-svg-oos" x="354" y="82" width="56" height="58" rx="4" />
      <rect className="wiki-svg-is" x="430" y="82" width="104" height="58" rx="4" />
      <rect className="wiki-svg-oos" x="534" y="82" width="56" height="58" rx="4" />
      <rect className="wiki-svg-is" x="610" y="82" width="104" height="58" rx="4" />
      <rect className="wiki-svg-oos" x="714" y="82" width="56" height="58" rx="4" />
      <rect className="wiki-svg-blind" x="790" y="82" width="76" height="58" rx="4" />
      <text className="wiki-svg-label" x="122" y="116" textAnchor="middle">IS</text>
      <text className="wiki-svg-label" x="302" y="116" textAnchor="middle">IS</text>
      <text className="wiki-svg-label" x="482" y="116" textAnchor="middle">IS</text>
      <text className="wiki-svg-label" x="662" y="116" textAnchor="middle">IS</text>
      <text className="wiki-svg-label" x="202" y="116" textAnchor="middle">OOS</text>
      <text className="wiki-svg-label" x="382" y="116" textAnchor="middle">OOS</text>
      <text className="wiki-svg-label" x="562" y="116" textAnchor="middle">OOS</text>
      <text className="wiki-svg-label" x="742" y="116" textAnchor="middle">OOS</text>
      <text className="wiki-svg-label" x="828" y="108" textAnchor="middle">63 日</text>
      <text className="wiki-svg-label" x="828" y="126" textAnchor="middle">盲测</text>
      <text className="wiki-svg-caption" x="70" y="174">IS：选 k × 止损、TPE 搜索、plateau_score 排序</text>
      <text className="wiki-svg-caption" x="70" y="198">OOS：用 IS 锁定参数直接验证，不重新调参</text>
      <text className="wiki-svg-caption" x="70" y="222">盲测：最后 63 个交易日完全不参与选择，最接近实盘预期</text>
      <path className="wiki-svg-arrow" d="M70 152 L200 152" markerEnd="url(#wiki-walk-arrow)" />
      <path className="wiki-svg-arrow" d="M250 152 L380 152" markerEnd="url(#wiki-walk-arrow)" />
      <path className="wiki-svg-arrow" d="M430 152 L560 152" markerEnd="url(#wiki-walk-arrow)" />
      <path className="wiki-svg-arrow" d="M610 152 L760 152" markerEnd="url(#wiki-walk-arrow)" />
      <defs>
        <marker id="wiki-walk-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">
          <path d="M0,0 L10,5 L0,10 z" fill="currentColor" />
        </marker>
      </defs>
    </svg>
  );
}

export function WikiPage() {
  const [searchParams] = useSearchParams();
  const [query, setQuery] = useState('');
  const [activeModule, setActiveModule] = useState('all');
  const [targetSection, setTargetSection] = useState<string | null>(null);
  const [targetTerm, setTargetTerm] = useState<string | null>(null);
  const rootRef = useRef<HTMLDivElement>(null);

  const rawTerm = searchParams.get('term');
  const rawSection = searchParams.get('section');

  useEffect(() => {
    const resolvedTerm = resolveTermId(rawTerm);
    const resolvedSec = resolvedTerm ? 'sec-6' : resolveSectionId(rawSection);
    setTargetTerm(resolvedTerm);
    setTargetSection(resolvedSec);

    if (resolvedTerm) {
      setQuery('');
      setActiveModule('all');
    }

    const scrollTargetId = resolvedTerm ? `term-${resolvedTerm}` : resolvedSec;
    if (!scrollTargetId) return;

    const timer = window.setTimeout(() => {
      const el = document.getElementById(scrollTargetId);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        if (typeof (el as HTMLElement).focus === 'function') {
          try {
            (el as HTMLElement).focus({ preventScroll: true });
          } catch {
            // ignore
          }
        }
      }
    }, 30);
    return () => window.clearTimeout(timer);
  }, [rawTerm, rawSection]);

  const filteredGlossary = useMemo(
    () => filterGlossary(query, activeModule, GLOSSARY),
    [query, activeModule],
  );

  const normalizedKey = normalizeQuery(query);
  const statusText =
    `显示 ${filteredGlossary.length} / ${GLOSSARY.length} 条 · 模块：${moduleLabel(activeModule)}` +
    (normalizedKey ? ` · 关键词「${query.trim()}」` : '');

  const chapterCardCls = (sec: string) =>
    `wiki-chapter rounded-card border bg-surface p-5 shadow-card transition-shadow ${
      targetSection === sec ? 'is-target border-accent' : 'border-border'
    }`;

  return (
    <div ref={rootRef} className="wiki-page space-y-5">
      {/* Hero */}
      <section className="wiki-hero rounded-card border border-border bg-surface p-5 shadow-card">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
          <div className="wiki-hero-main space-y-2.5 max-w-3xl">
            <div className="flex items-center gap-2 text-xs font-medium text-accent">
              <BookOpen className="h-4 w-4" aria-hidden="true" />
              <span className="wiki-eyebrow font-mono uppercase tracking-wider">FinHub · 独立知识页</span>
            </div>
            <h1 className="text-xl font-bold tracking-tight text-ink">网格百科</h1>
            <p className="wiki-lead text-[13.5px] leading-relaxed text-ink-2">
              按实盘决策顺序，把网格交易与全站页面涉及的维度、指标、方法、精确公式、专有名词与英文缩写讲清楚。只解释口径，不触发计算，不构成投资建议。
            </p>
            <div className="wiki-hero-actions flex flex-wrap gap-2 pt-1">
              <a
                className="inline-flex items-center rounded-control bg-accent px-3 py-1.5 text-xs font-medium text-white hover:bg-accent-hover"
                href="#/screener"
              >
                从筛选开始
              </a>
              <a
                className="inline-flex items-center rounded-control border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-ink hover:border-border-strong"
                href="#/wiki?section=sec-6"
              >
                查名词总表
              </a>
              <a
                className="inline-flex items-center rounded-control border border-border bg-surface-2 px-3 py-1.5 text-xs font-medium text-ink hover:border-border-strong"
                href="#/grid"
              >
                打开网格工作台
              </a>
            </div>
          </div>

          <div
            className="wiki-hero-stats grid grid-cols-3 gap-2.5 shrink-0 sm:w-auto"
            aria-label="百科内容规模"
          >
            <div className="rounded-control border border-border bg-surface-2 px-3.5 py-2.5 text-center">
              <div className="font-mono text-lg font-bold text-ink"><b>6</b></div>
              <div className="text-[11px] text-ink-3">章</div>
            </div>
            <div className="rounded-control border border-border bg-surface-2 px-3.5 py-2.5 text-center">
              <div className="font-mono text-lg font-bold text-ink"><b>3</b></div>
              <div className="text-[11px] text-ink-3">幅 SVG</div>
            </div>
            <div className="rounded-control border border-border bg-surface-2 px-3.5 py-2.5 text-center">
              <div className="font-mono text-lg font-bold text-ink"><b>{GLOSSARY.length}</b></div>
              <div className="text-[11px] text-ink-3">个词条</div>
            </div>
          </div>
        </div>
      </section>

      {/* Main layout: Sticky TOC + Content */}
      <div className="wiki-layout grid grid-cols-1 gap-5 lg:grid-cols-[248px_minmax(0,1fr)] lg:items-start">
        <nav
          className="wiki-toc rounded-card border border-border bg-surface p-3.5 shadow-card lg:sticky lg:top-16"
          aria-label="百科目录"
        >
          <span className="wiki-toc-title mb-2 block px-2 font-mono text-[11px] font-semibold uppercase tracking-wider text-ink-3">
            目录
          </span>
          <div className="flex flex-col gap-1">
            {CHAPTERS.map((item) => {
              const isCurrent = targetSection === item.sec;
              return (
                <a
                  key={item.sec}
                  href={`#/wiki?section=${item.sec}`}
                  data-wiki-section-link={item.sec}
                  className={`flex items-center gap-2 rounded-control px-2.5 py-1.5 text-xs transition-colors ${
                    isCurrent
                      ? 'bg-accent-soft text-accent font-semibold'
                      : 'text-ink-2 hover:bg-surface-2 hover:text-ink'
                  }`}
                >
                  <b className="shrink-0 rounded bg-surface-2 px-1.5 py-0.5 font-mono text-[10px] text-ink-3">
                    {item.short}
                  </b>
                  <span className="truncate">{item.label}</span>
                </a>
              );
            })}
          </div>
        </nav>

        <div className="wiki-content space-y-5 text-[13.5px] leading-relaxed text-ink-2">
          {/* Chapter 1 */}
          <section
            className={chapterCardCls('sec-1')}
            id="sec-1"
            data-wiki-section="sec-1"
            aria-label="第一章：网格交易本质与前置前提"
          >
            <ChapterHead
              sec="sec-1"
              eyebrow="第一章"
              title="网格交易本质与前置前提"
              lead="先回答「为什么可能赚钱、什么时候会亏、下单前必须确认什么」，再进入任何指标与参数。"
            />
            <div className="wiki-body space-y-3">
              <div className="rounded-control border border-accent-line bg-accent-soft/60 px-3.5 py-2.5 text-[13px] text-ink">
                <strong>一句话：</strong>网格赚的是区间内反复穿越的价差，扣掉双边成本后的剩余；它不预测方向，也不保证回归。
              </div>
              <h3 className="pt-2 text-sm font-semibold text-ink">1.1 收益从哪里来</h3>
              <p>价格每从上一档跌到下一档，买入一格；反弹回上一档，卖出该格。单格毛利是名义价差，净利还要扣除佣金、印花税、过户费与滑点。</p>
              <WikiFormula
                title="单格净收益（近似）"
                code="单格净收益 ≈ (卖出价 − 买入价) − 买入佣金 − 卖出佣金 − 卖出印花税 − 双边过户费 − 滑点"
                note="实际撮合按每笔成交额分别计费；最低佣金 min_fee 在小额单上会显著放大成本。"
              />
              <WikiFormula
                title="成本覆盖率（筛选硬条件）"
                code="cost_cover = step_pct / round_trip_cost_pct；要求 ≥ 2"
                note="step_pct 是格距百分比，round_trip_cost_pct 是单格往返成本率。"
              />
              <WikiFormula
                title="长期收益的直觉分解"
                code="年化收益 ≈ 有效穿越次数 × 单格净收益率 × 平均资金利用率 − 破网/踏空损失"
                note="这是解释框架，不是收益承诺；穿越次数与资金利用率会随行情和参数变化。"
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">1.2 三类主要失败模式</h3>
              <WikiTable
                headers={['失败模式', '发生条件', '结果', '对应防线']}
                rows={[
                  ['单边下跌', '价格跌破下轨并持续下行', '不断补仓、现金耗尽或触发止损', '破网止损、仓位上限、区间下轨'],
                  ['单边上涨', '价格突破上轨后继续上涨', '提前卖光、踏空后续涨幅', '保留底仓、上轨不追、接受机会成本'],
                  ['窄幅震荡', '波动不足以覆盖双边成本', '频繁成交但净收益为负', '成本覆盖率 ≥2、波动率下限、格距下限'],
                ]}
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">1.3 下单前的四项前提</h3>
              <ol className="wiki-list list-decimal space-y-1.5 pl-5">
                <li><strong>可交易</strong>：流动性充足、非 ST/退市整理、非货币现金类 ETF、可转债未触发强赎。</li>
                <li><strong>可回归</strong>：ADF 拒绝单位根、Hurst &lt; 0.45、OU 半衰期落在 3~20 日（ETF/可转债另设区间）。</li>
                <li><strong>可覆盖成本</strong>：单格价差 / 双边成本 ≥ 2；否则再高的胜率也会被费用吃掉。</li>
                <li><strong>可承受回撤</strong>：明确止损、仓位与最大可投入资金；网格不是无风险套利。</li>
              </ol>

              <h3 className="pt-2 text-sm font-semibold text-ink">1.4 全站决策顺序</h3>
              <div className="wiki-flow grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7" role="list" aria-label="实盘决策顺序">
                {['筛选标的', '定区间与格距', '5 分钟回测', '参数高原/TPE', '组合分散', '主力追踪', '运维与数据新鲜度'].map(
                  (label, index) => (
                    <div
                      key={label}
                      className="flex items-center gap-2 rounded-control border border-border bg-surface-2 px-2.5 py-2 text-xs text-ink"
                      role="listitem"
                    >
                      <span className="inline-flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-accent text-[11px] font-mono font-bold text-white">
                        {index + 1}
                      </span>
                      <span className="truncate font-medium">{label}</span>
                    </div>
                  ),
                )}
              </div>
              <p className="wiki-note text-xs text-ink-3">
                对应页面：筛选 <a className="text-accent underline" href="#/screener">#/screener</a> → 网格{' '}
                <a className="text-accent underline" href="#/grid">#/grid</a> → 组合{' '}
                <a className="text-accent underline" href="#/overlap">#/overlap</a> / 追踪{' '}
                <a className="text-accent underline" href="#/track">#/track</a> → 运维{' '}
                <a className="text-accent underline" href="#/ops">#/ops</a>。本页只解释，不触发任何计算。
              </p>
            </div>
          </section>

          {/* Chapter 2 */}
          <section
            className={chapterCardCls('sec-2')}
            id="sec-2"
            data-wiki-section="sec-2"
            aria-label="第二章：标的筛选维度、硬过滤、指标与打分公式（#/screener，含 A 股/ETF 四维 + 可转债五维 + 242 年化基准）"
          >
            <ChapterHead
              sec="sec-2"
              eyebrow="第二章 · #/screener"
              title="标的筛选：维度、硬过滤、指标与打分公式"
              lead="筛选页先把「不能做」的标的剔除，再在同资产池内做百分位打分；分数是相对排名，不是收益预测。"
            />
            <div className="wiki-body space-y-3">
              <h3 className="pt-1 text-sm font-semibold text-ink">2.1 四类资产与打分维度</h3>
              <WikiTable
                headers={['资产', '打分维度与权重', '等级阈值']}
                rows={[
                  ['A 股 / 场内 ETF / 美股 ETF', '均值回归 35% · 波动性 25% · 区间稳定性 20% · 流动性 20%', 'A ≥72，B ≥55，其余 C'],
                  ['可转债（CB）', '条款 30% · 波动性 25% · 安全性 20% · 流动性 15% · 正股震荡 10%', 'A ≥72，B ≥55，其余 C'],
                ]}
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">2.2 硬过滤（一票否决）</h3>
              <WikiTable
                headers={['资产', '关键硬过滤']}
                rows={[
                  ['A 股', '非 ST/退市整理；上市 ≥730 天；历史 ≥500 日；20 日均成交额 ≥5000 万；年化波动 ≥10%；OU 半衰期 3~20 日且回归系数 b<0；涨跌停占比 ≤2%；停牌占比 ≤1%；成本覆盖率 ≥2。'],
                  ['场内 ETF', '非货币/现金/短融；上市 ≥365 天；历史 ≥400 日；20 日均成交额 ≥1 亿；年化波动 ≥6%；半衰期 3~30 日；成本覆盖率 ≥2。'],
                  ['美股 ETF', '上市 ≥365 天；历史 ≥400 日；20 日均成交额 ≥500 万美元；年化波动 ≥6%；半衰期 3~30 日；成本覆盖率 ≥2。'],
                  ['可转债', '价格 95~125 元；转股溢价率 ≤30%；纯债溢价率 ≤30%；发行规模 2~20 亿；20 日均成交额 ≥1000 万；剩余期限 ≥1.5 年；评级 ≥AA-；强赎进度 <10/15 且未触发；YTM >−3%；成本覆盖率 ≥2。'],
                ]}
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">2.3 指标与精确公式</h3>
              <WikiFormula
                title="年化波动率 vol_ann（242 日基准）"
                code="vol_ann_pct = std(log(close_t / close_{t−1}), ddof=1) × √242 × 100"
                note="窗口 250 日；至少 30 个收盘价、20 个收益，否则返回 null。筛选页 vol_ann 为小数比例，API/CSV 出口转百分数。"
              />
              <WikiFormula
                title="Wilder ATR(14)%"
                code="TR_t = max(high_t−low_t, |high_t−close_{t−1}|, |low_t−close_{t−1}|)；ATR_t = (ATR_{t−1}×13 + TR_t)/14；atr_pct = ATR / close × 100"
                note="种子为前 14 个 TR 的简单平均；TR 含跳空缺口。"
              />
              <WikiFormula
                title="ADF τ 与近似 p 值"
                code="Δy_t = a + b·y_{t−1} + Σ c_i·Δy_{t−i} + ε；τ = b / se(b)"
                note="按 AIC 选 0~5 阶滞后；页面把 τ 分段线性插值为近似 p 值，标注「近似」。"
              />
              <WikiFormula
                title="Hurst 指数"
                code="τ(lag)=std(lnP[lag:]−lnP[:−lag])；raw = slope(ln τ, ln lag)；H = 0.5 + (raw − mean_rw)"
                note="用固定种子模拟随机游走做偏差校正；≈0.5 随机游走，<0.45 反持续，>0.55 趋势。"
              />
              <WikiFormula
                title="OU 半衰期"
                code="Δy_t = a + b·y_{t−1}；θ = −b；half_life = ln2 / θ"
                note="b ≥ 0 视为无回归；筛选要求半衰期在资产对应区间内。"
              />
              <WikiFormula
                title="ADX（Wilder DMI）"
                code="DX = 100×|+DI − −DI| / (+DI + −DI)；ADX = Wilder(DX, 14)"
                note="ADX 越低越震荡；≥25 视为趋势偏强，网格易被套。"
              />
              <WikiFormula
                title="250 日分位箱体与穿越"
                code="P20/P50/P80 = percentile(close₂₅₀, [20,50,80])；ch_width=(P80−P20)/P50；crossings=价格穿越 P50 的次数"
                note="P20/P80 用于筛选建议区间；crossings 越多说明震荡越充分。"
              />
              <WikiFormula
                title="年化趋势斜率"
                code="slope = polyfit(t, ln(close₂₅₀), 1)[0]；slope_ann = slope × 242"
                note="|slope_ann| 越大趋势越强；筛选稳定性打分会对大斜率扣分。"
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">2.4 打分公式：池内百分位 + 加权</h3>
              <WikiFormula
                title="池内百分位 rank"
                code="并列取平均序位：rank = (i + j) / 2 / (n − 1)；缺失值记 0.5"
                note="只用「通过硬过滤」的标的建池，避免被大量不可交易标的稀释。"
              />
              <WikiFormula
                title="总分 score"
                code="score = 100 × Σ(w_i × s_i) / Σw_i；s_i 先 clamp(0, 1)"
                note="A 股/ETF 的 w=(0.35,0.25,0.20,0.20)；可转债 w=(0.30,0.25,0.20,0.15,0.10)。A 级 ≥72，B 级 ≥55。"
              />
              <div className="rounded-control border border-accent-line bg-accent-soft/60 px-3.5 py-2.5 text-[13px] text-ink">
                <strong>242 vs 243：</strong>筛选页的 <code className="rounded bg-surface px-1 py-0.5 text-xs">vol_ann</code> 用 √242（对数收益）；网格间距的历史口径{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">sigma_annual_pct</code> 用 √243（简单收益），两者不可互换。见第六章{' '}
                <a className="text-accent underline" href="#/wiki?term=year-242">242</a> /{' '}
                <a className="text-accent underline" href="#/wiki?term=year-243">243</a>。
              </div>
            </div>
          </section>

          {/* Chapter 3 */}
          <section
            className={chapterCardCls('sec-3')}
            id="sec-3"
            data-wiki-section="sec-3"
            aria-label="第三章：网格构建、三大区间算法、等比档位、费用（含 min_fee 差异注记）与诊断指标（BOLL/Keltner/TTM Squeeze/vol_of_vol + 242 vs 243 口径注记）"
          >
            <ChapterHead
              sec="sec-3"
              eyebrow="第三章 · #/grid"
              title="网格构建：三大区间算法、等比档位、费用与诊断指标"
              lead="网格页把「区间、格距、档位、每格股数、止损」变成可执行方案；所有档位在回测窗口开始前固定，不随行情重锚。"
            />
            <div className="wiki-body space-y-3">
              <h3 className="pt-1 text-sm font-semibold text-ink">3.1 三幅原理图之一：等比档位与止损</h3>
              <SvgGridDiagram />

              <h3 className="pt-2 text-sm font-semibold text-ink">3.2 三大自动区间算法</h3>
              <WikiTable
                headers={['模式', '下轨 lower', '上轨 upper', '适用']}
                rows={[
                  [<code>pct_250</code>, 'max(P15 − 0.5×ATR, P15×0.90)', 'P85 + 0.5×ATR', '默认推荐；抗单日插针，贴合近 1 年核心震荡'],
                  [<code>median_atr</code>, 'max(median60 − 3×ATR, median60×0.70)', 'median60 + 3×ATR', '波动率自适应；区间随当前波动扩张/收缩'],
                  [<code>60d_hl</code>, 'range_low × 1.02', 'range_high × 0.98', '传统 60 日高低点；对趋势与插针最敏感'],
                ]}
              />
              <p>
                三种模式都遵循：区间宽度 <code className="rounded bg-surface-2 px-1 py-0.5 text-xs">upper/lower − 1 &lt; 15%</code>{' '}
                时退回中轴 ±8%；锚定价高于上轨时上轨外扩 4%，低于下轨时下轨外扩 4%；手动上下限可覆盖自动结果。
              </p>
              <WikiFormula
                title="等比档位"
                code="level_{n+1} = level_n × (1 + gap)；levels = [lower, ..., upper]"
                note="最高档不买入；按 tick_size 取整；档位数不足 2 时拒绝建格。"
              />
              <WikiFormula
                title="格距 gap"
                code="gap_target = k × ATR14%；min_gap = spread + 2×slippage + round_trip_cost + 0.15%；gap = min(max(gap_target, min_gap), max_gap_pct)"
                note="max_gap_pct 默认 8%；资金不足一手时按最多可买档位数反推更大间距，并标记 capital_constrained。"
              />
              <WikiFormula
                title="每格股数 / 张数"
                code="shares = floor(每格预算 / (anchor × (1 + fee_pct)) / lot) × lot"
                note="股票/ETF lot=100 股，可转债 lot=10 张；每格预算 = 可用资金 / 可买档位数；不足一手时标记 lot_affordable=false。"
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">3.3 费用：佣金、印花税、过户费与 min_fee 差异</h3>
              <WikiTable
                headers={['费用', '公式 / 口径', '注意']}
                rows={[
                  ['佣金', 'commission = max(amount × fee_pct / 100, min_fee)', '单边计；最低佣金常见 5 元'],
                  ['印花税', '卖出 amount × 0.0005', '仅 A 股股票；ETF/可转债为 0'],
                  ['过户费', '每边 amount × 0.001%', '买卖各一次；ETF/可转债为 0'],
                  ['滑点', '买入 ×(1+slip)，卖出 ×(1−slip)', '同时进入 min_gap 成本门槛'],
                  ['往返成本', '(买入佣金 + 卖出佣金 + 印花税 + 每边过户费×2) / amount × 100', '成本覆盖率的分母'],
                ]}
              />
              <div className="rounded-control border border-warn/40 bg-warn-soft px-3.5 py-2.5 text-[13px] text-ink">
                <strong>min_fee 差异注记：</strong>最低佣金按「每笔成交」收取。小资金、少格数或单格金额很小时，
                <code className="rounded bg-surface px-1 py-0.5 text-xs">max(amount×fee_pct, min_fee)</code>{' '}
                会让实际费率远高于名义万 2.5。评估成本覆盖率必须用<strong>每格成交金额</strong>，不能只看账户总资金；否则回测/实盘会出现「参数很漂亮、落地不赚钱」。
              </div>

              <h3 className="pt-2 text-sm font-semibold text-ink">3.4 诊断指标：BOLL、Keltner、TTM Squeeze、vol_of_vol</h3>
              <SvgBandDiagram />
              <WikiFormula
                title="BOLL(20, 2)"
                code="mid = MA20；sd = pstdev(close₂₀)；upper = mid + 2sd；lower = mid − 2sd；bandwidth_pct = (upper−lower)/mid×100"
                note="带宽百分位 = 当前带宽在历史带宽序列中的分位；≤10% 记为 squeeze 条件之一。"
              />
              <WikiFormula
                title="Keltner 通道"
                code="EMA20 = 指数移动平均(close, 20)；upper = EMA20 + 2×ATR14；lower = EMA20 − 2×ATR14"
                note="与 BOLL 不同，Keltner 用 ATR 而非标准差定宽。"
              />
              <WikiFormula
                title="TTM Squeeze"
                code="squeeze_ttm = (BOLL.upper < Keltner.upper) AND (BOLL.lower > Keltner.lower)"
                note="布林带完全落入 Keltner 通道；另加 bandwidth_percentile ≤10% 的 squeeze 标记。"
              />
              <WikiFormula
                title="vol_of_vol"
                code="rolling_sigma_t = stdev(simple_ret_{t−19..t})；vol_of_vol_pct = stdev(rolling_sigma) × √243 × 100"
                note="滚动波动率自身的离散度；不足 2 个窗口记 0；用于识别波动率 regime 是否稳定。"
              />
              <div className="rounded-control border border-accent-line bg-accent-soft/60 px-3.5 py-2.5 text-[13px] text-ink">
                <strong>242 vs 243 口径注记：</strong>跨页面展示年化波动用 <code className="rounded bg-surface px-1 py-0.5 text-xs">√242</code>；网格间距{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">sigma_annual_pct</code> 与回测内置年化用{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">√243</code>；quantstats 默认{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">√252</code>。同一数字在不同页面可能因口径不同而略有差异，先看字段名与{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">metrics_engine</code>，不要直接横比。
              </div>
            </div>
          </section>

          {/* Chapter 4 */}
          <section
            className={chapterCardCls('sec-4')}
            id="sec-4"
            data-wiki-section="sec-4"
            aria-label="第四章：5 分钟回测规则（T+1/一字板/停牌）、绩效指标公式与无未来函数参数寻优（TPE/plateau_score/63 日盲测）"
          >
            <ChapterHead
              sec="sec-4"
              eyebrow="第四章 · #/grid（5 分钟回测）"
              title="5 分钟回测：交易规则、绩效公式与无未来函数寻优"
              lead="回测只读本地 5 分钟/日线缓存。建格只用窗口开始日之前的日线；样本内选参，样本外验证，最后 63 日盲测。"
            />
            <div className="wiki-body space-y-3">
              <h3 className="pt-1 text-sm font-semibold text-ink">4.1 撮合规则</h3>
              <WikiTable
                headers={['规则', '处理']}
                rows={[
                  ['T+1', '股票/ETF 当日买入不可当日卖出；按 trading_day 校验；可转债 T+0、10 张/手。'],
                  ['一字板', 'high == low 且相对前收达到 price_limit_pct 的 bar 不撮合；板块阈值自动推导，显式 0 关闭。'],
                  ['停牌/无成交', 'volume ≤ 0 的 bar 只记录权益，不撮合买卖；volume 缺失时保持旧行为。'],
                  ['现金约束', '买入不能透支；不足则跳过该格买单并计入 skipped_buys。'],
                  ['破网止损', 'stop_price = lower × (1 − stop_loss_pct/100)；触发后清仓并停止新交易。'],
                  ['费用', '佣金 + 卖出印花税 0.05% + 每边过户费 0.001%；ETF/可转债按标的规则置 0。'],
                ]}
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">4.2 绩效指标精确公式</h3>
              <WikiFormula
                title="年化收益 CAGR"
                code="CAGR = (final_equity / capital)^(243 / trading_days) − 1"
                note="内置口径 243；最终权益 ≤0 时返回 −100%；短窗口极端复利做溢出保护。"
              />
              <WikiFormula
                title="Sharpe"
                code="Sharpe = mean(r) / std(r, ddof=1) × √243"
                note="r 为日权益收益率；少于 2 个收益或 std=0 时记 0。"
              />
              <WikiFormula
                title="Sortino"
                code="Sortino = mean(r) / sqrt(mean(min(0, r)²)) × √243"
                note="只惩罚下行波动；下行偏差为 0 时记 0。"
              />
              <WikiFormula
                title="Calmar"
                code="Calmar = total_annual_pct / |max_drawdown_pct|"
                note="最大回撤为 0 时记 0；回撤越大，Calmar 越低。"
              />
              <WikiFormula
                title="最大回撤 MDD"
                code="MDD = max_t(1 − equity_t / peak_t)"
                note="按日权益曲线取最后一个权益点后计算。"
              />
              <WikiFormula
                title="盈亏比 PF / 胜率"
                code="PF = gross_profit / gross_loss；win_rate = win_count / realized_trades × 100%"
                note="无亏损交易时 PF 返回 null，不伪造无穷大。"
              />
              <WikiFormula
                title="暴露 exposure"
                code="exposure_pct = max_position_cost / capital × 100%"
                note="最大持仓成本相对初始资金；不是平均仓位。"
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">4.3 参数高原、TPE 与盲测</h3>
              <SvgWalkforwardDiagram />
              <WikiFormula
                title="滚动窗口"
                code="每段 = IS（选参）+ OOS（验证）；步长 = OOS 长度；最后预留 final_blind_days=63"
                note="IS 建格只用窗口开始日前的日线；OOS 不重新调参；盲测完全不参与任何选择。"
              />
              <WikiFormula
                title="plateau_score"
                code="越大越好：mean(metric) − stdev(metric)；回撤类指标：−(mean + stdev)"
                note="偏好跨窗口均值高且波动小的参数区域，而不是孤立尖峰。"
              />
              <WikiFormula
                title="TPE 搜索"
                code="startup_trials 次随机探索 → 用 l(x)/g(x) 密度比采样；n_trials 控制预算，seed 保证复现"
                note="缺 optuna 时自动退化为网格搜索；稀疏热力图只回测被采样组合，需要完整热力图请用穷举。"
              />
              <WikiFormula
                title="无未来函数"
                code="建格数据 = daily_before(t0)；锚定价 = t0 前最后收盘；OOS/盲测不回头调参"
                note="任何使用窗口内未来日线建格或选参都会高估收益，本系统通过 _daily_before / _rolling_windows 规避。"
              />
              <div className="rounded-control border border-accent-line bg-accent-soft/60 px-3.5 py-2.5 text-[13px] text-ink">
                <strong>指标口径：</strong>引擎内置年化 243；quantstats 默认 252。响应里的{' '}
                <code className="rounded bg-surface px-1 py-0.5 text-xs">summary.metrics_engine</code> 标记实际引擎，比较前先确认口径。
              </div>
            </div>
          </section>

          {/* Chapter 5 */}
          <section
            className={chapterCardCls('sec-5')}
            id="sec-5"
            data-wiki-section="sec-5"
            aria-label="第五章：组合分散（Σmin/C_w/Jaccard/小样本抑制）、主力追踪（L1/L2/稳健 z-score/MAD/四大主力）与系统运维（数据源链/429 退避/CSRF/SSRF）"
          >
            <ChapterHead
              sec="sec-5"
              eyebrow="第五章 · #/overlap / #/track / #/ops"
              title="组合分散、主力追踪与系统运维"
              lead="单票网格解决「怎么买」，组合与资金流解决「买什么、和谁一起买」，运维解决「数据是否可信、系统是否可用」。"
            />
            <div className="wiki-body space-y-3">
              <h3 className="pt-1 text-sm font-semibold text-ink">5.1 ETF 重叠：Σmin、C_w、Jaccard 与小样本抑制</h3>
              <WikiTable
                headers={['指标', '公式', '读法']}
                rows={[
                  ['Σmin 软重叠', 'Σmin = Σ_{i∈A∩B} min(w_A,i, w_B,i)', '逐股权重取小后求和；越高真实敞口越重合'],
                  ['数量覆盖率', 'cov(A→B) = |A∩B| / |A|', 'A 的多少只成分被 B 覆盖'],
                  ['权重覆盖率 C_w', 'C_w(A→B) = Σ_{i∈A∩B} w_A,i', 'A 的多少权重被 B 覆盖（反向同理）'],
                  ['Jaccard', 'Jaccard = |A∩B| / |A∪B|', '集合整体相似度；对只数敏感'],
                  ['小样本抑制', '交集或单边差集元素数 1~2 → 相关权重指标置 null，suppressed="small_n"', '防止从 1~2 只股票反推个体权重'],
                ]}
              />
              <p>
                计算前每只指数权重先归一化到合计 1；两个快照日期不一致时{' '}
                <code className="rounded bg-surface-2 px-1 py-0.5 text-xs">status=date_mismatch</code>，全部指标为 null，不跨日期硬算。
              </p>

              <h3 className="pt-2 text-sm font-semibold text-ink">5.2 主力追踪：L1/L2、稳健 z、MAD 与四大主力</h3>
              <WikiFormula
                title="稳健 z 分数"
                code="z = (x − median₆₀) / (1.4826 × MAD₆₀)；MAD = median(|x_i − median|)"
                note="窗口为 T 之前最近 60 个合格日；MAD=0 时 z=null，不触发信号。"
              />
              <WikiFormula
                title="L1（单只 ETF）"
                code="|z| ≥ 6 AND |r| ≥ P99 AND |ΔS × NAV_T| ≥ 10 亿元；r = ΔS / S_{T−1}"
                note="P99：合格日 ≥250 用历史 250 日；40~249 用冷启动 0.027；方向取 r 的符号。份额变化只反映一级市场申赎，不能识别投资者身份。"
              />
              <WikiFormula
                title="L2（指数组）"
                code="分支 A：同向 L1 只数 ≥2；分支 B：|z_group| ≥ 6 AND |F_group| > P99(|F_group|)"
                note="组合计 r_group = Σ ΔS_i × NAV_i / Σ(S_i,T−1 × NAV_i,T)；合格日 <60 记 insufficient_history。"
              />
              <WikiTable
                headers={['主力', '追踪对象', '关键阈值']}
                rows={[
                  ['国家队 / 中央汇金系', '上证50/沪深300/中证500/中证1000 核心宽基 ETF', 'L1/L2 脉冲放量申赎；大盘跌 ≥1% 时逆势净申购 ≥3 亿元'],
                  ['银行 / 险资 / 社保', '上证50/沪深300/中证A500 价值宽基', '排除国家队脉冲日后的常态稳健净申赎'],
                  ['机构席位 / 公募 / QFII', '科创50/创业板/中证500/中证1000 成长宽基 + 龙虎榜机构席位', '常态申赎 + 机构专用席位净买入'],
                  ['活跃游资', '龙虎榜游资营业部', '净买入、上榜活跃度与短线资金聚合方向'],
                ]}
              />

              <h3 className="pt-2 text-sm font-semibold text-ink">5.3 系统运维：数据源链、429 退避、CSRF、SSRF、WAL</h3>
              <WikiTable
                headers={['主题', '口径']}
                rows={[
                  ['数据源链', '腾讯 → fuyao → iFinD 自动降级；5 分钟 BaoStock → 东方财富 → 腾讯；网络/5xx/限流才切换，参数错误不重试。'],
                  ['429 / 5xx / 超时退避', '有 Retry-After：min(30, Retry-After) + 0~0.5s 抖动；否则 1/2/4/8s 指数退避，单次上限 30s，最多 5 次；400/403/404/409 不重试。'],
                  ['CSRF', '写接口校验 X-CSRF-Token + Origin；页面注入 token，8 小时有效；nginx 登录门禁与应用层校验缺一不可。'],
                  ['SSRF', 'Webhook 只允许 https；解析结果禁止回环、链路本地、私网、云元数据；请求体 webhook_url 被忽略。'],
                  ['WAL', 'SQLite journal_mode=WAL；synchronous=NORMAL；busy_timeout=5000；foreign_keys=ON；写进程单实例，Web 只读。'],
                  ['备份', '定时备份 SQLite，保留最近 FINHUB_BACKUP_KEEP 份（默认 7，生产 3）；文件缺失/旧库缺表时降级而不是整页失败。'],
                ]}
              />
              <p className="wiki-note text-xs text-ink-3">
                运维页还有「空库空态 vs 真实异常」的区分：筛选页看{' '}
                <code className="rounded bg-surface-2 px-1 py-0.5 text-xs">has_run</code>，主力追踪/重叠看{' '}
                <code className="rounded bg-surface-2 px-1 py-0.5 text-xs">has_sync</code>；空库不等于「没有标的/没有资金/没有重叠」。
              </p>
            </div>
          </section>

          {/* Chapter 6 */}
          <section
            className={chapterCardCls('sec-6')}
            id="sec-6"
            data-wiki-section="sec-6"
            aria-label="第六章：全站专有名词与缩写总表"
          >
            <ChapterHead
              sec="sec-6"
              eyebrow="第六章"
              title="全站专有名词与缩写总表"
              lead="支持关键词实时搜索与模块标签筛选；可用 #/wiki?term=[id] 直接定位词条。"
            />
            <div className="wiki-body space-y-4">
              <div className="wiki-glossary-toolbar space-y-3 rounded-control border border-border bg-surface-2/60 p-3.5">
                <div className="wiki-search-row flex flex-wrap items-end gap-2">
                  <label className="wiki-search-field flex-1 min-w-[220px]" htmlFor="wiki-search">
                    <span className="mb-1 block text-xs font-medium text-ink-2">搜索词条</span>
                    <div className="relative">
                      <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-3" />
                      <input
                        id="wiki-search"
                        name="wiki-search"
                        data-wiki-search
                        type="search"
                        value={query}
                        onChange={(e) => setQuery(e.target.value)}
                        autoComplete="off"
                        spellCheck={false}
                        placeholder="输入缩写、英文或中文，例如 ADF / 回撤 / Σmin"
                        aria-describedby="wiki-glossary-status"
                        className="w-full rounded-control border border-border bg-surface py-1.5 pl-8 pr-3 text-xs text-ink placeholder:text-ink-3 focus:border-accent focus:outline-none"
                      />
                    </div>
                  </label>
                  <button
                    type="button"
                    id="wiki-clear"
                    onClick={() => {
                      setQuery('');
                      setActiveModule('all');
                      setTargetTerm(null);
                    }}
                    className="wiki-clear inline-flex items-center gap-1 rounded-control border border-border bg-surface px-3 py-1.5 text-xs font-medium text-ink-2 hover:border-border-strong hover:text-ink"
                  >
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                    清除条件
                  </button>
                </div>

                <div
                  className="wiki-module-filters wiki-filter flex flex-wrap gap-1.5"
                  id="wiki-module-filters"
                  data-wiki-filter
                  role="group"
                  aria-label="按模块筛选"
                >
                  {MODULES.map((item) => {
                    const active = activeModule === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        data-wiki-module={item.id}
                        data-module={item.id}
                        aria-pressed={active}
                        onClick={() => setActiveModule(item.id)}
                        className={`wiki-module-chip rounded-full border px-2.5 py-1 text-xs transition-colors ${
                          active
                            ? 'is-active border-accent bg-accent text-white font-medium'
                            : 'border-border bg-surface text-ink-2 hover:border-border-strong hover:text-ink'
                        }`}
                      >
                        {item.label}
                      </button>
                    );
                  })}
                </div>

                <p className="wiki-glossary-status text-xs text-ink-3" id="wiki-glossary-status" role="status" aria-live="polite">
                  {statusText}
                </p>
              </div>

              <div className="wiki-glossary grid grid-cols-1 gap-3 md:grid-cols-2" id="wiki-glossary">
                {filteredGlossary.map((item) => {
                  const modList = item.modules || [item.module];
                  const aliases = (item.aliases || []).join(' / ');
                  const isTarget = targetTerm === item.id;
                  return (
                    <article
                      key={item.id}
                      id={`term-${item.id}`}
                      data-term={item.id}
                      data-modules={modList.join(' ')}
                      data-module={item.module}
                      tabIndex={-1}
                      aria-labelledby={`term-${item.id}-title`}
                      className={`wiki-term rounded-control border bg-surface p-3.5 transition-shadow focus:outline-none ${
                        isTarget ? 'is-target border-accent' : 'border-border'
                      }`}
                    >
                      <div className="wiki-term-head flex flex-wrap items-start justify-between gap-2">
                        <h3 id={`term-${item.id}-title`} className="text-sm font-semibold text-ink">
                          <span className="wiki-term-name">{item.term}</span>
                          {item.en ? (
                            <span className="wiki-term-en ml-1.5 font-mono text-xs font-normal text-ink-3">{item.en}</span>
                          ) : null}
                        </h3>
                        <div className="wiki-term-tags flex flex-wrap gap-1">
                          {modList.map((id) => (
                            <a
                              key={id}
                              href={MODULE_HREFS[id] || '#/wiki?section=sec-6'}
                              className="wiki-term-tag rounded bg-surface-2 px-1.5 py-0.5 text-[11px] font-medium text-ink-2 hover:bg-accent-soft hover:text-accent"
                            >
                              {moduleLabel(id)}
                            </a>
                          ))}
                        </div>
                      </div>
                      <p className="wiki-term-def mt-2 text-xs leading-relaxed text-ink-2">{item.definition}</p>
                      {item.formula ? (
                        <p className="wiki-term-formula mt-2 rounded bg-surface-2/80 px-2.5 py-1.5 text-[11.5px] text-ink">
                          <span className="mr-1.5 font-semibold text-accent">公式</span>
                          <code className="font-mono">{item.formula}</code>
                        </p>
                      ) : null}
                      {item.tip ? (
                        <p className="wiki-term-tip mt-1.5 rounded border border-warn/30 bg-warn-soft/60 px-2.5 py-1 text-[11.5px] leading-relaxed text-ink">
                          <span className="mr-1.5 font-semibold text-warn">实战提示</span>
                          {item.tip}
                        </p>
                      ) : null}
                      {aliases ? (
                        <p className="wiki-term-alias mt-1.5 text-[11px] text-ink-3">别名：{aliases}</p>
                      ) : null}
                      {item.source ? (
                        <p className="wiki-term-source mt-1 text-[11px] text-ink-3">
                          口径来源：<code className="font-mono text-ink-2">{item.source}</code>
                        </p>
                      ) : null}
                    </article>
                  );
                })}
              </div>

              <div
                className="wiki-empty rounded-control border border-dashed border-border p-8 text-center"
                id="wiki-empty"
                hidden={filteredGlossary.length > 0}
              >
                <h3 className="text-sm font-semibold text-ink">没有匹配的词条</h3>
                <p className="mt-1 text-xs text-ink-3">试试更短的关键词，或点「全部」清除模块筛选。</p>
              </div>
            </div>
          </section>

          <p className="wiki-footnote text-xs text-ink-3">
            本页为研究工具的知识说明，不构成投资建议。指标、公式与阈值以源码和{' '}
            <code className="font-mono">docs/technical/</code> 为准；页面若与源码不一致，以源码为准。
          </p>
        </div>
      </div>
    </div>
  );
}
