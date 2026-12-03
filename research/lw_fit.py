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

    # 清洗瞬间归零脏点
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

    m["y_light"] = m["lw_light"].diff().fillna(m["lw_light"])
    m["y_dark"] = m["lw_dark"].diff().fillna(m["lw_dark"])
    m["y_total"] = m["lw_total"].diff().fillna(m["lw_total"])

    cap = max(day_amt_wan * 0.25, 3000.0)
    for col in ["y_light", "y_dark", "y_total"]:
        m[col] = m[col].clip(-cap, cap)

    # === 100% 手机通达信免费分时可得特征 ===
    c = m["close"]
    amt = m["amt_wan"]
    vwap = m["vwap"]
    idx = np.arange(1, len(m) + 1)

    c_p1 = c.shift(1).fillna(pre_close)
    c_p3 = c.shift(3).fillna(pre_close)
    c_p5 = c.shift(5).fillna(pre_close)
    vwap_p1 = vwap.shift(1).fillna(vwap)
    vwap_p5 = vwap.shift(5).fillna(vwap)

    dc = c - c_p1
    zdf = (c - pre_close) / pre_close * 100.0
    ret1 = dc / pre_close * 100.0
    ret3 = (c - c_p3) / pre_close * 100.0
    ret5 = (c - c_p5) / pre_close * 100.0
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

    ma_amt15 = amt.rolling(15, min_periods=1).mean()
    pulse_15 = np.maximum(amt - 1.5 * ma_amt15, 0.0)
    spike_20 = np.where(amt >= 2.0 * ma_amt15, amt, 0.0)
    steady_15 = np.minimum(amt, 1.5 * ma_amt15)
    big_500 = np.where(amt >= 500.0, amt, 0.0)
    small_300 = np.minimum(amt, 300.0)

    # 保留 V3 旧版特征（用于同台对比）
    m["V3_FSV"] = steady_15 * np.clip(vwap_bias, -3.0, 3.0)
    m["V3_FSD"] = steady_15 * dir_mix
    m["V3_FSD3"] = steady_15 * dir_3
    m["V3_OP15"] = np.where(idx <= 15, amt, 0.0) * dir_p

    # === Q组：严格「零漏水」纯流量特征（横盘不动立刻归0，绝不因久压均线下而虚胖） ===
    m["Q_amt_dirP"] = amt * dir_p
    m["Q_amt_dir3"] = amt * dir_3
    m["Q_amt_dir5"] = amt * dir_5
    m["Q_amt_ret1"] = amt * np.clip(ret1, -2.0, 2.0)
    m["Q_amt_ret3"] = amt * np.clip(ret3, -3.0, 3.0)
    m["Q_amt_ret5"] = amt * np.clip(ret5, -3.0, 3.0)
    m["Q_amt_dvwap1"] = amt * np.clip(vwap_chg1 * 15.0, -2.0, 2.0)
    m["Q_amt_dvwap5"] = amt * np.clip(vwap_chg5 * 6.0, -2.0, 2.0)

    m["Q_pulse15_dirP"] = pulse_15 * dir_p
    m["Q_pulse15_ret1"] = pulse_15 * np.clip(ret1, -2.0, 2.0)
    m["Q_spike20_dirP"] = spike_20 * dir_p
    m["Q_big500_dirP"] = big_500 * dir_p

    m["Q_steady15_dirP"] = steady_15 * dir_p
    m["Q_steady15_dir3"] = steady_15 * dir_3
    m["Q_steady15_ret1"] = steady_15 * np.clip(ret1, -2.0, 2.0)
    m["Q_steady15_dvwap5"] = steady_15 * np.clip(vwap_chg5 * 6.0, -2.0, 2.0)
    m["Q_small300_dirP"] = small_300 * dir_p
    m["Q_small300_dir3"] = small_300 * dir_3
    m["Q_open15_dirP"] = np.where(idx <= 15, amt, 0.0) * dir_p
    m["Q_limit_amt"] = (is_zt - is_dt) * amt

    # === G组：门控均线特征（仅当价格真正在均线同侧继续推进时计入，横盘或反弹立刻关阀） ===
    m["G_gate_bias1"] = steady_15 * np.where(dir_p == dir_vwap, np.clip(vwap_bias, -1.0, 1.0), 0.0)
    m["G_gate_dirV"] = steady_15 * np.where(dir_p == dir_vwap, dir_vwap, 0.0)
    m["G_amt_gate_bias1"] = amt * np.where(dir_p == dir_vwap, np.clip(vwap_bias, -1.0, 1.0), 0.0)
    m["G_bias_cap05"] = steady_15 * np.clip(vwap_bias, -0.5, 0.5)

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
    rel_errs = []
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
        amt_d = sl["day_amt_wan"]
        # 金额相对成交额误差（%）——直接抓出华正新材/海思科这类虚胖爆表
        err_pct = abs(p_end - t_end) / max(amt_d, 1000.0) * 100.0
        rel_errs.append(err_pct)

        scale = max(amt_d * 0.005, 50.0)
        if abs(t_end) >= scale:
            dir_hits.append(int(np.sign(t_end) == np.sign(p_end)))
        if return_detail:
            details.append(
                {
                    "key": sl["key"],
                    "code": sl["code"],
                    "name": sl["name"],
                    "regime": sl["regime"],
                    "day_amt_wan": amt_d,
                    "corr": r,
                    "true_end": t_end,
                    "pred_end": p_end,
                    "err_pct": err_pct,
                }
            )
    res = {
        "corr_med": float(np.nanmedian(corrs)) if corrs else 0.0,
        "dir_acc": float(np.mean(dir_hits) * 100.0) if dir_hits else 0.0,
        "mae_pct": float(np.median(rel_errs)) if rel_errs else 0.0,
        "p90_pct": float(np.percentile(rel_errs, 90)) if rel_errs else 0.0,
    }
    if return_detail:
        res["detail"] = pd.DataFrame(details)
    return res


