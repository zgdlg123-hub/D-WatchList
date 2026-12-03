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

    # 清洗历史快照中瞬间全归零的脏点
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
    # 强制严格校验 total = light + dark 与 spread = dark - light
    m["lw_total"] = m["lw_light"] + m["lw_dark"]
    m["lw_spread"] = m["lw_dark"] - m["lw_light"]

    m["y_light"] = m["lw_light"].diff().fillna(m["lw_light"])
    m["y_dark"] = m["lw_dark"].diff().fillna(m["lw_dark"])
    m["y_total"] = m["lw_total"].diff().fillna(m["lw_total"])
    m["y_spread"] = m["lw_spread"].diff().fillna(m["lw_spread"])

    cap = max(day_amt_wan * 0.25, 3000.0)
    for col in ["y_light", "y_dark", "y_total", "y_spread"]:
        m[col] = m[col].clip(-cap, cap)

    # === 100% 手机通达信免费分时函数可复刻特征 ===
    c = m["close"]
    v = m["vol"]
    amt = m["amt_wan"]
    vwap = m["vwap"]
    idx = np.arange(1, len(m) + 1)  # 对应通达信 BARSCOUNT(C)

    c_p1 = c.shift(1).fillna(pre_close)
    c_p3 = c.shift(3).fillna(pre_close)
    c_p5 = c.shift(5).fillna(pre_close)
    c_p10 = c.shift(10).fillna(pre_close)
    vwap_p1 = vwap.shift(1).fillna(vwap)
    vwap_p5 = vwap.shift(5).fillna(vwap)

    dc = c - c_p1
    zdf = (c - pre_close) / pre_close * 100.0
    ret1 = dc / pre_close * 100.0
    ret3 = (c - c_p3) / pre_close * 100.0
    ret5 = (c - c_p5) / pre_close * 100.0
    ret10 = (c - c_p10) / pre_close * 100.0
    vwap_bias = (c - vwap) / pre_close * 100.0
    vwap_chg1 = (vwap - vwap_p1) / pre_close * 100.0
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

    # 脉冲大单 vs 温和拆单拆分
    pulse_15 = np.maximum(amt - 1.5 * ma_amt15, 0.0)
    pulse_20 = np.maximum(amt - 2.0 * ma_amt15, 0.0)
    spike_20 = np.where(amt >= 2.0 * ma_amt15, amt, 0.0)
    spike_30 = np.where(amt >= 3.0 * ma_amt15, amt, 0.0)
    steady_15 = np.minimum(amt, 1.5 * ma_amt15)
    quiet_12 = np.where(amt <= 1.2 * ma_amt15, amt, 0.0)

    # 绝对金额分档（反映大单阈值门槛）
    big_300 = np.where(amt >= 300.0, amt - 300.0, 0.0)
    big_500 = np.where(amt >= 500.0, amt, 0.0)
    big_1000 = np.where(amt >= 1000.0, amt, 0.0)
    small_300 = np.minimum(amt, 300.0)

    # 20分钟分时箱体相对强弱位置（纯 HHV/LLV of C）
    hh20 = c.rolling(20, min_periods=1).max()
    ll20 = c.rolling(20, min_periods=1).min()
    pos20 = np.where((hh20 - ll20) > 1e-4, 2.0 * (c - ll20) / (hh20 - ll20) - 1.0, 0.0)

    # --- A组：基础/趋势特征 ---
    m["F_amt_dir"] = amt * dir_mix
    m["F_amt_dirP"] = amt * dir_p
    m["F_amt_ret1"] = amt * np.clip(ret1, -2.0, 2.0)
    m["F_amt_ret5"] = amt * np.clip(ret5, -3.0, 3.0)
    m["F_amt_vwap_bias"] = amt * np.clip(vwap_bias, -3.0, 3.0)
    m["F_amt_vwap_dir"] = amt * dir_vwap
    m["F_amt_vwap_chg5"] = amt * np.clip(vwap_chg5 * 5.0, -2.0, 2.0)
    m["F_limit_amt"] = (is_zt - is_dt) * amt

    # --- B组：纯明盘大单脉冲候选（专供架构C明盘与背离识别） ---
    m["P_pulse15_dirP"] = pulse_15 * dir_p
    m["P_pulse20_dirP"] = pulse_20 * dir_p
    m["P_spike20_dirP"] = spike_20 * dir_p
    m["P_spike30_dirP"] = spike_30 * dir_p
    m["P_pulse15_ret1"] = pulse_15 * np.clip(ret1, -2.0, 2.0)
    m["P_big300_dirP"] = big_300 * dir_p
    m["P_big500_dirP"] = big_500 * dir_p
    m["P_big1000_dirP"] = big_1000 * dir_p
    m["P_open15_dirP"] = np.where(idx <= 15, amt, 0.0) * dir_p
    m["P_limit_amt"] = (is_zt - is_dt) * amt

    # --- C组：温和拆单与均线承接特征（暗盘核心） ---
    m["F_steady15_dir"] = steady_15 * dir_mix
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

    # --- D组：显式明暗背离特征（瞬时冲杀 vs 均线/趋势/轻推效率） ---
    m["F_div_tick_vwap"] = amt * (dir_vwap - dir_p)
    m["F_div_tick_dir5"] = amt * (dir_5 - dir_p)
    m["F_div_tick_dir10"] = amt * (dir_10 - dir_p)
    m["F_div_spike_vwap"] = pulse_15 * (dir_vwap - dir_p)
    m["F_div_big500_vwap"] = big_500 * (dir_vwap - dir_p)
    m["F_eff_push"] = steady_15 * np.clip(ret1 / (vol_ratio + 0.3), -3.0, 3.0)
    m["F_dip_above_vwap"] = np.where((dc < 0) & (c >= vwap), amt, 0.0)
    m["F_pop_below_vwap"] = np.where((dc > 0) & (c < vwap), amt, 0.0)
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
    dir_hits = []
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
            dir_hits.append(int(np.sign(t_end) == np.sign(p_end)))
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
    res = {
        "corr_med": float(np.nanmedian(corrs)) if corrs else 0.0,
        "corr_mean": float(np.nanmean(corrs)) if corrs else 0.0,
        "dir_acc": float(np.mean(dir_hits) * 100.0) if dir_hits else 0.0,
        "n_dir": len(dir_hits),
    }
    if return_detail:
        res["detail"] = pd.DataFrame(details)
    return res


