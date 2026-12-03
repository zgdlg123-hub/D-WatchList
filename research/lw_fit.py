import glob
import json
import os
import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge


def load_latest_json():
    candidates = sorted(
        glob.glob("research/lw_*.json") + glob.glob("lw_*.json"),
        key=os.path.getmtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError("未找到 research/lw_*.json 样本文件")
    path = candidates[0]
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return path, data


def parse_sample(sample):
    em_raw = sample.get("em_min") or []
    snap = sample.get("lw_snapshot") or {}
    lw_raw = snap.get("gray_money_line") or []
    info = snap.get("stock_info") or {}

    if len(em_raw) < 180 or len(lw_raw) < 120:
        return None

    em_rows = []
    for line in em_raw:
        parts = str(line).split(",")
        if len(parts) < 8:
            continue
        t = parts[0].strip()
        if t < "09:30" or t > "15:00":
            continue
        em_rows.append(
            {
                "time": t,
                "close": float(parts[2]),
                "vol": float(parts[5]),
                "amount": float(parts[6]),
            }
        )
    df = pd.DataFrame(em_rows).drop_duplicates(subset=["time"]).sort_values("time").reset_index(drop=True)
    if len(df) < 180:
        return None

    info_trade = float(info.get("trade") or 0)
    info_zdf = float(info.get("zdf") or 0)
    if info_trade > 0 and (1.0 + info_zdf / 100.0) > 0.5:
        pre_close = round(info_trade / (1.0 + info_zdf / 100.0), 2)
    else:
        pre_close = float(df["close"].iloc[0])

    cum_amt = df["amount"].cumsum()
    cum_vol = df["vol"].cumsum()
    df["vwap"] = np.where(cum_vol > 0, cum_amt / (cum_vol * 100.0), df["close"])
    df["amt_wan"] = df["amount"] / 10000.0
    day_amt_wan = float(df["amt_wan"].sum())
    if day_amt_wan < 500:
        return None

    lw_rows = []
    for p in lw_raw:
        t = str(p.get("time") or "").strip()
        if t < "09:30" or t > "15:00" or ("11:30" < t < "13:01"):
            continue
        lw_rows.append(
            {
                "time": t,
                "lw_light": float(p.get("plain_money") or 0.0),
                "lw_dark": float(p.get("gray_money") or 0.0),
                "lw_total": float(p.get("total_money") or 0.0),
            }
        )
    lw_df = pd.DataFrame(lw_rows).drop_duplicates(subset=["time"]).sort_values("time").reset_index(drop=True)
    if len(lw_df) < 100:
        return None

    # 清洗历史快照中瞬间全归零脏点
    all_zero = (lw_df["lw_light"] == 0) & (lw_df["lw_dark"] == 0) & (lw_df["lw_total"] == 0)
    prev_nonzero = (lw_df["lw_light"].abs() + lw_df["lw_dark"].abs()).shift(1).fillna(0) > 1.0
    glitch_mask = all_zero & prev_nonzero
    in_glitch = False
    clean_mask = np.zeros(len(lw_df), dtype=bool)
    for i in range(len(lw_df)):
        if glitch_mask.iloc[i]:
            in_glitch = True
            clean_mask[i] = True
        elif in_glitch and all_zero.iloc[i]:
            clean_mask[i] = True
        else:
            in_glitch = False
    lw_df.loc[clean_mask, ["lw_light", "lw_dark", "lw_total"]] = np.nan

    m = df.merge(lw_df, on="time", how="left")
    m[["lw_light", "lw_dark", "lw_total"]] = m[["lw_light", "lw_dark", "lw_total"]].ffill().fillna(0.0)
    m["lw_total"] = m["lw_light"] + m["lw_dark"]
    m["lw_spread"] = m["lw_dark"] - m["lw_light"]

    m["y_light"] = m["lw_light"].diff().fillna(m["lw_light"])
    m["y_dark"] = m["lw_dark"].diff().fillna(m["lw_dark"])
    m["y_total"] = m["lw_total"].diff().fillna(m["lw_total"])
    m["y_spread"] = m["lw_spread"].diff().fillna(m["lw_spread"])

    cap = max(day_amt_wan * 0.25, 3000.0)
    for col in ["y_light", "y_dark", "y_total", "y_spread"]:
        m[col] = m[col].clip(-cap, cap)

    # === 100% 手机通达信免费分时可得 & 严格奇对称（杜绝任何单边正/负漂移） ===
    c = m["close"]
    amt = m["amt_wan"]
    vwap = m["vwap"]
    idx = np.arange(1, len(m) + 1)

    c_p1 = c.shift(1).fillna(pre_close)
    c_p3 = c.shift(3).fillna(pre_close)
    c_p5 = c.shift(5).fillna(pre_close)
    c_p10 = c.shift(10).fillna(pre_close)
    vwap_p5 = vwap.shift(5).fillna(vwap)

    dc = c - c_p1
    zdf = (c - pre_close) / pre_close * 100.0
    ret1 = dc / pre_close * 100.0
    ret3 = (c - c_p3) / pre_close * 100.0
    ret5 = (c - c_p5) / pre_close * 100.0
    vwap_bias = (c - vwap) / pre_close * 100.0
    vwap_chg5 = (vwap - vwap_p5) / pre_close * 100.0

    is_zt = (zdf >= 9.6).astype(float)
    is_dt = (zdf <= -9.6).astype(float)

    dir_p = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(dc)))
    dir_vwap = np.sign(c - vwap)
    dir_mix = np.where(dir_p != 0, dir_p, 0.5 * dir_vwap)
    dir_3 = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(c - c_p3)))
    dir_5 = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(c - c_p5)))
    dir_10 = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(c - c_p10)))

    ma_amt15 = amt.rolling(15, min_periods=1).mean()
    vol_ratio = amt / (ma_amt15 + 1e-6)

    pulse_15 = np.maximum(amt - 1.5 * ma_amt15, 0.0)
    pulse_20 = np.maximum(amt - 2.0 * ma_amt15, 0.0)
    spike_20 = np.where(amt >= 2.0 * ma_amt15, amt, 0.0)
    steady_15 = np.minimum(amt, 1.5 * ma_amt15)
    quiet_12 = np.where(amt <= 1.2 * ma_amt15, amt, 0.0)

    big_300 = np.where(amt >= 300.0, amt - 300.0, 0.0)
    big_500 = np.where(amt >= 500.0, amt, 0.0)
    big_1000 = np.where(amt >= 1000.0, amt, 0.0)
    small_300 = np.minimum(amt, 300.0)

    hh20 = c.rolling(20, min_periods=1).max()
    ll20 = c.rolling(20, min_periods=1).min()
    pos20 = np.where((hh20 - ll20) > 1e-4, 2.0 * (c - ll20) / (hh20 - ll20) - 1.0, 0.0)

    # --- 1. 趋势/全量基础特征（全部奇对称） ---
    m["F_amt_dir"] = amt * dir_mix
    m["F_amt_dirP"] = amt * dir_p
    m["F_amt_ret1"] = amt * np.clip(ret1, -2.0, 2.0)
    m["F_amt_ret3"] = amt * np.clip(ret3, -3.0, 3.0)
    m["F_amt_ret5"] = amt * np.clip(ret5, -3.0, 3.0)
    m["F_amt_vwap_bias"] = amt * np.clip(vwap_bias, -3.0, 3.0)
    m["F_amt_vwap_dir"] = amt * dir_vwap
    m["F_amt_vwap_chg5"] = amt * np.clip(vwap_chg5 * 5.0, -2.0, 2.0)
    m["F_limit_amt"] = (is_zt - is_dt) * amt

    # --- 2. 大单脉冲特征（全部奇对称） ---
    m["F_pulse15_dirP"] = pulse_15 * dir_p
    m["F_pulse20_dirP"] = pulse_20 * dir_p
    m["F_spike20_dirP"] = spike_20 * dir_p
    m["F_pulse15_ret1"] = pulse_15 * np.clip(ret1, -2.0, 2.0)
    m["F_big300_dirP"] = big_300 * dir_p
    m["F_big500_dirP"] = big_500 * dir_p
    m["F_big1000_dirP"] = big_1000 * dir_p
    m["F_open15_dirP"] = np.where(idx <= 15, amt, 0.0) * dir_p

    # --- 3. 温和拆单/均线承接特征（全部奇对称） ---
    m["F_steady15_dir"] = steady_15 * dir_mix
    m["F_steady15_dir3"] = steady_15 * dir_3
    m["F_steady15_vwap"] = steady_15 * np.clip(vwap_bias, -3.0, 3.0)
    m["F_steady15_vwapD"] = steady_15 * dir_vwap
    m["F_steady15_vwapChg5"] = steady_15 * np.clip(vwap_chg5 * 5.0, -2.0, 2.0)
    m["F_steady15_ret1"] = steady_15 * np.clip(ret1, -2.0, 2.0)
    m["F_steady15_ret5"] = steady_15 * np.clip(ret5, -3.0, 3.0)
    m["F_steady15_pos20"] = steady_15 * pos20
    m["F_quiet12_dir"] = quiet_12 * dir_mix
    m["F_quiet12_vwap"] = quiet_12 * np.clip(vwap_bias, -3.0, 3.0)
    m["F_quiet12_dir5"] = quiet_12 * dir_5
    m["F_small300_dir"] = small_300 * dir_mix
    m["F_small300_vwap"] = small_300 * np.clip(vwap_bias, -3.0, 3.0)

    # --- 4. 严格奇对称背离特征（暗吸为正、诱多为负，数学零漂移） ---
    m["F_div_tick_vwap"] = amt * (dir_vwap - dir_p)
    m["F_div_tick_dir5"] = amt * (dir_5 - dir_p)
    m["F_div_tick_dir10"] = amt * (dir_10 - dir_p)
    m["F_div_spike_vwap"] = pulse_15 * (dir_vwap - dir_p)
    m["F_div_big500_vwap"] = big_500 * (dir_vwap - dir_p)
    m["F_sym_absorb_trap"] = (
        np.where((dc < 0) & (c >= vwap), amt, 0.0)
        - np.where((dc > 0) & (c < vwap), amt, 0.0)
    )
    m["F_sym_pulse_absorb"] = (
        np.where((dc < 0) & (c >= vwap), pulse_15, 0.0)
        - np.where((dc > 0) & (c < vwap), pulse_15, 0.0)
    )
    m["F_sym_steady_vs_pulse"] = steady_15 * dir_vwap - pulse_15 * dir_p
    m["F_sym_small_vs_big"] = small_300 * dir_vwap - big_300 * dir_p
    m["F_sym_vwap_minus_ret1"] = amt * (np.clip(vwap_bias, -3.0, 3.0) - np.clip(ret1 * 2.0, -3.0, 3.0))
    m["F_eff_push"] = steady_15 * np.clip(ret1 / (vol_ratio + 0.3), -3.0, 3.0)
    m["F_tail30_vwap"] = np.where(idx >= 210, amt, 0.0) * dir_vwap

    m["key"] = sample["key"]
    m["trade_date"] = sample["trade_date"]
    m["code"] = sample["code"]
    m["name"] = sample["name"]
    m["split"] = sample.get("split", "train")
    m["regime"] = sample.get("regime", "chop")
    m["day_amt_wan"] = day_amt_wan
    return m