def calibrate_l1_mult(raw_pred, true_cum_tr, slices_tr):
    # 直接在训练集最小化「日终金额相对日成交额的 L1 绝对误差」，杜绝爆表虚胖
    p_ends = np.array([float(np.sum(raw_pred[sl["s"] : sl["e"]])) for sl in slices_tr])
    t_ends = np.array([float(true_cum_tr[sl["e"] - 1]) for sl in slices_tr])
    amts = np.array([max(sl["day_amt_wan"], 1000.0) for sl in slices_tr])

    best_m = 1.0
    best_loss = 1e18
    for m in np.linspace(0.15, 2.50, 48):
        errs = np.abs(m * p_ends - t_ends) / amts
        # 均值 + 90分位尾部惩罚，死守不虚胖
        loss = float(np.mean(errs) + 0.35 * np.percentile(errs, 90))
        if loss < best_loss:
            best_loss = loss
            best_m = float(m)
    return best_m


def fit_sparse_v4(X_tr, X_tr_n, y_tr_n, true_cum_tr, slices_tr, feat_names, max_k=3, alpha=8.0):
    selected = []
    best_score = -1e9
    best_cal_coefs = None
    best_mult = 1.0

    for _ in range(max_k):
        cand_idx = None
        cand_score = best_score
        cand_coefs = best_cal_coefs
        cand_mult = best_mult
        for j in range(len(feat_names)):
            if j in selected:
                continue
            trial = selected + [j]
            model = Ridge(alpha=alpha, fit_intercept=False)
            model.fit(X_tr_n[:, trial], y_tr_n)
            raw_pred = X_tr[:, trial] @ model.coef_
            mult = calibrate_l1_mult(raw_pred, true_cum_tr, slices_tr)
            m_res = eval_pred_array(raw_pred * mult, true_cum_tr, slices_tr)
            # 综合评分：方向准率 + 曲线相关度 - 金额中位误差惩罚 - 尾部爆表惩罚
            score = (
                m_res["dir_acc"] * 0.60
                + m_res["corr_med"] * 35.0
                - m_res["mae_pct"] * 2.5
                - m_res["p90_pct"] * 1.2
            )
            if score > cand_score + 0.2:
                cand_score = score
                cand_idx = j
                cand_coefs = model.coef_.copy() * mult
                cand_mult = mult
        if cand_idx is None:
            break
        selected.append(cand_idx)
        best_score = cand_score
        best_cal_coefs = cand_coefs
        best_mult = cand_mult

    sel_names = [feat_names[j] for j in selected]
    return selected, sel_names, best_cal_coefs, best_mult


def fmt_formula(names, coefs):
    return " + ".join([f"({w:+.4f} * {f})" for f, w in zip(names, coefs)])


def eval_triplet(name, pl, pd_v, pt, df_eval, slices_eval):
    ml = eval_pred_array(pl, df_eval["lw_light"].values, slices_eval, return_detail=True)
    md = eval_pred_array(pd_v, df_eval["lw_dark"].values, slices_eval, return_detail=True)
    mt = eval_pred_array(pt, df_eval["lw_total"].values, slices_eval, return_detail=True)
    return {"name": name, "ml": ml, "md": md, "mt": mt}