def fit_sparse(X_tr, X_tr_norm, y_tr_norm, true_cum_tr, slices_tr, feat_names, max_k=4, alpha=5.0, dir_weight=0.35):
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
            model.fit(X_tr_norm[:, trial], y_tr_norm)
            pred_chg = X_tr[:, trial] @ model.coef_
            m_res = eval_pred_array(pred_chg, true_cum_tr, slices_tr)
            score = m_res["corr_med"] * (1.0 - dir_weight) + (m_res["dir_acc"] / 100.0) * dir_weight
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
    # 训练集无前视量级校准（让预测万元值与老王接近，不改变相关度与方向）
    raw_pred = X_tr[:, selected] @ best_coefs
    ratios = []
    for sl in slices_tr:
        s, e = sl["s"], sl["e"]
        t_end = float(true_cum_tr[e - 1])
        p_end = float(np.sum(raw_pred[s:e]))
        scale = max(sl["day_amt_wan"] * 0.01, 100.0)
        if abs(t_end) >= scale and abs(p_end) > 1e-3 and np.sign(t_end) == np.sign(p_end):
            ratios.append(abs(t_end) / abs(p_end))
    mult = float(np.clip(np.median(ratios), 0.3, 6.0)) if ratios else 1.0
    cal_coefs = best_coefs * mult
    return selected, sel_names, cal_coefs, mult


def eval_system(name, p_l_chg, p_d_chg, p_t_chg, df_eval, slices_eval):
    p_s_chg = p_d_chg - p_l_chg
    ml = eval_pred_array(p_l_chg, df_eval["lw_light"].values, slices_eval, return_detail=True)
    md = eval_pred_array(p_d_chg, df_eval["lw_dark"].values, slices_eval, return_detail=True)
    mt = eval_pred_array(p_t_chg, df_eval["lw_total"].values, slices_eval, return_detail=True)
    ms = eval_pred_array(p_s_chg, df_eval["lw_spread"].values, slices_eval, return_detail=True)

    # 专项统计背离形态（明砸暗吸 & 明拉暗砸）的真实命中情况
    dl = ml["detail"].set_index("key")
    dd = md["detail"].set_index("key")
    ds = ms["detail"].set_index("key")
    div_hits = 0
    div_total = 0
    spread_div_hits = 0
    for k in dl.index:
        reg = dl.loc[k, "regime"]
        if reg in ("dark_absorb", "bull_trap"):
            div_total += 1
            pl, pd_v = dl.loc[k, "pred_end"], dd.loc[k, "pred_end"]
            tl, td_v = dl.loc[k, "true_end"], dd.loc[k, "true_end"]
            # 严格命中：明盘与暗盘符号双双对上
            if np.sign(pl) == np.sign(tl) and np.sign(pd_v) == np.sign(td_v):
                div_hits += 1
            # 相对强弱命中：暗明差方向对上（暗吸预测 暗>明，诱多预测 明>暗）
            if np.sign(ds.loc[k, "pred_end"]) == np.sign(ds.loc[k, "true_end"]):
                spread_div_hits += 1

    return {
        "name": name,
        "ml": ml,
        "md": md,
        "mt": mt,
        "ms": ms,
        "div_hits": div_hits,
        "spread_div_hits": spread_div_hits,
        "div_total": div_total,
    }