def build_slices(df):
    df = df.sort_values(["key", "time"]).reset_index(drop=True)
    keys = df["key"].values
    bounds = np.flatnonzero(keys[1:] != keys[:-1]) + 1
    starts = np.concatenate([[0], bounds])
    ends = np.concatenate([bounds, [len(df)]])
    slices = []
    for s, e in zip(starts, ends):
        slices.append(
            {
                "s": int(s),
                "e": int(e),
                "key": str(keys[s]),
                "code": str(df["code"].iloc[s]),
                "name": str(df["name"].iloc[s]),
                "regime": str(df["regime"].iloc[s]),
                "day_amt_wan": float(df["day_amt_wan"].iloc[s]),
            }
        )
    return df, slices


def fast_corr(a, b):
    am = a - a.mean()
    bm = b - b.mean()
    da = np.dot(am, am)
    db = np.dot(bm, bm)
    if da < 1e-12 or db < 1e-12:
        return np.nan
    return float(np.dot(am, bm) / np.sqrt(da * db))


def eval_pred_array(pred_chg, true_cum_arr, slices, return_detail=False):
    corrs = []
    pos_hits, neg_hits = [], []
    details = []
    for sl in slices:
        s, e = sl["s"], sl["e"]
        p_cum = np.cumsum(pred_chg[s:e])
        t_cum = true_cum_arr[s:e]
        r = fast_corr(p_cum, t_cum)
        if not np.isnan(r):
            corrs.append(r)
        t_end = float(t_cum[-1])
        p_end = float(p_cum[-1])
        scale = max(sl["day_amt_wan"] * 0.005, 50.0)
        if abs(t_end) >= scale:
            hit = int(np.sign(t_end) == np.sign(p_end))
            if t_end > 0:
                pos_hits.append(hit)
            else:
                neg_hits.append(hit)
        if return_detail:
            details.append(
                {
                    "key": sl["key"],
                    "code": sl["code"],
                    "name": sl["name"],
                    "regime": sl["regime"],
                    "day_amt_wan": sl["day_amt_wan"],
                    "corr": r,
                    "true_end": t_end,
                    "pred_end": p_end,
                }
            )
    all_hits = pos_hits + neg_hits
    pos_acc = float(np.mean(pos_hits) * 100.0) if pos_hits else 0.0
    neg_acc = float(np.mean(neg_hits) * 100.0) if neg_hits else 0.0
    bal_acc = 0.5 * (pos_acc + neg_acc) if (pos_hits and neg_hits) else (float(np.mean(all_hits) * 100.0) if all_hits else 0.0)
    res = {
        "corr_med": float(np.nanmedian(corrs)) if corrs else 0.0,
        "corr_mean": float(np.nanmean(corrs)) if corrs else 0.0,
        "dir_acc": float(np.mean(all_hits) * 100.0) if all_hits else 0.0,
        "pos_acc": pos_acc,
        "neg_acc": neg_acc,
        "bal_acc": bal_acc,
        "n_pos": len(pos_hits),
        "n_neg": len(neg_hits),
    }
    if return_detail:
        res["detail"] = pd.DataFrame(details)
    return res


