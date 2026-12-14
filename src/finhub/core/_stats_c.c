#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#ifndef M_LN2
#define M_LN2 0.69314718055994530941723212145818
#endif

static PyObject *sk_date = NULL;
static PyObject *sk_high = NULL;
static PyObject *sk_low = NULL;
static PyObject *sk_close = NULL;
static PyObject *sk_amount = NULL;
static PyObject *sk_keys = NULL;

static PyObject *sk_asset = NULL;
static PyObject *sk_as_of = NULL;
static PyObject *sk_start_date = NULL;
static PyObject *sk_n_days = NULL;
static PyObject *sk_prev_close = NULL;
static PyObject *sk_change_pct = NULL;
static PyObject *sk_vol_ann = NULL;
static PyObject *sk_atr = NULL;
static PyObject *sk_atr_pct = NULL;
static PyObject *sk_amp20 = NULL;
static PyObject *sk_adf_tau = NULL;
static PyObject *sk_adf_p = NULL;
static PyObject *sk_adf_p_resid = NULL;
static PyObject *sk_hurst = NULL;
static PyObject *sk_ar1_b = NULL;
static PyObject *sk_half_life = NULL;
static PyObject *sk_adx = NULL;
static PyObject *sk_p20 = NULL;
static PyObject *sk_p50 = NULL;
static PyObject *sk_p80 = NULL;
static PyObject *sk_ch_width = NULL;
static PyObject *sk_crossings = NULL;
static PyObject *sk_slope_ann = NULL;
static PyObject *sk_avg_amount = NULL;
static PyObject *sk_amount_min20 = NULL;
static PyObject *sk_turnover = NULL;
static PyObject *sk_limit_ratio = NULL;
static PyObject *sk_suspend_ratio = NULL;
static PyObject *sk_empty = NULL;

static int init_stats_keys(void) {
    if (sk_close) return 0;
#define MK_KEY(var, lit) do { var = PyUnicode_InternFromString(lit); if (!var) return -1; } while (0)
    MK_KEY(sk_date, "date");
    MK_KEY(sk_high, "high");
    MK_KEY(sk_low, "low");
    MK_KEY(sk_close, "close");
    MK_KEY(sk_amount, "amount");
    MK_KEY(sk_keys, "keys");
    MK_KEY(sk_asset, "asset");
    MK_KEY(sk_as_of, "as_of");
    MK_KEY(sk_start_date, "start_date");
    MK_KEY(sk_n_days, "n_days");
    MK_KEY(sk_prev_close, "prev_close");
    MK_KEY(sk_change_pct, "change_pct");
    MK_KEY(sk_vol_ann, "vol_ann");
    MK_KEY(sk_atr, "atr");
    MK_KEY(sk_atr_pct, "atr_pct");
    MK_KEY(sk_amp20, "amp20");
    MK_KEY(sk_adf_tau, "adf_tau");
    MK_KEY(sk_adf_p, "adf_p");
    MK_KEY(sk_adf_p_resid, "adf_p_resid");
    MK_KEY(sk_hurst, "hurst");
    MK_KEY(sk_ar1_b, "ar1_b");
    MK_KEY(sk_half_life, "half_life");
    MK_KEY(sk_adx, "adx");
    MK_KEY(sk_p20, "p20");
    MK_KEY(sk_p50, "p50");
    MK_KEY(sk_p80, "p80");
    MK_KEY(sk_ch_width, "ch_width");
    MK_KEY(sk_crossings, "crossings");
    MK_KEY(sk_slope_ann, "slope_ann");
    MK_KEY(sk_avg_amount, "avg_amount");
    MK_KEY(sk_amount_min20, "amount_min20");
    MK_KEY(sk_turnover, "turnover");
    MK_KEY(sk_limit_ratio, "limit_ratio");
    MK_KEY(sk_suspend_ratio, "suspend_ratio");
    MK_KEY(sk_empty, "");
#undef MK_KEY
    return 0;
}

static int cmp_double(const void *a, const void *b) {
    double da = *(const double *)a;
    double db = *(const double *)b;
    if (da < db) return -1;
    if (da > db) return 1;
    return 0;
}

static void wilder_core(const double *vals, Py_ssize_t n, int period, double *out) {
    for (Py_ssize_t i = 0; i < n; i++) out[i] = NAN;
    if (n <= 0 || period <= 0 || n < period) return;

    double sum = 0.0;
    Py_ssize_t cnt = 0;
    for (Py_ssize_t i = 0; i < period; i++) {
        if (isfinite(vals[i])) {
            sum += vals[i];
            cnt++;
        }
    }
    double seed = cnt > 0 ? (sum / (double)cnt) : NAN;
    out[period - 1] = seed;
    double inv_p = 1.0 / (double)period;
    double prev = seed;
    for (Py_ssize_t i = period; i < n; i++) {
        double x = vals[i];
        if (!isnan(x)) {
            prev = prev + (x - prev) * inv_p;
        }
        out[i] = prev;
    }
}

static double last_valid_c(const double *vals, Py_ssize_t n) {
    for (Py_ssize_t i = n - 1; i >= 0; i--) {
        if (isfinite(vals[i])) return vals[i];
    }
    return NAN;
}

static double percentile_sorted(const double *sorted, Py_ssize_t n, double q_pct) {
    if (n <= 0) return NAN;
    if (n == 1) return sorted[0];
    double pos = (double)(n - 1) * (q_pct / 100.0);
    Py_ssize_t lo = (Py_ssize_t)floor(pos);
    Py_ssize_t hi = lo + 1 < n ? lo + 1 : n - 1;
    double frac = pos - (double)lo;
    return sorted[lo] + frac * (sorted[hi] - sorted[lo]);
}

/* 1D linear regression slope: y = a + b*x */
static double ols_1d_slope(const double *x, const double *y, Py_ssize_t n) {
    if (n < 2) return NAN;
    double sx = 0.0, sy = 0.0;
    for (Py_ssize_t i = 0; i < n; i++) {
        sx += x[i];
        sy += y[i];
    }
    double mx = sx / (double)n;
    double my = sy / (double)n;
    double num = 0.0, den = 0.0;
    for (Py_ssize_t i = 0; i < n; i++) {
        double dx = x[i] - mx;
        num += dx * (y[i] - my);
        den += dx * dx;
    }
    if (den <= 0.0 || !isfinite(den)) return NAN;
    return num / den;
}

/* Solve symmetric (p x p) normal equations A * beta = b and compute A^{-1}.
 * Returns 0 on success, -1 if singular. p <= 32.
 */
static int solve_normal_eq(int p, const double *A_in, const double *b_in, double *beta_out, double *inv_out) {
    double M[32][65]; /* [A | I | b] */
    int cols = 2 * p + 1;
    for (int r = 0; r < p; r++) {
        for (int c = 0; c < p; c++) {
            M[r][c] = A_in[r * p + c];
            M[r][p + c] = (r == c) ? 1.0 : 0.0;
        }
        M[r][2 * p] = b_in[r];
    }

    for (int col = 0; col < p; col++) {
        int piv = col;
        double maxv = fabs(M[col][col]);
        for (int r = col + 1; r < p; r++) {
            double v = fabs(M[r][col]);
            if (v > maxv) {
                maxv = v;
                piv = r;
            }
        }
        if (maxv < 1e-13 || !isfinite(maxv)) {
            return -1;
        }
        if (piv != col) {
            for (int c = col; c < cols; c++) {
                double tmp = M[col][c];
                M[col][c] = M[piv][c];
                M[piv][c] = tmp;
            }
        }
        double inv_piv = 1.0 / M[col][col];
        for (int c = col; c < cols; c++) {
            M[col][c] *= inv_piv;
        }
        for (int r = 0; r < p; r++) {
            if (r == col) continue;
            double factor = M[r][col];
            if (factor == 0.0) continue;
            for (int c = col; c < cols; c++) {
                M[r][c] -= factor * M[col][c];
            }
        }
    }

    for (int r = 0; r < p; r++) {
        beta_out[r] = M[r][2 * p];
        for (int c = 0; c < p; c++) {
            inv_out[r * p + c] = M[r][p + c];
        }
    }
    return 0;
}

