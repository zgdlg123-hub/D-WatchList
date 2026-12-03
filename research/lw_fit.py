import glob
import json
import os
import sys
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
        raise FileNotFoundError("未找到 research/lw_*.json 样本文件，请先上传导出的脱敏 JSON")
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

    # 1. 解析东财标准 1 分钟价量（仅保留通达信免费分时可得的 close, vol, amount）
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

    # 2. 用老王当日收盘与涨跌幅反推精准历史昨收（修复 em_pre_close 跨日错位）
    info_trade = float(info.get("trade") or 0)
    info_zdf = float(info.get("zdf") or 0)
    if info_trade > 0 and (1.0 + info_zdf / 100.0) > 0.5:
        pre_close = round(info_trade / (1.0 + info_zdf / 100.0), 2)
    else:
        pre_close = float(df["close"].iloc[0])

    # 3. 严格按手机通达信分时公式重算累计均价 VWAP = SUM(AMOUNT,0)/(SUM(V,0)*100)
    cum_amt = df["amount"].cumsum()
    cum_vol = df["vol"].cumsum()
    df["vwap"] = np.where(cum_vol > 0, cum_amt / (cum_vol * 100.0), df["close"])
    df["amt_wan"] = df["amount"] / 10000.0
    day_amt_wan = float(df["amt_wan"].sum())
    if day_amt_wan < 500:
        return None

    # 4. 解析并清洗老王逐分钟明暗盘（重点剔除 11:28~11:30 / 13:44~13:46 等瞬间归零脏点）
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

    # 清洗瞬间全归零脏点（保护森林包装这类明盘恒为0但暗盘非0的正常股票）
    all_zero = (lw_df["lw_light"] == 0) & (lw_df["lw_dark"] == 0) & (lw_df["lw_total"] == 0)
    prev_nonzero = (lw_df["lw_light"].abs() + lw_df["lw_dark"].abs()).shift(1).fillna(0) > 1.0
    glitch_mask = all_zero & prev_nonzero
    # 连续归零段一起置 NaN（如 11:28, 11:29, 11:30 连续3分钟归零）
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

    # 对齐到标准 1 分钟时间轴
    m = df.merge(lw_df, on="time", how="left")
    m[["lw_light", "lw_dark", "lw_total"]] = m[["lw_light", "lw_dark", "lw_total"]].ffill().fillna(0.0)

    # 一阶差分（单分钟资金增量，万元）
    m["y_light"] = m["lw_light"].diff().fillna(m["lw_light"])
    m["y_dark"] = m["lw_dark"].diff().fillna(m["lw_dark"])
    m["y_total"] = m["lw_total"].diff().fillna(m["lw_total"])

    # 极端异常单分钟跳变截断（防残余脏数据）
    cap = max(day_amt_wan * 0.25, 3000.0)
    for col in ["y_light", "y_dark", "y_total"]:
        m[col] = m[col].clip(-cap, cap)

    # 5. 构造 100% 手机通达信免费分时可复刻特征（全部以万元量纲，系数无量纲跨市值通用）
    c = m["close"]
    v = m["vol"]
    amt = m["amt_wan"]
    vwap = m["vwap"]
    c_prev1 = c.shift(1).fillna(pre_close)
    c_prev3 = c.shift(3).fillna(pre_close)
    c_prev5 = c.shift(5).fillna(pre_close)
    vwap_prev1 = vwap.shift(1).fillna(vwap)
    vwap_prev3 = vwap.shift(3).fillna(vwap)

    dc = c - c_prev1
    zdf = (c - pre_close) / pre_close * 100.0
    ret1 = dc / pre_close * 100.0
    ret3 = (c - c_prev3) / pre_close * 100.0
    ret5 = (c - c_prev5) / pre_close * 100.0
    vwap_bias = (c - vwap) / pre_close * 100.0
    vwap_chg1 = (vwap - vwap_prev1) / pre_close * 100.0
    vwap_chg3 = (vwap - vwap_prev3) / pre_close * 100.0

    is_zt = (zdf >= 9.6).astype(float)
    is_dt = (zdf <= -9.6).astype(float)

    # 纯价格方向（涨停封板视为+1，跌停封板视为-1）
    dir_p = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(dc)))
    # 价格平盘时用相对均价位置辅助定方向（通达信单行 IF 即可实现）
    dir_vwap = np.sign(c - vwap)
    dir_mix = np.where(dir_p != 0, dir_p, 0.5 * dir_vwap)
    dir_3 = np.where(is_zt > 0, 1.0, np.where(is_dt > 0, -1.0, np.sign(c - c_prev3)))

    # 量能拆分：脉冲大额 vs 常规平滑额（15分钟滑动均值）
    ma_amt15 = amt.rolling(15, min_periods=1).mean()
    pulse_15 = np.maximum(amt - 1.5 * ma_amt15, 0.0)
    pulse_20 = np.maximum(amt - 2.0 * ma_amt15, 0.0)
    steady_15 = np.minimum(amt, 1.5 * ma_amt15)

    # 绝对金额分档（匹配小成交股明盘为 0 的现象）
    big_150 = np.where(amt >= 150.0, amt - 150.0, 0.0)
    big_300 = np.where(amt >= 300.0, amt - 300.0, 0.0)
    big_500 = np.where(amt >= 500.0, amt, 0.0)
    small_150 = np.minimum(amt, 150.0)
    small_300 = np.minimum(amt, 300.0)

    # 所有特征均为「金额(万) × 方向/强度」
    m["F_amt_dir"] = amt * dir_mix
    m["F_amt_dirP"] = amt * dir_p
    m["F_amt_ret1"] = amt * np.clip(ret1, -2.0, 2.0)
    m["F_amt_ret3"] = amt * np.clip(ret3, -3.0, 3.0)
    m["F_amt_dir3"] = amt * dir_3
    m["F_amt_vwap_bias"] = amt * np.clip(vwap_bias, -3.0, 3.0)
    m["F_amt_vwap_dir"] = amt * dir_vwap
    m["F_amt_vwap_chg1"] = amt * np.clip(vwap_chg1 * 10.0, -2.0, 2.0)
    m["F_amt_vwap_chg3"] = amt * np.clip(vwap_chg3 * 5.0, -2.0, 2.0)

    m["F_pulse15_dir"] = pulse_15 * dir_mix
    m["F_pulse20_dir"] = pulse_20 * dir_mix
    m["F_pulse15_ret1"] = pulse_15 * np.clip(ret1, -2.0, 2.0)

    m["F_steady15_dir"] = steady_15 * dir_mix
    m["F_steady15_dir3"] = steady_15 * dir_3
    m["F_steady15_ret1"] = steady_15 * np.clip(ret1, -2.0, 2.0)
    m["F_steady15_vwap"] = steady_15 * np.clip(vwap_bias, -3.0, 3.0)
    m["F_steady15_vwapD"] = steady_15 * dir_vwap

    m["F_big150_dir"] = big_150 * dir_mix
    m["F_big300_dir"] = big_300 * dir_mix
    m["F_big500_dir"] = big_500 * dir_mix
    m["F_small150_dir"] = small_150 * dir_mix
    m["F_small300_dir"] = small_300 * dir_mix
    m["F_limit_amt"] = (is_zt - is_dt) * amt

    # 背离特征（回踩均线承接 / 均线下脉冲诱多）
    m["F_dip_above_vwap"] = np.where((dc < 0) & (c >= vwap), steady_15, 0.0)
    m["F_pop_below_vwap"] = np.where((dc > 0) & (c < vwap), pulse_15, 0.0)

    m["key"] = sample["key"]
    m["trade_date"] = sample["trade_date"]
    m["code"] = sample["code"]
    m["name"] = sample["name"]
    m["split"] = sample.get("split", "train")
    m["regime"] = sample.get("regime", "chop")
    m["day_amt_wan"] = day_amt_wan
    m["pre_close"] = pre_close
    return m