def make_balanced_weights(true_cum_tr, slices_tr):
    pos_sl = [sl for sl in slices_tr if true_cum_tr[sl["e"] - 1] > 0]
    neg_sl = [sl for sl in slices_tr if true_cum_tr[sl["e"] - 1] < 0]
    w = np.ones(len(true_cum_tr), dtype=float)
    if len(pos_sl) > 0 and len(neg_sl) > 0:
        w_pos = 0.5 * (len(pos_sl) + len(neg_sl)) / len(pos_sl)
        w_neg = 0.5 * (len(pos_sl) + len(neg_sl)) / len(neg_sl)
        for sl in pos_sl:
            w[sl["s"] : sl["e"]] = w_pos
        for sl in neg_sl:
            w[sl["s"] : sl["e"]] = w_neg
    return w


def calibrate_scale(raw_pred, true_cum_tr, slices_tr, clip_max=3.5):
    ratios = []
    for sl in slices_tr:
        s, e = sl["s"], sl["e"]
        t_end = float(true_cum_tr[e - 1])
        p_end = float(np.sum(raw_pred[s:e]))
        scale = max(sl["day_amt_wan"] * 0.01, 100.0)
        if abs(t_end) >= scale and abs(p_end) > 1e-3 and np.sign(t_end) == np.sign(p_end):
            ratios.append(abs(t_end) / abs(p_end))
    return float(np.clip(np.median(ratios), 0.3, clip_max)) if ratios else 1.0