static double adf_tau_core(const double *y_raw, Py_ssize_t n_raw, int maxlag, int *out_lag, int *out_singular) {
    *out_lag = 0;
    *out_singular = 0;
    if (n_raw < 60 || maxlag > 28) return NAN;

    double stack_y[2048];
    double stack_dy[2048];
    double *y = stack_y;
    double *dy = stack_dy;
    int heap = (n_raw > 2048);
    if (heap) {
        y = (double *)malloc((size_t)n_raw * sizeof(double));
        dy = (double *)malloc((size_t)n_raw * sizeof(double));
        if (!y || !dy) {
            free(y); free(dy);
            return NAN;
        }
    }

    Py_ssize_t ny = 0;
    for (Py_ssize_t i = 0; i < n_raw; i++) {
        if (isfinite(y_raw[i])) y[ny++] = y_raw[i];
    }
    if (ny < 60) {
        if (heap) { free(y); free(dy); }
        return NAN;
    }
    for (Py_ssize_t i = 0; i < ny - 1; i++) {
        dy[i] = y[i + 1] - y[i];
    }

    int has_best = 0;
    double best_tau = NAN;
    int best_lag = 0;
    double best_aic = 0.0;

    for (int lag = 0; lag <= maxlag; lag++) {
        Py_ssize_t n_obs = ny - lag - 1;
        if (n_obs < 30) continue;
        int p = 2 + lag;
        double A[32 * 32];
        double b[32];
        double beta[32];
        double invA[32 * 32];
        memset(A, 0, (size_t)(p * p) * sizeof(double));
        memset(b, 0, (size_t)p * sizeof(double));

        double row[32];
        row[0] = 1.0;
        for (Py_ssize_t t = 0; t < n_obs; t++) {
            double y_val = dy[lag + t];
            row[1] = y[lag + t];
            for (int j = 1; j <= lag; j++) {
                row[1 + j] = dy[lag + t - j];
            }
            for (int r = 0; r < p; r++) {
                double xr = row[r];
                b[r] += xr * y_val;
                for (int c = r; c < p; c++) {
                    A[r * p + c] += xr * row[c];
                }
            }
        }
        for (int r = 0; r < p; r++) {
            for (int c = 0; c < r; c++) {
                A[r * p + c] = A[c * p + r];
            }
        }

        if (solve_normal_eq(p, A, b, beta, invA) != 0) {
            *out_singular = 1;
            if (heap) { free(y); free(dy); }
            return NAN;
        }

        double rss = 0.0;
        for (Py_ssize_t t = 0; t < n_obs; t++) {
            double pred = beta[0] + beta[1] * y[lag + t];
            for (int j = 1; j <= lag; j++) {
                pred += beta[1 + j] * dy[lag + t - j];
            }
            double e = dy[lag + t] - pred;
            rss += e * e;
        }

        Py_ssize_t dof = n_obs - p;
        if (dof < 1) dof = 1;
        double sigma2 = rss / (double)dof;
        double cov11 = sigma2 * invA[1 * p + 1];
        double se1 = cov11 > 0.0 ? sqrt(cov11) : 0.0;
        double rss_ratio = rss / (double)n_obs;
        if (rss_ratio < 1e-12) rss_ratio = 1e-12;
        double aic = (double)n_obs * log(rss_ratio) + 2.0 * (double)p;
        double tau = (se1 > 0.0 && isfinite(se1)) ? (beta[1] / se1) : NAN;

        if (!has_best || aic < best_aic) {
            has_best = 1;
            best_tau = tau;
            best_lag = lag;
            best_aic = aic;
        }
    }

    if (heap) { free(y); free(dy); }
    *out_lag = best_lag;
    return best_tau;
}

static double adf_pvalue_core(double tau) {
    static const double xs[13] = {
        -4.50, -3.43, -2.86, -2.57, -2.20, -1.75, -1.35,
        -0.90, -0.45, 0.00, 0.60, 1.20, 2.50
    };
    static const double ys[13] = {
        0.0001, 0.01, 0.05, 0.10, 0.20, 0.35, 0.50,
        0.65, 0.80, 0.90, 0.96, 0.99, 0.999
    };
    if (!isfinite(tau)) return 1.0;
    if (tau <= xs[0]) return ys[0];
    if (tau >= xs[12]) return ys[12];
    for (int i = 0; i < 12; i++) {
        if (tau <= xs[i + 1]) {
            double t = (tau - xs[i]) / (xs[i + 1] - xs[i]);
            return ys[i] + t * (ys[i + 1] - ys[i]);
        }
    }
    return ys[12];
}

static double hurst_raw_core(const double *x_raw, Py_ssize_t n_raw, const int *lags, int n_lags) {
    if (n_raw < 60 || n_lags <= 0) return NAN;

    double stack_x[2048];
    double *x = stack_x;
    int heap = (n_raw > 2048);
    if (heap) {
        x = (double *)malloc((size_t)n_raw * sizeof(double));
        if (!x) return NAN;
    }
    Py_ssize_t nx = 0;
    for (Py_ssize_t i = 0; i < n_raw; i++) {
        if (isfinite(x_raw[i])) x[nx++] = x_raw[i];
    }
    if (nx < 60) {
        if (heap) free(x);
        return NAN;
    }

    double log_lags[64];
    double log_taus[64];
    int nu = 0;
    Py_ssize_t max_lag = nx / 5;
    for (int li = 0; li < n_lags && nu < 64; li++) {
        int lag = lags[li];
        if (lag < 3 || lag > max_lag) continue;
        Py_ssize_t m = nx - lag;
        if (m < 2) continue;
        double sum = 0.0;
        for (Py_ssize_t i = 0; i < m; i++) {
            sum += x[i + lag] - x[i];
        }
        double mean = sum / (double)m;
        double ss = 0.0;
        for (Py_ssize_t i = 0; i < m; i++) {
            double d = (x[i + lag] - x[i]) - mean;
            ss += d * d;
        }
        double tau = sqrt(ss / (double)(m - 1));
        if (!isfinite(tau) || tau <= 0.0) tau = 1e-12;
        log_lags[nu] = log((double)lag);
        log_taus[nu] = log(tau);
        nu++;
    }
    if (heap) free(x);
    if (nu < 5) return NAN;
    return ols_1d_slope(log_lags, log_taus, nu);
}

static double half_life_core(const double *y_raw, Py_ssize_t n_raw, double *out_b) {
    *out_b = NAN;
    if (n_raw < 40) return INFINITY;

    double stack_y[2048];
    double *y = stack_y;
    int heap = (n_raw > 2048);
    if (heap) {
        y = (double *)malloc((size_t)n_raw * sizeof(double));
        if (!y) return INFINITY;
    }
    Py_ssize_t ny = 0;
    for (Py_ssize_t i = 0; i < n_raw; i++) {
        if (isfinite(y_raw[i])) y[ny++] = y_raw[i];
    }
    if (ny < 40) {
        if (heap) free(y);
        return INFINITY;
    }
    Py_ssize_t m = ny - 1;
    double sx = 0.0, sy = 0.0;
    for (Py_ssize_t i = 0; i < m; i++) {
        sx += y[i];
        sy += (y[i + 1] - y[i]);
    }
    double mx = sx / (double)m;
    double my = sy / (double)m;
    double num = 0.0, den = 0.0;
    for (Py_ssize_t i = 0; i < m; i++) {
        double dx = y[i] - mx;
        double dy = (y[i + 1] - y[i]) - my;
        num += dx * dy;
        den += dx * dx;
    }
    if (heap) free(y);
    double b = (den > 0.0 && isfinite(den)) ? (num / den) : NAN;
    *out_b = b;
    if (!isfinite(b) || b >= 0.0) return INFINITY;
    return M_LN2 / (-b);
}