def safe_corr(a, b):
    if len(a) < 5 or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return np.nan
    return float(np.corrcoef(a, b)[0, 1])


def eval_curve_metrics(df_eval, feat_cols, coefs, target_col, cum_col):
    corrs = []
    end_matches = []
    rows = []
    for key, g in df_eval.groupby("key"):
        pred_chg = g[feat_cols].values @ coefs
        pred_cum = np.cumsum(pred_chg)
        true_cum = g[cum_col].values
        r = safe_corr(pred_cum, true_cum)
        if not np.isnan(r):
            corrs.append(r)
        # 末分钟方向一致（忽略接近 0 的极小噪音）
        t_end = float(true_cum[-1])
        p_end = float(pred_cum[-1])
        scale = max(float(g["day_amt_wan"].iloc[0]) * 0.005, 50.0)
        if abs(t_end) >= scale:
            end_matches.append(int(np.sign(t_end) == np.sign(p_end)))
        rows.append(
            {
                "key": key,
                "code": g["code"].iloc[0],
                "name": g["name"].iloc[0],
                "regime": g["regime"].iloc[0],
                "corr": r,
                "true_end": t_end,
                "pred_end": p_end,
            }
        )
    return {
        "corr_median": float(np.nanmedian(corrs)) if corrs else 0.0,
        "corr_mean": float(np.nanmean(corrs)) if corrs else 0.0,
        "end_dir_acc": float(np.mean(end_matches) * 100.0) if end_matches else 0.0,
        "n_dir_eval": len(end_matches),
        "detail": pd.DataFrame(rows),
    }