def fmt_formula(names, coefs):
    return " + ".join([f"({w:+.4f} * {f})" for f, w in zip(names, coefs)])


def main():
    path, raw = load_latest_json()
    frames = []
    skipped = 0
    for s in raw.get("samples", []):
        p = parse_sample(s)
        if p is None:
            skipped += 1
        else:
            frames.append(p)

    panel = pd.concat(frames, ignore_index=True)
    all_feats = [c for c in panel.columns if c.startswith("F_") or c.startswith("P_")]
    pulse_feats = [c for c in panel.columns if c.startswith("P_")]

    oos_keys = set(panel.loc[panel["split"] == "oos", "key"].unique())
    train_df, tr_slices = build_slices(panel[~panel["key"].isin(oos_keys)].copy())
    oos_df, oos_slices = build_slices(panel[panel["key"].isin(oos_keys)].copy())

    scale_tr = (train_df["day_amt_wan"].values / 240.0) + 10.0

    X_tr_all = train_df[all_feats].values
    X_tr_all_n = X_tr_all / scale_tr[:, None]
    X_oos_all = oos_df[all_feats].values

    X_tr_p = train_df[pulse_feats].values
    X_tr_p_n = X_tr_p / scale_tr[:, None]
    X_oos_p = oos_df[pulse_feats].values

    y_l_n = train_df["y_light"].values / scale_tr
    y_d_n = train_df["y_dark"].values / scale_tr
    y_t_n = train_df["y_total"].values / scale_tr
    y_s_n = train_df["y_spread"].values / scale_tr

    lines = []
    lines.append("# 老王明暗盘 V2 正交背离专项回归报告")
    lines.append(f"- 数据源：`{path}` | 有效样本：**{len(tr_slices) + len(oos_slices)} 只**（训练 {len(tr_slices)} 只 / 12-02 独立样本外 {len(oos_slices)} 只）")
    lines.append(f"- 候选纯免费特征：**{len(all_feats)} 个**（其中纯脉冲大单特征 {len(pulse_feats)} 个）\n")

    # 1. 先看「暗明差 (暗盘 - 明盘)」单因子排行榜（解开背离密码！）
    spread_scores = []
    for j, f in enumerate(all_feats):
        m_pos = eval_pred_array(X_tr_all[:, j], train_df["lw_spread"].values, tr_slices)
        m_neg = eval_pred_array(-X_tr_all[:, j], train_df["lw_spread"].values, tr_slices)
        if abs(m_pos["corr_med"]) >= abs(m_neg["corr_med"]) and m_pos["corr_med"] >= 0:
            spread_scores.append((f, "+", m_pos["corr_med"], m_pos["dir_acc"]))
        else:
            spread_scores.append((f, "-", -m_neg["corr_med"], m_neg["dir_acc"]))
    spread_scores.sort(key=lambda x: abs(x[2]), reverse=True)
    lines.append("## 一、背离密码：「暗明差 (暗 - 明)」单因子相关度 Top 8")
    lines.append("| 特征名 | 方向 | 暗明差中位相关 | 暗明差方向一致率 |")
    lines.append("|---|:---:|---:|---:|")
    for f, sgn, r, acc in spread_scores[:8]:
        lines.append(f"| `{f}` | {sgn} | {r:+.3f} | {acc:.1f}% |")
    lines.append("")

    # 2. 训练核心子模型
    # 公共总资金模型
    idx_t, f_t, w_t, mult_t = fit_sparse(
        X_tr_all, X_tr_all_n, y_t_n, train_df["lw_total"].values, tr_slices, all_feats, max_k=4, alpha=5.0, dir_weight=0.35
    )
    oos_t_chg = X_oos_all[:, idx_t] @ w_t

    # 架构 A：独立拟合（全特征池）
    idx_la, f_la, w_la, _ = fit_sparse(
        X_tr_all, X_tr_all_n, y_l_n, train_df["lw_light"].values, tr_slices, all_feats, max_k=4, alpha=5.0, dir_weight=0.35
    )
    idx_da, f_da, w_da, _ = fit_sparse(
        X_tr_all, X_tr_all_n, y_d_n, train_df["lw_dark"].values, tr_slices, all_feats, max_k=4, alpha=5.0, dir_weight=0.35
    )
    res_a = eval_system(
        "架构A：独立拟合(V2全特征)",
        X_oos_all[:, idx_la] @ w_la,
        X_oos_all[:, idx_da] @ w_da,
        oos_t_chg,
        oos_df,
        oos_slices,
    )

    # 架构 B：正交分解（总资金 + 暗明差 -> 明=(总-差)/2, 暗=(总+差)/2）
    idx_sb, f_sb, w_sb, mult_s = fit_sparse(
        X_tr_all, X_tr_all_n, y_s_n, train_df["lw_spread"].values, tr_slices, all_feats, max_k=4, alpha=8.0, dir_weight=0.50
    )
    oos_sb_chg = X_oos_all[:, idx_sb] @ w_sb
    res_b = eval_system(
        "架构B：正交分解(总资+暗明差)",
        0.5 * (oos_t_chg - oos_sb_chg),
        0.5 * (oos_t_chg + oos_sb_chg),
        oos_t_chg,
        oos_df,
        oos_slices,
    )

    # 架构 C：物理机理分解（明盘=纯脉冲大单，暗盘=总资金-明盘）
    idx_lc, f_lc, w_lc, mult_lc = fit_sparse(
        X_tr_p, X_tr_p_n, y_l_n, train_df["lw_light"].values, tr_slices, pulse_feats, max_k=4, alpha=5.0, dir_weight=0.40
    )
    oos_lc_chg = X_oos_p[:, idx_lc] @ w_lc
    res_c = eval_system(
        "架构C：机理分解(明=纯脉冲, 暗=总-明)",
        oos_lc_chg,
        oos_t_chg - oos_lc_chg,
        oos_t_chg,
        oos_df,
        oos_slices,
    )

    # 3. 三架构样本外总评对比
    lines.append("## 二、三套架构样本外（56 只，12-02）盲测 PK")
    lines.append("| 架构 | 明盘相关/方向 | 暗盘相关/方向 | 总资相关/方向 | 暗明差方向一致 | 背离股(暗吸/诱多)相对强弱命中 | 背离股双符号严苛命中 |")
    lines.append("|---|---|---|---|---:|---:|---:|")
    all_res = [res_a, res_b, res_c]
    for r in all_res:
        lines.append(
            f"| **{r['name']}** | {r['ml']['corr_med']:.3f} / **{r['ml']['dir_acc']:.1f}%** | "
            f"{r['md']['corr_med']:.3f} / **{r['md']['dir_acc']:.1f}%** | "
            f"{r['mt']['corr_med']:.3f} / **{r['mt']['dir_acc']:.1f}%** | "
            f"**{r['ms']['dir_acc']:.1f}%** | "
            f"**{r['spread_div_hits']}/{r['div_total']}** | **{r['div_hits']}/{r['div_total']}** |"
        )
    lines.append("")

    # 4. 打印三套架构的最终校准公式（万元量纲，可直接翻译通达信）
    lines.append("## 三、各核心子模型校准公式（可直接转通达信 `SUM(...,0)`）")
    lines.append(f"- **公共·总资金**（量级校准×{mult_t:.2f}）：\n  `{fmt_formula(f_t, w_t)}`")
    lines.append(f"- **架构A·明盘**：\n  `{fmt_formula(f_la, w_la)}`")
    lines.append(f"- **架构A·暗盘**：\n  `{fmt_formula(f_da, w_da)}`")
    lines.append(f"- **架构B·暗明差(暗-明)**（量级校准×{mult_s:.2f}）：\n  `{fmt_formula(f_sb, w_sb)}`")
    lines.append(f"- **架构C·纯脉冲明盘**（量级校准×{mult_lc:.2f}）：\n  `{fmt_formula(f_lc, w_lc)}`\n")

    # 5. 自动挑出背离综合最强的架构，打印 12-02 背离股 + 代表股逐股明细
    best_sys = max(
        all_res,
        key=lambda x: (x["ml"]["dir_acc"] + x["md"]["dir_acc"] + x["mt"]["dir_acc"]) / 3.0 + x["ms"]["dir_acc"] * 0.5,
    )
    lines.append(f"## 四、综合冠军（{best_sys['name']}）样本外背离股与重点股体检")
    dl = best_sys["ml"]["detail"].set_index("key")
    dd = best_sys["md"]["detail"].set_index("key")
    ds = best_sys["ms"]["detail"].set_index("key")

    lines.append("| 样本 | 形态 | 明盘真/预测 | 暗盘真/预测 | 暗明差(真/预测) | 背离方向 |")
    lines.append("|---|---|---|---|---|:---:|")
    # 优先排背离股，再排其他代表股
    ordered_keys = sorted(
        dl.index.tolist(),
        key=lambda k: (0 if dl.loc[k, "regime"] in ("dark_absorb", "bull_trap") else 1, k),
    )
    for k in ordered_keys:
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