def main():
    path, raw = load_latest_json()
    frames = []
    for s in raw.get("samples", []):
        p = parse_sample(s)
        if p is not None:
            frames.append(p)

    panel = pd.concat(frames, ignore_index=True)
    q_feats = [c for c in panel.columns if c.startswith("Q_")]
    qg_feats = [c for c in panel.columns if c.startswith("Q_") or c.startswith("G_")]

    oos_keys = set(panel.loc[panel["split"] == "oos", "key"].unique())
    tr_df, tr_sl = build_slices(panel[~panel["key"].isin(oos_keys)].copy())
    oos_df, oos_sl = build_slices(panel[panel["key"].isin(oos_keys)].copy())

    scale_tr = (tr_df["day_amt_wan"].values / 240.0) + 10.0
    y_l_n = tr_df["y_light"].values / scale_tr
    y_d_n = tr_df["y_dark"].values / scale_tr
    y_t_n = tr_df["y_total"].values / scale_tr

    # 1. 复现旧版 V3（靶子）
    v3_t_oos = 0.1612 * oos_df["V3_FSV"].values + 0.3388 * oos_df["V3_FSD"].values
    v3_d_oos = 0.1219 * oos_df["V3_FSV"].values + 0.1525 * oos_df["V3_FSD3"].values - 0.0801 * oos_df["V3_OP15"].values
    v3_l_oos = v3_t_oos - v3_d_oos
    res_v3 = eval_triplet("V3旧版(带无限制BIAS漏水)", v3_l_oos, v3_d_oos, v3_t_oos, oos_df, oos_sl)

    # 2. V4-A：严格零漏水「纯流量版」（独立拟合明/暗，总=明+暗，天然不倒挂）
    Xq_tr = tr_df[q_feats].values
    Xq_tr_n = Xq_tr / scale_tr[:, None]
    Xq_oos = oos_df[q_feats].values

    il_q, fl_q, wl_q, _ = fit_sparse_v4(Xq_tr, Xq_tr_n, y_l_n, tr_df["lw_light"].values, tr_sl, q_feats, max_k=3, alpha=8.0)
    id_q, fd_q, wd_q, _ = fit_sparse_v4(Xq_tr, Xq_tr_n, y_d_n, tr_df["lw_dark"].values, tr_sl, q_feats, max_k=3, alpha=8.0)
    pl_q = Xq_oos[:, il_q] @ wl_q
    pd_q = Xq_oos[:, id_q] @ wd_q
    res_q = eval_triplet("V4-纯流量双核(零漏水,总=明+暗)", pl_q, pd_q, pl_q + pd_q, oos_df, oos_sl)

    # 3. V4-B：门控均线「双核独立版」（横盘关阀，明/暗各自独立控金额，总=明+暗）
    Xqg_tr = tr_df[qg_feats].values
    Xqg_tr_n = Xqg_tr / scale_tr[:, None]
    Xqg_oos = oos_df[qg_feats].values

    il_g, fl_g, wl_g, _ = fit_sparse_v4(Xqg_tr, Xqg_tr_n, y_l_n, tr_df["lw_light"].values, tr_sl, qg_feats, max_k=3, alpha=8.0)
    id_g, fd_g, wd_g, _ = fit_sparse_v4(Xqg_tr, Xqg_tr_n, y_d_n, tr_df["lw_dark"].values, tr_sl, qg_feats, max_k=3, alpha=8.0)
    it_g, ft_g, wt_g, _ = fit_sparse_v4(Xqg_tr, Xqg_tr_n, y_t_n, tr_df["lw_total"].values, tr_sl, qg_feats, max_k=3, alpha=8.0)

    pl_g = Xqg_oos[:, il_g] @ wl_g
    pd_g = Xqg_oos[:, id_g] @ wd_g
    pt_g = Xqg_oos[:, it_g] @ wt_g

    res_g_sum = eval_triplet("V4-门控双核(横盘关阀,总=明+暗)", pl_g, pd_g, pl_g + pd_g, oos_df, oos_sl)
    res_g_anc = eval_triplet("V4-门控暗锚(横盘关阀,明=总-暗)", pt_g - pd_g, pd_g, pt_g, oos_df, oos_sl)

    all_res = [res_v3, res_q, res_g_sum, res_g_anc]

    lines = []
    lines.append("# 老王明暗盘 V4 防漏水 + 金额误差强控回归报告")
    lines.append(f"- 数据源：`{path}` | 有效样本：**{len(tr_sl) + len(oos_sl)} 只**（训练 {len(tr_sl)} 只 / 12-02 样本外 {len(oos_sl)} 只）")
    lines.append("- 核心目标：保持方向一致率的同时，彻底压平 **华正新材/海思科** 类久压均线导致的 **8~10倍暗盘虚胖**。\n")

    lines.append("## 一、V3 旧版 vs V4 新版（56 只独立样本外：方向 + 金额误差全面 PK）")
    lines.append("> 误差口径：`中位误差% / 90分位爆表%` = `|预测额 - 真实额| ÷ 当日成交额 × 100%`（越小越贴近老王真实万元数）\n")
    lines.append("| 方案 | 明盘(方向 / 相关 / 误差%·爆表%) | 暗盘(方向 / 相关 / 误差%·爆表%) | 总和(方向 / 相关 / 误差%·爆表%) |")
    lines.append("|---|---|---|---|")
    for r in all_res:
        ml, md, mt = r["ml"], r["md"], r["mt"]
        lines.append(
            f"| **{r['name']}** | **{ml['dir_acc']:.1f}%** / {ml['corr_med']:.2f} / `{ml['mae_pct']:.1f}%·{ml['p90_pct']:.1f}%` | "
            f"**{md['dir_acc']:.1f}%** / {md['corr_med']:.2f} / `{md['mae_pct']:.1f}%·{md['p90_pct']:.1f}%` | "
            f"**{mt['dir_acc']:.1f}%** / {mt['corr_med']:.2f} / `{mt['mae_pct']:.1f}%·{mt['p90_pct']:.1f}%` |"
        )
    lines.append("")

    lines.append("## 二、V4 候选终版公式（零未来 / 纯免费通达信函数）")
    lines.append(f"- **V4-纯流量·明盘**：`{fmt_formula(fl_q, wl_q)}`")
    lines.append(f"- **V4-纯流量·暗盘**：`{fmt_formula(fd_q, wd_q)}`")
    lines.append(f"- **V4-门控·明盘**：`{fmt_formula(fl_g, wl_g)}`")
    lines.append(f"- **V4-门控·暗盘**：`{fmt_formula(fd_g, wd_g)}`")
    lines.append(f"- **V4-门控·总和**：`{fmt_formula(ft_g, wt_g)}`\n")

    # 挑出 V4 综合最佳（方向 + 金额低误差），逐股对比 V3 旧版 vs V4 新版
    best_v4 = max(
        [res_q, res_g_sum, res_g_anc],
        key=lambda r: (r["ml"]["dir_acc"] + r["md"]["dir_acc"] + r["mt"]["dir_acc"]) / 3.0
        - (r["ml"]["mae_pct"] + r["md"]["mae_pct"] + r["mt"]["mae_pct"]) * 1.5
        - (r["md"]["p90_pct"] + r["mt"]["p90_pct"]) * 0.8,
    )

    lines.append(f"## 三、重点样本外个股金额对比：V3 旧版 vs 冠军【{best_v4['name']}】")
    v3_l = res_v3["ml"]["detail"].set_index("key")
    v3_d = res_v3["md"]["detail"].set_index("key")
    v4_l = best_v4["ml"]["detail"].set_index("key")
    v4_d = best_v4["md"]["detail"].set_index("key")

    # 优先展示你今天对照过的同款票（华正新材/成飞集成/海思科/大北农）+ 高成交/背离票
    priority_codes = {"603186", "002190", "002653", "002385", "000100", "000651", "600703", "002594", "000858", "603986"}
    ordered_keys = sorted(
        v4_l.index.tolist(),
        key=lambda k: (0 if v4_l.loc[k, "code"] in priority_codes else 1, -v4_l.loc[k, "day_amt_wan"]),
    )

    lines.append("| 样本(12-02) | 真实明/暗(万) | V3旧版 明/暗(万) | V4新版 明/暗(万) | 暗盘误差(V3→V4) |")
    lines.append("|---|---|---|---|---:|")
    for k in ordered_keys[:22]:
        tl, td = v4_l.loc[k, "true_end"], v4_d.loc[k, "true_end"]
        p3l, p3d = v3_l.loc[k, "pred_end"], v3_d.loc[k, "pred_end"]
        p4l, p4d = v4_l.loc[k, "pred_end"], v4_d.loc[k, "pred_end"]
        e3, e4 = v3_d.loc[k, "err_pct"], v4_d.loc[k, "err_pct"]
        lines.append(
            f"| {v4_l.loc[k, 'code']} {v4_l.loc[k, 'name']} | {tl:+.0f} / {td:+.0f} | "
            f"{p3l:+.0f} / {p3d:+.0f} | {p4l:+.0f} / {p4d:+.0f} | `{e3:.1f}% → {e4:.1f}%` |"
        )

    report = "\n".join(lines)
    print(report)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "w", encoding="utf-8") as sf:
            sf.write(report)


if __name__ == "__main__":
    main()