#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifndef INFINITY
#define INFINITY (1e300 * 1e300)
#endif

static const char *CAPSULE_NAME = "finhub.backtest5m.bars_c";

/* Pre-interned Python dict keys (initialized once in PyInit__engine_c) */
static PyObject *K_ROUNDS = NULL;
static PyObject *K_BUY_COUNT = NULL;
static PyObject *K_SELL_COUNT = NULL;
static PyObject *K_NET_PROFIT = NULL;
static PyObject *K_RETURN_PCT = NULL;
static PyObject *K_ANNUAL_PCT = NULL;
static PyObject *K_MAX_HOLDING_CNT = NULL;
static PyObject *K_MAX_POSITION_COST = NULL;
static PyObject *K_MAX_DRAWDOWN_PCT = NULL;
static PyObject *K_END_HOLDING = NULL;
static PyObject *K_END_HOLDING_QTY = NULL;
static PyObject *K_END_HOLDING_VALUE = NULL;
static PyObject *K_END_CASH = NULL;
static PyObject *K_MIN_FLOAT_PNL = NULL;
static PyObject *K_MIN_EQUITY_PNL = NULL;
static PyObject *K_TOTAL_FEES = NULL;
static PyObject *K_RATE_COMMISSION = NULL;
static PyObject *K_MIN_FEE_SURCHARGE = NULL;
static PyObject *K_MIN_FEE_TRADES = NULL;
static PyObject *K_MIN_FEE_SURCHARGE_PCT = NULL;
static PyObject *K_REALIZED_PNL = NULL;
static PyObject *K_UNREALIZED_PNL = NULL;
static PyObject *K_SKIPPED_BUYS = NULL;
static PyObject *K_STOP_TRIGGERED = NULL;
static PyObject *K_STOP_DATE = NULL;
static PyObject *K_STOP_PRICE = NULL;
static PyObject *K_STOP_FILL_PRICE = NULL;
static PyObject *K_INIT_COST = NULL;
static PyObject *K_TURNOVER = NULL;
static PyObject *K_REALIZED_TRADES = NULL;
static PyObject *K_WIN_COUNT = NULL;
static PyObject *K_LOSS_COUNT = NULL;
static PyObject *K_GROSS_PROFIT = NULL;
static PyObject *K_GROSS_LOSS = NULL;
static PyObject *K_TRADING_DAYS = NULL;
static PyObject *K_PRICE_LIMIT_PCT = NULL;
static PyObject *K_LIMIT_LOCKED_BARS = NULL;
static PyObject *K_LIMIT_LOCKED_DAYS = NULL;
static PyObject *K_EQUITY_CURVE = NULL;
static PyObject *K_TRADES = NULL;
static PyObject *K_REANCHOR_COUNT = NULL;
static PyObject *K_REANCHOR_FEES = NULL;
static PyObject *K_REANCHOR_TURNOVER = NULL;
static PyObject *K_REANCHOR_EVENTS = NULL;

/* Equity / trade / input dict keys */
static PyObject *K_TD = NULL;
static PyObject *K_EQ = NULL;
static PyObject *K_DATE = NULL;
static PyObject *K_TS = NULL;
static PyObject *K_PX = NULL;
static PyObject *K_CL = NULL;
static PyObject *K_PV = NULL;
static PyObject *K_OPEN = NULL;
static PyObject *K_HIGH = NULL;
static PyObject *K_LOW = NULL;
static PyObject *K_VOLUME = NULL;
static PyObject *K_AMOUNT = NULL;
static PyObject *K_SIDE = NULL;
static PyObject *K_REASON = NULL;
static PyObject *K_LEVEL_IDX = NULL;
static PyObject *K_LEVEL_PX = NULL;
static PyObject *K_SHARES = NULL;
static PyObject *K_FEE = NULL;
static PyObject *K_XFER = NULL;
static PyObject *K_STAX = NULL;
static PyObject *K_PNL = NULL;
static PyObject *K_PNL_PCT = NULL;
static PyObject *S_BUY = NULL;
static PyObject *S_SELL = NULL;
static PyObject *S_REASONS[6] = {NULL};

/* Metrics dict keys */
static PyObject *KM_REALIZED_ANNUAL = NULL;
static PyObject *KM_TOTAL_ANNUAL = NULL;
static PyObject *KM_CALMAR = NULL;
static PyObject *KM_SHARPE = NULL;
static PyObject *KM_SORTINO = NULL;
static PyObject *KM_MDD = NULL;
static PyObject *KM_WIN_RATE = NULL;
static PyObject *KM_PROFIT_FACTOR = NULL;
static PyObject *KM_STOP_COUNT = NULL;
static PyObject *KM_EXPOSURE = NULL;
static PyObject *KM_TOTAL_RETURN = NULL;
static PyObject *KM_TRADE_COUNT = NULL;

static int intern_keys(void) {
    #define INTK(var, name) do { \
        if (!(var)) { (var) = PyUnicode_InternFromString(name); if (!(var)) return -1; } \
    } while (0)
    INTK(K_ROUNDS, "rounds");
    INTK(K_BUY_COUNT, "buy_count");
    INTK(K_SELL_COUNT, "sell_count");
    INTK(K_NET_PROFIT, "net_profit");
    INTK(K_RETURN_PCT, "return_pct");
    INTK(K_ANNUAL_PCT, "annual_pct");
    INTK(K_MAX_HOLDING_CNT, "max_holding_cnt");
    INTK(K_MAX_POSITION_COST, "max_position_cost");
    INTK(K_MAX_DRAWDOWN_PCT, "max_drawdown_pct");
    INTK(K_END_HOLDING, "end_holding");
    INTK(K_END_HOLDING_QTY, "end_holding_qty");
    INTK(K_END_HOLDING_VALUE, "end_holding_value");
    INTK(K_END_CASH, "end_cash");
    INTK(K_MIN_FLOAT_PNL, "min_float_pnl");
    INTK(K_MIN_EQUITY_PNL, "min_equity_pnl");
    INTK(K_TOTAL_FEES, "total_fees");
    INTK(K_RATE_COMMISSION, "rate_commission");
    INTK(K_MIN_FEE_SURCHARGE, "min_fee_surcharge");
    INTK(K_MIN_FEE_TRADES, "min_fee_trades");
    INTK(K_MIN_FEE_SURCHARGE_PCT, "min_fee_surcharge_pct");
    INTK(K_REALIZED_PNL, "realized_pnl");
    INTK(K_UNREALIZED_PNL, "unrealized_pnl");
    INTK(K_SKIPPED_BUYS, "skipped_buys");
    INTK(K_STOP_TRIGGERED, "stop_triggered");
    INTK(K_STOP_DATE, "stop_date");
    INTK(K_STOP_PRICE, "stop_price");
    INTK(K_STOP_FILL_PRICE, "stop_fill_price");
    INTK(K_INIT_COST, "init_cost");
    INTK(K_TURNOVER, "turnover");
    INTK(K_REALIZED_TRADES, "realized_trades");
    INTK(K_WIN_COUNT, "win_count");
    INTK(K_LOSS_COUNT, "loss_count");
    INTK(K_GROSS_PROFIT, "gross_profit");
    INTK(K_GROSS_LOSS, "gross_loss");
    INTK(K_TRADING_DAYS, "trading_days");
    INTK(K_PRICE_LIMIT_PCT, "price_limit_pct");
    INTK(K_LIMIT_LOCKED_BARS, "limit_locked_bars");
    INTK(K_LIMIT_LOCKED_DAYS, "limit_locked_days");
    INTK(K_EQUITY_CURVE, "equity_curve");
    INTK(K_TRADES, "trades");
    INTK(K_REANCHOR_COUNT, "reanchor_count");
    INTK(K_REANCHOR_FEES, "reanchor_fees");
    INTK(K_REANCHOR_TURNOVER, "reanchor_turnover");
    INTK(K_REANCHOR_EVENTS, "reanchor_events");

    INTK(K_TD, "trading_day");
    INTK(K_EQ, "equity");
    INTK(K_DATE, "date");
    INTK(K_TS, "timestamp");
    INTK(K_PX, "price");
    INTK(K_CL, "close");
    INTK(K_PV, "position_value");
    INTK(K_OPEN, "open");
    INTK(K_HIGH, "high");
    INTK(K_LOW, "low");
    INTK(K_VOLUME, "volume");
    INTK(K_AMOUNT, "amount");
    INTK(K_SIDE, "side");
    INTK(K_REASON, "reason");
    INTK(K_LEVEL_IDX, "level_index");
    INTK(K_LEVEL_PX, "level_price");
    INTK(K_SHARES, "shares");
    INTK(K_FEE, "fee");
    INTK(K_XFER, "transfer_fee");
    INTK(K_STAX, "stamp_tax");
    INTK(K_PNL, "pnl");
    INTK(K_PNL_PCT, "pnl_pct");
    INTK(S_BUY, "buy");
    INTK(S_SELL, "sell");
    INTK(S_REASONS[0], "grid");
    INTK(S_REASONS[1], "grid_gap");
    INTK(S_REASONS[2], "stop");
    INTK(S_REASONS[3], "stop_liquidation");
    INTK(S_REASONS[4], "init_grid");
    INTK(S_REASONS[5], "init");

    INTK(KM_REALIZED_ANNUAL, "realized_annual_pct");
    INTK(KM_TOTAL_ANNUAL, "total_annual_pct");
    INTK(KM_CALMAR, "calmar");
    INTK(KM_SHARPE, "sharpe");
    INTK(KM_SORTINO, "sortino");
    INTK(KM_MDD, "max_drawdown_pct");
    INTK(KM_WIN_RATE, "win_rate_pct");
    INTK(KM_PROFIT_FACTOR, "profit_factor");
    INTK(KM_STOP_COUNT, "stop_count");
    INTK(KM_EXPOSURE, "exposure_pct");
    INTK(KM_TOTAL_RETURN, "total_return_pct");
    INTK(KM_TRADE_COUNT, "trade_count");
    #undef INTK
    return 0;
}

typedef struct {
    Py_ssize_t n_bars;
    int32_t n_days;
    double *open;
    double *close;
    double *high;
    double *low;
    double *volume;
    double *prev_day_close;
    int32_t *day_id;
    int32_t *day_rank;
    double first_open;
} PreparedBarsC;

static void free_bars_c(PreparedBarsC *bars) {
    if (!bars) return;
    free(bars->open);
    free(bars->close);
    free(bars->high);
    free(bars->low);
    free(bars->volume);
    free(bars->prev_day_close);
    free(bars->day_id);
    free(bars->day_rank);
    free(bars);
}

static void bars_capsule_destructor(PyObject *capsule) {
    PreparedBarsC *bars = (PreparedBarsC *)PyCapsule_GetPointer(capsule, CAPSULE_NAME);
    if (!bars) {
        PyErr_Clear();
        return;
    }
    free_bars_c(bars);
}

static int alloc_bars_arrays(PreparedBarsC *bars, Py_ssize_t n) {
    bars->n_bars = n;
    if (n <= 0) return 0;
    size_t sz_d = (size_t)n * sizeof(double);
    size_t sz_i = (size_t)n * sizeof(int32_t);
    bars->open = (double *)malloc(sz_d);
    bars->close = (double *)malloc(sz_d);
    bars->high = (double *)malloc(sz_d);
    bars->low = (double *)malloc(sz_d);
    bars->volume = (double *)malloc(sz_d);
    bars->prev_day_close = (double *)malloc(sz_d);
    bars->day_id = (int32_t *)malloc(sz_i);
    bars->day_rank = (int32_t *)malloc(sz_i);
    if (!bars->open || !bars->close || !bars->high || !bars->low ||
        !bars->volume || !bars->prev_day_close || !bars->day_id || !bars->day_rank) {
        return -1;
    }
    return 0;
}

static inline int32_t bisect_left_d(const double *arr, Py_ssize_t n, double x) {
    Py_ssize_t lo = 0, hi = n;
    while (lo < hi) {
        Py_ssize_t mid = lo + ((hi - lo) >> 1);
        if (arr[mid] < x) lo = mid + 1;
        else hi = mid;
    }
    return (int32_t)lo;
}

static inline int32_t bisect_right_d(const double *arr, Py_ssize_t n, double x) {
    Py_ssize_t lo = 0, hi = n;
    while (lo < hi) {
        Py_ssize_t mid = lo + ((hi - lo) >> 1);
        if (x < arr[mid]) hi = mid;
        else lo = mid + 1;
    }
    return (int32_t)lo;
}