/* Compute all screening indicators on contiguous clean arrays (c > 0, finite). */
typedef struct {
    double vol_ann;
    double atr;
    double atr_pct;
    double canonical_atr;
    double canonical_atr_pct;
    double amp20;
    double adf_tau;
    double adf_p;
    double adf_p_resid;
    double hurst;
    double ar1_b;
    double half_life;
    double adx;
    double p20;
    double p50;
    double p80;
    double ch_width;
    int64_t crossings;
    double slope_ann;
    double avg_amount;
    double amount_min20;
    double limit_ratio;
    double prev_close;
    double change_pct;
    int has_vol;
    int has_atr;
    int has_canon_atr;
    int has_amp20;
    int has_adf;
    int has_adf_resid;
    int has_hurst;
    int has_ar1_b;
    int has_half_life;
    int has_adx;
    int has_chan;
    int has_slope;
    int has_amount;
    int has_limit;
    int has_prev_close;
    int adf_singular;
} AllStats;

static void compute_all_core(
    Py_ssize_t n,
    const double *h,
    const double *l,
    const double *c,
    const double *amt,
    double limit_pct,
    double rw_mean,
    int vol_win,
    int atr_win,
    int amp_win,
    int adf_max_lag,
    const int *hurst_lags,
    int n_hurst_lags,
    int cross_win,
    int amount_win,
    int limit_win,
    double year_days,
    int compute_canonical,
    AllStats *out
) {
    memset(out, 0, sizeof(*out));
    out->adf_tau = NAN;
    out->ar1_b = NAN;
    out->half_life = INFINITY;

    /* Allocate working buffers once */
    double stack_buf[2048 * 7];
    double *buf = stack_buf;
    int heap = (n > 2048);
    if (heap) {
        buf = (double *)malloc((size_t)(n * 7) * sizeof(double));
        if (!buf) return;
    }
    double *log_c = buf;
    double *tr = buf + n;
    double *atr_arr = buf + 2 * n;
    double *tmp1 = buf + 3 * n;
    double *tmp2 = buf + 4 * n;
    double *tmp3 = buf + 5 * n;
    double *tmp4 = buf + 6 * n;

    for (Py_ssize_t i = 0; i < n; i++) {
        log_c[i] = c[i] > 0.0 ? log(c[i]) : NAN;
    }

    /* 1. Annualized vol (last vol_win + 1 closes) */
    {
        Py_ssize_t s0 = n > (vol_win + 1) ? n - (vol_win + 1) : 0;
        Py_ssize_t seg_n = n - s0;
        if (seg_n >= 30) {
            Py_ssize_t m = 0;
            for (Py_ssize_t i = s0 + 1; i < n; i++) {
                double lr = log_c[i] - log_c[i - 1];
                if (isfinite(lr)) tmp1[m++] = lr;
            }
            if (m >= 20) {
                double s = 0.0;
                for (Py_ssize_t i = 0; i < m; i++) s += tmp1[i];
                double mean = s / (double)m;
                double ss = 0.0;
                for (Py_ssize_t i = 0; i < m; i++) {
                    double d = tmp1[i] - mean;
                    ss += d * d;
                }
                out->vol_ann = sqrt(ss / (double)(m - 1)) * sqrt(year_days);
                out->has_vol = 1;
            }
        }
    }

    /* 2. ATR series (indicators_stats口径: includes tr[0]) */
    tr[0] = h[0] - l[0];
    for (Py_ssize_t i = 1; i < n; i++) {
        double pc = c[i - 1];
        double a = h[i] - l[i];
        double b = fabs(h[i] - pc);
        double d = fabs(l[i] - pc);
        double m = a;
        if (isnan(m) || b > m) m = b;
        if (isnan(m) || d > m) m = d;
        tr[i] = m;
    }
    wilder_core(tr, n, atr_win, atr_arr);
    double atr_last = last_valid_c(atr_arr, n);
    if (isfinite(atr_last)) {
        out->atr = atr_last;
        out->has_atr = 1;
        if (c[n - 1] > 0.0) {
            out->atr_pct = atr_last / c[n - 1];
        }
    }

    /* 2b. Canonical ATR(14) (metrics_canonical口径: omits tr[0], span = min(period, n-1)) */
    if (compute_canonical && n >= 2) {
        Py_ssize_t n_tr = n - 1;
        int span = atr_win < (int)n_tr ? atr_win : (int)n_tr;
        if (span < 1) span = 1;
        double sum = 0.0;
        for (int i = 0; i < span; i++) {
            double hi = isfinite(h[i + 1]) ? h[i + 1] : c[i + 1];
            double lo = isfinite(l[i + 1]) ? l[i + 1] : c[i + 1];
            double pc = c[i];
            double a = hi - lo;
            double b = fabs(hi - pc);
            double d = fabs(lo - pc);
            double m = a > b ? a : b;
            if (d > m) m = d;
            sum += m;
        }
        double catr = sum / (double)span;
        for (Py_ssize_t i = span + 1; i < n; i++) {
            double hi = isfinite(h[i]) ? h[i] : c[i];
            double lo = isfinite(l[i]) ? l[i] : c[i];
            double pc = c[i - 1];
            double a = hi - lo;
            double b = fabs(hi - pc);
            double d = fabs(lo - pc);
            double m = a > b ? a : b;
            if (d > m) m = d;
            catr = (catr * (double)(span - 1) + m) / (double)span;
        }
        if (isfinite(catr)) {
            out->canonical_atr = catr;
            out->has_canon_atr = 1;
            if (c[n - 1] > 0.0) {
                out->canonical_atr_pct = catr / c[n - 1];
            }
        }
    } else if (compute_canonical && n == 1) {
        double hi = isfinite(h[0]) ? h[0] : c[0];
        double lo = isfinite(l[0]) ? l[0] : c[0];
        out->canonical_atr = hi - lo;
        out->has_canon_atr = 1;
        if (c[0] > 0.0) out->canonical_atr_pct = out->canonical_atr / c[0];
    }

    /* 3. avg_amplitude */
    if (n >= amp_win + 1) {
        Py_ssize_t k = 0;
        for (Py_ssize_t i = 1; i < n; i++) {
            if (c[i - 1] > 0.0) {
                double v = (h[i] - l[i]) / c[i - 1];
                if (isfinite(v)) tmp1[k++] = v;
            }
        }
        if (k > 0) {
            Py_ssize_t start = k > amp_win ? k - amp_win : 0;
            double s = 0.0;
            for (Py_ssize_t i = start; i < k; i++) s += tmp1[i];
            out->amp20 = s / (double)(k - start);
            out->has_amp20 = 1;
        }
    }

    /* 4. ADF on log_close[-vol_win:] and detrended residual lnP - MA60 */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        int lag_used = 0, sing = 0;
        double tau = adf_tau_core(log_c + s0, n - s0, adf_max_lag, &lag_used, &sing);
        if (sing) out->adf_singular = 1;
        if (isfinite(tau)) {
            out->adf_tau = tau;
            out->adf_p = adf_pvalue_core(tau);
            out->has_adf = 1;
        }
        if (n >= 120) {
            /* MA60 sliding sum with periodic exact re-summation to match np.convolve */
            double win_sum = 0.0;
            for (Py_ssize_t i = 0; i < 60; i++) win_sum += c[i];
            Py_ssize_t n_ma = n - 59;
            for (Py_ssize_t i = 0; i < n_ma; i++) {
                double ma = win_sum / 60.0;
                tmp1[i] = log_c[59 + i] - log(ma);
                if (i + 60 < n) {
                    if ((i & 63) == 63) {
                        double rs = 0.0;
                        for (Py_ssize_t j = i + 1; j <= i + 60; j++) rs += c[j];
                        win_sum = rs;
                    } else {
                        win_sum += c[i + 60] - c[i];
                    }
                }
            }
            Py_ssize_t rs0 = n_ma > vol_win ? n_ma - vol_win : 0;
            int rlag = 0, rsing = 0;
            double rtau = adf_tau_core(tmp1 + rs0, n_ma - rs0, adf_max_lag, &rlag, &rsing);
            if (rsing) out->adf_singular = 1;
            if (isfinite(rtau)) {
                out->adf_p_resid = adf_pvalue_core(rtau);
                out->has_adf_resid = 1;
            }
        }
    }

    /* 5. Hurst exponent (using caller-provided rw_mean calibration for exactness) */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        if (n - s0 >= 120 && isfinite(rw_mean)) {
            double raw = hurst_raw_core(log_c + s0, n - s0, hurst_lags, n_hurst_lags);
            if (isfinite(raw)) {
                out->hurst = 0.5 + (raw - rw_mean);
                out->has_hurst = 1;
            }
        }
    }

    /* 6. OU half_life */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        double b = NAN;
        double hl = half_life_core(log_c + s0, n - s0, &b);
        if (isfinite(b)) {
            out->ar1_b = b;
            out->has_ar1_b = 1;
        }
        if (isfinite(hl)) {
            out->half_life = hl;
            out->has_half_life = 1;
        }
    }

    /* 7. ADX on [-vol_win:] */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        Py_ssize_t m = n - s0;
        if (m >= atr_win * 3) {
            const double *hh = h + s0;
            const double *ll = l + s0;
            const double *cc = c + s0;
            tmp1[0] = hh[0] - ll[0]; /* tr_sub */
            tmp2[0] = 0.0;           /* plus_dm */
            tmp3[0] = 0.0;           /* minus_dm */
            for (Py_ssize_t i = 1; i < m; i++) {
                double up = hh[i] - hh[i - 1];
                double dn = -(ll[i] - ll[i - 1]);
                tmp2[i] = (up > dn && up > 0.0) ? up : 0.0;
                tmp3[i] = (dn > up && dn > 0.0) ? dn : 0.0;
                double a = hh[i] - ll[i];
                double b = fabs(hh[i] - cc[i - 1]);
                double d = fabs(ll[i] - cc[i - 1]);
                double mx = a;
                if (isnan(mx) || b > mx) mx = b;
                if (isnan(mx) || d > mx) mx = d;
                tmp1[i] = mx;
            }
            /* Reuse atr_arr, tmp4 */
            wilder_core(tmp1, m, atr_win, atr_arr);
            wilder_core(tmp2, m, atr_win, tmp4); /* w_pdm */
            wilder_core(tmp3, m, atr_win, tmp1); /* w_mdm (reuse tmp1) */
            Py_ssize_t n_dx = 0;
            for (Py_ssize_t i = 0; i < m; i++) {
                double a = atr_arr[i];
                double pdi = 100.0 * tmp4[i] / a;
                double mdi = 100.0 * tmp1[i] / a;
                double dx = 100.0 * fabs(pdi - mdi) / (pdi + mdi);
                if (isfinite(dx)) {
                    tmp2[n_dx++] = dx;
                }
            }
            wilder_core(tmp2, n_dx, atr_win, tmp3);
            double adx_v = last_valid_c(tmp3, n_dx);
            if (isfinite(adx_v)) {
                out->adx = adx_v;
                out->has_adx = 1;
            }
        }
    }

    /* 8. Percentile channel on c[-vol_win:] */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        Py_ssize_t m = n - s0;
        if (m >= 60) {
            memcpy(tmp1, c + s0, (size_t)m * sizeof(double));
            qsort(tmp1, (size_t)m, sizeof(double), cmp_double);
            double p20 = percentile_sorted(tmp1, m, 20.0);
            double p50 = percentile_sorted(tmp1, m, 50.0);
            double p80 = percentile_sorted(tmp1, m, 80.0);
            out->p20 = p20;
            out->p50 = p50;
            out->p80 = p80;
            out->ch_width = p50 > 0.0 ? (p80 - p20) / p50 : NAN;
            out->has_chan = 1;
        }
    }

    /* 9. Crossings on c[-cross_win:] */
    {
        Py_ssize_t s0 = n > cross_win ? n - cross_win : 0;
        Py_ssize_t m = n - s0;
        if (m >= 60) {
            memcpy(tmp1, c + s0, (size_t)m * sizeof(double));
            qsort(tmp1, (size_t)m, sizeof(double), cmp_double);
            double med = percentile_sorted(tmp1, m, 50.0);
            int prev_sign = 0;
            int64_t cross_cnt = 0;
            for (Py_ssize_t i = s0; i < n; i++) {
                double diff = c[i] - med;
                int s = (diff > 0.0) ? 1 : ((diff < 0.0) ? -1 : 0);
                if (s != 0) {
                    if (prev_sign != 0 && s != prev_sign) cross_cnt++;
                    prev_sign = s;
                }
            }
            out->crossings = cross_cnt;
        }
    }

    /* 10. Trend slope on c[-vol_win:] */
    {
        Py_ssize_t s0 = n > vol_win ? n - vol_win : 0;
        Py_ssize_t m = n - s0;
        if (m >= 60) {
            /* x = 0..m-1, y = log_c[s0..n-1] */
            double mx = 0.5 * (double)(m - 1);
            double sy = 0.0;
            for (Py_ssize_t i = 0; i < m; i++) sy += log_c[s0 + i];
            double my = sy / (double)m;
            double num = 0.0, den = 0.0;
            for (Py_ssize_t i = 0; i < m; i++) {
                double dx = (double)i - mx;
                num += dx * (log_c[s0 + i] - my);
                den += dx * dx;
            }
            if (den > 0.0) {
                out->slope_ann = (num / den) * year_days;
                out->has_slope = 1;
            }
        }
    }

    /* 11. Amount stats on amt[-amount_win:] */
    {
        Py_ssize_t s0 = n > amount_win ? n - amount_win : 0;
        double sum = 0.0;
        double mn = 0.0;
        Py_ssize_t cnt = 0;
        for (Py_ssize_t i = s0; i < n; i++) {
            double v = amt[i];
            if (isfinite(v)) {
                sum += v;
                if (cnt == 0 || v < mn) mn = v;
                cnt++;
            }
        }
        if (cnt > 0) {
            out->avg_amount = sum / (double)cnt;
            out->amount_min20 = mn;
            out->has_amount = 1;
        }
    }

    /* 12. Limit ratio on c[-(limit_win+1):] */
    if (n >= 30) {
        Py_ssize_t s0 = n > (limit_win + 1) ? n - (limit_win + 1) : 0;
        double thr = limit_pct - 0.003;
        Py_ssize_t tot = 0, hits = 0;
        for (Py_ssize_t i = s0 + 1; i < n; i++) {
            if (c[i - 1] > 0.0) {
                double ret = c[i] / c[i - 1] - 1.0;
                if (isfinite(ret)) {
                    tot++;
                    if (fabs(ret) >= thr) hits++;
                }
            }
        }
        if (tot > 0) {
            out->limit_ratio = (double)hits / (double)tot;
            out->has_limit = 1;
        }
    }

    /* 13. prev_close / change_pct */
    if (n >= 2) {
        out->prev_close = c[n - 2];
        out->has_prev_close = 1;
        if (c[n - 2] > 0.0) {
            out->change_pct = c[n - 1] / c[n - 2] - 1.0;
        }
    }

    if (heap) free(buf);
}