def fit_sparse(
    X_tr,
    X_tr_norm,
    y_tr_norm,
    true_cum_tr,
    slices_tr,
    feat_names,
    max_k=4,
    alpha=5.0,
    dir_weight=0.40,
    use_balanced=False,
):
    sw = make_balanced_weights(true_cum_tr, slices_tr) if use_balanced else None
    selected = []
    best_score = -1e9
    best_coefs = None

    for _ in range(max_k):
        cand_idx = None
        cand_score = best_score
        cand_coefs = best_coefs
        for j in range(len(feat_names)):
            if j in selected:
                continue
            trial = selected + [j]
            model = Ridge(alpha=alpha, fit_intercept=False)
            model.fit(X_tr_norm[:, trial], y_tr_norm, sample_weight=sw)
            pred_chg = X_tr[:, trial] @ model.coef_
            m_res = eval_pred_array(pred_chg, true_cum_tr, slices_tr)
            acc_metric = m_res["bal_acc"] if use_balanced else m_res["dir_acc"]
            score = m_res["corr_med"] * (1.0 - dir_weight) + (acc_metric / 100.0) * dir_weight
            if score > cand_score + 0.002:
                cand_score = score
                cand_idx = j
                cand_coefs = model.coef_.copy()
        if cand_idx is None:
            break
        selected.append(cand_idx)
        best_score = cand_score
        best_coefs = cand_coefs

    sel_names = [feat_names[j] for j in selected]
    raw_pred = X_tr[:, selected] @ best_coefs
    mult = calibrate_scale(raw_pred, true_cum_tr, slices_tr)
    return selected, sel_names, best_coefs, best_coefs * mult, mult


