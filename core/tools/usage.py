"""Part C: subscription usage forecasts (Claude, Codex, Gemini). Display only.

usage_forecast(provider) -> JSON-serialisable dict with a short `summary`.

Data (read only), all under the board directory (paths.board_dir):
  Claude : USAGE_HISTORY.tsv           rows (time, subscription=Claude, used_pct, reset_time), weekly window
  Codex  : CODEX_VERIFIED_WEEKLY.tsv   rows (login-scope hash, time, used_pct, reset_time), weekly window
           (+ the old Codex rows of USAGE_HISTORY.tsv; merged for history only)
  Gemini : GOOGLE_QUOTA.tsv            rows (time, account, used_pct, reset_time); "Google Gemini ..." pools
           "Gemini" = the Google AI weekly Gemini pool ("Google Gemini 本周"), the long window that binds;
           the 5-hour pool ("Google Gemini 5小时") is reported as a secondary, unbacktested field.
           used_pct is 100 - remaining % (see google_quota() in collect_board.py).

Method (stdlib only):
  1. Current segment: rows whose reset time chains within 6 h of the newest row's reset (the reset time drifts
     by hours and can move; isolated foreign rows are skipped), then cut at the last persistent level drop of
     >= 8 points (a manual quota reset inside the window).
  2. Clean: median filter (5) then monotone (isotonic) fit, since usage inside a window only grows.
  3. Block bootstrap: increments of the cleaned series over the last W hours in blocks of B hours are resampled
     with replacement over the horizon to the reset. Gives rate, pct at reset and exhaustion time, each with
     a 10-90 % interval. W and B were chosen by backtest.
Manual resets in the future are not forecast.
"""
from __future__ import annotations

import bisect
import datetime as dt
import math
import os
import random
import time
from pathlib import Path
from zoneinfo import ZoneInfo

import sys
sys.path.append(str(Path(__file__).resolve().parents[1]))       # core/: settings and the board modules
import settings  # noqa: E402
from settings import GEMINI_POOL_NOTE  # noqa: E402

ET = ZoneInfo("America/New_York")
BOARD_DIR = Path(os.environ.get("USAGE_BOARD_DIR", settings.BOARD_DIR))
HOUR = 3600
WEEK = 7 * 86400
CHAIN_TOL = 6 * HOUR          # reset drift treated as the same window
DROP_POINTS = 8.0             # persistent level drop treated as a manual quota reset
STALE_S = 30 * 60
LOW, HIGH = 0.10, 0.90        # interval quantiles (80 % interval)

# Chosen by backtest: rate window (hours, None = whole segment) and block length (hours).
DEFAULT_WINDOW_H = 24
DEFAULT_BLOCK_H = 3
DEFAULT_SIGMA = 0.5           # log-normal rate-regime multiplier per bootstrap path (chosen by backtest)

PROVIDERS = ("Claude", "Codex", "Gemini")


# ---------------------------------------------------------------- loading
def _read_tsv(path):
    try:
        with open(path, encoding="utf-8") as f:
            return [line.rstrip("\n").split("\t") for line in f][1:]
    except OSError:
        return []


def load_series(provider, board_dir=None):
    """Return {pool: [(t, used, reset|None), ...]} sorted by time, for one provider."""
    board = Path(board_dir) if board_dir else BOARD_DIR
    out = {}
    if provider == "Claude":
        rows = []
        for r in _read_tsv(board / "USAGE_HISTORY.tsv"):
            if len(r) == 4 and r[1] == "Claude":
                rows.append(_row(r[0], r[2], r[3]))
        out["weekly"] = rows
    elif provider == "Codex":
        rows = []
        for r in _read_tsv(board / "CODEX_VERIFIED_WEEKLY.tsv"):
            if len(r) == 4:
                rows.append(_row(r[1], r[2], r[3]))
        for r in _read_tsv(board / "USAGE_HISTORY.tsv"):
            if len(r) == 4 and r[1] == "Codex":
                rows.append(_row(r[0], r[2], r[3]))
        out["weekly"] = rows
    elif provider == "Gemini":
        weekly, five = [], []
        for r in _read_tsv(board / "GOOGLE_QUOTA.tsv"):
            if len(r) != 4:
                continue
            if r[1] == "Google Gemini 本周":
                weekly.append(_row(r[0], r[2], r[3]))
            elif r[1] == "Google Gemini 5小时":
                five.append(_row(r[0], r[2], r[3]))
        out["weekly"], out["five_hour"] = weekly, five
    else:
        raise ValueError(f"provider must be one of {PROVIDERS}, got {provider!r}")
    for pool, rows in out.items():
        rows = [r for r in rows if r is not None and 0 <= r[1] <= 100]
        rows = sorted(set(rows), key=lambda r: (r[0], r[1], r[2] or 0))
        out[pool] = rows
    return out