/* Helper to extract contiguous double buffer via PEP 3118 buffer protocol */
static int get_f64_buffer(PyObject *obj, Py_buffer *view, const double **ptr, Py_ssize_t *len) {
    if (PyObject_GetBuffer(obj, view, PyBUF_SIMPLE | PyBUF_FORMAT) == 0) {
        if (view->format != NULL && strcmp(view->format, "d") == 0 && view->itemsize == sizeof(double) && PyBuffer_IsContiguous(view, 'C')) {
            *ptr = (const double *)view->buf;
            *len = view->len / (Py_ssize_t)sizeof(double);
            return 0;
        }
        PyBuffer_Release(view);
    } else {
        PyErr_Clear();
    }
    return -1;
}

static PyObject *py_wilder_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *buf_obj;
    int period;
    if (!PyArg_ParseTuple(args, "Oi", &buf_obj, &period)) return NULL;
    Py_buffer view;
    const double *vals;
    Py_ssize_t n;
    if (get_f64_buffer(buf_obj, &view, &vals, &n) != 0) {
        Py_RETURN_NONE;
    }
    double *out = (double *)malloc((size_t)(n > 0 ? n : 1) * sizeof(double));
    if (!out) {
        PyBuffer_Release(&view);
        return PyErr_NoMemory();
    }
    Py_BEGIN_ALLOW_THREADS
    wilder_core(vals, n, period, out);
    Py_END_ALLOW_THREADS
    PyBuffer_Release(&view);

    PyObject *bytes = PyBytes_FromStringAndSize((const char *)out, n * (Py_ssize_t)sizeof(double));
    free(out);
    return bytes;
}