static inline double round_scale_c(double x, double scale) {
    double p = x * scale;
    double fp = floor(p);
    double k;
    if (p - fp == 0.5) {
        double err = fma(x, scale, -p);
        if (err < 0.0) k = fp;
        else if (err > 0.0) k = fp + 1.0;
        else k = nearbyint(p);
    } else {
        k = nearbyint(p);
    }
    double v = k / scale;
    return v == 0.0 ? 0.0 : v;
}

static inline double round2_c(double x) {
    return round_scale_c(x, 100.0);
}

static inline double round4_c(double x) {
    return round_scale_c(x, 10000.0);
}

/* Neumaier compensated sum for matching Python math.fsum */
static double neumaier_sum(const double *vals, Py_ssize_t n) {
    double sum = 0.0;
    double c = 0.0;
    for (Py_ssize_t i = 0; i < n; i++) {
        double x = vals[i];
        double t = sum + x;
        if (fabs(sum) >= fabs(x)) {
            c += (sum - t) + x;
        } else {
            c += (x - t) + sum;
        }
        sum = t;
    }
    return sum + c;
}

static double neumaier_sq_diff_sum(const double *vals, Py_ssize_t n, double mean) {
    double sum = 0.0;
    double c = 0.0;
    for (Py_ssize_t i = 0; i < n; i++) {
        double d = vals[i] - mean;
        double x = d * d;
        double t = sum + x;
        if (fabs(sum) >= fabs(x)) {
            c += (sum - t) + x;
        } else {
            c += (x - t) + sum;
        }
        sum = t;
    }
    return sum + c;
}

static int compute_day_ranks(PreparedBarsC *bars, PyObject *unique_days_list) {
    int32_t next_day_id = bars->n_days;
    if (next_day_id <= 0) return 0;
    PyObject *sorted_days = PyList_GetSlice(unique_days_list, 0, next_day_id);
    int32_t *rank_of_id = (int32_t *)malloc((size_t)next_day_id * sizeof(int32_t));
    if (!sorted_days || !rank_of_id || PyList_Sort(sorted_days) < 0) {
        Py_XDECREF(sorted_days);
        free(rank_of_id);
        return -1;
    }
    PyObject *rank_map = PyDict_New();
    if (!rank_map) {
        Py_DECREF(sorted_days);
        free(rank_of_id);
        return -1;
    }
    for (int32_t r = 0; r < next_day_id; r++) {
        PyObject *day_obj = PyList_GET_ITEM(sorted_days, r);
        int32_t rank_val = (PyUnicode_Check(day_obj) && PyUnicode_GET_LENGTH(day_obj) == 0) ? -1 : r;
        PyObject *robj = PyLong_FromLong(rank_val);
        if (!robj || PyDict_SetItem(rank_map, day_obj, robj) < 0) {
            Py_XDECREF(robj);
            Py_DECREF(rank_map);
            Py_DECREF(sorted_days);
            free(rank_of_id);
            return -1;
        }
        Py_DECREF(robj);
    }
    for (int32_t id = 0; id < next_day_id; id++) {
        PyObject *d = PyList_GET_ITEM(unique_days_list, id);
        PyObject *robj = PyDict_GetItem(rank_map, d);
        rank_of_id[id] = (int32_t)PyLong_AsLong(robj);
    }
    Py_DECREF(rank_map);
    Py_DECREF(sorted_days);
    for (Py_ssize_t i = 0; i < bars->n_bars; i++) {
        bars->day_rank[i] = rank_of_id[bars->day_id[i]];
    }
    free(rank_of_id);
    return 0;
}

/* Pack PreparedBars.rows and PreparedBars.prev_day_close into a C capsule.
 * Returns (capsule, unique_days_tuple).
 */
static PyObject *py_pack_bars(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *rows_obj, *prev_obj;
    if (!PyArg_ParseTuple(args, "OO", &rows_obj, &prev_obj)) return NULL;

    PyObject *rows_seq = PySequence_Fast(rows_obj, "rows must be a sequence");
    if (!rows_seq) return NULL;
    PyObject *prev_seq = PySequence_Fast(prev_obj, "prev_day_close must be a sequence");
    if (!prev_seq) { Py_DECREF(rows_seq); return NULL; }

    Py_ssize_t n = PySequence_Fast_GET_SIZE(rows_seq);
    if (PySequence_Fast_GET_SIZE(prev_seq) != n) {
        Py_DECREF(rows_seq); Py_DECREF(prev_seq);
        PyErr_SetString(PyExc_ValueError, "rows and prev_day_close length mismatch");
        return NULL;
    }

    PreparedBarsC *bars = (PreparedBarsC *)calloc(1, sizeof(PreparedBarsC));
    if (!bars || alloc_bars_arrays(bars, n) != 0) {
        Py_DECREF(rows_seq); Py_DECREF(prev_seq);
        free_bars_c(bars);
        return PyErr_NoMemory();
    }

    PyObject *day_map = PyDict_New();
    PyObject *unique_days_list = PyList_New(0);
    if (!day_map || !unique_days_list) {
        Py_XDECREF(day_map); Py_XDECREF(unique_days_list);
        Py_DECREF(rows_seq); Py_DECREF(prev_seq);
        free_bars_c(bars);
        return NULL;
    }

    PyObject **rows_items = PySequence_Fast_ITEMS(rows_seq);
    PyObject **prev_items = PySequence_Fast_ITEMS(prev_seq);
    PyObject *last_day_obj = NULL;
    int32_t last_day_id = -1;
    int32_t next_day_id = 0;

    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *row_fast = PySequence_Fast(rows_items[i], "row must be a tuple/sequence");
        if (!row_fast || PySequence_Fast_GET_SIZE(row_fast) < 7) {
            Py_XDECREF(row_fast);
            Py_DECREF(day_map); Py_DECREF(unique_days_list);
            Py_DECREF(rows_seq); Py_DECREF(prev_seq);
            free_bars_c(bars);
            PyErr_SetString(PyExc_ValueError, "invalid bar row");
            return NULL;
        }
        PyObject **r = PySequence_Fast_ITEMS(row_fast);
        bars->open[i] = PyFloat_AsDouble(r[0]);
        bars->close[i] = PyFloat_AsDouble(r[1]);
        bars->high[i] = PyFloat_AsDouble(r[2]);
        bars->low[i] = PyFloat_AsDouble(r[3]);
        bars->volume[i] = (r[4] == Py_None) ? NAN : PyFloat_AsDouble(r[4]);
        bars->prev_day_close[i] = (prev_items[i] == Py_None) ? NAN : PyFloat_AsDouble(prev_items[i]);
        if (PyErr_Occurred()) {
            Py_DECREF(row_fast);
            Py_DECREF(day_map); Py_DECREF(unique_days_list);
            Py_DECREF(rows_seq); Py_DECREF(prev_seq);
            free_bars_c(bars);
            return NULL;
        }

        PyObject *day_obj = r[5];
        int32_t did;
        if (last_day_obj != NULL && (day_obj == last_day_obj || PyObject_RichCompareBool(day_obj, last_day_obj, Py_EQ) == 1)) {
            did = last_day_id;
        } else {
            PyObject *found = PyDict_GetItem(day_map, day_obj);
            if (found != NULL) {
                did = (int32_t)PyLong_AsLong(found);
            } else {
                did = next_day_id++;
                PyObject *did_obj = PyLong_FromLong(did);
                if (!did_obj || PyDict_SetItem(day_map, day_obj, did_obj) < 0 || PyList_Append(unique_days_list, day_obj) < 0) {
                    Py_XDECREF(did_obj);
                    Py_DECREF(row_fast);
                    Py_DECREF(day_map); Py_DECREF(unique_days_list);
                    Py_DECREF(rows_seq); Py_DECREF(prev_seq);
                    free_bars_c(bars);
                    return NULL;
                }
                Py_DECREF(did_obj);
            }
            last_day_obj = day_obj;
            last_day_id = did;
        }
        bars->day_id[i] = did;
        Py_DECREF(row_fast);
    }

    Py_DECREF(day_map);
    Py_DECREF(rows_seq);
    Py_DECREF(prev_seq);

    bars->n_days = next_day_id;
    bars->first_open = n > 0 ? bars->open[0] : 0.0;
    if (compute_day_ranks(bars, unique_days_list) != 0) {
        Py_DECREF(unique_days_list);
        free_bars_c(bars);
        return NULL;
    }

    PyObject *unique_days_tuple = PyList_AsTuple(unique_days_list);
    Py_DECREF(unique_days_list);
    if (!unique_days_tuple) { free_bars_c(bars); return NULL; }

    PyObject *capsule = PyCapsule_New(bars, CAPSULE_NAME, bars_capsule_destructor);
    if (!capsule) {
        Py_DECREF(unique_days_tuple);
        free_bars_c(bars);
        return NULL;
    }
    PyObject *ret = PyTuple_Pack(2, capsule, unique_days_tuple);
    Py_DECREF(capsule);
    Py_DECREF(unique_days_tuple);
    return ret;
}

/* Fast single-pass C unpacker for prepare_bars(list[dict]).
 * Returns (rows_tuple, prev_day_close_tuple, trading_days, min_price, max_price, capsule, unique_days_tuple)
 * or None if any element is not an exact dict (caller falls back to Python).
 */