def _row(t, used, reset):
    try:
        return (int(float(t)), float(used), int(float(reset)) if reset not in ("", None) else None)
    except ValueError:
        return None


# ---------------------------------------------------------------- series logic
def _median(xs):
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else 0.5 * (s[n // 2 - 1] + s[n // 2])


def chain_segment(rows, now, tol=CHAIN_TOL, stop_after=3):
    """Rows of the newest reset window as of `now` (reset time chained within tol; isolated foreign rows skipped)."""
    hi = bisect.bisect_right([r[0] for r in rows], now)
    rows = [r for r in rows[:hi] if r[2] is not None]
    if not rows:
        return []
    ref, foreign, seg = rows[-1][2], 0, []
    for r in reversed(rows):
        if abs(r[2] - ref) <= tol:
            seg.append(r)
            ref, foreign = r[2], 0
        else:
            foreign += 1
            if foreign >= stop_after:
                break
    seg.reverse()
    return seg


def level_shift_indices(u, drop=DROP_POINTS):
    """Indices i where the series drops persistently (median of previous 3 minus median of next 1-3 >= drop)."""
    out, i, n = [], 1, len(u)
    while i < n:
        after = u[i:i + 3]
        if len(after) >= 2:
            before = _median(u[max(0, i - 3):i])
            if before - _median(after) >= drop:
                mid = 0.5 * (before + _median(after))
                j = i
                while j - 1 >= 1 and u[j - 1] < mid:
                    j -= 1
                out.append(j)
                i = max(i, j) + 3
                continue
        i += 1
    return out


def current_segment(rows, now):
    """Chain segment as of `now`, cut at the last manual reset (level drop)."""
    seg = chain_segment(rows, now)
    if len(seg) >= 3:
        shifts = level_shift_indices([r[1] for r in seg])
        if shifts:
            seg = seg[shifts[-1]:]
    return seg


def clean_series(seg):
    """Median filter (5) then isotonic (non-decreasing) fit; returns [(t, u)]."""
    u = [r[1] for r in seg]
    n = len(u)
    m = [_median(u[max(0, i - 2):i + 3]) for i in range(n)]
    blocks = []  # pool adjacent violators: [sum, count]
    for x in m:
        blocks.append([x, 1])
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            s, c = blocks.pop()
            blocks[-1][0] += s
            blocks[-1][1] += c
    fit = []
    for s, c in blocks:
        fit.extend([s / c] * c)
    return [(seg[i][0], min(100.0, max(0.0, fit[i]))) for i in range(n)]


def _interp(points, t):
    ts = [p[0] for p in points]
    i = bisect.bisect_right(ts, t)
    if i == 0:
        return points[0][1]
    if i == len(points):
        return points[-1][1]
    (t0, u0), (t1, u1) = points[i - 1], points[i]
    return u0 if t1 == t0 else u0 + (u1 - u0) * (t - t0) / (t1 - t0)


def block_increments(points, now, window_h, block_h):
    """Increments (percentage points) of consecutive blocks of block_h ending at `now`, over the last window_h
    (or the whole segment when window_h is None), using only blocks fully inside the data span."""
    span = now - points[0][0]
    if window_h is not None:
        span = min(span, window_h * HOUR)
    nb = int(span // (block_h * HOUR))
    inc = []
    for k in range(nb):
        t1 = now - k * block_h * HOUR
        t0 = t1 - block_h * HOUR
        inc.append(max(0.0, _interp(points, t1) - _interp(points, t0)))
    return inc


def _quantile(xs, q):
    s = sorted(xs)
    if not s:
        return None
    pos = q * (len(s) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    if s[lo] == s[hi]:
        return s[lo]
    if math.inf in (s[lo], s[hi]):
        return s[hi] if pos - lo >= 0.5 else s[lo]
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def forecast_segment(seg, now, window_h=DEFAULT_WINDOW_H, block_h=DEFAULT_BLOCK_H, n_boot=2000, seed=0,
                     period=WEEK, sigma=None):
    """Core forecast for one segment of rows (t, used, reset). Returns a dict of numbers (epoch times), or None."""
    if not seg:
        return None
    reset = seg[-1][2]
    pts = clean_series(seg)
    u0 = pts[-1][1]
    t_last = seg[-1][0]
    horizon = reset - now
    out = dict(used_pct=u0, reset_epoch=reset, horizon_h=horizon / HOUR, t_last=t_last,
               readings=len(seg), segment_start=seg[0][0])
    if horizon <= 0:
        out.update(method="reset_passed", low_confidence=True)
        return out
    inc = block_increments(pts, now, window_h, block_h)
    need = 100.0 - u0
    bh = block_h * HOUR
    sigma = DEFAULT_SIGMA if sigma is None else sigma
    if len(inc) >= 2:
        nfull, frac = divmod(horizon, bh)
        nfull = int(nfull)
        rng = random.Random(seed)
        total, exh = [], []
        for _ in range(n_boot):
            cum, t_ex = 0.0, None
            mult = math.exp(sigma * rng.gauss(0, 1) - sigma * sigma / 2) if sigma > 0 else 1.0
            for k in range(nfull + (1 if frac > 0 else 0)):
                x = rng.choice(inc) * mult
                if k == nfull:
                    x *= frac / bh
                    width = frac
                else:
                    width = bh
                if t_ex is None and need <= 0:
                    t_ex = 0.0
                if t_ex is None and cum + x >= need and x > 0:
                    t_ex = k * bh + width * (need - cum) / x
                cum += x
            if t_ex is None and need <= 0:
                t_ex = 0.0
            total.append(cum)
            exh.append(t_ex)
        pct = [min(100.0, u0 + c) for c in total]
        rate = [c / (horizon / HOUR) for c in total]
        ex_t = [now + e if e is not None else math.inf for e in exh]
        out.update(method=f"block_bootstrap(window={'all' if window_h is None else window_h}h,block={block_h}h)",
                   n_blocks=len(inc), low_confidence=False)
    else:
        # too little history in the segment: average since the window start, wide band, flagged
        start = max(reset - period, seg[0][0])
        hours = max(1.0, (now - start) / HOUR)
        r = u0 / hours
        scen = [0.0, r, 2 * r]
        total = [s * horizon / HOUR for s in scen]
        pct = [min(100.0, u0 + c) for c in total]
        rate = scen
        ex_t = [now + need / s * HOUR if s > 0 and need / s * HOUR <= horizon else math.inf for s in scen]
        if need <= 0:
            ex_t = [now] * 3
        out.update(method="average_since_start(low_data)", n_blocks=len(inc), low_confidence=True)
    out["rate"] = dict(p10=_quantile(rate, LOW), p50=_quantile(rate, 0.5), p90=_quantile(rate, HIGH),
                       mean=sum(rate) / len(rate))
    out["pct_at_reset"] = dict(p10=_quantile(pct, LOW), p50=_quantile(pct, 0.5), p90=_quantile(pct, HIGH))
    finite = [x for x in ex_t if x != math.inf]
    out["prob_exhaust_before_reset"] = len(finite) / len(ex_t)
    out["exhaustion_epoch"] = {k: (None if _quantile(ex_t, q) == math.inf else _quantile(ex_t, q))
                               for k, q in (("p10", LOW), ("p50", 0.5), ("p90", HIGH))}
    return out


# ---------------------------------------------------------------- presentation
def _et(epoch):
    if epoch is None:
        return None
    return dt.datetime.fromtimestamp(epoch, ET).strftime("%m-%d %H:%M %Z")


def _round(x, nd=1):
    return None if x is None else round(x, nd)


def _present(fc, now):
    if fc is None:
        return None
    d = dict(used_pct=_round(fc["used_pct"]), reset_epoch=fc["reset_epoch"], reset_et=_et(fc["reset_epoch"]),
             hours_to_reset=_round(fc["horizon_h"]), readings_in_segment=fc["readings"],
             segment_start_et=_et(fc["segment_start"]), last_reading_et=_et(fc["t_last"]),
             stale_minutes=int(max(0, now - fc["t_last"]) // 60), method=fc["method"],
             low_confidence=fc["low_confidence"])
    if "rate" in fc:
        d["rate_pct_per_h"] = {k: _round(v, 2) for k, v in fc["rate"].items() if k != "mean"}
        d["pct_at_reset"] = {k: _round(v) for k, v in fc["pct_at_reset"].items()}
        d["prob_exhaust_before_reset"] = _round(fc["prob_exhaust_before_reset"], 2)
        d["exhaustion"] = {k: (_et(v) if v is not None else "after reset") for k, v in fc["exhaustion_epoch"].items()}
        d["exhaustion_epoch"] = fc["exhaustion_epoch"]
    return d


def _summary(provider, pool, d):
    if d is None:
        return f"{provider} {pool}: no usable data."
    s = f"{provider} {pool}: {d['used_pct']:g}% used, resets {d['reset_et']} ({d['hours_to_reset']} h)."
    if "rate_pct_per_h" not in d:
        return s + " Reset time has passed; waiting for a new reading."
    r, p = d["rate_pct_per_h"], d["pct_at_reset"]
    s += (f" Rate {r['p50']} %/h (80% interval {r['p10']}-{r['p90']}); at reset {p['p50']}% "
          f"({p['p10']}-{p['p90']}); P(exhausted before reset) {d['prob_exhaust_before_reset']}.")
    if d["prob_exhaust_before_reset"] >= 0.5:
        s += f" Median exhaustion {d['exhaustion']['p50']}."
    if d["low_confidence"]:
        s += " Low confidence (little data in this window)."
    if d["stale_minutes"] > STALE_S // 60:
        s += f" Last reading {d['stale_minutes']} min old."
    return s


def usage_forecast(provider: str, now: float | None = None, board_dir=None) -> dict:
    """Usage forecast for provider in Claude / Codex / Gemini. Display only; reads the board ledgers."""
    names = {p.lower(): p for p in PROVIDERS}
    key = names.get(str(provider).strip().lower())
    if key is None:
        return dict(provider=provider, error=f"unknown provider; use one of {list(PROVIDERS)}",
                    summary=f"Unknown provider {provider!r}.")
    now = int(now if now is not None else time.time())
    series = load_series(key, board_dir)
    result = dict(provider=key, as_of_epoch=now, as_of_et=_et(now), interval="80% (p10-p90)",
                  note="Display only. Intervals come from a block bootstrap over recent usage; manual quota resets are not predicted.")
    if key == "Gemini":
        result["pool_definition"] = ("Gemini = Google AI weekly Gemini pool ('Google Gemini 本周'); the 5-hour pool "
                                     "is shown under pools.five_hour (not backtested). " + GEMINI_POOL_NOTE)
    result["pool"] = "weekly"
    result["backtest_note"] = ("Backtest over 7 days, pooled: median error of the p50 forecast 2.0 pp at 6 h "
                               "(p90 7.6) and 8.8 pp at 24 h (p90 27.7); the 80% interval covered 67% and 53% of actuals, "
                               "so read intervals as optimistic when the usage rate is changing (Gemini and Codex ramped up).")
    weekly = _present(forecast_segment(current_segment(series["weekly"], now), now), now)
    result["weekly"] = weekly
    summaries = [_summary(key, "weekly", weekly)]
    if key == "Gemini":
        five_rows = series["five_hour"]
        seg5 = current_segment(five_rows, now)
        # a 5-hour window that has not started has no reset time; the newest row decides
        if five_rows and five_rows[-1][2] is not None and seg5:
            five = _present(forecast_segment(seg5, now, window_h=2, block_h=0.5, period=5 * HOUR), now)
        else:
            five = None
        result["pools"] = {"five_hour": five}
        if five is None:
            summaries.append("Gemini 5-hour: window not started or no data.")
        else:
            summaries.append(_summary(key, "5-hour", five))
    result["summary"] = " ".join(summaries)
    return result


if __name__ == "__main__":
    import json
    import sys
    for p in (sys.argv[1:] or PROVIDERS):
        print(json.dumps(usage_forecast(p), ensure_ascii=False, indent=2))