def fit_sparse_stepwise(train_df, feat_cols, target_col, cum_col, max_k=4, alpha=1.0):
    # 按日成交额缩放，让小盘股与大盘股等权参与拟合（且公式无需日成交额，零未来函数）
    scale = (train_df["day_amt_wan"].values / 240.0) + 10.0
    y_norm = train_df[target_col].values / scale
    X_all_norm = train_df[feat_cols].values / scale[:, None]

    selected = []
    best_score = -1e9
    best_coefs = None

    for step in range(max_k):
        cand_best_f = None
        cand_best_score = best_score
        cand_best_coefs = best_coefs
        for idx, col in enumerate(feat_cols):
            if col in selected:
                continue
            trial = selected + [col]
            trial_idx = [feat_cols.index(c) for c in trial]
            model = Ridge(alpha=alpha, fit_intercept=False)
            model.fit(X_all_norm[:, trial_idx], y_norm)
            metrics = eval_curve_metrics(train_df, trial, model.coef_, target_col, cum_col)
            # 综合评分：中位曲线相关度为主 + 日终方向一致率为辅
            score = metrics["corr_median"] * 0.7 + (metrics["end_dir_acc"] / 100.0) * 0.3
            if score > cand_best_score + 0.003:
                cand_best_score = score
                cand_best_f = col
                cand_best_coefs = model.coef_.copy()
        if cand_best_f is None:
            break
        selected.append(cand_best_f)
        best_score = cand_best_score
        best_coefs = cand_best_coefs

    return selected, best_coefs