static PyObject *py_prepare_bars_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *klines_obj;
    if (!PyArg_ParseTuple(args, "O", &klines_obj)) return NULL;

    PyObject *seq = PySequence_Fast(klines_obj, "klines must be sequence");
    if (!seq) return NULL;
    Py_ssize_t n = PySequence_Fast_GET_SIZE(seq);
    PyObject **items = PySequence_Fast_ITEMS(seq);

    for (Py_ssize_t i = 0; i < n; i++) {
        if (!PyDict_CheckExact(items[i])) {
            Py_DECREF(seq);
            Py_RETURN_NONE;
        }
    }

    PreparedBarsC *bars = (PreparedBarsC *)calloc(1, sizeof(PreparedBarsC));
    if (!bars || alloc_bars_arrays(bars, n) != 0) {
        Py_DECREF(seq);
        free_bars_c(bars);
        return PyErr_NoMemory();
    }

    PyObject *rows_tuple = PyTuple_New(n);
    PyObject *prev_tuple = PyTuple_New(n);
    PyObject *day_map = PyDict_New();
    PyObject *unique_days_list = PyList_New(0);
    if (!rows_tuple || !prev_tuple || !day_map || !unique_days_list) {
        Py_XDECREF(rows_tuple); Py_XDECREF(prev_tuple);
        Py_XDECREF(day_map); Py_XDECREF(unique_days_list);
        Py_DECREF(seq);
        free_bars_c(bars);
        return NULL;
    }

    PyObject *empty_str = PyUnicode_FromString("");
    if (!empty_str) {
        Py_DECREF(rows_tuple); Py_DECREF(prev_tuple);
        Py_DECREF(day_map); Py_DECREF(unique_days_list);
        Py_DECREF(seq); free_bars_c(bars);
        return NULL;
    }

    PyObject *last_day_obj = NULL;
    int32_t last_day_id = -1;
    int32_t next_day_id = 0;
    PyObject *day_close_obj = NULL;
    PyObject *prev_day_close_obj = Py_None;
    double prev_day_close_d = NAN;
    double min_price = INFINITY;
    double max_price = -INFINITY;

    for (Py_ssize_t i = 0; i < n; i++) {
        PyObject *bar = items[i];
        PyObject *o_obj = PyDict_GetItemWithError(bar, K_OPEN);
        if (!o_obj) { if (!PyErr_Occurred()) PyErr_SetObject(PyExc_KeyError, K_OPEN); goto err; }
        PyObject *c_obj = PyDict_GetItemWithError(bar, K_CL);
        if (!c_obj) { if (!PyErr_Occurred()) PyErr_SetObject(PyExc_KeyError, K_CL); goto err; }
        PyObject *h_obj = PyDict_GetItemWithError(bar, K_HIGH);
        if (!h_obj) { if (!PyErr_Occurred()) PyErr_SetObject(PyExc_KeyError, K_HIGH); goto err; }
        PyObject *l_obj = PyDict_GetItemWithError(bar, K_LOW);
        if (!l_obj) { if (!PyErr_Occurred()) PyErr_SetObject(PyExc_KeyError, K_LOW); goto err; }
        PyObject *v_obj = PyDict_GetItem(bar, K_VOLUME);
        if (!v_obj) v_obj = Py_None;

        double open_ = PyFloat_AsDouble(o_obj);
        double close = PyFloat_AsDouble(c_obj);
        double high = PyFloat_AsDouble(h_obj);
        double low = PyFloat_AsDouble(l_obj);
        double vol = (v_obj == Py_None) ? NAN : PyFloat_AsDouble(v_obj);
        if (PyErr_Occurred()) goto err;

        /* day = str(bar.get("trading_day") or bar.get("date") or "") */
        PyObject *day_raw = PyDict_GetItem(bar, K_TD);
        if (!day_raw || !PyObject_IsTrue(day_raw)) {
            day_raw = PyDict_GetItem(bar, K_DATE);
            if (!day_raw || !PyObject_IsTrue(day_raw)) day_raw = empty_str;
        }
        PyObject *day_str = PyUnicode_CheckExact(day_raw) ? (Py_INCREF(day_raw), day_raw) : PyObject_Str(day_raw);
        if (!day_str) goto err;

        /* stamp = str(bar.get("timestamp") or bar.get("date") or day) */
        PyObject *stamp_raw = PyDict_GetItem(bar, K_TS);
        if (!stamp_raw || !PyObject_IsTrue(stamp_raw)) {
            stamp_raw = PyDict_GetItem(bar, K_DATE);
            if (!stamp_raw || !PyObject_IsTrue(stamp_raw)) stamp_raw = day_str;
        }
        PyObject *stamp_str = PyUnicode_CheckExact(stamp_raw) ? (Py_INCREF(stamp_raw), stamp_raw) : PyObject_Str(stamp_raw);
        if (!stamp_str) { Py_DECREF(day_str); goto err; }

        int32_t did;
        if (last_day_obj == NULL) {
            last_day_obj = day_str;
            Py_INCREF(last_day_obj);
            did = next_day_id++;
            PyObject *did_obj = PyLong_FromLong(did);
            if (!did_obj || PyDict_SetItem(day_map, day_str, did_obj) < 0 || PyList_Append(unique_days_list, day_str) < 0) {
                Py_XDECREF(did_obj); Py_DECREF(day_str); Py_DECREF(stamp_str); goto err;
            }
            Py_DECREF(did_obj);
            last_day_id = did;
        } else {
            int same = (day_str == last_day_obj) || (PyObject_RichCompareBool(day_str, last_day_obj, Py_EQ) == 1);
            if (same) {
                did = last_day_id;
            } else {
                if (day_close_obj != NULL && day_close_obj != Py_None) {
                    prev_day_close_obj = day_close_obj;
                    prev_day_close_d = PyFloat_AsDouble(day_close_obj);
                }
                Py_DECREF(last_day_obj);
                last_day_obj = day_str;
                Py_INCREF(last_day_obj);
                PyObject *found = PyDict_GetItem(day_map, day_str);
                if (found != NULL) {
                    did = (int32_t)PyLong_AsLong(found);
                } else {
                    did = next_day_id++;
                    PyObject *did_obj = PyLong_FromLong(did);
                    if (!did_obj || PyDict_SetItem(day_map, day_str, did_obj) < 0 || PyList_Append(unique_days_list, day_str) < 0) {
                        Py_XDECREF(did_obj); Py_DECREF(day_str); Py_DECREF(stamp_str); goto err;
                    }
                    Py_DECREF(did_obj);
                }
                last_day_id = did;
            }
        }
        day_close_obj = c_obj;

        if (open_ < min_price) min_price = open_;
        if (low < min_price) min_price = low;
        if (close < min_price) min_price = close;
        if (open_ > max_price) max_price = open_;
        if (high > max_price) max_price = high;
        if (close > max_price) max_price = close;

        bars->open[i] = open_;
        bars->close[i] = close;
        bars->high[i] = high;
        bars->low[i] = low;
        bars->volume[i] = vol;
        bars->prev_day_close[i] = prev_day_close_d;
        bars->day_id[i] = did;

        PyObject *row_tup = PyTuple_New(7);
        if (!row_tup) { Py_DECREF(day_str); Py_DECREF(stamp_str); goto err; }
        Py_INCREF(o_obj); Py_INCREF(c_obj); Py_INCREF(h_obj); Py_INCREF(l_obj); Py_INCREF(v_obj);
        PyTuple_SET_ITEM(row_tup, 0, o_obj);
        PyTuple_SET_ITEM(row_tup, 1, c_obj);
        PyTuple_SET_ITEM(row_tup, 2, h_obj);
        PyTuple_SET_ITEM(row_tup, 3, l_obj);
        PyTuple_SET_ITEM(row_tup, 4, v_obj);
        PyTuple_SET_ITEM(row_tup, 5, day_str);
        PyTuple_SET_ITEM(row_tup, 6, stamp_str);
        PyTuple_SET_ITEM(rows_tuple, i, row_tup);

        Py_INCREF(prev_day_close_obj);
        PyTuple_SET_ITEM(prev_tuple, i, prev_day_close_obj);
    }

    Py_XDECREF(last_day_obj);
    Py_DECREF(empty_str);
    Py_DECREF(day_map);
    Py_DECREF(seq);

    if (n == 0) {
        min_price = 0.0;
        max_price = 0.0;
    }
    bars->n_days = next_day_id;
    bars->first_open = n > 0 ? bars->open[0] : 0.0;
    if (compute_day_ranks(bars, unique_days_list) != 0) {
        Py_DECREF(rows_tuple); Py_DECREF(prev_tuple); Py_DECREF(unique_days_list);
        free_bars_c(bars);
        return NULL;
    }

    PyObject *unique_days_tuple = PyList_AsTuple(unique_days_list);
    Py_DECREF(unique_days_list);
    if (!unique_days_tuple) {
        Py_DECREF(rows_tuple); Py_DECREF(prev_tuple); free_bars_c(bars);
        return NULL;
    }
    PyObject *capsule = PyCapsule_New(bars, CAPSULE_NAME, bars_capsule_destructor);
    if (!capsule) {
        Py_DECREF(rows_tuple); Py_DECREF(prev_tuple); Py_DECREF(unique_days_tuple);
        free_bars_c(bars);
        return NULL;
    }

    PyObject *ret = Py_BuildValue("(OOiddOO)", rows_tuple, prev_tuple, (int)next_day_id, min_price, max_price, capsule, unique_days_tuple);
    Py_DECREF(rows_tuple);
    Py_DECREF(prev_tuple);
    Py_DECREF(capsule);
    Py_DECREF(unique_days_tuple);
    return ret;

err:
    Py_XDECREF(last_day_obj);
    Py_DECREF(empty_str);
    Py_DECREF(rows_tuple);
    Py_DECREF(prev_tuple);
    Py_DECREF(day_map);
    Py_DECREF(unique_days_list);
    Py_DECREF(seq);
    free_bars_c(bars);
    return NULL;
}

static int parse_num_fast(PyObject *obj, double *out) {
    if (PyFloat_CheckExact(obj)) {
        *out = PyFloat_AS_DOUBLE(obj);
        return 0;
    }
    if (PyLong_CheckExact(obj)) {
        *out = PyLong_AsDouble(obj);
        return PyErr_Occurred() ? -1 : 0;
    }
    if (obj == Py_None) return -2;
    double v = PyFloat_AsDouble(obj);
    if (v == -1.0 && PyErr_Occurred()) {
        PyErr_Clear();
        return -2;
    }
    *out = v;
    return 0;
}

/* Pack raw SQLite rows (timestamp, trading_day, open, high, low, close, volume, amount)
 * directly into a master PreparedBarsC capsule + day boundaries (if days are strictly contiguous & ascending).
 * Returns (capsule, unique_days_tuple, day_starts_tuple, day_ends_tuple, day_min_prices_tuple) or None.
 */
static PyObject *py_pack_raw_rows_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *rows_obj;
    if (!PyArg_ParseTuple(args, "O", &rows_obj)) return NULL;

    PyObject *seq = PySequence_Fast(rows_obj, "rows must be a sequence");
    if (!seq) return NULL;
    Py_ssize_t n_raw = PySequence_Fast_GET_SIZE(seq);
    PyObject **items = PySequence_Fast_ITEMS(seq);

    PreparedBarsC *bars = (PreparedBarsC *)calloc(1, sizeof(PreparedBarsC));
    if (!bars || alloc_bars_arrays(bars, n_raw > 0 ? n_raw : 0) != 0) {
        Py_DECREF(seq);
        free_bars_c(bars);
        return PyErr_NoMemory();
    }

    PyObject *unique_days_list = PyList_New(0);
    PyObject *day_starts_list = PyList_New(0);
    PyObject *day_ends_list = PyList_New(0);
    PyObject *day_mins_list = PyList_New(0);
    if (!unique_days_list || !day_starts_list || !day_ends_list || !day_mins_list) {
        Py_XDECREF(unique_days_list); Py_XDECREF(day_starts_list);
        Py_XDECREF(day_ends_list); Py_XDECREF(day_mins_list);
        Py_DECREF(seq); free_bars_c(bars);
        return NULL;
    }

    PyObject *last_day = NULL;
    int32_t cur_did = -1;
    double prev_day_close = NAN;
    double last_close_of_day = NAN;
    double cur_day_min = INFINITY;
    Py_ssize_t valid_n = 0;

    for (Py_ssize_t i = 0; i < n_raw; i++) {
        PyObject *tup = items[i];
        if (!PyTuple_Check(tup) || PyTuple_GET_SIZE(tup) < 8) {
            Py_DECREF(seq); Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
            Py_DECREF(day_ends_list); Py_DECREF(day_mins_list); free_bars_c(bars);
            Py_RETURN_NONE;
        }
        double o, h, low_v, c, vol = 0.0;
        if (parse_num_fast(PyTuple_GET_ITEM(tup, 2), &o) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 3), &h) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 4), &low_v) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 5), &c) != 0) {
            if (PyErr_Occurred()) {
                Py_XDECREF(last_day);
                Py_DECREF(seq); Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
                Py_DECREF(day_ends_list); Py_DECREF(day_mins_list); free_bars_c(bars);
                return NULL;
            }
            continue;
        }
        if (c <= 0.0 || o <= 0.0 || h < low_v || h <= 0.0 || low_v <= 0.0) continue;

        PyObject *v_obj = PyTuple_GET_ITEM(tup, 6);
        if (v_obj != Py_None) {
            if (parse_num_fast(v_obj, &vol) == -1) {
                Py_XDECREF(last_day);
                Py_DECREF(seq); Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
                Py_DECREF(day_ends_list); Py_DECREF(day_mins_list); free_bars_c(bars);
                return NULL;
            }
        } else {
            vol = 0.0;
        }

        PyObject *day_raw = PyTuple_GET_ITEM(tup, 1);
        PyObject *day_str = (day_raw == Py_None) ? PyUnicode_FromString("") : (PyUnicode_CheckExact(day_raw) ? (Py_INCREF(day_raw), day_raw) : PyObject_Str(day_raw));
        if (!day_str) {
            Py_XDECREF(last_day);
            Py_DECREF(seq); Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
            Py_DECREF(day_ends_list); Py_DECREF(day_mins_list); free_bars_c(bars);
            return NULL;
        }

        if (last_day == NULL) {
            cur_did = 0;
            last_day = day_str;
            Py_INCREF(last_day);
            PyObject *st_obj = PyLong_FromSsize_t(valid_n);
            PyList_Append(unique_days_list, day_str);
            PyList_Append(day_starts_list, st_obj);
            Py_DECREF(st_obj);
            cur_day_min = INFINITY;
        } else {
            int cmp = PyUnicode_Compare(day_str, last_day);
            if (cmp < 0) {
                /* Out-of-order day: fallback to standard path */
                Py_DECREF(day_str);
                Py_DECREF(last_day);
                Py_DECREF(seq); Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
                Py_DECREF(day_ends_list); Py_DECREF(day_mins_list); free_bars_c(bars);
                Py_RETURN_NONE;
            }
            if (cmp > 0) {
                PyObject *end_obj = PyLong_FromSsize_t(valid_n);
                PyObject *min_obj = PyFloat_FromDouble(cur_day_min);
                PyList_Append(day_ends_list, end_obj);
                PyList_Append(day_mins_list, min_obj);
                Py_DECREF(end_obj);
                Py_DECREF(min_obj);

                prev_day_close = last_close_of_day;
                cur_did++;
                Py_DECREF(last_day);
                last_day = day_str;
                Py_INCREF(last_day);
                PyObject *st_obj = PyLong_FromSsize_t(valid_n);
                PyList_Append(unique_days_list, day_str);
                PyList_Append(day_starts_list, st_obj);
                Py_DECREF(st_obj);
                cur_day_min = INFINITY;
            }
        }
        Py_DECREF(day_str);

        if (o < cur_day_min) cur_day_min = o;
        if (low_v < cur_day_min) cur_day_min = low_v;
        if (c < cur_day_min) cur_day_min = c;

        last_close_of_day = c;
        bars->open[valid_n] = o;
        bars->close[valid_n] = c;
        bars->high[valid_n] = h;
        bars->low[valid_n] = low_v;
        bars->volume[valid_n] = vol;
        bars->prev_day_close[valid_n] = prev_day_close;
        bars->day_id[valid_n] = cur_did;
        bars->day_rank[valid_n] = cur_did; /* already strictly ascending */
        valid_n++;
    }

    Py_XDECREF(last_day);
    Py_DECREF(seq);

    if (cur_did >= 0) {
        PyObject *end_obj = PyLong_FromSsize_t(valid_n);
        PyObject *min_obj = PyFloat_FromDouble(cur_day_min);
        PyList_Append(day_ends_list, end_obj);
        PyList_Append(day_mins_list, min_obj);
        Py_DECREF(end_obj);
        Py_DECREF(min_obj);
    }

    bars->n_bars = valid_n;
    bars->n_days = cur_did + 1;
    bars->first_open = valid_n > 0 ? bars->open[0] : 0.0;

    PyObject *days_tup = PyList_AsTuple(unique_days_list);
    PyObject *starts_tup = PyList_AsTuple(day_starts_list);
    PyObject *ends_tup = PyList_AsTuple(day_ends_list);
    PyObject *mins_tup = PyList_AsTuple(day_mins_list);
    Py_DECREF(unique_days_list); Py_DECREF(day_starts_list);
    Py_DECREF(day_ends_list); Py_DECREF(day_mins_list);

    if (!days_tup || !starts_tup || !ends_tup || !mins_tup) {
        Py_XDECREF(days_tup); Py_XDECREF(starts_tup);
        Py_XDECREF(ends_tup); Py_XDECREF(mins_tup);
        free_bars_c(bars);
        return NULL;
    }

    PyObject *capsule = PyCapsule_New(bars, CAPSULE_NAME, bars_capsule_destructor);
    if (!capsule) {
        Py_DECREF(days_tup); Py_DECREF(starts_tup); Py_DECREF(ends_tup); Py_DECREF(mins_tup);
        free_bars_c(bars);
        return NULL;
    }
    PyObject *ret = PyTuple_Pack(5, capsule, days_tup, starts_tup, ends_tup, mins_tup);
    Py_DECREF(capsule); Py_DECREF(days_tup); Py_DECREF(starts_tup); Py_DECREF(ends_tup); Py_DECREF(mins_tup);
    return ret;
}