static PyObject *py_adf_tau_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *buf_obj;
    int maxlag;
    if (!PyArg_ParseTuple(args, "Oi", &buf_obj, &maxlag)) return NULL;
    Py_buffer view;
    const double *vals;
    Py_ssize_t n;
    if (get_f64_buffer(buf_obj, &view, &vals, &n) != 0) {
        Py_RETURN_NONE;
    }
    int lag = 0, singular = 0;
    double tau;
    Py_BEGIN_ALLOW_THREADS
    tau = adf_tau_core(vals, n, maxlag, &lag, &singular);
    Py_END_ALLOW_THREADS
    PyBuffer_Release(&view);
    if (singular) {
        Py_RETURN_NONE;
    }
    return Py_BuildValue("(di)", tau, lag);
}

static PyObject *py_hurst_raw_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *buf_obj, *lags_obj;
    if (!PyArg_ParseTuple(args, "OO", &buf_obj, &lags_obj)) return NULL;
    Py_buffer view;
    const double *vals;
    Py_ssize_t n;
    if (get_f64_buffer(buf_obj, &view, &vals, &n) != 0) {
        Py_RETURN_NONE;
    }
    PyObject *lags_seq = PySequence_Fast(lags_obj, "lags must be sequence");
    if (!lags_seq) {
        PyBuffer_Release(&view);
        return NULL;
    }
    Py_ssize_t nl = PySequence_Fast_GET_SIZE(lags_seq);
    int lags[64];
    int n_lags = (int)(nl < 64 ? nl : 64);
    for (int i = 0; i < n_lags; i++) {
        lags[i] = (int)PyLong_AsLong(PySequence_Fast_GET_ITEM(lags_seq, i));
    }
    Py_DECREF(lags_seq);
    if (PyErr_Occurred()) {
        PyBuffer_Release(&view);
        return NULL;
    }
    double h;
    Py_BEGIN_ALLOW_THREADS
    h = hurst_raw_core(vals, n, lags, n_lags);
    Py_END_ALLOW_THREADS
    PyBuffer_Release(&view);
    if (!isfinite(h)) {
        Py_RETURN_NONE;
    }
    return PyFloat_FromDouble(h);
}

static PyObject *py_half_life_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *buf_obj;
    if (!PyArg_ParseTuple(args, "O", &buf_obj)) return NULL;
    Py_buffer view;
    const double *vals;
    Py_ssize_t n;
    if (get_f64_buffer(buf_obj, &view, &vals, &n) != 0) {
        Py_RETURN_NONE;
    }
    double b = NAN, hl;
    Py_BEGIN_ALLOW_THREADS
    hl = half_life_core(vals, n, &b);
    Py_END_ALLOW_THREADS
    PyBuffer_Release(&view);
    return Py_BuildValue("(dd)", hl, b);
}

static int parse_double_or_nan(PyObject *obj, double *out) {
    if (obj == Py_None) {
        *out = NAN;
        return 0;
    }
    if (PyFloat_CheckExact(obj)) {
        *out = PyFloat_AS_DOUBLE(obj);
        return 0;
    }
    if (PyLong_CheckExact(obj)) {
        *out = PyLong_AsDouble(obj);
        return PyErr_Occurred() ? -1 : 0;
    }
    double v = PyFloat_AsDouble(obj);
    if (v == -1.0 && PyErr_Occurred()) {
        PyErr_Clear();
        *out = NAN;
        return 0;
    }
    *out = v;
    return 0;
}

static PyObject *extract_date_unicode(PyObject *raw) {
    if (!raw || raw == Py_None) {
        Py_INCREF(sk_empty);
        return sk_empty;
    }
    if (PyUnicode_Check(raw)) {
        Py_INCREF(raw);
        return raw;
    }
    if (PyObject_IsTrue(raw) == 0) {
        Py_INCREF(sk_empty);
        return sk_empty;
    }
    return PyObject_Str(raw);
}

static PyObject *build_metrics_dict(
    const char *asset_c,
    PyObject *as_of_obj,
    PyObject *start_date_obj,
    Py_ssize_t n,
    double close_last,
    const AllStats *st,
    PyObject *turnover_obj,
    int canonical_override
) {
    PyObject *d = _PyDict_NewPresized(29);
    if (!d) return NULL;

    #define SET_OBJ(k, obj) do { if (PyDict_SetItem(d, (k), (obj)) < 0) goto err; } while (0)
    #define SET_FLT(k, v) do { \
        PyObject *_o = PyFloat_FromDouble(v); \
        if (!_o || PyDict_SetItem(d, (k), _o) < 0) { Py_XDECREF(_o); goto err; } \
        Py_DECREF(_o); \
    } while (0)
    #define SET_OPT_FLT(k, has, v) do { \
        if ((has) && isfinite(v)) { SET_FLT((k), (v)); } \
        else { if (PyDict_SetItem(d, (k), Py_None) < 0) goto err; } \
    } while (0)
    #define SET_INT(k, v) do { \
        PyObject *_o = PyLong_FromLongLong((long long)(v)); \
        if (!_o || PyDict_SetItem(d, (k), _o) < 0) { Py_XDECREF(_o); goto err; } \
        Py_DECREF(_o); \
    } while (0)

    {
        PyObject *ao = PyUnicode_FromString(asset_c);
        if (!ao) goto err;
        int rc = PyDict_SetItem(d, sk_asset, ao);
        Py_DECREF(ao);
        if (rc < 0) goto err;
    }
    SET_OBJ(sk_as_of, as_of_obj);
    SET_OBJ(sk_start_date, start_date_obj);
    SET_INT(sk_n_days, n);
    SET_FLT(sk_close, close_last);
    SET_OPT_FLT(sk_prev_close, st->has_prev_close, st->prev_close);
    SET_OPT_FLT(sk_change_pct, st->has_prev_close && st->prev_close > 0.0, st->change_pct);
    SET_OPT_FLT(sk_vol_ann, st->has_vol, st->vol_ann);
    if (canonical_override) {
        SET_OPT_FLT(sk_atr, st->has_canon_atr, st->canonical_atr);
        SET_OPT_FLT(sk_atr_pct, st->has_canon_atr && close_last > 0.0, st->canonical_atr_pct);
    } else {
        SET_OPT_FLT(sk_atr, st->has_atr, st->atr);
        SET_OPT_FLT(sk_atr_pct, st->has_atr && close_last > 0.0 && st->atr != 0.0, st->atr_pct);
    }
    SET_OPT_FLT(sk_amp20, st->has_amp20, st->amp20);
    SET_OPT_FLT(sk_adf_tau, st->has_adf, st->adf_tau);
    SET_OPT_FLT(sk_adf_p, st->has_adf, st->adf_p);
    SET_OPT_FLT(sk_adf_p_resid, st->has_adf_resid, st->adf_p_resid);
    SET_OPT_FLT(sk_hurst, st->has_hurst, st->hurst);
    SET_OPT_FLT(sk_ar1_b, st->has_ar1_b, st->ar1_b);
    SET_OPT_FLT(sk_half_life, st->has_half_life, st->half_life);
    SET_OPT_FLT(sk_adx, st->has_adx, st->adx);
    SET_OPT_FLT(sk_p20, st->has_chan, st->p20);
    SET_OPT_FLT(sk_p50, st->has_chan, st->p50);
    SET_OPT_FLT(sk_p80, st->has_chan, st->p80);
    SET_OPT_FLT(sk_ch_width, st->has_chan && isfinite(st->ch_width), st->ch_width);
    SET_INT(sk_crossings, st->crossings);
    SET_OPT_FLT(sk_slope_ann, st->has_slope, st->slope_ann);
    SET_OPT_FLT(sk_avg_amount, st->has_amount, st->avg_amount);
    SET_OPT_FLT(sk_amount_min20, st->has_amount, st->amount_min20);
    SET_OBJ(sk_turnover, turnover_obj);
    SET_OPT_FLT(sk_limit_ratio, st->has_limit, st->limit_ratio);
    SET_OBJ(sk_suspend_ratio, Py_None);

    #undef SET_OBJ
    #undef SET_FLT
    #undef SET_OPT_FLT
    #undef SET_INT
    return d;