def eval_system(name, p_l_chg, p_d_chg, p_t_chg, df_eval, slices_eval):
    p_s_chg = p_d_chg - p_l_chg
    ml = eval_pred_array(p_l_chg, df_eval["lw_light"].values, slices_eval, return_detail=True)
    md = eval_pred_array(p_d_chg, df_eval["lw_dark"].values, slices_eval, return_detail=True)
    mt = eval_pred_array(p_t_chg, df_eval["lw_total"].values, slices_eval, return_detail=True)
    ms = eval_pred_array(p_s_chg, df_eval["lw_spread"].values, slices_eval, return_detail=True)

    dl = ml["detail"].set_index("key")
    dd = md["detail"].set_index("key")
    ds = ms["detail"].set_index("key")

    da_rel, da_strict, da_tot = 0, 0, 0
    bt_rel, bt_strict, bt_tot = 0, 0, 0
    for k in dl.index:
        reg = dl.loc[k, "regime"]
        pl, pd_v = dl.loc[k, "pred_end"], dd.loc[k, "pred_end"]
        tl, td_v = dl.loc[k, "true_end"], dd.loc[k, "true_end"]
        rel_ok = int(np.sign(ds.loc[k, "pred_end"]) == np.sign(ds.loc[k, "true_end"]))
        strict_ok = int(np.sign(pl) == np.sign(tl) and np.sign(pd_v) == np.sign(td_v))
        if reg == "dark_absorb":
            da_tot += 1
            da_rel += rel_ok
            da_strict += strict_ok
        elif reg == "bull_trap":
            bt_tot += 1
            bt_rel += rel_ok
            bt_strict += strict_ok

    return {
        "name": name,
        "ml": ml,
        "md": md,
        "mt": mt,
        "ms": ms,
        "da_rel": da_rel,
        "da_strict": da_strict,
        "da_tot": da_tot,
        "bt_rel": bt_rel,
        "bt_strict": bt_strict,
        "bt_tot": bt_tot,
    }


def fmt_formula(names, coefs):
    return " + ".join([f"({w:+.4f} * {f})" for f, w in zip(names, coefs)])