static PyObject *py_rows_to_bar_dicts_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *rows_obj;
    if (!PyArg_ParseTuple(args, "O", &rows_obj)) return NULL;

    PyObject *seq = PySequence_Fast(rows_obj, "rows must be a sequence");
    if (!seq) return NULL;
    Py_ssize_t n_raw = PySequence_Fast_GET_SIZE(seq);
    PyObject **items = PySequence_Fast_ITEMS(seq);

    PyObject *out = PyList_New(0);
    PyObject *empty_str = PyUnicode_FromString("");
    if (!out || !empty_str) {
        Py_XDECREF(out); Py_XDECREF(empty_str); Py_DECREF(seq);
        return NULL;
    }

    for (Py_ssize_t i = 0; i < n_raw; i++) {
        PyObject *tup = items[i];
        if (!PyTuple_Check(tup) || PyTuple_GET_SIZE(tup) < 8) {
            Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq);
            Py_RETURN_NONE;
        }
        double o, h, low_v, c, vol = 0.0, amt = 0.0;
        if (parse_num_fast(PyTuple_GET_ITEM(tup, 2), &o) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 3), &h) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 4), &low_v) != 0 ||
            parse_num_fast(PyTuple_GET_ITEM(tup, 5), &c) != 0) {
            if (PyErr_Occurred()) { Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq); return NULL; }
            continue;
        }
        if (c <= 0.0 || o <= 0.0 || h < low_v || h <= 0.0 || low_v <= 0.0) continue;

        PyObject *v_obj = PyTuple_GET_ITEM(tup, 6);
        PyObject *a_obj = PyTuple_GET_ITEM(tup, 7);
        if (v_obj != Py_None && parse_num_fast(v_obj, &vol) == -1) {
            Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq); return NULL;
        }
        if (a_obj != Py_None && parse_num_fast(a_obj, &amt) == -1) {
            Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq); return NULL;
        }

        PyObject *day_raw = PyTuple_GET_ITEM(tup, 1);
        PyObject *day_str = (day_raw == Py_None) ? (Py_INCREF(empty_str), empty_str)
            : (PyUnicode_CheckExact(day_raw) ? (Py_INCREF(day_raw), day_raw) : PyObject_Str(day_raw));
        PyObject *ts_raw = PyTuple_GET_ITEM(tup, 0);
        PyObject *stamp_str = (ts_raw == Py_None || !PyObject_IsTrue(ts_raw)) ? (Py_INCREF(day_str), day_str)
            : (PyUnicode_CheckExact(ts_raw) ? (Py_INCREF(ts_raw), ts_raw) : PyObject_Str(ts_raw));

        PyObject *d = _PyDict_NewPresized(9);
        PyObject *fo = PyFloat_FromDouble(o);
        PyObject *fh = PyFloat_FromDouble(h);
        PyObject *fl = PyFloat_FromDouble(low_v);
        PyObject *fc = PyFloat_FromDouble(c);
        PyObject *fv = PyFloat_FromDouble(vol);
        PyObject *fa = PyFloat_FromDouble(amt);
        if (!day_str || !stamp_str || !d || !fo || !fh || !fl || !fc || !fv || !fa) {
            Py_XDECREF(day_str); Py_XDECREF(stamp_str); Py_XDECREF(d);
            Py_XDECREF(fo); Py_XDECREF(fh); Py_XDECREF(fl); Py_XDECREF(fc); Py_XDECREF(fv); Py_XDECREF(fa);
            Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq);
            return NULL;
        }
        PyDict_SetItem(d, K_TS, stamp_str);
        PyDict_SetItem(d, K_TD, day_str);
        PyDict_SetItem(d, K_DATE, day_str);
        PyDict_SetItem(d, K_OPEN, fo);
        PyDict_SetItem(d, K_HIGH, fh);
        PyDict_SetItem(d, K_LOW, fl);
        PyDict_SetItem(d, K_CL, fc);
        PyDict_SetItem(d, K_VOLUME, fv);
        PyDict_SetItem(d, K_AMOUNT, fa);
        Py_DECREF(day_str); Py_DECREF(stamp_str);
        Py_DECREF(fo); Py_DECREF(fh); Py_DECREF(fl); Py_DECREF(fc); Py_DECREF(fv); Py_DECREF(fa);
        int rc = PyList_Append(out, d);
        Py_DECREF(d);
        if (rc < 0) { Py_DECREF(out); Py_DECREF(empty_str); Py_DECREF(seq); return NULL; }
    }

    Py_DECREF(empty_str);
    Py_DECREF(seq);
    return out;
}

typedef struct {
    Py_ssize_t bar_idx;
    int32_t level_idx;
    int32_t shares;
    uint8_t side;
    uint8_t reason;
    double level_price;
    double price;
    double amount;
    double fee;
    double transfer_fee;
    double stamp_tax;
    double pnl;
    double pnl_pct;
} CTrade;

typedef struct {
    int32_t day_id;
    double equity;
} CDailyEqPoint;

typedef struct {
    Py_ssize_t bar_idx;
    int32_t day_id;
    double equity;
    double price;
    double pos_value;
} CFullEqPoint;

typedef struct {
    int64_t rounds, buy_count, sell_count, skipped_buys, max_holding;
    int64_t min_fee_trades, realized_trades, win_count, loss_count;
    int64_t holding_shares;
    int32_t pos_count, limit_locked_bars, n_locked_days;
    int stop_triggered, trading_stopped;
    Py_ssize_t stop_bar_idx;
    double net_profit, return_pct, annual_pct, max_position_cost, inline_mdd_pct;
    double final_pv, cash, min_unrealized_pnl, min_equity_pnl;
    double total_fees, rate_commission, min_fee_surcharge, realized_pnl;
    double init_cost, turnover, gross_profit, gross_loss, stop_price, stop_fill_price;
    double limit_pct;
    int trading_days_total;
    Py_ssize_t daily_eq_len, full_eq_len, trades_len;
} SimResult;

static inline void commission_parts_c(
    double amount, double fee_pct, double min_fee,
    double *out_actual, double *out_rate_fee, double *out_surcharge
) {
    if (amount <= 0.0) {
        *out_actual = 0.0;
        *out_rate_fee = 0.0;
        *out_surcharge = 0.0;
        return;
    }
    double rate_fee = amount * fee_pct / 100.0;
    double actual = rate_fee >= min_fee ? rate_fee : min_fee;
    *out_actual = actual;
    *out_rate_fee = rate_fee;
    *out_surcharge = actual - rate_fee;
}

static double annualized_pct_c(double final_equity, double capital, int trading_days) {
    if (capital <= 0.0 || trading_days <= 0) return 0.0;
    if (final_equity <= 0.0) return -100.0;
    double ratio = final_equity / capital;
    double exponent = 243.0 / (double)trading_days;
    double value = pow(ratio, exponent);
    if (!isfinite(value)) return 1e12;
    return (value - 1.0) * 100.0;
}

/* Core GIL-free simulation on slice [start_bar, end_bar).
 * When start_bar > 0, first_day_id in the slice treats prev_day_close as NAN
 * (matching prepare_bars(slice) exact no-lookahead day-1 behavior).
 */