err:
    Py_DECREF(d);
    return NULL;
}

/* Clean signature:
 * compute_from_arrays(h, l, c, amt, asset, as_of, start_date, turnover,
 *                     limit_pct, rw_mean, vol_win, atr_win, amp_win, adf_max_lag,
 *                     hurst_lags, cross_win, amount_win, limit_win, year_days, canonical_override)
 * Format: "OOOOsOOOddiiiiOiiidp"
 */
static PyObject *py_compute_arrays_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *h_obj, *l_obj, *c_obj, *amt_obj;
    PyObject *as_of_obj, *start_date_obj, *turnover_obj, *hurst_lags_obj;
    const char *asset_c;
    double limit_pct, rw_mean, year_days;
    int vol_win, atr_win, amp_win, adf_max_lag, cross_win, amount_win, limit_win, canonical_override;

    if (!PyArg_ParseTuple(
            args, "OOOOsOOOddiiiiOiiidp",
            &h_obj, &l_obj, &c_obj, &amt_obj,
            &asset_c, &as_of_obj, &start_date_obj, &turnover_obj,
            &limit_pct, &rw_mean,
            &vol_win, &atr_win, &amp_win, &adf_max_lag,
            &hurst_lags_obj,
            &cross_win, &amount_win, &limit_win,
            &year_days, &canonical_override)) {
        return NULL;
    }

    Py_buffer vh, vl, vc, vamt;
    const double *h, *l, *c, *amt;
    Py_ssize_t nh, nl, nc, namt;
    if (get_f64_buffer(h_obj, &vh, &h, &nh) != 0) Py_RETURN_NONE;
    if (get_f64_buffer(l_obj, &vl, &l, &nl) != 0) { PyBuffer_Release(&vh); Py_RETURN_NONE; }
    if (get_f64_buffer(c_obj, &vc, &c, &nc) != 0) { PyBuffer_Release(&vh); PyBuffer_Release(&vl); Py_RETURN_NONE; }
    if (get_f64_buffer(amt_obj, &vamt, &amt, &namt) != 0) { PyBuffer_Release(&vh); PyBuffer_Release(&vl); PyBuffer_Release(&vc); Py_RETURN_NONE; }

    if (nh != nc || nl != nc || namt != nc || nc < 30) {
        PyBuffer_Release(&vh); PyBuffer_Release(&vl); PyBuffer_Release(&vc); PyBuffer_Release(&vamt);
        Py_RETURN_NONE;
    }

    PyObject *lags_seq = PySequence_Fast(hurst_lags_obj, "lags must be sequence");
    if (!lags_seq) {
        PyBuffer_Release(&vh); PyBuffer_Release(&vl); PyBuffer_Release(&vc); PyBuffer_Release(&vamt);
        return NULL;
    }
    Py_ssize_t n_hl_raw = PySequence_Fast_GET_SIZE(lags_seq);
    int hurst_lags[64];
    int n_hurst_lags = (int)(n_hl_raw < 64 ? n_hl_raw : 64);
    for (int i = 0; i < n_hurst_lags; i++) {
        hurst_lags[i] = (int)PyLong_AsLong(PySequence_Fast_GET_ITEM(lags_seq, i));
    }
    Py_DECREF(lags_seq);
    if (PyErr_Occurred()) {
        PyBuffer_Release(&vh); PyBuffer_Release(&vl); PyBuffer_Release(&vc); PyBuffer_Release(&vamt);
        return NULL;
    }

    AllStats st;
    Py_BEGIN_ALLOW_THREADS
    compute_all_core(
        nc, h, l, c, amt,
        limit_pct, rw_mean,
        vol_win, atr_win, amp_win, adf_max_lag,
        hurst_lags, n_hurst_lags,
        cross_win, amount_win, limit_win,
        year_days, canonical_override,
        &st
    );
    Py_END_ALLOW_THREADS

    double close_last = c[nc - 1];
    PyBuffer_Release(&vh); PyBuffer_Release(&vl); PyBuffer_Release(&vc); PyBuffer_Release(&vamt);

    if (st.adf_singular) {
        Py_RETURN_NONE;
    }
    return build_metrics_dict(
        asset_c, as_of_obj, start_date_obj, nc, close_last, &st, turnover_obj, canonical_override
    );
}

/* Compute metrics directly from raw SQLite tuples [(date, open, high, low, close, amount), ...].
 * Eliminates intermediate dicts & NumPy allocations in full-market screening.
 * Returns (metrics_dict, valid_dates_tail_list) or None if < 30 valid rows or fallback needed.
 */
