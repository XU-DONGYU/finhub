-- finhub SQLite schema (v1)
-- 约定：金额=元；比例=小数；API 展示百分比字段以 _pct 结尾且为百分数值。
PRAGMA journal_mode = WAL;
PRAGMA synchronous = NORMAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- ---------------------------------------------------------------- 标的
CREATE TABLE IF NOT EXISTS instrument (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    asset        TEXT NOT NULL CHECK (asset IN ('stock','etf','cb','us_etf','index')),
    code         TEXT NOT NULL,
    name         TEXT NOT NULL,
    exchange     TEXT,
    market       TEXT,
    listing_date TEXT,
    sector       TEXT,
    is_st        INTEGER NOT NULL DEFAULT 0,
    is_active    INTEGER NOT NULL DEFAULT 1,
    extra        TEXT,
    updated_at   TEXT NOT NULL,
    UNIQUE (asset, code)
);
CREATE INDEX IF NOT EXISTS idx_instrument_asset_name ON instrument(asset, name);
CREATE INDEX IF NOT EXISTS idx_instrument_code ON instrument(code);

-- ---------------------------------------------------------------- 日 K
CREATE TABLE IF NOT EXISTS bar_daily (
    instrument_id INTEGER NOT NULL REFERENCES instrument(id) ON DELETE CASCADE,
    date          TEXT NOT NULL,
    open          REAL,
    high          REAL,
    low           REAL,
    close         REAL,
    volume        REAL,
    amount        REAL,
    adjust        TEXT NOT NULL DEFAULT 'qfq' CHECK (adjust IN ('qfq','none','hfq')),
    source        TEXT NOT NULL,
    ingested_at   TEXT NOT NULL,
    PRIMARY KEY (instrument_id, date, adjust)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_bar_date ON bar_daily(date);
CREATE INDEX IF NOT EXISTS idx_bar_date_adj_cov
    ON bar_daily(date, adjust, instrument_id, close, volume, amount);

-- ---------------------------------------------------------------- 股票股本与参考市值（用于换算历史结束日市值）
CREATE TABLE IF NOT EXISTS stock_cap (
    instrument_id INTEGER PRIMARY KEY REFERENCES instrument(id) ON DELETE CASCADE,
    total_shares  REAL,
    total_mv      REAL,
    float_mv      REAL,
    ref_price     REAL,
    as_of         TEXT,
    source        TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

-- ---------------------------------------------------------------- 指标快照
CREATE TABLE IF NOT EXISTS metric (
    instrument_id  INTEGER PRIMARY KEY REFERENCES instrument(id) ON DELETE CASCADE,
    asset          TEXT NOT NULL,
    as_of          TEXT,
    start_date     TEXT,
    n_days         INTEGER,
    close          REAL,
    prev_close     REAL,
    change_pct     REAL,
    vol_ann        REAL,
    atr            REAL,
    atr_pct        REAL,
    amp20          REAL,
    adf_tau        REAL,
    adf_p          REAL,
    adf_p_resid    REAL,
    hurst          REAL,
    ar1_b          REAL,
    half_life      REAL,
    adx            REAL,
    p20            REAL,
    p50            REAL,
    p80            REAL,
    ch_width       REAL,
    crossings      INTEGER,
    slope_ann      REAL,
    avg_amount     REAL,
    amount_min20   REAL,
    turnover       REAL,
    limit_ratio    REAL,
    suspend_ratio  REAL,
    extra          TEXT,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_metric_asset ON metric(asset);
CREATE INDEX IF NOT EXISTS idx_metric_score_cols ON metric(asset, adf_p, hurst, half_life, vol_ann, avg_amount);

-- ---------------------------------------------------------------- 可转债条款
CREATE TABLE IF NOT EXISTS cb_profile (
    instrument_id      INTEGER PRIMARY KEY REFERENCES instrument(id) ON DELETE CASCADE,
    stock_code         TEXT,
    stock_name         TEXT,
    conv_price         REAL,
    conv_value         REAL,
    premium_rate       REAL,
    pure_bond_value    REAL,
    pure_bond_premium  REAL,
    double_low         REAL,
    redeem_trig_price  REAL,
    put_trig_price     REAL,
    maturity_price     REAL,
    remain_years       REAL,
    issue_scale        REAL,
    rating             TEXT,
    rating_rank        INTEGER,
    redeem_days        INTEGER,
    redeem_need        INTEGER,
    redeem_progress    REAL,
    redeem_triggered   INTEGER NOT NULL DEFAULT 0,
    redeem_note        TEXT,
    ytm                REAL,
    start_convert_date TEXT,
    expire_date        TEXT,
    coupon_json        TEXT,
    extra              TEXT,
    updated_at         TEXT NOT NULL
);

-- ---------------------------------------------------------------- 筛选运行与结果
CREATE TABLE IF NOT EXISTS screen_run (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    status       TEXT NOT NULL CHECK (status IN ('running','success','failed','skipped')),
    trigger      TEXT,
    message      TEXT,
    stats        TEXT,
    data_as_of   TEXT
);

CREATE TABLE IF NOT EXISTS screen_result (
    run_id        INTEGER NOT NULL REFERENCES screen_run(id) ON DELETE CASCADE,
    instrument_id INTEGER NOT NULL REFERENCES instrument(id) ON DELETE CASCADE,
    asset         TEXT NOT NULL,
    passed        INTEGER NOT NULL,
    score         REAL,
    grade         TEXT,
    fail_reasons  TEXT,
    reasons       TEXT,
    flags         TEXT,
    checks        TEXT,
    plan          TEXT,
    score_detail  TEXT,
    PRIMARY KEY (run_id, instrument_id)
);
CREATE INDEX IF NOT EXISTS idx_screen_result_page
    ON screen_result(run_id, asset, passed, score DESC, instrument_id);
CREATE INDEX IF NOT EXISTS idx_screen_result_asset
    ON screen_result(run_id, asset, instrument_id);

-- 当前激活的 run（读路径只看这里）
CREATE TABLE IF NOT EXISTS screen_state (
    asset      TEXT PRIMARY KEY,
    run_id     INTEGER NOT NULL REFERENCES screen_run(id),
    as_of      TEXT,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_screen_state_run ON screen_state(run_id);

-- ---------------------------------------------------------------- ETF / 指数
CREATE TABLE IF NOT EXISTS etf_profile (
    instrument_id      INTEGER PRIMARY KEY REFERENCES instrument(id) ON DELETE CASCADE,
    manager            TEXT,
    group_id           TEXT,
    exchange           TEXT,
    cross_market       INTEGER,
    cross_market_source TEXT,
    updated_at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_etf_profile_group ON etf_profile(group_id);

CREATE TABLE IF NOT EXISTS etf_share (
    instrument_id INTEGER NOT NULL REFERENCES instrument(id) ON DELETE CASCADE,
    day           TEXT NOT NULL,
    shares        INTEGER NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('prelim','final')),
    fetched_at    TEXT NOT NULL,
    PRIMARY KEY (instrument_id, day)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_etf_share_day ON etf_share(day, status);

CREATE TABLE IF NOT EXISTS etf_nav (
    instrument_id INTEGER NOT NULL REFERENCES instrument(id) ON DELETE CASCADE,
    day           TEXT NOT NULL,
    nav           REAL,
    close         REAL,
    source        TEXT,
    PRIMARY KEY (instrument_id, day)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS index_member (
    index_code TEXT NOT NULL,
    cons_date  TEXT NOT NULL,
    stock_code TEXT NOT NULL,
    name       TEXT,
    PRIMARY KEY (index_code, cons_date, stock_code)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_index_member_date ON index_member(cons_date);

CREATE TABLE IF NOT EXISTS index_weight (
    index_code  TEXT NOT NULL,
    weight_date TEXT NOT NULL,
    stock_code  TEXT NOT NULL,
    name        TEXT,
    industry    TEXT,
    weight      REAL NOT NULL,
    mv          REAL,
    PRIMARY KEY (index_code, weight_date, stock_code)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS index_close (
    index_code TEXT NOT NULL,
    day        TEXT NOT NULL,
    close      REAL NOT NULL,
    PRIMARY KEY (index_code, day)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS trade_calendar (
    day          TEXT PRIMARY KEY,
    calendar_ver TEXT NOT NULL
) WITHOUT ROWID;

-- 物化：ETF 申赎信号
CREATE TABLE IF NOT EXISTS etf_flow_signal (
    day        TEXT NOT NULL,
    level      TEXT NOT NULL CHECK (level IN ('L1','L2')),
    key        TEXT NOT NULL,
    group_id   TEXT,
    code       TEXT,
    direction  TEXT,
    payload    TEXT NOT NULL,
    PRIMARY KEY (day, level, key)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_flow_signal_day ON etf_flow_signal(day DESC);

-- 物化：ETF 当日明细（前端按日期查，避免每次重算）
CREATE TABLE IF NOT EXISTS etf_flow_day (
    day        TEXT NOT NULL,
    instrument_id INTEGER NOT NULL REFERENCES instrument(id) ON DELETE CASCADE,
    status     TEXT,
    s_t        INTEGER,
    s_prev     INTEGER,
    delta_s    INTEGER,
    r          REAL,
    nav        REAL,
    nav_source TEXT,
    amount_est REAL,
    z          REAL,
    r_p99      REAL,
    p99_basis  TEXT,
    qualified_days INTEGER,
    l1         INTEGER NOT NULL DEFAULT 0,
    group_l2   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, instrument_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_flow_day ON etf_flow_day(day DESC);

-- 物化：指数重叠
CREATE TABLE IF NOT EXISTS overlap_pair (
    weight_date TEXT NOT NULL,
    a           TEXT NOT NULL,
    b           TEXT NOT NULL,
    status      TEXT NOT NULL,
    inter       INTEGER,
    only_a      INTEGER,
    only_b      INTEGER,
    cov_a_b     REAL,
    cov_b_a     REAL,
    jaccard     REAL,
    sigma_min   REAL,
    cw_a_b      REAL,
    cw_b_a      REAL,
    mv_a_b      REAL,
    mv_b_a      REAL,
    suppressed  TEXT,
    ind_dist    TEXT,
    PRIMARY KEY (weight_date, a, b)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS overlap_matrix (
    weight_date TEXT NOT NULL,
    mode        TEXT NOT NULL,
    payload     TEXT NOT NULL,
    PRIMARY KEY (weight_date, mode)
) WITHOUT ROWID;

-- 物化：龙虎榜
CREATE TABLE IF NOT EXISTS dragon_tiger_day (
    trade_date  TEXT NOT NULL,
    board_type  TEXT NOT NULL,
    count       INTEGER,
    stock_count INTEGER,
    payload     TEXT,
    fetched_at  TEXT NOT NULL,
    PRIMARY KEY (trade_date, board_type)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS dragon_tiger_stock (
    trade_date TEXT NOT NULL,
    board_type TEXT NOT NULL,
    code       TEXT NOT NULL,
    name       TEXT,
    change     REAL,
    net_value  REAL,
    net_rate   REAL,
    org_net_value REAL,
    hot_money_net_value REAL,
    amount     REAL,
    hot_rank   INTEGER,
    limit_reason TEXT,
    payload    TEXT,
    PRIMARY KEY (trade_date, board_type, code)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_dragon_net ON dragon_tiger_stock(trade_date, board_type, net_value DESC);

-- ---------------------------------------------------------------- 运维
CREATE TABLE IF NOT EXISTS source_status (
    source_id      TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    kind           TEXT,
    data_date      TEXT,
    last_ok_at     TEXT,
    last_attempt_at TEXT,
    stale          INTEGER NOT NULL DEFAULT 0,
    latency_ms     INTEGER,
    error          TEXT,
    meta           TEXT
);

CREATE TABLE IF NOT EXISTS job_run (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    job         TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('queued','running','success','failed','skipped')),
    trigger     TEXT,
    started_at  TEXT,
    finished_at TEXT,
    stats       TEXT,
    error       TEXT
);
CREATE INDEX IF NOT EXISTS idx_job_run_job ON job_run(job, id DESC);

CREATE TABLE IF NOT EXISTS job_lock (
    name        TEXT PRIMARY KEY,
    owner       TEXT NOT NULL,
    acquired_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    ts     TEXT NOT NULL,
    actor  TEXT,
    action TEXT NOT NULL,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS csrf_token (
    token      TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- ---------------------------------------------------------------- 多用户与会话
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    display_name  TEXT NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('root','user')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    last_login_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_users_role_active ON users(role, is_active);

CREATE TABLE IF NOT EXISTS user_session (
    token_hash   TEXT PRIMARY KEY,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   TEXT NOT NULL,
    expires_at   TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    user_agent   TEXT,
    ip           TEXT
);
CREATE INDEX IF NOT EXISTS idx_user_session_user ON user_session(user_id);
CREATE INDEX IF NOT EXISTS idx_user_session_expires ON user_session(expires_at);

CREATE TABLE IF NOT EXISTS user_notify_setting (
    user_id               INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    feishu_webhook        TEXT NOT NULL DEFAULT '',
    notify_daily_brief    INTEGER NOT NULL DEFAULT 1,
    notify_national_alert INTEGER NOT NULL DEFAULT 1,
    notify_juejin_weekly  INTEGER NOT NULL DEFAULT 1,
    updated_at            TEXT NOT NULL
);

-- ---------------------------------------------------------------- 实盘网格账本与每日推送审计
CREATE TABLE IF NOT EXISTS active_grid (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER REFERENCES users(id) ON DELETE CASCADE,
    code        TEXT NOT NULL,
    asset       TEXT NOT NULL DEFAULT 'etf' CHECK (asset IN ('etf','stock','cb','us_etf')),
    name        TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','watch','paused','closed')),
    lower_price REAL NOT NULL,
    upper_price REAL NOT NULL,
    step_pct    REAL NOT NULL,
    base_price  REAL,
    lot_shares  INTEGER NOT NULL DEFAULT 100,
    avg_cost    REAL,
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_active_grid_status ON active_grid(status, code);
CREATE INDEX IF NOT EXISTS idx_active_grid_user_status ON active_grid(user_id, status, code);

CREATE TABLE IF NOT EXISTS notify_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    status     TEXT NOT NULL CHECK (status IN ('sent','skipped','failed')),
    summary    TEXT,
    user_id    INTEGER REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_notify_log_sent_unique
    ON notify_log(kind, trade_date, COALESCE(user_id, 0)) WHERE status = 'sent';

-- ---------------------------------------------------------------- 掘金双层漏斗精测、复盘与仿真聚合
CREATE TABLE IF NOT EXISTS juejin_batch (
    batch_id            TEXT PRIMARY KEY,
    status              TEXT NOT NULL CHECK (status IN ('pending','running','completed','partial','failed')),
    assets_json         TEXT NOT NULL DEFAULT '[]',
    config_json         TEXT NOT NULL DEFAULT '{}',
    stage1_summary_json TEXT NOT NULL DEFAULT '{}',
    candidates_json     TEXT NOT NULL DEFAULT '[]',
    worker_host         TEXT,
    created_at          TEXT NOT NULL,
    claimed_at          TEXT,
    finished_at         TEXT,
    error               TEXT
);
CREATE INDEX IF NOT EXISTS idx_juejin_batch_created ON juejin_batch(created_at DESC);

CREATE TABLE IF NOT EXISTS juejin_candidate_result (
    batch_id            TEXT NOT NULL REFERENCES juejin_batch(batch_id) ON DELETE CASCADE,
    code                TEXT NOT NULL,
    asset               TEXT NOT NULL,
    name                TEXT,
    stage1_rank         INTEGER,
    stage1_return_pct   REAL,
    stage1_annual_pct   REAL,
    stage1_mdd_pct      REAL,
    stage1_granularity  TEXT,
    mdd_180d_pct        REAL,
    adx_14              REAL,
    best_strategy       TEXT,
    final_score         REAL,
    recommended         INTEGER NOT NULL DEFAULT 0,
    reject_reasons_json TEXT NOT NULL DEFAULT '[]',
    ablation_json       TEXT NOT NULL DEFAULT '[]',
    attribution_json    TEXT NOT NULL DEFAULT '{}',
    equity_series_json  TEXT NOT NULL DEFAULT '[]',
    updated_at          TEXT NOT NULL,
    PRIMARY KEY (batch_id, code)
);
CREATE INDEX IF NOT EXISTS idx_juejin_res_batch_score
    ON juejin_candidate_result(batch_id, recommended DESC, final_score DESC);

CREATE TABLE IF NOT EXISTS juejin_paper_track (
    source_batch_id      TEXT NOT NULL REFERENCES juejin_batch(batch_id) ON DELETE CASCADE,
    code                 TEXT NOT NULL,
    asset                TEXT NOT NULL,
    name                 TEXT,
    best_strategy        TEXT,
    rec_date             TEXT NOT NULL,
    rec_price            REAL NOT NULL,
    grid_lower           REAL,
    grid_upper           REAL,
    horizon_weeks        INTEGER NOT NULL CHECK (horizon_weeks IN (1, 4, 12)),
    eval_date            TEXT,
    eval_price           REAL,
    stock_return_pct     REAL,
    benchmark_return_pct REAL,
    excess_return_pct    REAL,
    hit_band_break       INTEGER NOT NULL DEFAULT 0,
    status               TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','evaluated')),
    updated_at           TEXT NOT NULL,
    PRIMARY KEY (source_batch_id, code, horizon_weeks)
);
CREATE INDEX IF NOT EXISTS idx_juejin_paper_track_status
    ON juejin_paper_track(horizon_weeks, status, rec_date DESC);

CREATE TABLE IF NOT EXISTS juejin_sim_snapshot (
    strategy_key     TEXT PRIMARY KEY,
    strategy_name    TEXT NOT NULL,
    worker_host      TEXT,
    as_of            TEXT NOT NULL,
    status           TEXT NOT NULL CHECK (status IN ('running','idle','warning','error')),
    nav              REAL,
    cash             REAL,
    market_value     REAL,
    daily_pnl        REAL,
    total_return_pct REAL,
    positions_json   TEXT NOT NULL DEFAULT '[]',
    health_json      TEXT NOT NULL DEFAULT '{}',
    updated_at       TEXT NOT NULL
);