static int simulate_core(
    const PreparedBarsC *bars,
    Py_ssize_t start_bar,
    Py_ssize_t end_bar,
    double capital,
    int shares,
    const double *levels,
    Py_ssize_t n_levels,
    double gap_pct,
    double fee_pct,
    double min_fee,
    double init_position_pct,
    double stop_loss_pct,
    double slippage_pct,
    int max_positions,
    double price_limit_pct,
    double stamp_tax_rate,
    double transfer_fee_pct,
    int t_plus_days,
    int record_trades,
    int daily_equity_only,
    int auto_base_from_price,
    int trading_days_override,
    uint8_t *locked_day_seen,
    int32_t *locked_day_ids,
    CDailyEqPoint *daily_eq,
    CFullEqPoint *full_eq,
    CTrade **trades_buf_io,
    Py_ssize_t *trades_cap_io,
    SimResult *res
) {
    uint8_t stack_pos_active[512];
    uint8_t *pos_active = stack_pos_active;
    double stack_pos_price[512];
    double *pos_price = stack_pos_price;
    double stack_pos_fee[512];
    double *pos_fee = stack_pos_fee;
    int32_t stack_pos_rank[512];
    int32_t *pos_rank = stack_pos_rank;
    int32_t stack_pos_shares[512];
    int32_t *pos_shares = stack_pos_shares;

    int heap_levels = (n_levels > 512);
    if (heap_levels) {
        pos_active = (uint8_t *)calloc((size_t)n_levels, sizeof(uint8_t));
        pos_price = (double *)malloc((size_t)n_levels * sizeof(double));
        pos_fee = (double *)malloc((size_t)n_levels * sizeof(double));
        pos_rank = (int32_t *)malloc((size_t)n_levels * sizeof(int32_t));
        pos_shares = (int32_t *)malloc((size_t)n_levels * sizeof(int32_t));
        if (!pos_active || !pos_price || !pos_fee || !pos_rank || !pos_shares) {
            free(pos_active); free(pos_price); free(pos_fee); free(pos_rank); free(pos_shares);
            return -1;
        }
    } else {
        memset(pos_active, 0, (size_t)n_levels * sizeof(uint8_t));
    }

    double limit_pct = price_limit_pct > 0.0 ? price_limit_pct : 0.0;
    double stamp_rate = stamp_tax_rate > 0.0 ? stamp_tax_rate : 0.0;
    double transfer_rate = (transfer_fee_pct > 0.0 ? transfer_fee_pct : 0.0) / 100.0;
    double slip = (slippage_pct > 0.0 ? slippage_pct : 0.0) / 100.0;
    int max_pos = max_positions > 0 ? max_positions : 0;
    int t_plus = t_plus_days > 0 ? t_plus_days : 0;
    double gap_frac = gap_pct / 100.0;
    Py_ssize_t n_buyable = n_levels - 1;

    double cash = capital;
    int32_t pos_count = 0;
    int base_active = 0;
    double base_price = 0.0;
    double base_fee = 0.0;
    int32_t base_rank = -1;
    int32_t base_shares = 0;
    double base_target = 0.0;

    int64_t holding_shares = 0;
    double holding_cost = 0.0;
    int has_min_sell = 0;
    double min_sell_level = 0.0;

    double total_fees = 0.0;
    double rate_commission = 0.0;
    double min_fee_surcharge = 0.0;
    int64_t min_fee_trades = 0;
    double realized_pnl = 0.0;
    int64_t realized_trades = 0;
    int64_t win_count = 0;
    int64_t loss_count = 0;
    double gross_profit = 0.0;
    double gross_loss = 0.0;
    double turnover = 0.0;
    int64_t buy_count = 0;
    int64_t sell_count = 0;
    int64_t rounds = 0;
    int64_t skipped_buys = 0;
    int64_t max_holding = 0;
    double max_position_cost = 0.0;
    double min_equity_pnl = 0.0;
    double min_unrealized_pnl = 0.0;
    double init_cost = 0.0;

    int stop_triggered = 0;
    Py_ssize_t stop_bar_idx = -1;
    double stop_fill_price = 0.0;
    int trading_stopped = 0;

    int has_stop = (stop_loss_pct > 0.0);
    double stop_price = has_stop ? levels[0] * (1.0 - stop_loss_pct / 100.0) : 0.0;

    int32_t limit_locked_bars = 0;
    int32_t n_locked_days = 0;
    double peak_equity = capital;
    double inline_mdd_pct = 0.0;
    Py_ssize_t daily_eq_len = 0;
    Py_ssize_t full_eq_len = 0;
    Py_ssize_t trades_len = 0;
    int mem_error = 0;

    CTrade *trades_buf = trades_buf_io ? *trades_buf_io : NULL;
    Py_ssize_t trades_cap = trades_cap_io ? *trades_cap_io : 0;

    #define APPEND_TRADE(tr_val) do { \
        if (record_trades && !mem_error) { \
            if (trades_len >= trades_cap) { \
                Py_ssize_t new_cap = trades_cap > 0 ? trades_cap * 2 : 256; \
                CTrade *nb = (CTrade *)realloc(trades_buf, (size_t)new_cap * sizeof(CTrade)); \
                if (!nb) { mem_error = 1; } else { trades_buf = nb; trades_cap = new_cap; } \
            } \
            if (!mem_error) { trades_buf[trades_len++] = (tr_val); } \
        } \
    } while (0)

    #define REFRESH_MIN_SELL() do { \
        if (pos_count > 0) { \
            double m = INFINITY; \
            for (Py_ssize_t _k = 0; _k < n_buyable; _k++) { \
                if (pos_active[_k] && levels[_k + 1] < m) m = levels[_k + 1]; \
            } \
            has_min_sell = isfinite(m); \
            min_sell_level = m; \
        } else { \
            has_min_sell = 0; \
            min_sell_level = 0.0; \
        } \
    } while (0)

    #define UPDATE_HIGH_WATER() do { \
        int64_t _cnt = (int64_t)pos_count + (base_active ? 1 : 0); \
        if (_cnt > max_holding) max_holding = _cnt; \
        if (holding_cost > max_position_cost) max_position_cost = holding_cost; \
    } while (0)

    #define DO_BUY(idx, cur_rank, b_idx) do { \
        Py_ssize_t _idx = (idx); \
        if (!pos_active[_idx]) { \
            if (max_pos > 0 && ((int64_t)pos_count + (base_active ? 1 : 0)) >= max_pos) { \
                skipped_buys++; \
            } else { \
                double _lv = levels[_idx]; \
                double _fill = _lv * (1.0 + slip); \
                double _amt = _fill * shares; \
                double _fee, _rf, _sur; \
                commission_parts_c(_amt, fee_pct, min_fee, &_fee, &_rf, &_sur); \
                double _xfer = _amt * transfer_rate; \
                double _cost = _amt + _fee + _xfer; \
                if (_cost > cash + 1e-9) { \
                    skipped_buys++; \
                } else { \
                    cash -= _cost; \
                    rate_commission += _rf; \
                    min_fee_surcharge += _sur; \
                    if (_sur > 0.0) min_fee_trades++; \
                    total_fees += _fee + _xfer; \
                    turnover += _amt; \
                    buy_count++; \
                    pos_active[_idx] = 1; \
                    pos_price[_idx] = _fill; \
                    pos_rank[_idx] = (cur_rank); \
                    pos_shares[_idx] = shares; \
                    pos_fee[_idx] = _fee + _xfer; \
                    pos_count++; \
                    holding_shares += shares; \
                    holding_cost += _fill * shares; \
                    REFRESH_MIN_SELL(); \
                    if (record_trades) { \
                        CTrade _tr = { (b_idx), (int32_t)_idx, shares, 0, 0, _lv, _fill, _amt, _fee, _xfer, 0.0, 0.0, 0.0 }; \
                        APPEND_TRADE(_tr); \
                    } \
                    UPDATE_HIGH_WATER(); \
                } \
            } \
        } \
    } while (0)

    #define DO_SELL(idx, sell_px, b_idx, rsn) do { \
        Py_ssize_t _idx = (idx); \
        pos_active[_idx] = 0; \
        pos_count--; \
        int32_t _sh = pos_shares[_idx]; \
        double _pprice = pos_price[_idx]; \
        double _pfee = pos_fee[_idx]; \
        holding_shares -= _sh; \
        holding_cost -= _pprice * _sh; \
        REFRESH_MIN_SELL(); \
        double _fill = (sell_px) * (1.0 - slip); \
        double _amt = _fill * _sh; \
        double _fee, _rf, _sur; \
        commission_parts_c(_amt, fee_pct, min_fee, &_fee, &_rf, &_sur); \
        rate_commission += _rf; \
        min_fee_surcharge += _sur; \
        if (_sur > 0.0) min_fee_trades++; \
        double _stax = _amt * stamp_rate; \
        double _xfer = _amt * transfer_rate; \
        double _proc = _amt - _fee - _stax - _xfer; \
        cash += _proc; \
        total_fees += _fee + _stax + _xfer; \
        turnover += _amt; \
        sell_count++; \
        rounds++; \
        double _cost_basis = _pprice * _sh + _pfee; \
        double _tpnl = _proc - _cost_basis; \
        realized_pnl += _tpnl; \
        realized_trades++; \
        if (_tpnl >= 0.0) { \
            win_count++; \
            gross_profit += _tpnl; \
        } else { \
            loss_count++; \
            gross_loss += fabs(_tpnl); \
        } \
        if (record_trades) { \
            double _ppct = _cost_basis > 0.0 ? _tpnl / _cost_basis * 100.0 : 0.0; \
            CTrade _tr = { (b_idx), (int32_t)_idx, _sh, 1, (rsn), 0.0, _fill, _amt, _fee, _xfer, _stax, _tpnl, _ppct }; \
            APPEND_TRADE(_tr); \
        } \
    } while (0)

    #define DO_SELL_BASE(sell_px, b_idx, rsn) do { \
        if (base_active) { \
            holding_shares -= base_shares; \
            holding_cost -= base_price * base_shares; \
            double _fill = (sell_px) * (1.0 - slip); \
            double _amt = _fill * base_shares; \
            double _fee, _rf, _sur; \
            commission_parts_c(_amt, fee_pct, min_fee, &_fee, &_rf, &_sur); \
            rate_commission += _rf; \
            min_fee_surcharge += _sur; \
            if (_sur > 0.0) min_fee_trades++; \
            double _stax = _amt * stamp_rate; \
            double _xfer = _amt * transfer_rate; \
            double _proc = _amt - _fee - _stax - _xfer; \
            cash += _proc; \
            total_fees += _fee + _stax + _xfer; \
            turnover += _amt; \
            sell_count++; \
            double _cost_basis = base_price * base_shares + base_fee; \
            double _tpnl = _proc - _cost_basis; \
            realized_pnl += _tpnl; \
            realized_trades++; \
            if (_tpnl >= 0.0) { \
                win_count++; \
                gross_profit += _tpnl; \
            } else { \
                loss_count++; \
                gross_loss += fabs(_tpnl); \
            } \
            if (record_trades) { \
                double _ppct = _cost_basis > 0.0 ? _tpnl / _cost_basis * 100.0 : 0.0; \
                CTrade _tr = { (b_idx), -1, base_shares, 1, (rsn), 0.0, _fill, _amt, _fee, _xfer, _stax, _tpnl, _ppct }; \
                APPEND_TRADE(_tr); \
            } \
            base_active = 0; \
        } \
    } while (0)

    #define LIQUIDATE(px, cur_rank, b_idx, rsn) do { \
        for (Py_ssize_t _li = 0; _li < n_buyable; _li++) { \
            if (pos_active[_li] && (t_plus <= 0 || pos_rank[_li] < (cur_rank))) { \
                DO_SELL(_li, (px), (b_idx), (rsn)); \
            } \
        } \
        if (base_active && (t_plus <= 0 || base_rank < (cur_rank))) { \
            DO_SELL_BASE((px), (b_idx), (rsn)); \
        } \
    } while (0)

    double first_open = bars->open[start_bar];
    if (auto_base_from_price && first_open > 0.0) {
        for (Py_ssize_t idx = 0; idx < n_buyable; idx++) {
            double lv = levels[idx];
            if (lv >= first_open) {
                if (max_pos > 0 && ((int64_t)pos_count + (base_active ? 1 : 0)) >= max_pos) break;
                double fill = first_open * (1.0 + slip);
                double amount = fill * shares;
                double fee, rate_fee, surcharge;
                commission_parts_c(amount, fee_pct, min_fee, &fee, &rate_fee, &surcharge);
                double xfer = amount * transfer_rate;
                double cost = amount + fee + xfer;
                if (cost > cash + 1e-9) { skipped_buys++; break; }
                cash -= cost;
                rate_commission += rate_fee;
                min_fee_surcharge += surcharge;
                if (surcharge > 0.0) min_fee_trades++;
                total_fees += fee + xfer;
                turnover += amount;
                buy_count++;
                init_cost += cost;
                pos_active[idx] = 1;
                pos_price[idx] = fill;
                pos_rank[idx] = -1;
                pos_shares[idx] = shares;
                pos_fee[idx] = fee + xfer;
                pos_count++;
                holding_shares += shares;
                holding_cost += fill * shares;
                REFRESH_MIN_SELL();
                if (record_trades) {
                    CTrade tr = { start_bar, (int32_t)idx, shares, 0, 4, lv, fill, amount, fee, xfer, 0.0, 0.0, 0.0 };
                    APPEND_TRADE(tr);
                }
                UPDATE_HIGH_WATER();
            }
        }
    } else if (init_position_pct > 0.0 && first_open > 0.0) {
        double capped_pct = init_position_pct < 1.0 ? init_position_pct : 1.0;
        double budget = capital * capped_pct;
        int32_t init_shares = (int32_t)(floor(budget / (first_open * (1.0 + fee_pct / 100.0)) / 100.0)) * 100;
        if (init_shares > 0) {
            double fill = first_open * (1.0 + slip);
            double amount = fill * init_shares;
            double fee, rate_fee, surcharge;
            commission_parts_c(amount, fee_pct, min_fee, &fee, &rate_fee, &surcharge);
            double xfer = amount * transfer_rate;
            double cost = amount + fee + xfer;
            if (cost <= cash + 1e-9) {
                cash -= cost;
                rate_commission += rate_fee;
                min_fee_surcharge += surcharge;
                if (surcharge > 0.0) min_fee_trades++;
                total_fees += fee + xfer;
                turnover += amount;
                double min_t = fill * (1.0 + gap_frac);
                double target = levels[n_levels - 1] > min_t ? levels[n_levels - 1] : min_t;
                for (Py_ssize_t k = 0; k < n_levels; k++) {
                    if (levels[k] >= min_t) { target = levels[k]; break; }
                }
                base_active = 1;
                base_price = fill;
                base_rank = -1;
                base_shares = init_shares;
                base_fee = fee + xfer;
                base_target = target;
                holding_shares += init_shares;
                holding_cost += fill * init_shares;
                buy_count++;
                init_cost = cost;
                if (record_trades) {
                    CTrade tr = { start_bar, -1, init_shares, 0, 5, first_open, fill, amount, fee, xfer, 0.0, 0.0, 0.0 };
                    APPEND_TRADE(tr);
                }
                UPDATE_HIGH_WATER();
            }
        }
    }

    int has_prev_close = 0;
    double prev_close = 0.0;
    int32_t daily_pending_day_id = -1;
    double daily_pending_equity = 0.0;
    double bracket_lo = -INFINITY;
    double bracket_hi = -INFINITY;

    #define RECORD_BAR(close_px, d_id, b_idx) do { \
        double _pv = (double)holding_shares * (close_px); \
        double _eq = cash + _pv; \
        double _eq_r = round2_c(_eq); \
        if (_eq_r > peak_equity) { \
            peak_equity = _eq_r; \
        } else if (peak_equity > 0.0) { \
            double _dd = (peak_equity - _eq_r) / peak_equity * 100.0; \
            if (_dd > inline_mdd_pct) inline_mdd_pct = _dd; \
        } \
        double _epnl = _eq - capital; \
        if (_epnl < min_equity_pnl) min_equity_pnl = _epnl; \
        double _unr = (close_px) * (double)holding_shares - holding_cost; \
        if (_unr < min_unrealized_pnl) min_unrealized_pnl = _unr; \
        if (daily_equity_only) { \
            if (daily_pending_day_id < 0) { \
                daily_pending_day_id = (d_id); \
                daily_pending_equity = _eq_r; \
            } else if ((d_id) == daily_pending_day_id) { \
                daily_pending_equity = _eq_r; \
            } else { \
                daily_eq[daily_eq_len].day_id = daily_pending_day_id; \
                daily_eq[daily_eq_len].equity = daily_pending_equity; \
                daily_eq_len++; \
                daily_pending_day_id = (d_id); \
                daily_pending_equity = _eq_r; \
            } \
        } else { \
            full_eq[full_eq_len].bar_idx = (b_idx); \
            full_eq[full_eq_len].day_id = (d_id); \
            full_eq[full_eq_len].equity = _eq_r; \
            full_eq[full_eq_len].price = (close_px); \
            full_eq[full_eq_len].pos_value = round2_c(_pv); \
            full_eq_len++; \
        } \
    } while (0)

    const double *b_open = bars->open;
    const double *b_close = bars->close;
    const double *b_high = bars->high;
    const double *b_low = bars->low;
    const double *b_vol = bars->volume;
    const double *b_pdc = bars->prev_day_close;
    const int32_t *b_did = bars->day_id;
    const int32_t *b_drank = bars->day_rank;
    const int32_t first_did = b_did[start_bar];
    int32_t last_seen_did = -1;
    int slice_trading_days = 0;

    for (Py_ssize_t bar_index = start_bar; bar_index < end_bar; bar_index++) {
        double o = b_open[bar_index];
        double c = b_close[bar_index];
        double h = b_high[bar_index];
        double low = b_low[bar_index];
        double volume = b_vol[bar_index];
        int32_t cur_did = b_did[bar_index];
        int32_t cur_rank = b_drank[bar_index];
        double day_prev_close = (start_bar > 0 && cur_did == first_did) ? NAN : b_pdc[bar_index];
        if (cur_did != last_seen_did) {
            slice_trading_days++;
            last_seen_did = cur_did;
        }

        if (!isnan(volume) && volume <= 0.0) {
            RECORD_BAR(c, cur_did, bar_index);
            prev_close = c;
            has_prev_close = 1;
            bracket_lo = -INFINITY;
            bracket_hi = -INFINITY;
            continue;
        }

        if (limit_pct > 0.0 && !isnan(day_prev_close) && day_prev_close > 0.0) {
            int flat_bar = (h - low) <= 1e-9;
            double move_pct = fabs(c / day_prev_close - 1.0) * 100.0;
            if (flat_bar && move_pct >= limit_pct - 1e-9) {
                limit_locked_bars++;
                if (locked_day_seen && !locked_day_seen[cur_did]) {
                    locked_day_seen[cur_did] = 1;
                    locked_day_ids[n_locked_days++] = cur_did;
                }
                RECORD_BAR(c, cur_did, bar_index);
                prev_close = c;
                has_prev_close = 1;
                continue;
            }
        }

        int has_limit_down = (limit_pct > 0.0 && !isnan(day_prev_close) && day_prev_close > 0.0);
        double limit_down_px = has_limit_down ? day_prev_close * (1.0 - limit_pct / 100.0) : 0.0;

        if (trading_stopped) {
            if ((pos_count > 0 || base_active) && (!has_limit_down || o > limit_down_px + 1e-9)) {
                LIQUIDATE(o, cur_rank, bar_index, 3);
            }
            RECORD_BAR(c, cur_did, bar_index);
            prev_close = c;
            has_prev_close = 1;
            bracket_lo = -INFINITY;
            bracket_hi = -INFINITY;
            continue;
        }

        if (has_stop && o <= stop_price) {
            int can_liq = (!has_limit_down || o > limit_down_px + 1e-9);
            if (can_liq) {
                LIQUIDATE(o, cur_rank, bar_index, 2);
            }
            trading_stopped = 1;
            stop_triggered = 1;
            stop_bar_idx = bar_index;
            stop_fill_price = can_liq ? o : 0.0;
            RECORD_BAR(c, cur_did, bar_index);
            prev_close = c;
            has_prev_close = 1;
            bracket_lo = -INFINITY;
            bracket_hi = -INFINITY;
            continue;
        }

        if (has_prev_close) {
            double b_min = prev_close < o ? prev_close : o;
            if (low < b_min) b_min = low;
            if (c < b_min) b_min = c;
            double b_max = prev_close > o ? prev_close : o;
            if (h > b_max) b_max = h;
            if (c > b_max) b_max = c;
            if (b_min > bracket_lo && b_max < bracket_hi &&
                (!has_stop || b_min > stop_price) &&
                (!has_min_sell || b_max < min_sell_level) &&
                (!base_active || b_max < base_target)) {
                RECORD_BAR(c, cur_did, bar_index);
                prev_close = c;
                continue;
            }
        }

        if (has_min_sell && o >= min_sell_level) {
            for (Py_ssize_t i = 0; i < n_buyable; i++) {
                if (pos_active[i] && levels[i + 1] <= o && (t_plus <= 0 || pos_rank[i] < cur_rank)) {
                    DO_SELL(i, o, bar_index, 1);
                }
            }
        }
        if (base_active && base_target <= o && (t_plus <= 0 || base_rank < cur_rank)) {
            DO_SELL_BASE(o, bar_index, 1);
        }

        double start = has_prev_close ? prev_close : o;
        double point2, point3;
        if (c >= o) { point2 = low; point3 = h; }
        else { point2 = h; point3 = low; }
        double seg_points[4] = { o, point2, point3, c };
        double segment_prev = start;
        for (int seg = 0; seg < 4; seg++) {
            double point = seg_points[seg];
            if (point < segment_prev) {
                if (has_stop && point <= stop_price && stop_price < segment_prev) {
                    int32_t hi = bisect_right_d(levels, n_buyable, segment_prev);
                    int32_t lo = bisect_right_d(levels, n_buyable, stop_price);
                    for (int32_t i = hi - 1; i >= lo; i--) {
                        if (!pos_active[i]) DO_BUY(i, cur_rank, bar_index);
                    }
                    int can_liq = (!has_limit_down || stop_price > limit_down_px + 1e-9);
                    if (can_liq) LIQUIDATE(stop_price, cur_rank, bar_index, 2);
                    trading_stopped = 1;
                    stop_triggered = 1;
                    stop_bar_idx = bar_index;
                    stop_fill_price = can_liq ? stop_price : 0.0;
                    break;
                }
                int32_t hi = bisect_right_d(levels, n_buyable, segment_prev);
                int32_t lo = bisect_left_d(levels, n_buyable, point);
                for (int32_t i = hi - 1; i >= lo; i--) {
                    if (!pos_active[i]) DO_BUY(i, cur_rank, bar_index);
                }
            } else if (point > segment_prev) {
                if (pos_count > 0 || base_active) {
                    int32_t hi = bisect_right_d(levels, n_levels, point);
                    int32_t lo = bisect_right_d(levels, n_levels, segment_prev);
                    for (int32_t j = lo; j < hi; j++) {
                        int32_t i = j - 1;
                        if (i >= 0 && i < n_buyable && pos_active[i] && (t_plus <= 0 || pos_rank[i] < cur_rank)) {
                            DO_SELL(i, levels[j], bar_index, 0);
                        }
                    }
                    if (base_active && (t_plus <= 0 || base_rank < cur_rank)) {
                        if (segment_prev < base_target && base_target <= point) {
                            DO_SELL_BASE(base_target, bar_index, 0);
                        }
                    }
                }
            }
            segment_prev = point;
        }

        RECORD_BAR(c, cur_did, bar_index);
        prev_close = c;
        has_prev_close = 1;
        if (!(bracket_lo < c && c < bracket_hi)) {
            int32_t b_idx = bisect_right_d(levels, n_levels, c);
            bracket_lo = b_idx > 0 ? levels[b_idx - 1] : -INFINITY;
            bracket_hi = b_idx < n_levels ? levels[b_idx] : INFINITY;
        }
    }

    if (daily_equity_only && daily_pending_day_id >= 0) {
        daily_eq[daily_eq_len].day_id = daily_pending_day_id;
        daily_eq[daily_eq_len].equity = daily_pending_equity;
        daily_eq_len++;
    }

    double final_close = b_close[end_bar - 1];
    double final_pv = 0.0;
    for (Py_ssize_t i = 0; i < n_buyable; i++) {
        if (pos_active[i]) final_pv += (double)pos_shares[i] * final_close;
    }
    if (base_active) final_pv += (double)base_shares * final_close;

    #undef APPEND_TRADE
    #undef REFRESH_MIN_SELL
    #undef UPDATE_HIGH_WATER
    #undef DO_BUY
    #undef DO_SELL
    #undef DO_SELL_BASE
    #undef LIQUIDATE
    #undef RECORD_BAR

    if (heap_levels) {
        free(pos_active); free(pos_price); free(pos_fee); free(pos_rank); free(pos_shares);
    }
    if (trades_buf_io) {
        *trades_buf_io = trades_buf;
        *trades_cap_io = trades_cap;
    }
    if (mem_error) return -1;

    int td_total = trading_days_override > 0 ? trading_days_override : slice_trading_days;
    double final_equity = cash + final_pv;
    double net_profit = final_equity - capital;

    res->rounds = rounds;
    res->buy_count = buy_count;
    res->sell_count = sell_count;
    res->net_profit = net_profit;
    res->return_pct = capital ? (net_profit / capital * 100.0) : 0.0;
    res->annual_pct = annualized_pct_c(final_equity, capital, td_total);
    res->max_holding = max_holding;
    res->max_position_cost = max_position_cost;
    res->inline_mdd_pct = inline_mdd_pct;
    res->pos_count = pos_count + (base_active ? 1 : 0);
    res->holding_shares = holding_shares;
    res->final_pv = final_pv;
    res->cash = cash;
    res->min_unrealized_pnl = min_unrealized_pnl;
    res->min_equity_pnl = min_equity_pnl;
    res->total_fees = total_fees;
    res->rate_commission = rate_commission;
    res->min_fee_surcharge = min_fee_surcharge;
    res->min_fee_trades = min_fee_trades;
    res->realized_pnl = realized_pnl;
    res->skipped_buys = skipped_buys;
    res->stop_triggered = stop_triggered;
    res->stop_bar_idx = stop_bar_idx;
    res->stop_price = has_stop ? stop_price : 0.0;
    res->stop_fill_price = stop_fill_price;
    res->init_cost = init_cost;
    res->turnover = turnover;
    res->realized_trades = realized_trades;
    res->win_count = win_count;
    res->loss_count = loss_count;
    res->gross_profit = gross_profit;
    res->gross_loss = gross_loss;
    res->trading_days_total = td_total;
    res->limit_pct = limit_pct;
    res->limit_locked_bars = limit_locked_bars;
    res->n_locked_days = n_locked_days;
    res->daily_eq_len = daily_eq_len;
    res->full_eq_len = full_eq_len;
    res->trades_len = trades_len;
    return 0;
}