def main():
    path, raw = load_latest_json()
    samples = raw.get("samples", [])
    frames = []
    skipped = 0
    for s in samples:
        parsed = parse_sample(s)
        if parsed is None:
            skipped += 1
        else:
            frames.append(parsed)

    if len(frames) < 6:
        raise RuntimeError(f"有效样本过少（仅 {len(frames)} 只），请先采满样本")

    panel = pd.concat(frames, ignore_index=True)
    feat_cols = [c for c in panel.columns if c.startswith("F_")]

    # 切分训练集与独立样本外集（优先使用 split == 'oos'，若不足 5 只则按股票留出 25%）
    oos_keys = panel.loc[panel["split"] == "oos", "key"].unique().tolist()
    train_keys = panel.loc[panel["split"] != "oos", "key"].unique().tolist()
    split_note = "严格跨日样本外 (2026-12-02)"
    if len(oos_keys) < 5:
        all_keys = sorted(panel["key"].unique().tolist())
        cut = max(1, int(len(all_keys) * 0.75))
        train_keys = all_keys[:cut]
        oos_keys = all_keys[cut:]
        split_note = f"样本外日期不足5只，暂按股票 75%/25% 切分 ({len(train_keys)}/{len(oos_keys)})"

    train_df = panel[panel["key"].isin(train_keys)].copy()
    oos_df = panel[panel["key"].isin(oos_keys)].copy()

    lines = []
    lines.append("# 老王明暗盘因子挖掘与回归报告")
    lines.append(f"- 数据源：`{path}`")
    lines.append(f"- 有效样本：**{panel['key'].nunique()} 只**（跳过 {skipped} 只），总分钟行：**{len(panel):,} 行**")
    lines.append(f"- 切分方式：{split_note} | 训练集 {len(train_keys)} 只 / 样本外 {len(oos_keys)} 只")
    regime_cnt = panel.drop_duplicates("key")["regime"].value_counts().to_dict()
    lines.append(f"- 形态分布：`{regime_cnt}`\n")

    # 1. 单因子相关度 Top 8（明盘 vs 暗盘）
    lines.append("## 一、单因子日内曲线中位相关度 Top 8")
    for label, ycol, ccol in [("明盘 (plain_money)", "y_light", "lw_light"), ("暗盘 (gray_money)", "y_dark", "lw_dark")]:
        scores = []
        for f in feat_cols:
            m_res = eval_curve_metrics(train_df, [f], np.array([1.0]), ycol, ccol)
            scores.append((f, m_res["corr_median"], m_res["end_dir_acc"]))
        scores.sort(key=lambda x: abs(x[1]), reverse=True)
        lines.append(f"**{label}**")
        lines.append("| 特征名 | 中位曲线相关度 | 方向一致率 |")
        lines.append("|---|---:|---:|")
        for f, r, acc in scores[:8]:
            lines.append(f"| `{f}` | {r:+.3f} | {acc:.1f}% |")
        lines.append("")

    # 2. 稀疏回归拟合（最多 4 因子，直接对应通达信极简公式）
    lines.append("## 二、稀疏模型拟合结果（直接翻译通达信公式用）")
    fitted = {}
    for name, ycol, ccol in [
        ("明盘", "y_light", "lw_light"),
        ("暗盘", "y_dark", "lw_dark"),
        ("总资金", "y_total", "lw_total"),
    ]:
        sel_feats, coefs = fit_sparse_stepwise(train_df, feat_cols, ycol, ccol, max_k=4, alpha=5.0)
        tr_m = eval_curve_metrics(train_df, sel_feats, coefs, ycol, ccol)
        oos_m = eval_curve_metrics(oos_df, sel_feats, coefs, ycol, ccol)
        fitted[name] = (sel_feats, coefs, tr_m, oos_m)

        formula_str = " + ".join([f"({w:+.4f} * {f})" for f, w in zip(sel_feats, coefs)])
        lines.append(f"### {name}代理模型")
        lines.append(f"- **公式（单分钟增量，通达信外层套 `SUM(..., 0)` 即可）**：`{formula_str}`")
        lines.append(
            f"- **训练集**：中位曲线相关度 `{tr_m['corr_median']:.3f}`（均值 `{tr_m['corr_mean']:.3f}`） | 日终方向一致率 **`{tr_m['end_dir_acc']:.1f}%`** ({tr_m['n_dir_eval']}只)"
        )
        lines.append(
            f"- **样本外**：中位曲线相关度 `{oos_m['corr_median']:.3f}`（均值 `{oos_m['corr_mean']:.3f}`） | 日终方向一致率 **`{oos_m['end_dir_acc']:.1f}%`** ({oos_m['n_dir_eval']}只)\n"
        )

    # 3. 样本外逐股明细（核验明砸暗吸 / 明拉暗砸方向吻合度）
    lines.append("## 三、样本外逐股实战对比明细")
    l_det = fitted["明盘"][3]["detail"].set_index("key")
    d_det = fitted["暗盘"][3]["detail"].set_index("key")
    t_det = fitted["总资金"][3]["detail"].set_index("key")
    lines.append("| 样本 | 形态 | 明盘相关 | 明盘真/预测 | 暗盘相关 | 暗盘真/预测 | 总资相关 |")
    lines.append("|---|---|---:|---|---:|---|---:|")
    for k in l_det.index:
        row_l = l_det.loc[k]
        row_d = d_det.loc[k]
        row_t = t_det.loc[k]
        lines.append(
            f"| {row_l['code']} {row_l['name']} | {row_l['regime']} | {row_l['corr']:.2f} | "
            f"{row_l['true_end']:+.0f}/{row_l['pred_end']:+.0f} | {row_d['corr']:.2f} | "
            f"{row_d['true_end']:+.0f}/{row_d['pred_end']:+.0f} | {row_t['corr']:.2f} |"
        )

    report = "\n".join(lines)
    print(report)

    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "w", encoding="utf-8") as sf:
            sf.write(report)


if __name__ == "__main__":
    main()