static PyObject *py_compute_from_tuples_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *rows_obj, *turnover_obj, *hurst_lags_obj;
    const char *asset_c;
    double limit_pct, rw_mean, year_days;
    int vol_win, atr_win, amp_win, adf_max_lag, cross_win, amount_win, limit_win, canonical_override;

    if (!PyArg_ParseTuple(
            args, "OsOddiiiiOiiidp",
            &rows_obj, &asset_c, &turnover_obj,
            &limit_pct, &rw_mean,
            &vol_win, &atr_win, &amp_win, &adf_max_lag,
            &hurst_lags_obj,
            &cross_win, &amount_win, &limit_win,
            &year_days, &canonical_override)) {
        return NULL;
    }

    PyObject *rows_seq = PySequence_Fast(rows_obj, "rows must be a sequence");
    if (!rows_seq) return NULL;
    Py_ssize_t n_raw = PySequence_Fast_GET_SIZE(rows_seq);
    if (n_raw < 30) {
        Py_DECREF(rows_seq);
        Py_RETURN_NONE;
    }

    PyObject *lags_seq = PySequence_Fast(hurst_lags_obj, "lags must be sequence");
    if (!lags_seq) {
        Py_DECREF(rows_seq);
        return NULL;
    }
    Py_ssize_t n_hl_raw = PySequence_Fast_GET_SIZE(lags_seq);
    int hurst_lags[64];
    int n_hurst_lags = (int)(n_hl_raw < 64 ? n_hl_raw : 64);
    for (int i = 0; i < n_hurst_lags; i++) {
        hurst_lags[i] = (int)PyLong_AsLong(PySequence_Fast_GET_ITEM(lags_seq, i));
    }
    Py_DECREF(lags_seq);
    if (PyErr_Occurred()) {
        Py_DECREF(rows_seq);
        return NULL;
    }

    double stack_arr[2048 * 4];
    Py_ssize_t stack_idx[2048];
    double *h = stack_arr;
    double *l = stack_arr + 2048;
    double *c = stack_arr + 4096;
    double *amt = stack_arr + 6144;
    Py_ssize_t *valid_idx = stack_idx;
    int heap = (n_raw > 2048);
    if (heap) {
        h = (double *)malloc((size_t)n_raw * sizeof(double));
        l = (double *)malloc((size_t)n_raw * sizeof(double));
        c = (double *)malloc((size_t)n_raw * sizeof(double));
        amt = (double *)malloc((size_t)n_raw * sizeof(double));
        valid_idx = (Py_ssize_t *)malloc((size_t)n_raw * sizeof(Py_ssize_t));
        if (!h || !l || !c || !amt || !valid_idx) {
            Py_DECREF(rows_seq);
            free(h); free(l); free(c); free(amt); free(valid_idx);
            return PyErr_NoMemory();
        }
    }

    PyObject **items = PySequence_Fast_ITEMS(rows_seq);
    Py_ssize_t n = 0;
    for (Py_ssize_t i = 0; i < n_raw; i++) {
        PyObject *tup = items[i];
        if (!PyTuple_Check(tup) || PyTuple_GET_SIZE(tup) < 6) {
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            Py_RETURN_NONE;
        }
        double cv;
        if (parse_double_or_nan(PyTuple_GET_ITEM(tup, 4), &cv) < 0) {
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        if (!isfinite(cv) || cv <= 0.0) continue;

        double hv, lv, av;
        if (parse_double_or_nan(PyTuple_GET_ITEM(tup, 2), &hv) < 0 ||
            parse_double_or_nan(PyTuple_GET_ITEM(tup, 3), &lv) < 0 ||
            parse_double_or_nan(PyTuple_GET_ITEM(tup, 5), &av) < 0) {
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        h[n] = hv;
        l[n] = lv;
        c[n] = cv;
        amt[n] = av;
        valid_idx[n] = i;
        n++;
    }

    if (n < 30) {
        Py_DECREF(rows_seq);
        if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
        Py_RETURN_NONE;
    }

    /* Extract start_date, as_of, and tail dates for suspend_ratio before releasing rows_seq */
    PyObject *start_date_raw = PyTuple_GET_ITEM(items[valid_idx[0]], 0);
    PyObject *as_of_raw = PyTuple_GET_ITEM(items[valid_idx[n - 1]], 0);
    PyObject *start_date_obj = extract_date_unicode(start_date_raw);
    PyObject *as_of_obj = extract_date_unicode(as_of_raw);

    Py_ssize_t tail_count = n < limit_win ? n : limit_win;
    PyObject *tail_dates = PyList_New(tail_count);
    if (!start_date_obj || !as_of_obj || !tail_dates) {
        Py_XDECREF(start_date_obj); Py_XDECREF(as_of_obj); Py_XDECREF(tail_dates);
        Py_DECREF(rows_seq);
        if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
        return NULL;
    }
    Py_ssize_t tail_start = n - tail_count;
    for (Py_ssize_t k = 0; k < tail_count; k++) {
        PyObject *dr = PyTuple_GET_ITEM(items[valid_idx[tail_start + k]], 0);
        PyObject *ds = extract_date_unicode(dr);
        if (!ds) {
            Py_DECREF(tail_dates); Py_DECREF(start_date_obj); Py_DECREF(as_of_obj);
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        PyList_SET_ITEM(tail_dates, k, ds);
    }
    Py_DECREF(rows_seq);

    AllStats st;
    Py_BEGIN_ALLOW_THREADS
    compute_all_core(
        n, h, l, c, amt,
        limit_pct, rw_mean,
        vol_win, atr_win, amp_win, adf_max_lag,
        hurst_lags, n_hurst_lags,
        cross_win, amount_win, limit_win,
        year_days, canonical_override,
        &st
    );
    Py_END_ALLOW_THREADS

    double close_last = c[n - 1];
    if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }

    if (st.adf_singular) {
        Py_DECREF(tail_dates); Py_DECREF(start_date_obj); Py_DECREF(as_of_obj);
        Py_RETURN_NONE;
    }

    PyObject *dict = build_metrics_dict(
        asset_c, as_of_obj, start_date_obj, n, close_last, &st, turnover_obj, canonical_override
    );
    Py_DECREF(start_date_obj);
    Py_DECREF(as_of_obj);
    if (!dict) {
        Py_DECREF(tail_dates);
        return NULL;
    }
    PyObject *ret = PyTuple_Pack(2, dict, tail_dates);
    Py_DECREF(dict);
    Py_DECREF(tail_dates);
    return ret;
}

static inline int mapping_get_borrowed_or_new(PyObject *row, PyObject *key, PyObject **out_val, int *need_decref) {
    if (PyDict_CheckExact(row)) {
        PyObject *v = PyDict_GetItemWithError(row, key);
        if (!v && PyErr_Occurred()) return -1;
        *out_val = v;
        *need_decref = 0;
        return 0;
    }
    PyObject *v = PyObject_GetItem(row, key);
    if (!v) {
        if (PyErr_ExceptionMatches(PyExc_KeyError)) {
            PyErr_Clear();
            *out_val = NULL;
            *need_decref = 0;
            return 0;
        }
        return -1;
    }
    *out_val = v;
    *need_decref = 1;
    return 0;
}

static PyObject *py_compute_from_dicts_c(PyObject *self, PyObject *args) {
    (void)self;
    PyObject *rows_obj, *turnover_obj, *hurst_lags_obj;
    const char *asset_c;
    double limit_pct, rw_mean, year_days;
    int vol_win, atr_win, amp_win, adf_max_lag, cross_win, amount_win, limit_win, canonical_override;

    if (!PyArg_ParseTuple(
            args, "OsOddiiiiOiiidp",
            &rows_obj, &asset_c, &turnover_obj,
            &limit_pct, &rw_mean,
            &vol_win, &atr_win, &amp_win, &adf_max_lag,
            &hurst_lags_obj,
            &cross_win, &amount_win, &limit_win,
            &year_days, &canonical_override)) {
        return NULL;
    }

    PyObject *rows_seq = PySequence_Fast(rows_obj, "rows must be a sequence");
    if (!rows_seq) return NULL;
    Py_ssize_t n_raw = PySequence_Fast_GET_SIZE(rows_seq);
    if (n_raw <= 0) {
        Py_DECREF(rows_seq);
        Py_RETURN_NONE;
    }

    PyObject **items = PySequence_Fast_ITEMS(rows_seq);
    PyObject *first = items[0];
    if (!PyDict_Check(first) && !PyObject_HasAttr(first, sk_keys)) {
        Py_DECREF(rows_seq);
        PyErr_SetString(PyExc_TypeError, "rows must be mapping objects");
        return NULL;
    }
    if (n_raw < 30) {
        Py_DECREF(rows_seq);
        Py_RETURN_NONE;
    }

    PyObject *lags_seq = PySequence_Fast(hurst_lags_obj, "lags must be sequence");
    if (!lags_seq) {
        Py_DECREF(rows_seq);
        return NULL;
    }
    Py_ssize_t n_hl_raw = PySequence_Fast_GET_SIZE(lags_seq);
    int hurst_lags[64];
    int n_hurst_lags = (int)(n_hl_raw < 64 ? n_hl_raw : 64);
    for (int i = 0; i < n_hurst_lags; i++) {
        hurst_lags[i] = (int)PyLong_AsLong(PySequence_Fast_GET_ITEM(lags_seq, i));
    }
    Py_DECREF(lags_seq);
    if (PyErr_Occurred()) {
        Py_DECREF(rows_seq);
        return NULL;
    }

    double stack_arr[2048 * 4];
    Py_ssize_t stack_idx[2048];
    double *h = stack_arr;
    double *l = stack_arr + 2048;
    double *c = stack_arr + 4096;
    double *amt = stack_arr + 6144;
    Py_ssize_t *valid_idx = stack_idx;
    int heap = (n_raw > 2048);
    if (heap) {
        h = (double *)malloc((size_t)n_raw * sizeof(double));
        l = (double *)malloc((size_t)n_raw * sizeof(double));
        c = (double *)malloc((size_t)n_raw * sizeof(double));
        amt = (double *)malloc((size_t)n_raw * sizeof(double));
        valid_idx = (Py_ssize_t *)malloc((size_t)n_raw * sizeof(Py_ssize_t));
        if (!h || !l || !c || !amt || !valid_idx) {
            Py_DECREF(rows_seq);
            free(h); free(l); free(c); free(amt); free(valid_idx);
            return PyErr_NoMemory();
        }
    }

    Py_ssize_t n = 0;
    for (Py_ssize_t i = 0; i < n_raw; i++) {
        PyObject *row = items[i];
        PyObject *cv_obj = NULL, *hv_obj = NULL, *lv_obj = NULL, *av_obj = NULL;
        int dc = 0, dh = 0, dl = 0, da = 0;

        if (mapping_get_borrowed_or_new(row, sk_close, &cv_obj, &dc) < 0) {
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        double cv = NAN;
        if (cv_obj) {
            int rc = parse_double_or_nan(cv_obj, &cv);
            if (dc) Py_DECREF(cv_obj);
            if (rc < 0) {
                Py_DECREF(rows_seq);
                if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
                return NULL;
            }
        }
        if (!isfinite(cv) || cv <= 0.0) continue;

        double hv = NAN, lv = NAN, av = NAN;
        if (mapping_get_borrowed_or_new(row, sk_high, &hv_obj, &dh) < 0 ||
            mapping_get_borrowed_or_new(row, sk_low, &lv_obj, &dl) < 0 ||
            mapping_get_borrowed_or_new(row, sk_amount, &av_obj, &da) < 0) {
            if (dh) Py_XDECREF(hv_obj);
            if (dl) Py_XDECREF(lv_obj);
            if (da) Py_XDECREF(av_obj);
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        int rch = hv_obj ? parse_double_or_nan(hv_obj, &hv) : 0;
        int rcl = lv_obj ? parse_double_or_nan(lv_obj, &lv) : 0;
        int rca = av_obj ? parse_double_or_nan(av_obj, &av) : 0;
        if (dh) Py_DECREF(hv_obj);
        if (dl) Py_DECREF(lv_obj);
        if (da) Py_DECREF(av_obj);
        if (rch < 0 || rcl < 0 || rca < 0) {
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        h[n] = hv;
        l[n] = lv;
        c[n] = cv;
        amt[n] = av;
        valid_idx[n] = i;
        n++;
    }

    if (n < 30) {
        Py_DECREF(rows_seq);
        if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
        Py_RETURN_NONE;
    }

    PyObject *d_start = NULL, *d_as_of = NULL;
    int ds_dec = 0, da_dec = 0;
    if (mapping_get_borrowed_or_new(items[valid_idx[0]], sk_date, &d_start, &ds_dec) < 0 ||
        mapping_get_borrowed_or_new(items[valid_idx[n - 1]], sk_date, &d_as_of, &da_dec) < 0) {
        if (ds_dec) Py_XDECREF(d_start);
        if (da_dec) Py_XDECREF(d_as_of);
        Py_DECREF(rows_seq);
        if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
        return NULL;
    }
    PyObject *start_date_obj = extract_date_unicode(d_start);
    PyObject *as_of_obj = extract_date_unicode(d_as_of);
    if (ds_dec) Py_XDECREF(d_start);
    if (da_dec) Py_XDECREF(d_as_of);

    Py_ssize_t tail_count = n < limit_win ? n : limit_win;
    PyObject *tail_dates = PyList_New(tail_count);
    if (!start_date_obj || !as_of_obj || !tail_dates) {
        Py_XDECREF(start_date_obj); Py_XDECREF(as_of_obj); Py_XDECREF(tail_dates);
        Py_DECREF(rows_seq);
        if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
        return NULL;
    }
    Py_ssize_t tail_start = n - tail_count;
    for (Py_ssize_t k = 0; k < tail_count; k++) {
        PyObject *dr = NULL;
        int d_dec = 0;
        if (mapping_get_borrowed_or_new(items[valid_idx[tail_start + k]], sk_date, &dr, &d_dec) < 0) {
            Py_DECREF(tail_dates); Py_DECREF(start_date_obj); Py_DECREF(as_of_obj);
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        PyObject *ds = extract_date_unicode(dr);
        if (d_dec) Py_XDECREF(dr);
        if (!ds) {
            Py_DECREF(tail_dates); Py_DECREF(start_date_obj); Py_DECREF(as_of_obj);
            Py_DECREF(rows_seq);
            if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }
            return NULL;
        }
        PyList_SET_ITEM(tail_dates, k, ds);
    }
    Py_DECREF(rows_seq);

    AllStats st;
    Py_BEGIN_ALLOW_THREADS
    compute_all_core(
        n, h, l, c, amt,
        limit_pct, rw_mean,
        vol_win, atr_win, amp_win, adf_max_lag,
        hurst_lags, n_hurst_lags,
        cross_win, amount_win, limit_win,
        year_days, canonical_override,
        &st
    );
    Py_END_ALLOW_THREADS

    double close_last = c[n - 1];
    if (heap) { free(h); free(l); free(c); free(amt); free(valid_idx); }

    if (st.adf_singular) {
        Py_DECREF(tail_dates); Py_DECREF(start_date_obj); Py_DECREF(as_of_obj);
        Py_RETURN_NONE;
    }

    PyObject *dict = build_metrics_dict(
        asset_c, as_of_obj, start_date_obj, n, close_last, &st, turnover_obj, canonical_override
    );
    Py_DECREF(start_date_obj);
    Py_DECREF(as_of_obj);
    if (!dict) {
        Py_DECREF(tail_dates);
        return NULL;
    }
    PyObject *ret = PyTuple_Pack(2, dict, tail_dates);
    Py_DECREF(dict);
    Py_DECREF(tail_dates);
    return ret;
}

static PyMethodDef StatsCMethods[] = {
    {"wilder_c", py_wilder_c, METH_VARARGS, "Wilder smoothing in C99"},
    {"adf_tau_c", py_adf_tau_c, METH_VARARGS, "ADF tau statistic in C99"},
    {"hurst_raw_c", py_hurst_raw_c, METH_VARARGS, "Raw Hurst exponent in C99"},
    {"half_life_c", py_half_life_c, METH_VARARGS, "OU half-life in C99"},
    {"compute_arrays_c", py_compute_arrays_c, METH_VARARGS, "Compute all indicators from float64 arrays"},
    {"compute_from_tuples_c", py_compute_from_tuples_c, METH_VARARGS, "Unpack raw DB tuples and compute all indicators in C99"},
    {"compute_from_dicts_c", py_compute_from_dicts_c, METH_VARARGS, "Unpack dict/Row mappings and compute all indicators in C99"},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef stats_c_module = {
    PyModuleDef_HEAD_INIT,
    "_stats_c",
    "C99 accelerated screening metrics kernel",
    -1,
    StatsCMethods
};

PyMODINIT_FUNC PyInit__stats_c(void) {
    if (init_stats_keys() < 0) return NULL;
    return PyModule_Create(&stats_c_module);
}