static inline int set_k_float(PyObject *d, PyObject *k, double val) {
    PyObject *v = PyFloat_FromDouble(val);
    if (!v) return -1;
    int rc = PyDict_SetItem(d, k, v);
    Py_DECREF(v);
    return rc;
}

static inline int set_k_long(PyObject *d, PyObject *k, long long val) {
    PyObject *v = PyLong_FromLongLong(val);
    if (!v) return -1;
    int rc = PyDict_SetItem(d, k, v);
    Py_DECREF(v);
    return rc;
}

static PyObject *py_run_backtest_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *capsule, *unique_days_tuple, *rows_obj, *levels_obj;
    double capital, gap_pct, fee_pct, min_fee, init_position_pct, stop_loss_pct;
    double slippage_pct, price_limit_pct, stamp_tax_rate, transfer_fee_pct;
    int shares, max_positions, t_plus_days, record_trades, daily_equity_only, auto_base_from_price;
    int trading_days_total;

    if (!PyArg_ParseTuple(
            args, "OOOdiOdidddddidddippp",
            &capsule, &unique_days_tuple, &rows_obj,
            &capital, &shares, &levels_obj, &gap_pct, &trading_days_total,
            &fee_pct, &min_fee, &init_position_pct, &stop_loss_pct,
            &slippage_pct, &max_positions, &price_limit_pct,
            &stamp_tax_rate, &transfer_fee_pct, &t_plus_days,
            &record_trades, &daily_equity_only, &auto_base_from_price)) {
        return NULL;
    }

    PreparedBarsC *bars = (PreparedBarsC *)PyCapsule_GetPointer(capsule, CAPSULE_NAME);
    if (!bars) return NULL;

    PyObject *levels_seq = PySequence_Fast(levels_obj, "levels must be a sequence");
    if (!levels_seq) return NULL;
    Py_ssize_t n_levels = PySequence_Fast_GET_SIZE(levels_seq);
    if (bars->n_bars <= 0 || capital <= 0.0 || shares <= 0 || n_levels < 2) {
        Py_DECREF(levels_seq);
        Py_RETURN_NONE;
    }

    double stack_levels[512];
    double *levels = stack_levels;
    int heap_levels = (n_levels > 512);
    if (heap_levels) {
        levels = (double *)malloc((size_t)n_levels * sizeof(double));
        if (!levels) { Py_DECREF(levels_seq); return PyErr_NoMemory(); }
    }
    PyObject **lv_items = PySequence_Fast_ITEMS(levels_seq);
    for (Py_ssize_t i = 0; i < n_levels; i++) {
        levels[i] = PyFloat_AsDouble(lv_items[i]);
        if (PyErr_Occurred()) {
            Py_DECREF(levels_seq);
            if (heap_levels) free(levels);
            return NULL;
        }
    }
    Py_DECREF(levels_seq);

    int32_t n_days = bars->n_days > 0 ? bars->n_days : 1;
    uint8_t *locked_day_seen = (uint8_t *)calloc((size_t)n_days, sizeof(uint8_t));
    int32_t *locked_day_ids = (int32_t *)malloc((size_t)n_days * sizeof(int32_t));
    CDailyEqPoint *daily_eq = daily_equity_only ? (CDailyEqPoint *)malloc((size_t)n_days * sizeof(CDailyEqPoint)) : NULL;
    CFullEqPoint *full_eq = daily_equity_only ? NULL : (CFullEqPoint *)malloc((size_t)bars->n_bars * sizeof(CFullEqPoint));
    CTrade *trades_buf = record_trades ? (CTrade *)malloc(256 * sizeof(CTrade)) : NULL;
    Py_ssize_t trades_cap = record_trades ? 256 : 0;

    if (!locked_day_seen || !locked_day_ids ||
        (daily_equity_only && !daily_eq) ||
        (!daily_equity_only && !full_eq) ||
        (record_trades && !trades_buf)) {
        free(locked_day_seen); free(locked_day_ids);
        free(daily_eq); free(full_eq); free(trades_buf);
        if (heap_levels) free(levels);
        return PyErr_NoMemory();
    }

    SimResult sim;
    int rc;
    Py_BEGIN_ALLOW_THREADS
    rc = simulate_core(
        bars, 0, bars->n_bars, capital, shares, levels, n_levels, gap_pct,
        fee_pct, min_fee, init_position_pct, stop_loss_pct, slippage_pct,
        max_positions, price_limit_pct, stamp_tax_rate, transfer_fee_pct,
        t_plus_days, record_trades, daily_equity_only, auto_base_from_price,
        trading_days_total, locked_day_seen, locked_day_ids,
        daily_eq, full_eq, &trades_buf, &trades_cap, &sim
    );
    Py_END_ALLOW_THREADS

    if (heap_levels) free(levels);
    if (rc != 0) {
        free(locked_day_seen); free(locked_day_ids);
        free(daily_eq); free(full_eq); free(trades_buf);
        return PyErr_NoMemory();
    }

    PyObject *eq_list = NULL;
    if (daily_equity_only) {
        eq_list = PyList_New(sim.daily_eq_len);
        if (eq_list) {
            for (Py_ssize_t i = 0; i < sim.daily_eq_len; i++) {
                PyObject *d = _PyDict_NewPresized(2);
                PyObject *eq_v = PyFloat_FromDouble(daily_eq[i].equity);
                if (!d || !eq_v) { Py_XDECREF(d); Py_XDECREF(eq_v); Py_DECREF(eq_list); eq_list = NULL; break; }
                PyDict_SetItem(d, K_TD, PyTuple_GET_ITEM(unique_days_tuple, daily_eq[i].day_id));
                PyDict_SetItem(d, K_EQ, eq_v);
                Py_DECREF(eq_v);
                PyList_SET_ITEM(eq_list, i, d);
            }
        }
        free(daily_eq);
    } else {
        eq_list = PyList_New(sim.full_eq_len);
        if (eq_list) {
            for (Py_ssize_t i = 0; i < sim.full_eq_len; i++) {
                PyObject *d = _PyDict_NewPresized(7);
                if (!d) { Py_DECREF(eq_list); eq_list = NULL; break; }
                PyObject *row_tup = PyTuple_GET_ITEM(rows_obj, full_eq[i].bar_idx);
                PyObject *stamp = PyTuple_GET_ITEM(row_tup, 6);
                PyObject *day_str = PyTuple_GET_ITEM(unique_days_tuple, full_eq[i].day_id);
                PyDict_SetItem(d, K_DATE, stamp);
                PyDict_SetItem(d, K_TS, stamp);
                PyDict_SetItem(d, K_TD, day_str);
                set_k_float(d, K_EQ, full_eq[i].equity);
                set_k_float(d, K_PX, full_eq[i].price);
                set_k_float(d, K_CL, full_eq[i].price);
                set_k_float(d, K_PV, full_eq[i].pos_value);
                PyList_SET_ITEM(eq_list, i, d);
            }
        }
        free(full_eq);
    }
    if (!eq_list) {
        free(trades_buf); free(locked_day_seen); free(locked_day_ids);
        return NULL;
    }

    PyObject *trades_list = PyList_New(record_trades ? sim.trades_len : 0);
    if (!trades_list) {
        Py_DECREF(eq_list); free(trades_buf); free(locked_day_seen); free(locked_day_ids);
        return NULL;
    }
    if (record_trades && sim.trades_len > 0) {
        for (Py_ssize_t i = 0; i < sim.trades_len; i++) {
            const CTrade *tr = &trades_buf[i];
            PyObject *d = _PyDict_NewPresized(13);
            if (!d) { Py_DECREF(trades_list); trades_list = NULL; break; }
            PyObject *row_tup = PyTuple_GET_ITEM(rows_obj, tr->bar_idx);
            PyDict_SetItem(d, K_TS, PyTuple_GET_ITEM(row_tup, 6));
            PyDict_SetItem(d, K_TD, PyTuple_GET_ITEM(row_tup, 5));
            PyDict_SetItem(d, K_SIDE, tr->side == 0 ? S_BUY : S_SELL);
            PyDict_SetItem(d, K_REASON, S_REASONS[tr->reason]);
            set_k_long(d, K_LEVEL_IDX, tr->level_idx);
            if (tr->side == 0) set_k_float(d, K_LEVEL_PX, round4_c(tr->level_price));
            set_k_float(d, K_PX, round4_c(tr->price));
            set_k_long(d, K_SHARES, tr->shares);
            set_k_float(d, K_AMOUNT, round2_c(tr->amount));
            set_k_float(d, K_FEE, round2_c(tr->fee));
            set_k_float(d, K_XFER, round4_c(tr->transfer_fee));
            set_k_float(d, K_STAX, round4_c(tr->stamp_tax));
            set_k_float(d, K_PNL, round2_c(tr->pnl));
            if (tr->side == 1) set_k_float(d, K_PNL_PCT, round4_c(tr->pnl_pct));
            PyList_SET_ITEM(trades_list, i, d);
        }
    }
    free(trades_buf);
    if (!trades_list) {
        Py_DECREF(eq_list); free(locked_day_seen); free(locked_day_ids);
        return NULL;
    }

    PyObject *locked_days_list = PyList_New(sim.n_locked_days);
    if (!locked_days_list) {
        Py_DECREF(eq_list); Py_DECREF(trades_list); free(locked_day_seen); free(locked_day_ids);
        return NULL;
    }
    for (int32_t i = 0; i < sim.n_locked_days; i++) {
        PyObject *ds = PyTuple_GET_ITEM(unique_days_tuple, locked_day_ids[i]);
        Py_INCREF(ds);
        PyList_SET_ITEM(locked_days_list, i, ds);
    }
    free(locked_day_seen);
    free(locked_day_ids);

    PyObject *stop_date_obj = Py_None;
    if (sim.stop_bar_idx >= 0) {
        stop_date_obj = PyTuple_GET_ITEM(PyTuple_GET_ITEM(rows_obj, sim.stop_bar_idx), 6);
    }

    PyObject *empty_re = PyList_New(0);
    PyObject *out = _PyDict_NewPresized(44);
    if (!out || !empty_re) {
        Py_XDECREF(out); Py_XDECREF(empty_re);
        Py_DECREF(eq_list); Py_DECREF(trades_list); Py_DECREF(locked_days_list);
        return NULL;
    }

    int err = 0;
    err |= set_k_long(out, K_ROUNDS, sim.rounds);
    err |= set_k_long(out, K_BUY_COUNT, sim.buy_count);
    err |= set_k_long(out, K_SELL_COUNT, sim.sell_count);
    err |= set_k_float(out, K_NET_PROFIT, sim.net_profit);
    err |= set_k_float(out, K_RETURN_PCT, sim.return_pct);
    err |= set_k_float(out, K_ANNUAL_PCT, sim.annual_pct);
    err |= set_k_long(out, K_MAX_HOLDING_CNT, sim.max_holding);
    err |= set_k_float(out, K_MAX_POSITION_COST, sim.max_position_cost);
    err |= set_k_float(out, K_MAX_DRAWDOWN_PCT, sim.inline_mdd_pct);
    err |= set_k_long(out, K_END_HOLDING, sim.pos_count);
    err |= set_k_long(out, K_END_HOLDING_QTY, sim.holding_shares);
    err |= set_k_float(out, K_END_HOLDING_VALUE, sim.final_pv);
    err |= set_k_float(out, K_END_CASH, sim.cash);
    err |= set_k_float(out, K_MIN_FLOAT_PNL, sim.min_unrealized_pnl);
    err |= set_k_float(out, K_MIN_EQUITY_PNL, sim.min_equity_pnl);
    err |= set_k_float(out, K_TOTAL_FEES, sim.total_fees);
    err |= set_k_float(out, K_RATE_COMMISSION, sim.rate_commission);
    err |= set_k_float(out, K_MIN_FEE_SURCHARGE, sim.min_fee_surcharge);
    err |= set_k_long(out, K_MIN_FEE_TRADES, sim.min_fee_trades);
    err |= set_k_float(out, K_MIN_FEE_SURCHARGE_PCT, sim.total_fees > 0.0 ? (sim.min_fee_surcharge / sim.total_fees * 100.0) : 0.0);
    err |= set_k_float(out, K_REALIZED_PNL, sim.realized_pnl);
    err |= set_k_float(out, K_UNREALIZED_PNL, sim.net_profit - sim.realized_pnl);
    err |= set_k_long(out, K_SKIPPED_BUYS, sim.skipped_buys);
    err |= PyDict_SetItem(out, K_STOP_TRIGGERED, sim.stop_triggered ? Py_True : Py_False);
    err |= PyDict_SetItem(out, K_STOP_DATE, stop_date_obj);
    err |= set_k_float(out, K_STOP_PRICE, sim.stop_price);
    err |= set_k_float(out, K_STOP_FILL_PRICE, sim.stop_fill_price);
    err |= set_k_float(out, K_INIT_COST, sim.init_cost);
    err |= set_k_float(out, K_TURNOVER, sim.turnover);
    err |= set_k_long(out, K_REALIZED_TRADES, sim.realized_trades);
    err |= set_k_long(out, K_WIN_COUNT, sim.win_count);
    err |= set_k_long(out, K_LOSS_COUNT, sim.loss_count);
    err |= set_k_float(out, K_GROSS_PROFIT, sim.gross_profit);
    err |= set_k_float(out, K_GROSS_LOSS, sim.gross_loss);
    err |= set_k_long(out, K_TRADING_DAYS, sim.trading_days_total);
    err |= set_k_float(out, K_PRICE_LIMIT_PCT, sim.limit_pct);
    err |= set_k_long(out, K_LIMIT_LOCKED_BARS, sim.limit_locked_bars);
    err |= PyDict_SetItem(out, K_LIMIT_LOCKED_DAYS, locked_days_list);
    err |= PyDict_SetItem(out, K_EQUITY_CURVE, eq_list);
    err |= PyDict_SetItem(out, K_TRADES, trades_list);
    err |= set_k_long(out, K_REANCHOR_COUNT, 0);
    err |= set_k_float(out, K_REANCHOR_FEES, 0.0);
    err |= set_k_float(out, K_REANCHOR_TURNOVER, 0.0);
    err |= PyDict_SetItem(out, K_REANCHOR_EVENTS, empty_re);

    Py_DECREF(empty_re);
    Py_DECREF(locked_days_list);
    Py_DECREF(eq_list);
    Py_DECREF(trades_list);
    if (err) { Py_DECREF(out); return NULL; }
    return out;
}