def main():
    path, raw = load_latest_json()
    frames = []
    for s in raw.get("samples", []):
        p = parse_sample(s)
        if p is not None:
            frames.append(p)

    panel = pd.concat(frames, ignore_index=True)
    all_feats = [c for c in panel.columns if c.startswith("F_")]

    oos_keys = set(panel.loc[panel["split"] == "oos", "key"].unique())
    train_df, tr_slices = build_slices(panel[~panel["key"].isin(oos_keys)].copy())
    oos_df, oos_slices = build_slices(panel[panel["key"].isin(oos_keys)].copy())

    scale_tr = (train_df["day_amt_wan"].values / 240.0) + 10.0
    X_tr = train_df[all_feats].values
    X_tr_n = X_tr / scale_tr[:, None]
    X_oos = oos_df[all_feats].values

    y_l_n = train_df["y_light"].values / scale_tr
    y_d_n = train_df["y_dark"].values / scale_tr
    y_t_n = train_df["y_total"].values / scale_tr
    y_s_n = train_df["y_spread"].values / scale_tr

    lines = []
    lines.append("# 老王明暗盘 V3 严格奇对称无偏回归报告")
    lines.append(f"- 数据源：`{path}` | 有效样本：**{len(tr_slices) + len(oos_slices)} 只**（训练 {len(tr_slices)} 只 / 12-02 样本外 {len(oos_slices)} 只）")
    lines.append(f"- 全奇对称免费特征：**{len(all_feats)} 个**（已彻底剔除单边非负漂移项）\n")

    # 1. 无偏暗明差单因子 Top 8（按正负均衡准确率 + 相关度排序）
    sp_scores = []
    for j, f in enumerate(all_feats):
        mp = eval_pred_array(X_tr[:, j], train_df["lw_spread"].values, tr_slices)
        mn = eval_pred_array(-X_tr[:, j], train_df["lw_spread"].values, tr_slices)
        if mp["bal_acc"] >= mn["bal_acc"]:
            sp_scores.append((f, "+", mp["corr_med"], mp["bal_acc"], mp["pos_acc"], mp["neg_acc"]))
        else:
            sp_scores.append((f, "-", -mn["corr_med"], mn["bal_acc"], mn["pos_acc"], mn["neg_acc"]))
    sp_scores.sort(key=lambda x: x[3] * 0.6 + abs(x[2]) * 40.0, reverse=True)
    lines.append("## 一、严格无偏「暗明差 (暗 - 明)」单因子 Top 8（暗>明 / 明>暗 双向均衡）")
    lines.append("| 特征名 | 方向 | 中位相关 | 双向均衡准率 | 暗>明准率 | 明>暗准率 |")
    lines.append("|---|:---:|---:|---:|---:|---:|")
    for f, sgn, r, bal, pa, na in sp_scores[:8]:
        lines.append(f"| `{f}` | {sgn} | {r:+.3f} | **{bal:.1f}%** | {pa:.1f}% | {na:.1f}% |")
    lines.append("")

    # 2. 拟合 4 个严格奇对称子模型（均在训练集完成）
    idx_t, f_t, _, w_t, mult_t = fit_sparse(
        X_tr, X_tr_n, y_t_n, train_df["lw_total"].values, tr_slices, all_feats, max_k=3, alpha=5.0, dir_weight=0.35
    )
    idx_l, f_l, _, w_l, mult_l = fit_sparse(
        X_tr, X_tr_n, y_l_n, train_df["lw_light"].values, tr_slices, all_feats, max_k=4, alpha=5.0, dir_weight=0.40, use_balanced=True
    )
    idx_d, f_d, _, w_d, mult_d = fit_sparse(
        X_tr, X_tr_n, y_d_n, train_df["lw_dark"].values, tr_slices, all_feats, max_k=3, alpha=5.0, dir_weight=0.40, use_balanced=True
    )
    idx_s, f_s, w_s_raw, _, _ = fit_sparse(
        X_tr, X_tr_n, y_s_n, train_df["lw_spread"].values, tr_slices, all_feats, max_k=4, alpha=8.0, dir_weight=0.55, use_balanced=True
    )

    tr_t = X_tr[:, idx_t] @ w_t
    tr_s_raw = X_tr[:, idx_s] @ w_s_raw

    # 架构 B2 训练集联合寻优暗明差阻尼系数 gamma（不碰样本外，严防挤爆明盘）
    best_gamma = 1.0
    best_b2_score = -1e9
    for g in np.linspace(0.2, 2.4, 23):
        pl_tr = 0.5 * (tr_t - g * tr_s_raw)
        pd_tr = 0.5 * (tr_t + g * tr_s_raw)
        ml_tr = eval_pred_array(pl_tr, train_df["lw_light"].values, tr_slices)
        md_tr = eval_pred_array(pd_tr, train_df["lw_dark"].values, tr_slices)
        score = (
            ml_tr["dir_acc"] * 0.45
            + md_tr["dir_acc"] * 0.45
            + (ml_tr["corr_med"] + md_tr["corr_med"]) * 5.0
        )
        if score > best_b2_score:
            best_b2_score = score
            best_gamma = float(g)
    w_s_b2 = w_s_raw * best_gamma

    # 样本外预测
    oos_t = X_oos[:, idx_t] @ w_t
    oos_l = X_oos[:, idx_l] @ w_l
    oos_d = X_oos[:, idx_d] @ w_d
    oos_s_b2 = X_oos[:, idx_s] @ w_s_b2

    res_b2 = eval_system("架构B2：对称正交(总+阻尼暗明差)", 0.5 * (oos_t - oos_s_b2), 0.5 * (oos_t + oos_s_b2), oos_t, oos_df, oos_slices)
    res_d = eval_system("架构D：明盘锚定(明独立, 暗=总-明)", oos_l, oos_t - oos_l, oos_t, oos_df, oos_slices)
    res_e = eval_system("架构E：暗盘锚定(暗独立, 明=总-暗)", oos_t - oos_d, oos_d, oos_t, oos_df, oos_slices)
    res_f = eval_system("架构F：双核汇总(明/暗独立, 总=明+暗)", oos_l, oos_d, oos_l + oos_d, oos_df, oos_slices)

    all_res = [res_b2, res_d, res_e, res_f]

    lines.append("## 二、四套恒等架构（明+暗=总）样本外 56 只盲测 PK")
    lines.append("| 架构 | 明盘相关/方向 | 暗盘相关/方向 | 总资相关/方向 | 暗明差双向均衡(暗>明/明>暗) | 暗吸命中(相对/严苛) | 诱多命中(相对/严苛) |")
    lines.append("|---|---|---|---|---:|---:|---:|")
    for r in all_res:
        lines.append(
            f"| **{r['name']}** | {r['ml']['corr_med']:.3f} / **{r['ml']['dir_acc']:.1f}%** | "
            f"{r['md']['corr_med']:.3f} / **{r['md']['dir_acc']:.1f}%** | "
            f"{r['mt']['corr_med']:.3f} / **{r['mt']['dir_acc']:.1f}%** | "
            f"**{r['ms']['bal_acc']:.1f}%** ({r['ms']['pos_acc']:.0f}%/{r['ms']['neg_acc']:.0f}%) | "
            f"{r['da_rel']}/{r['da_tot']} ({r['da_strict']}/{r['da_tot']}) | "
            f"{r['bt_rel']}/{r['bt_tot']} ({r['bt_strict']}/{r['bt_tot']}) |"
        )
    lines.append("")

    lines.append("## 三、终版无偏子模型公式（可直接翻译手机通达信 `SUM(...,0)`）")
    lines.append(f"- **总资金**（校准×{mult_t:.2f}）：\n  `{fmt_formula(f_t, w_t)}`")
    lines.append(f"- **独立明盘**（均衡拟合，校准×{mult_l:.2f}）：\n  `{fmt_formula(f_l, w_l)}`")
    lines.append(f"- **独立暗盘**（均衡拟合，校准×{mult_d:.2f}）：\n  `{fmt_formula(f_d, w_d)}`")
    lines.append(f"- **对称暗明差(暗-明)**（训练集联合阻尼×{best_gamma:.2f}）：\n  `{fmt_formula(f_s, w_s_b2)}`\n")

    # 选出综合冠军：三线方向均值 + 暗明差双向均衡分
    best_sys = max(
        all_res,
        key=lambda r: (r["ml"]["dir_acc"] + r["md"]["dir_acc"] + r["mt"]["dir_acc"]) / 3.0 + r["ms"]["bal_acc"] * 0.4,
    )
    lines.append(f"## 四、综合冠军（{best_sys['name']}）样本外重点股体检")
    dl = best_sys["ml"]["detail"].set_index("key")
    dd = best_sys["md"]["detail"].set_index("key")
    ds = best_sys["ms"]["detail"].set_index("key")

    lines.append("| 样本 | 形态 | 明盘真/预测 | 暗盘真/预测 | 暗明差(真/预测) | 暗明差方向 |")
    lines.append("|---|---|---|---|---|:---:|")
    ordered_keys = sorted(
        dl.index.tolist(),
        key=lambda k: (0 if dl.loc[k, "regime"] in ("dark_absorb", "bull_trap") else 1, k),
    )
    for k in ordered_keys[:28]:
        reg = dl.loc[k, "regime"]
        tl, pl = dl.loc[k, "true_end"], dl.loc[k, "pred_end"]
        td, pd_v = dd.loc[k, "true_end"], dd.loc[k, "pred_end"]
        ts, ps = ds.loc[k, "true_end"], ds.loc[k, "pred_end"]
        hit_mark = "✅" if np.sign(ts) == np.sign(ps) else "❌"
        lines.append(
            f"| {dl.loc[k, 'code']} {dl.loc[k, 'name']} | {reg} | "
            f"{tl:+.0f}/{pl:+.0f} | {td:+.0f}/{pd_v:+.0f} | {ts:+.0f}/{ps:+.0f} | {hit_mark} |"
        )

    report = "\n".join(lines)
    print(report)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "w", encoding="utf-8") as sf:
            sf.write(report)


if __name__ == "__main__":
    main()