/* Zero-dict slice simulation + metric calculation directly in C (GIL released).
 * Matches metrics.compute_metrics(engine.run_backtest(..., record_trades=False, daily_equity_only=True), capital)
 * bit-for-bit without allocating any intermediate equity_curve dicts.
 */
static PyObject *py_run_backtest_slice_metrics_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *capsule, *levels_obj;
    Py_ssize_t start_bar, end_bar;
    double capital, gap_pct, fee_pct, min_fee, init_position_pct, stop_loss_pct;
    double slippage_pct, price_limit_pct, stamp_tax_rate, transfer_fee_pct;
    int shares, max_positions, t_plus_days, auto_base_from_price;

    if (!PyArg_ParseTuple(
            args, "OnndiOddddddidddip",
            &capsule, &start_bar, &end_bar,
            &capital, &shares, &levels_obj, &gap_pct,
            &fee_pct, &min_fee, &init_position_pct, &stop_loss_pct,
            &slippage_pct, &max_positions, &price_limit_pct,
            &stamp_tax_rate, &transfer_fee_pct, &t_plus_days,
            &auto_base_from_price)) {
        return NULL;
    }

    PreparedBarsC *bars = (PreparedBarsC *)PyCapsule_GetPointer(capsule, CAPSULE_NAME);
    if (!bars) return NULL;
    if (start_bar < 0) start_bar = 0;
    if (end_bar > bars->n_bars) end_bar = bars->n_bars;

    PyObject *levels_seq = PySequence_Fast(levels_obj, "levels must be a sequence");
    if (!levels_seq) return NULL;
    Py_ssize_t n_levels = PySequence_Fast_GET_SIZE(levels_seq);
    if (start_bar >= end_bar || capital <= 0.0 || shares <= 0 || n_levels < 2) {
        Py_DECREF(levels_seq);
        Py_RETURN_NONE;
    }

    double stack_levels[512];
    double *levels = stack_levels;
    int heap_levels = (n_levels > 512);
    if (heap_levels) {
        levels = (double *)malloc((size_t)n_levels * sizeof(double));
        if (!levels) { Py_DECREF(levels_seq); return PyErr_NoMemory(); }
    }
    PyObject **lv_items = PySequence_Fast_ITEMS(levels_seq);
    for (Py_ssize_t i = 0; i < n_levels; i++) {
        levels[i] = PyFloat_AsDouble(lv_items[i]);
        if (PyErr_Occurred()) {
            Py_DECREF(levels_seq);
            if (heap_levels) free(levels);
            return NULL;
        }
    }
    Py_DECREF(levels_seq);

    int32_t max_days = bars->n_days > 0 ? bars->n_days : 1;
    CDailyEqPoint stack_deq[512];
    CDailyEqPoint *daily_eq = max_days <= 512 ? stack_deq : (CDailyEqPoint *)malloc((size_t)max_days * sizeof(CDailyEqPoint));
    double stack_ret[512];
    double *rets = max_days <= 512 ? stack_ret : (double *)malloc((size_t)max_days * sizeof(double));
    if (!daily_eq || !rets) {
        if (daily_eq != stack_deq) free(daily_eq);
        if (rets != stack_ret) free(rets);
        if (heap_levels) free(levels);
        return PyErr_NoMemory();
    }

    SimResult sim;
    int rc;
    double sharpe = 0.0, sortino = 0.0;

    Py_BEGIN_ALLOW_THREADS
    rc = simulate_core(
        bars, start_bar, end_bar, capital, shares, levels, n_levels, gap_pct,
        fee_pct, min_fee, init_position_pct, stop_loss_pct, slippage_pct,
        max_positions, price_limit_pct, stamp_tax_rate, transfer_fee_pct,
        t_plus_days, 0, 1, auto_base_from_price, 0,
        NULL, NULL, daily_eq, NULL, NULL, NULL, &sim
    );
    if (rc == 0 && sim.daily_eq_len >= 3) {
        Py_ssize_t nr = 0;
        for (Py_ssize_t i = 1; i < sim.daily_eq_len; i++) {
            double prev = daily_eq[i - 1].equity;
            if (prev > 0.0) {
                rets[nr++] = daily_eq[i].equity / prev - 1.0;
            }
        }
        if (nr >= 2) {
            double mean = neumaier_sum(rets, nr) / (double)nr;
            double ss = neumaier_sq_diff_sum(rets, nr, mean);
            double stdev = sqrt(ss / (double)(nr - 1));
            if (stdev > 0.0) {
                double v = mean / stdev * sqrt(243.0);
                if (isfinite(v)) sharpe = v;
            }
            /* Sortino */
            double dsum = 0.0, dc = 0.0;
            for (Py_ssize_t i = 0; i < nr; i++) {
                if (rets[i] < 0.0) {
                    double x = rets[i] * rets[i];
                    double t = dsum + x;
                    if (fabs(dsum) >= fabs(x)) dc += (dsum - t) + x;
                    else dc += (x - t) + dsum;
                    dsum = t;
                }
            }
            double downside_dev = sqrt((dsum + dc) / (double)nr);
            if (downside_dev > 0.0) {
                double v = mean / downside_dev * sqrt(243.0);
                if (isfinite(v)) sortino = v;
            }
        }
    }
    Py_END_ALLOW_THREADS

    if (daily_eq != stack_deq) free(daily_eq);
    if (rets != stack_ret) free(rets);
    if (heap_levels) free(levels);
    if (rc != 0) return PyErr_NoMemory();

    double td = (double)sim.trading_days_total;
    double realized_ret_pct = capital > 0.0 ? (sim.realized_pnl / capital * 100.0) : 0.0;
    double realized_annual = td > 0.0 ? (realized_ret_pct * 243.0 / td) : 0.0;
    if (!isfinite(realized_annual)) realized_annual = 0.0;
    double total_annual = isfinite(sim.annual_pct) ? sim.annual_pct : 0.0;
    double calmar = sim.inline_mdd_pct > 0.0 ? (total_annual / sim.inline_mdd_pct) : 0.0;
    if (!isfinite(calmar)) calmar = 0.0;
    double win_rate = sim.realized_trades ? ((double)sim.win_count / (double)sim.realized_trades * 100.0) : 0.0;
    double exposure = capital > 0.0 ? (sim.max_position_cost / capital * 100.0) : 0.0;
    double min_fee_sur_pct = sim.total_fees > 0.0 ? (sim.min_fee_surcharge / sim.total_fees * 100.0) : 0.0;

    PyObject *out = _PyDict_NewPresized(22);
    if (!out) return NULL;
    int err = 0;
    err |= set_k_float(out, KM_REALIZED_ANNUAL, realized_annual);
    err |= set_k_float(out, KM_TOTAL_ANNUAL, total_annual);
    err |= set_k_float(out, KM_CALMAR, calmar);
    err |= set_k_float(out, KM_SHARPE, sharpe);
    err |= set_k_float(out, KM_SORTINO, sortino);
    err |= set_k_float(out, KM_MDD, sim.inline_mdd_pct);
    err |= set_k_float(out, KM_WIN_RATE, win_rate);
    if (sim.gross_loss > 0.0) err |= set_k_float(out, KM_PROFIT_FACTOR, sim.gross_profit / sim.gross_loss);
    else err |= PyDict_SetItem(out, KM_PROFIT_FACTOR, Py_None);
    err |= set_k_long(out, KM_STOP_COUNT, sim.stop_triggered ? 1 : 0);
    err |= set_k_float(out, KM_EXPOSURE, exposure);
    err |= set_k_float(out, KM_TOTAL_RETURN, sim.return_pct);
    err |= set_k_float(out, K_NET_PROFIT, sim.net_profit);
    err |= set_k_float(out, K_TOTAL_FEES, sim.total_fees);
    err |= set_k_float(out, K_RATE_COMMISSION, sim.rate_commission);
    err |= set_k_float(out, K_MIN_FEE_SURCHARGE, sim.min_fee_surcharge);
    err |= set_k_long(out, K_MIN_FEE_TRADES, sim.min_fee_trades);
    err |= set_k_float(out, K_MIN_FEE_SURCHARGE_PCT, min_fee_sur_pct);
    err |= set_k_long(out, KM_TRADE_COUNT, sim.realized_trades);
    err |= set_k_long(out, K_TRADING_DAYS, sim.trading_days_total);
    err |= set_k_long(out, K_REANCHOR_COUNT, 0);
    err |= set_k_float(out, K_REANCHOR_FEES, 0.0);
    err |= set_k_float(out, K_REANCHOR_TURNOVER, 0.0);
    if (err) { Py_DECREF(out); return NULL; }
    return out;
}

static PyMethodDef EngineCMethods[] = {
    {"pack_bars", py_pack_bars, METH_VARARGS, "Pack PreparedBars into C capsule"},
    {"prepare_bars_c", py_prepare_bars_c, METH_VARARGS, "Unpack list[dict] into PreparedBars + C capsule in one pass"},
    {"pack_raw_rows_c", py_pack_raw_rows_c, METH_VARARGS, "Pack raw SQLite bar tuples directly into master C capsule"},
    {"rows_to_bar_dicts_c", py_rows_to_bar_dicts_c, METH_VARARGS, "Convert raw SQLite bar tuples into filtered bar dicts"},
    {"run_backtest_c", py_run_backtest_c, METH_VARARGS, "Run static grid backtest in C99"},
    {"run_backtest_slice_metrics_c", py_run_backtest_slice_metrics_c, METH_VARARGS, "Run static grid backtest on slice and return metrics directly in C99"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef engine_c_module = {
    PyModuleDef_HEAD_INIT,
    "_engine_c",
    "C99 accelerated 5-minute grid backtest engine",
    -1,
    EngineCMethods
};

PyMODINIT_FUNC PyInit__engine_c(void) {
    if (intern_keys() != 0) return NULL;
    return PyModule_Create(&engine_c_module);
}
