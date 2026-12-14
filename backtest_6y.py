#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V46.6_TRUE6Y_ALL3LINES — 25号首席组合数学 · 真·满血6年(2021~2026)全主板三剑+P4深水穷举终审引擎
（彻底根治 P4=0 与 P2 仅剩最后100日两大历史截断 Bug · 100% 对齐 core_v98 口径 · 纯标准库 Merge）

V46.6 根治的 3 个致命底层 Bug：
1. 【根治 V46.5 P4=0 误杀】：
   - V46.5 探针按 `close * vol * amt_mult` 反推成交额，当探针日收盘低于均价时 `amt_mult > 100`，导致全局 `raw_vwap > C`，
     直接把 `vwap_hold` 与 P4 全部误杀为 0！
   - V46.6 严格 1:1 复刻 `core_v98.fetch_qq_kline` 公式：`amount = ((o + h + l + c) / 4.0) * v * 100.0`、`turn_hist = np.nan`、
     精确 8 列 `["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"]`，与实盘引擎 `0.000000` 对齐。
2. 【根治 core_v98 实盘尾段优化导致 2021~2026上半年 P2/P4 筹码与近压失效】：
   - 实盘 `core_v98.py` 为提速把 `calc_chip_metrics` 限制在最后 80 根（此前 `scr=30 / winner=50 / chip_up=NaN`），
     并把 `ov05_fast` 限制在最后 100 根（此前 `ov05_fast=15.0`，直接把 `P2(ov05<=12)` 前 5.5 年全部误杀为 0）！
   - V46.6 运行期自动热解锁 `v98.calc_chip_metrics`（全 6 年逐日因果筹码，`bins=240` 对数等比网格防多倍牛股精度坍塌）
     及 `v98.compute_v10_series` 内 `_ov_st_k = 15`（全 6 年逐日精准计算 `ov05_fast / ov60_fast / sup60_fast`），
     不动线上 `core_v98.py` 一行文件，即可让 P1 / P2 / P4 在 2021~2026 全部 6 年真刀真枪火力全开！
3. 【第零章升级为三剑分年完整性体检】：
   - 报告与 Releases 摘要顶部强制公示 `2021~2026` 逐年 `P1 / P2 / P4` 信号数、上证/中证1000基准天数、个股平均 K 线长度与满 6 年老股占比。
"""

import os
import re
import sys
import math
import time
import json
import inspect
import threading
import importlib
import subprocess


FRICTION_PCT = 0.20
SHARD_MAGIC = "V466_TRUE6Y_SHARD_V7"

# 4段重叠窗口（按最新 -> 最早排序，每段均 < 510 交易日，远低于腾讯 640 根硬上限；15~20天重叠用于 qfq 无缝连续性校验）
QQ_CHUNKS_6Y = [
    ("2025-01-01", "2026-12-31"),
    ("2023-01-01", "2025-01-25"),
    ("2021-01-01", "2023-01-25"),
    ("2019-06-01", "2021-01-25"),
]

QQ_ENDPOINTS = (
    "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
    "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get",
)

USER_5_STOCKS = {
    "002780": "三夫户外",
    "002922": "伊戈尔",
    "002345": "潮宏基",
    "000525": "红太阳",
    "000997": "新大陆",
}
AUDIT_FOCUS_STOCKS = {
    "605011": "杭州热电",
    "000572": "海马汽车",
    "603616": "韩建河山",
    "603439": "三力制药",
    "600821": "金开新能",
    "002010": "传化智联",
    **USER_5_STOCKS,
}

BASE_REPORT_OUTPUTS = [
    "docs/backtest_t1_6y_report.txt",
    "backtest_t1_6y_report.txt",
    "backtest_v262_6y_matrix_report.txt",
    "backtest_6y_report.txt",
    "backtest_v18_wide_report.txt",
    "V26.2_6y_backtest_report.txt",
]

BASE_SUMMARY_OUTPUTS = [
    "docs/backtest_t1_6y_summary.txt",
    "backtest_t1_6y_summary.txt",
    "release_body.md",
]


def wilson_lower_95(wins: int, total: int) -> float:
    if total <= 0:
        return 0.0
    z = 1.959964
    phat = wins / total
    denom = 1.0 + z * z / total
    center = phat + z * z / (2.0 * total)
    rad = z * math.sqrt((phat * (1.0 - phat) + z * z / (4.0 * total)) / total)
    return max(0.0, (center - rad) / denom) * 100.0


def one_sided_p_from_t(t_val: float) -> float:
    """用标准正态尾近似计算单侧 p 值 (H0: mu <= 0 vs H1: mu > 0)，纯标准库 math.erfc 零依赖"""
    if t_val <= 0.0:
        return 0.5 + 0.5 * math.erf((-t_val) / math.sqrt(2.0))
    return 0.5 * math.erfc(t_val / math.sqrt(2.0))


def bh_fdr_adjust(p_values):
    """Benjamini-Hochberg FDR 多重假设校正，返回对应 q 值列表"""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda x: x[1])
    q_vals = [1.0] * m
    prev_q = 1.0
    for rank_rev in range(m, 0, -1):
        orig_idx, pv = indexed[rank_rev - 1]
        qv = min(prev_q, pv * m / rank_rev)
        qv = max(0.0, min(1.0, qv))
        q_vals[orig_idx] = qv
        prev_q = qv
    return q_vals


def new_acc():
    """可跨 20 分片精确无损相加的 10 维充分统计量：
    [0:n, 1:wins, 2:sum_ret, 3:sum_sq, 4:pos_sum, 5:neg_sum, 6:big_loss_4, 7:sum_days, 8:heavy_loss_8, 9:big_win_5]
    """
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0, 0, 0]


def acc_add(bucket: dict, key: str, ret: float, hold_days: float):
    st = bucket.get(key)
    if st is None:
        st = new_acc()
        bucket[key] = st
    st[0] += 1
    if ret > 0.0:
        st[1] += 1
        st[4] += ret
    else:
        st[5] += abs(ret)
    st[2] += ret
    st[3] += ret * ret
    if ret <= -4.0:
        st[6] += 1
    st[7] += max(1.0, float(hold_days))
    if ret <= -8.0:
        st[8] += 1
    if ret >= 5.0:
        st[9] += 1


def acc_merge_into(target: dict, src: dict):
    for k, v in (src or {}).items():
        if not isinstance(v, list) or len(v) < 8:
            continue
        hl8 = int(v[8]) if len(v) > 8 else 0
        bw5 = int(v[9]) if len(v) > 9 else 0
        st = target.get(k)
        if st is None:
            target[k] = [
                int(v[0]), int(v[1]), float(v[2]), float(v[3]),
                float(v[4]), float(v[5]), int(v[6]), float(v[7]),
                hl8, bw5,
            ]
        else:
            st[0] += int(v[0])
            st[1] += int(v[1])
            st[2] += float(v[2])
            st[3] += float(v[3])
            st[4] += float(v[4])
            st[5] += float(v[5])
            st[6] += int(v[6])
            st[7] += float(v[7])
            st[8] += hl8
            st[9] += bw5


def acc_sum_lists(acc_list):
    out = new_acc()
    for v in acc_list:
        if not v or len(v) < 8:
            continue
        out[0] += int(v[0])
        out[1] += int(v[1])
        out[2] += float(v[2])
        out[3] += float(v[3])
        out[4] += float(v[4])
        out[5] += float(v[5])
        out[6] += int(v[6])
        out[7] += float(v[7])
        out[8] += int(v[8]) if len(v) > 8 else 0
        out[9] += int(v[9]) if len(v) > 9 else 0
    return out


def metrics_from_acc(st):
    n = int(st[0]) if st else 0
    if n <= 0:
        return {
            "n": 0, "wins": 0, "win_pct": 0.0, "wilson95": 0.0,
            "avg_ret": 0.0, "std": 0.0, "t_stat": 0.0, "p_val": 1.0,
            "pf": 0.0, "big_loss_pct": 0.0, "heavy_loss_pct": 0.0,
            "big_win_pct": 0.0, "avg_days": 0.0, "daily_eff": 0.0,
        }
    wins = int(st[1])
    s_ret = float(st[2])
    s_sq = float(st[3])
    p_sum = float(st[4])
    n_sum = float(st[5])
    bl = int(st[6])
    s_days = float(st[7])
    hl8 = int(st[8]) if len(st) > 8 else 0
    bw5 = int(st[9]) if len(st) > 9 else 0
    avg = s_ret / n
    var = max(0.0, (s_sq / n) - (avg * avg))
    std = math.sqrt(var * (n / (n - 1))) if n > 1 else 0.0
    t_stat = (avg / (std / math.sqrt(n))) if (n > 1 and std > 1e-9) else (10.0 if avg > 0 else -10.0)
    p_val = one_sided_p_from_t(t_stat)
    pf = (p_sum / n_sum) if n_sum > 1e-6 else (99.9 if p_sum > 0 else 0.0)
    avg_days = s_days / n if n > 0 else 1.0
    daily_eff = s_ret / max(s_days, 1.0)
    return {
        "n": n, "wins": wins, "win_pct": wins / n * 100.0,
        "wilson95": wilson_lower_95(wins, n),
        "avg_ret": avg, "std": std, "t_stat": t_stat, "p_val": p_val,
        "pf": pf, "big_loss_pct": bl / n * 100.0,
        "heavy_loss_pct": hl8 / n * 100.0,
        "big_win_pct": bw5 / n * 100.0,
        "avg_days": avg_days, "daily_eff": daily_eff,
    }


def merge_qq_chunks_rows(chunks_newest_first, is_qfq: bool):
    """纯标准库无损拼接多段腾讯 K 线行（每行格式: [date, open, close, high, low, volume]）。
    - is_qfq=True 时利用相邻段重叠交易日自动校验前复权价格连续性，若跨段存在局部除权漂移自动按比值平滑对齐。
    """
    merged = {}
    for raw_rows in chunks_newest_first:
        if not raw_rows:
            continue
        parsed = []
        for row in raw_rows:
            if not isinstance(row, (list, tuple)) or len(row) < 6:
                continue
            dt = str(row[0]).strip()[:10]
            if len(dt) != 10 or dt[4] != "-":
                continue
            try:
                o = float(row[1])
                c = float(row[2])
                h = float(row[3])
                l = float(row[4])
                v = float(row[5])
            except Exception:
                continue
            if o <= 0 or c <= 0 or h <= 0 or l <= 0:
                continue
            parsed.append([dt, o, c, h, l, max(0.0, v)])
        if not parsed:
            continue

        scale = 1.0
        if is_qfq and merged:
            ov_dates = [r[0] for r in parsed if r[0] in merged]
            if ov_dates:
                anchor = max(ov_dates)
                c_new = merged[anchor][2]
                c_old = 0.0
                for r in parsed:
                    if r[0] == anchor:
                        c_old = r[2]
                        break
                if c_old > 1e-6 and c_new > 1e-6:
                    ratio = c_new / c_old
                    if 0.05 < ratio < 20.0 and abs(ratio - 1.0) > 1e-4:
                        scale = ratio

        for dt, o, c, h, l, v in parsed:
            if dt in merged:
                continue
            if scale != 1.0:
                merged[dt] = [dt, o * scale, c * scale, h * scale, l * scale, v]
            else:
                merged[dt] = [dt, o, c, h, l, v]

    if not merged:
        return []
    return [merged[k] for k in sorted(merged.keys())]


def inspect_workflow_paths():
    """只读扫描 .github/workflows/*.yml，自动识别 upload-artifact 路径、release 报告文件与 --notes-file 摘要文件"""
    upload_patterns = []
    release_files = []
    summary_files = []
    wf_dir = os.path.join(".github", "workflows")
    if not os.path.isdir(wf_dir):
        return upload_patterns, release_files, summary_files
    for fn in sorted(os.listdir(wf_dir)):
        if not (fn.endswith(".yml") or fn.endswith(".yaml")):
            continue
        fp = os.path.join(wf_dir, fn)
        try:
            with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                txt = f.read()
        except Exception:
            continue
        if not any(k in txt for k in ("backtest_6y", "backtest_v18", "--merge", "merge-and-release")):
            continue
        lines = txt.splitlines()
        for idx, ln in enumerate(lines):
            if "upload-artifact" in ln:
                for k in range(idx + 1, min(len(lines), idx + 14)):
                    s = lines[k].strip()
                    if s.startswith("- ") or s.startswith("uses:"):
                        break
                    m = re.match(r"^path:\s*(.+)$", s)
                    if m:
                        val = m.group(1).strip().strip("'\"")
                        if val == "|":
                            for k2 in range(k + 1, min(len(lines), k + 8)):
                                s2 = lines[k2].strip()
                                if not s2 or ":" in s2:
                                    break
                                upload_patterns.append(s2.strip("'\""))
                        elif val:
                            upload_patterns.append(val)
            if "gh-release" in ln or "gh release" in ln:
                for k in range(idx + 1, min(len(lines), idx + 18)):
                    s = lines[k].strip()
                    m = re.match(r"^files:\s*(.+)$", s)
                    if m:
                        val = m.group(1).strip().strip("'\"")
                        if val == "|":
                            for k2 in range(k + 1, min(len(lines), k + 10)):
                                s2 = lines[k2].strip()
                                if not s2 or ":" in s2:
                                    break
                                release_files.append(s2.strip("'\""))
                        elif val:
                            for part in re.split(r"[\s,]+", val):
                                if part:
                                    release_files.append(part.strip("'\""))
            for tm in re.findall(r"([A-Za-z0-9_./-]*report[A-Za-z0-9_.-]*\.txt)", ln, re.I):
                if tm not in release_files and "$" not in tm and "*" not in tm:
                    release_files.append(tm)
            for sm in re.findall(r"--notes-file\s+['\"]?([A-Za-z0-9_./-]+\.(?:txt|md))['\"]?", ln, re.I):
                if sm not in summary_files and "$" not in sm and "*" not in sm:
                    summary_files.append(sm)
            for sm2 in re.findall(r"([A-Za-z0-9_./-]*summary[A-Za-z0-9_.-]*\.txt)", ln, re.I):
                if sm2 not in summary_files and "$" not in sm2 and "*" not in sm2:
                    summary_files.append(sm2)
    return (
        list(dict.fromkeys(upload_patterns)),
        list(dict.fromkeys(release_files)),
        list(dict.fromkeys(summary_files)),
    )


def resolve_shard_output_paths(shard_idx: int, out_file=None):
    up_pats, _, _ = inspect_workflow_paths()
    targets = []
    for pat in up_pats:
        p = pat.strip().lstrip("./")
        if not p or ".." in p or "report" in os.path.basename(p).lower():
            continue
        if "${{" in p:
            p1 = re.sub(r"\$\{\{[^}]+\}\}", str(shard_idx), p)
            p2 = re.sub(r"\$\{\{[^}]+\}\}", f"{shard_idx:02d}", p)
            targets.extend([p1, p2])
        elif "*" in p:
            p1 = p.replace("*", f"{shard_idx:02d}")
            if not p1.endswith(".json") and not p1.endswith(".txt"):
                p1 = p1 + ".json"
            targets.append(p1)
        elif p.endswith("/") or "." not in os.path.basename(p):
            targets.append(os.path.join(p.rstrip("/"), f"shard_{shard_idx}.json"))
        else:
            targets.append(p)

    fallback = [
        f"bt_wide_shards/shard_{shard_idx}.json",
        f"bt_wide_shards/shard_{shard_idx:02d}.json",
        f"shard_{shard_idx}.json",
        f"shard_{shard_idx:02d}.json",
        f"shards/shard_{shard_idx:02d}.json",
    ]
    for fb in fallback:
        if fb not in targets:
            targets.append(fb)
    if out_file and out_file not in targets:
        targets.insert(0, out_file)
    return list(dict.fromkeys(targets))


def parse_cli_args(argv):
    is_merge = False
    shard_idx = None
    total_shards = None
    workers = 24
    max_stocks = 0
    out_file = None
    in_dir = None

    i = 1
    n = len(argv)
    while i < n:
        a = str(argv[i]).strip()
        if a in ("--merge", "merge", "--merge-only", "--combine"):
            is_merge = True
        elif any(a.startswith(px) for px in ("--shard-idx=", "--shard=", "--shard-id=", "--shard-index=", "--part=", "--chunk=", "--idx=", "--index=")):
            try:
                shard_idx = int(a.split("=", 1)[1])
            except Exception:
                pass
        elif a in ("--shard-idx", "--shard", "--shard-id", "--shard-index", "--part", "--chunk", "--idx", "--index", "-s") and i + 1 < n:
            try:
                shard_idx = int(argv[i + 1])
                i += 1
            except Exception:
                pass
        elif any(a.startswith(px) for px in ("--shard-total=", "--total-shards=", "--shards=", "--num-shards=", "--parts=", "--chunks=", "--total=")):
            try:
                total_shards = int(a.split("=", 1)[1])
            except Exception:
                pass
        elif a in ("--shard-total", "--total-shards", "--shards", "--num-shards", "--parts", "--chunks", "--total", "-n") and i + 1 < n:
            try:
                total_shards = int(argv[i + 1])
                i += 1
            except Exception:
                pass
        elif any(a.startswith(px) for px in ("--workers=", "--threads=", "--concurrency=")):
            try:
                workers = max(1, min(64, int(a.split("=", 1)[1])))
            except Exception:
                pass
        elif a in ("--workers", "--threads", "--concurrency", "-w") and i + 1 < n:
            try:
                workers = max(1, min(64, int(argv[i + 1])))
                i += 1
            except Exception:
                pass
        elif any(a.startswith(px) for px in ("--max-stocks=", "--limit=")):
            try:
                max_stocks = max(0, int(a.split("=", 1)[1]))
            except Exception:
                pass
        elif a in ("--max-stocks", "--limit") and i + 1 < n:
            try:
                max_stocks = max(0, int(argv[i + 1]))
                i += 1
            except Exception:
                pass
        elif a.startswith("--out=") or a.startswith("--output="):
            out_file = a.split("=", 1)[1].strip()
        elif a in ("--out", "--output", "-o") and i + 1 < n:
            out_file = str(argv[i + 1]).strip()
            i += 1
        elif any(a.startswith(px) for px in ("--in-dir=", "--input-dir=", "--shards-dir=")):
            in_dir = a.split("=", 1)[1].strip()
        elif a in ("--in-dir", "--input-dir", "--shards-dir") and i + 1 < n:
            in_dir = str(argv[i + 1]).strip()
            i += 1
        elif a.isdigit() and shard_idx is None:
            shard_idx = int(a)
        elif a.isdigit() and shard_idx is not None and total_shards is None:
            total_shards = int(a)
        i += 1

    if not is_merge and str(os.environ.get("BT_MODE", "")).lower() == "merge":
        is_merge = True
    if shard_idx is None:
        for ek in ("SHARD_IDX", "SHARD_ID", "SHARD_INDEX", "MATRIX_SHARD", "BT_SHARD", "PART_IDX"):
            ev = os.environ.get(ek, "").strip()
            if ev.isdigit():
                shard_idx = int(ev)
                break
    if total_shards is None:
        for ek in ("TOTAL_SHARDS", "NUM_SHARDS", "SHARD_TOTAL", "SHARDS", "BT_TOTAL_SHARDS", "TOTAL_PARTS"):
            ev = os.environ.get(ek, "").strip()
            if ev.isdigit():
                total_shards = int(ev)
                break
    if shard_idx is not None and total_shards is None:
        total_shards = 20

    return {
        "is_merge": is_merge,
        "shard_idx": shard_idx,
        "total_shards": total_shards,
        "workers": workers,
        "max_stocks": max_stocks,
        "out_file": out_file,
        "in_dir": in_dir,
    }


def _ensure_scientific_deps():
    dep_dir = "/tmp/bt_pydeps"
    if os.path.isdir(dep_dir) and dep_dir not in sys.path:
        sys.path.insert(0, dep_dir)
        importlib.invalidate_caches()
    try:
        import numpy  # noqa: F401
        import pandas  # noqa: F401
        import requests  # noqa: F401
        return
    except ImportError:
        pass

    print(f"⚙️ 裸机节点缺库，正在用 --target {dep_dir} 安装 numpy/pandas/requests 并热挂载...", flush=True)
    os.makedirs(dep_dir, exist_ok=True)
    subprocess.check_call([
        sys.executable, "-m", "pip", "install",
        "--quiet", "--disable-pip-version-check", "--no-cache-dir",
        "--target", dep_dir,
        "numpy", "pandas", "requests",
    ])
    if dep_dir not in sys.path:
        sys.path.insert(0, dep_dir)
    importlib.invalidate_caches()
    import numpy  # noqa: F401
    import pandas  # noqa: F401
    import requests  # noqa: F401
    print("✅ 科学计算依赖热挂载验证通过！", flush=True)


def sim_fix_hold(entry_px_qfq, buy_idx, hold_h, O_q, H_q, L_q, C_q, is_dt_raw, stop_loss_pct=6.5):
    """固定持有 h 日后收盘卖出（严格T+1，可选盘中硬止损与一字跌停顺延），返回 (净收益%, 实际锁仓天数)"""
    n = len(C_q)
    if entry_px_qfq <= 0 or buy_idx + 1 >= n:
        return None, 0
    end_idx = min(n - 1, buy_idx + hold_h)
    nuke_px = entry_px_qfq * (1.0 - stop_loss_pct / 100.0) if (stop_loss_pct is not None and stop_loss_pct > 0) else 0.0
    if nuke_px > 0:
        for step in range(1, (end_idx - buy_idx) + 1):
            k = buy_idx + step
            ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
            if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
                continue
            if ok <= nuke_px:
                return (ok / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
            if lk <= nuke_px:
                return (nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
    k_end = end_idx
    while k_end < n - 1 and is_dt_raw[k_end] and abs(H_q[k_end] - L_q[k_end]) <= max(0.01, C_q[k_end] * 0.001):
        k_end += 1
    return (C_q[k_end] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, (k_end - buy_idx)


def sim_sw_h(
    entry_px_qfq, buy_idx, max_hold, O_q, H_q, L_q, C_q, ma5_q, is_zt_raw, is_dt_raw,
    split_pct=3.5, tp_pct=10.0, be_pct=0.3, nuke_pct=6.5, close_stop_pct=3.0, use_ma5_trail=True,
):
    """通用卖半保本模拟：
    - 现行 SW_H: split=+3.5%, tp=+10.0%, be=+0.3%, nuke=-6.5%, close_stop=-3.0%, use_ma5_trail=True
    - 深水 DEEP_SW: split=+5.0%, tp=+10.0%, be=+0.5%, nuke=-8.0%, close_stop=-5.5%, use_ma5_trail=False
    """
    n = len(C_q)
    if entry_px_qfq <= 0 or buy_idx + 1 >= n:
        return None, 0
    half_sold = False
    half1_ret = 0.0
    half2_ret = None
    split_px = entry_px_qfq * (1.0 + split_pct / 100.0)
    tp_px = entry_px_qfq * (1.0 + tp_pct / 100.0)
    be_px = entry_px_qfq * (1.0 + be_pct / 100.0)
    nuke_px = entry_px_qfq * (1.0 - nuke_pct / 100.0)
    close_stop_px = entry_px_qfq * (1.0 - close_stop_pct / 100.0)
    gap_take_px = entry_px_qfq * max(1.070, 1.0 + (split_pct + 3.5) / 100.0)

    d_step = 1
    last_step = 1
    while d_step <= max_hold + 3 and (buy_idx + d_step) < n:
        k = buy_idx + d_step
        last_step = d_step
        ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
        m5v = ma5_q[k]
        m5k = m5v if (m5v is not None and m5v == m5v) else 0.0
        if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
            d_step += 1
            continue
        if not half_sold:
            if ok <= nuke_px or ok >= gap_take_px:
                return (ok / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step
            if lk <= nuke_px and (ck < ok or ok < entry_px_qfq * 0.98):
                return (nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step
            if hk >= split_px:
                fill1 = max(ok, split_px)
                half1_ret = (fill1 / entry_px_qfq - 1.0) * 100.0
                half_sold = True
                if hk >= tp_px and ck >= fill1:
                    half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                    break
                if is_zt_raw[k]:
                    d_step += 1
                    continue
                if ck <= be_px:
                    half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                    break
                if d_step >= max_hold or (use_ma5_trail and m5k > 0 and ck < m5k):
                    half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                    break
            else:
                if lk <= nuke_px:
                    return (nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step
                if ck <= close_stop_px or d_step >= max_hold:
                    return (ck / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, d_step
        else:
            if ok <= be_px:
                half2_ret = (ok / entry_px_qfq - 1.0) * 100.0
                break
            if hk >= tp_px:
                half2_ret = (max(ok, tp_px) / entry_px_qfq - 1.0) * 100.0
                break
            if lk <= be_px and not is_zt_raw[k]:
                half2_ret = (be_px / entry_px_qfq - 1.0) * 100.0
                break
            if is_zt_raw[k]:
                d_step += 1
                continue
            if d_step >= max_hold or (use_ma5_trail and m5k > 0 and ck < m5k):
                half2_ret = (ck / entry_px_qfq - 1.0) * 100.0
                break
        d_step += 1

    if half_sold:
        if half2_ret is None:
            last_k = min(n - 1, buy_idx + max_hold)
            half2_ret = (C_q[last_k] / entry_px_qfq - 1.0) * 100.0
            last_step = last_k - buy_idx
        return 0.5 * half1_ret + 0.5 * half2_ret - FRICTION_PCT, last_step
    last_k = min(n - 1, buy_idx + max_hold)
    return (C_q[last_k] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, (last_k - buy_idx)


def eval_p4_deep_signal(
    i, code, name, dates, ri, O_q, H_q, L_q, C_q, ma5_q, rd_v, r0_v,
    p4_deep_acc, p4_deep_samples,
):
    """P4 深水低吸全空间穷举核心（严格因果 · 零未来函数 · 缓存加速）"""
    n = len(C_q)
    if i + 19 >= n or C_q[i] <= 0:
        return

    raw_is_zt = ri["is_zt"]
    raw_is_dt = ri["is_dt"]
    raw_not_ow = ri["not_ow"]
    open_pct = ri["open_pct"]
    low_pct = ri["low_pct"]
    close_pct = ri["close_pct"]
    c0_q = C_q[i]
    is_space6 = (rd_v >= 6.0)

    exit_cache = {}

    def run_exit(buy_idx, ep_qfq, xmode, h):
        ck = (buy_idx, round(ep_qfq, 4), xmode, h)
        res = exit_cache.get(ck)
        if res is not None:
            return res
        if xmode == "FIX_RAW":
            res = sim_fix_hold(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=None)
        elif xmode == "FIX_SL7":
            res = sim_fix_hold(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=7.0)
        elif xmode == "SW_H":
            res = sim_sw_h(ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
        else:
            res = sim_sw_h(
                ep_qfq, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt,
                split_pct=5.0, tp_pct=10.0, be_pct=0.5, nuke_pct=8.0, close_stop_pct=5.5, use_ma5_trail=False,
            )
        exit_cache[ck] = res
        return res

    no_fly_before = {}
    flew = False
    for step in range(1, 9):
        no_fly_before[step] = (not flew)
        k = i + step
        if raw_is_zt[k] or (H_q[k] / c0_q - 1.0) * 100.0 >= 8.0:
            flew = True

    op1 = open_pct[i + 1]
    lo1 = low_pct[i + 1]
    yr1 = dates[i + 1][:4]
    ep_base = None
    if -3.5 <= op1 <= -1.0:
        ep_base = O_q[i + 1]
    elif -1.0 < op1 <= 2.5 and lo1 <= -1.0:
        ep_base = c0_q * 0.99
    if ep_base is not None and ep_base > 0:
        rt_b, dy_b = run_exit(i + 1, ep_base, "SW_H", 3)
        if rt_b is not None:
            acc_add(p4_deep_acc, f"BASE|P4_SW3|{yr1}", rt_b, dy_b)
        rt_b5, dy_b5 = run_exit(i + 1, ep_base, "FIX_RAW", 5)
        if rt_b5 is not None:
            acc_add(p4_deep_acc, f"BASE|P4_FIX5|{yr1}", rt_b5, dy_b5)

    depths = (4, 5, 6, 7, 8, 9)
    windows = (1, 3, 5, 8)
    hold_days_list = (1, 2, 3, 5, 7, 10)
    exit_modes = ("FIX_RAW", "FIX_SL7", "SW_H", "DEEP_SW")

    for d in depths:
        d_neg = -float(d)
        first_touch = None
        first_close = None

        for step in range(1, 9):
            k = i + step
            prev_c_q = C_q[k - 1]
            if prev_c_q <= 0:
                continue
            if raw_is_zt[k] and not raw_not_ow[k]:
                continue
            op_k = open_pct[k]
            lo_k = low_pct[k]
            cl_k = close_pct[k]

            if first_touch is None and lo_k <= d_neg:
                ep_t = O_q[k] if op_k <= d_neg else prev_c_q * (1.0 + d_neg / 100.0)
                if ep_t > 0:
                    first_touch = (step, k, ep_t, op_k, bool(raw_is_dt[k]))

            if first_close is None and cl_k <= d_neg and (not raw_is_dt[k]):
                ep_c = C_q[k]
                if ep_c > 0:
                    first_close = (step, k, ep_c, op_k)

            if first_touch is not None and first_close is not None:
                break

        if first_touch is not None:
            st_t, k_t, ep_t, op_t, dt_t = first_touch
            yr_t = dates[k_t][:4]
            nf_ok = no_fly_before[st_t]
            no_gap_nuke = (op_t > -5.0)
            for w in windows:
                if st_t > w:
                    continue
                for xm in exit_modes:
                    for h in hold_days_list:
                        rt, dy = run_exit(k_t, ep_t, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"MAIN|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                        if w in (3, 5) and d in (5, 6, 7, 8) and xm in ("FIX_RAW", "DEEP_SW") and h in (3, 5, 7):
                            if nf_ok:
                                acc_add(p4_deep_acc, f"FLT|NO_FLY|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if no_gap_nuke:
                                acc_add(p4_deep_acc, f"FLT|NO_GAPNUKE|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            else:
                                acc_add(p4_deep_acc, f"FLT|OPEN_NUKE|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if is_space6:
                                acc_add(p4_deep_acc, f"FLT|SPACE6|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            if dt_t:
                                acc_add(p4_deep_acc, f"FLT|CLOSE_DT|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)
                            else:
                                acc_add(p4_deep_acc, f"FLT|NON_DT|W{w}|D{d}|TOUCH|{xm}|h{h}|{yr_t}", rt, dy)

            if d == 6 and st_t <= 5 and dates[k_t] >= "2022-01-01" and len(p4_deep_samples) < 10:
                rt5, _ = run_exit(k_t, ep_t, "FIX_RAW", 5)
                rt3, _ = run_exit(k_t, ep_t, "DEEP_SW", 5)
                if rt5 is not None:
                    p4_deep_samples.append({
                        "code": code, "name": name,
                        "sig_date": dates[i], "buy_date": dates[k_t], "step": st_t,
                        "open_pct": round(op_t, 2), "close_dt": dt_t,
                        "rd": round(rd_v, 1), "r0": round(r0_v, 0),
                        "ret_fix5": round(rt5, 2), "ret_dsw5": round(rt3 if rt3 is not None else rt5, 2),
                    })

        if first_close is not None:
            st_c, k_c, ep_c, _ = first_close
            yr_c = dates[k_c][:4]
            for w in windows:
                if st_c > w:
                    continue
                for xm in exit_modes:
                    for h in hold_days_list:
                        rt, dy = run_exit(k_c, ep_c, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"MAIN|W{w}|D{d}|CLOSE|{xm}|h{h}|{yr_c}", rt, dy)

    # 相对 P4 信号日收盘(T0)的累计回撤低吸：CUM ∈ {-5%, -6%, -8%, -10%}
    for cd in (5, 6, 8, 10):
        target_px = c0_q * (1.0 - cd / 100.0)
        first_cum = None
        for step in range(1, 9):
            k = i + step
            if raw_is_zt[k] and not raw_not_ow[k]:
                continue
            if L_q[k] <= target_px:
                ep_cum = O_q[k] if O_q[k] <= target_px else target_px
                if ep_cum > 0:
                    first_cum = (step, k, ep_cum)
                    break
        if first_cum is not None:
            st_m, k_m, ep_m = first_cum
            yr_m = dates[k_m][:4]
            for w in (3, 5, 8):
                if st_m > w:
                    continue
                for xm in ("FIX_RAW", "DEEP_SW", "SW_H"):
                    for h in (2, 3, 5, 7, 10):
                        rt, dy = run_exit(k_m, ep_m, xm, h)
                        if rt is None:
                            continue
                        acc_add(p4_deep_acc, f"CUM|W{w}|C{cd}|{xm}|h{h}|{yr_m}", rt, dy)


def render_final_report(
    cartesian_acc: dict,
    water_acc: dict,
    grid_acc: dict,
    p4_deep_acc: dict,
    p4_deep_samples: list,
    funnel_counts: dict,
    coverage_stats: dict,
    audits: list,
    user5_traces: list,
    stock_cnt: int,
    shard_cnt: int,
    elapsed: float,
    out_override=None,
):
    """100% 纯标准库完成 6 年满血三剑 + P4 深水低吸全矩阵统计、BH-FDR 校正、样本外校验与双报告原子落盘"""
    from datetime import datetime

    # ==================== A. 原有 640 组笛卡尔积聚合 ====================
    combo_years = {}
    for k, v in cartesian_acc.items():
        parts = k.split("|")
        if len(parts) != 6:
            continue
        line, emode, xmode, bs, hs, yr = parts
        ck = (line, emode, xmode, int(bs[1:]), int(hs[1:]))
        combo_years.setdefault(ck, {})[yr] = v

    combo_stats = {}
    all_keys_for_fdr = []
    p_vals_for_fdr = []
    for ck, ymap in combo_years.items():
        tot_acc = acc_sum_lists(list(ymap.values()))
        tr_acc = acc_sum_lists([v for y, v in ymap.items() if y <= "2023"])
        oo_acc = acc_sum_lists([v for y, v in ymap.items() if y >= "2024"])
        m_all = metrics_from_acc(tot_acc)
        m_tr = metrics_from_acc(tr_acc)
        m_oo = metrics_from_acc(oo_acc)
        pos_years = sum(1 for y, v in ymap.items() if v[0] >= 10 and (v[2] / v[0]) > 0.0)
        valid_years = sum(1 for y, v in ymap.items() if v[0] >= 10)
        combo_stats[ck] = {
            "ck": ck, "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_acc(v) for y, v in sorted(ymap.items())},
            "pos_years": pos_years, "valid_years": valid_years,
            "fdr_q": 1.0, "flat_ok": False, "flat_ratio": 0.0,
        }
        if m_all["n"] >= 30:
            all_keys_for_fdr.append(ck)
            p_vals_for_fdr.append(m_all["p_val"])

    for ck, qv in zip(all_keys_for_fdr, bh_fdr_adjust(p_vals_for_fdr)):
        combo_stats[ck]["fdr_q"] = qv

    for ck, st in combo_stats.items():
        line, emode, xmode, b, h = ck
        nbrs = []
        for nb, nh in ((b - 1, h), (b + 1, h), (b, h - 1), (b, h + 1)):
            if 1 <= nb <= 4 and 1 <= nh <= 5:
                nst = combo_stats.get((line, emode, xmode, nb, nh))
                if nst and nst["all"]["n"] >= 20:
                    nbrs.append(nst["all"]["avg_ret"])
        if nbrs:
            pos_n = sum(1 for x in nbrs if x > 0.0)
            st["flat_ratio"] = pos_n / len(nbrs)
            st["flat_ok"] = (pos_n >= max(1, len(nbrs) - 1)) and (sum(nbrs) / len(nbrs) > 0.0)

    # ==================== B. P4 深水低吸全矩阵聚合 + 独立 BH-FDR 校正 ====================
    deep_main_years = {}
    deep_flt_years = {}
    deep_cum_years = {}
    deep_base_years = {}

    for k, v in (p4_deep_acc or {}).items():
        parts = k.split("|")
        tag0 = parts[0]
        if tag0 == "MAIN" and len(parts) == 7:
            _, ws, ds, trig, xm, hs, yr = parts
            dk = (int(ws[1:]), int(ds[1:]), trig, xm, int(hs[1:]))
            deep_main_years.setdefault(dk, {})[yr] = v
        elif tag0 == "FLT" and len(parts) == 8:
            _, flt, ws, ds, trig, xm, hs, yr = parts
            fk = (flt, int(ws[1:]), int(ds[1:]), trig, xm, int(hs[1:]))
            deep_flt_years.setdefault(fk, {})[yr] = v
        elif tag0 == "CUM" and len(parts) == 6:
            _, ws, cds, xm, hs, yr = parts
            ck2 = (int(ws[1:]), int(cds[1:]), xm, int(hs[1:]))
            deep_cum_years.setdefault(ck2, {})[yr] = v
        elif tag0 == "BASE" and len(parts) == 3:
            _, btag, yr = parts
            deep_base_years.setdefault(btag, {})[yr] = v

    def pack_ymap(ymap):
        m_all = metrics_from_acc(acc_sum_lists(list(ymap.values())))
        m_tr = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y <= "2023"]))
        m_oo = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y >= "2024"]))
        pos_y = sum(1 for y, v in ymap.items() if v[0] >= 10 and (v[2] / v[0]) > 0.0)
        val_y = sum(1 for y, v in ymap.items() if v[0] >= 10)
        return {
            "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_acc(v) for y, v in sorted(ymap.items())},
            "pos_years": pos_y, "valid_years": val_y,
            "fdr_q": 1.0,
        }

    deep_main_stats = {dk: {"dk": dk, **pack_ymap(ym)} for dk, ym in deep_main_years.items()}
    deep_flt_stats = {fk: {"fk": fk, **pack_ymap(ym)} for fk, ym in deep_flt_years.items()}
    deep_cum_stats = {ck2: {"ck": ck2, **pack_ymap(ym)} for ck2, ym in deep_cum_years.items()}
    deep_base_stats = {bt: pack_ymap(ym) for bt, ym in deep_base_years.items()}

    dk_fdr_keys, dk_fdr_p = [], []
    for dk, st in deep_main_stats.items():
        if st["all"]["n"] >= 30:
            dk_fdr_keys.append(dk)
            dk_fdr_p.append(st["all"]["p_val"])
    for dk, qv in zip(dk_fdr_keys, bh_fdr_adjust(dk_fdr_p)):
        deep_main_stats[dk]["fdr_q"] = qv

    def summarize_water_tag(tag_prefix: str, label: str):
        ymap = {}
        for k, v in water_acc.items():
            if k.startswith(tag_prefix + "|"):
                yr = k.split("|", 1)[1]
                ymap[yr] = v
        return {"label": label, **pack_ymap(ymap)}

    em_cn = {
        "OPEN": "开盘直买",
        "DIP": "水下/5日线低吸",
        "WASH_OPEN": "洗盘后开盘买",
        "WASH_DIP": "洗盘后水下/5日线吸",
    }
    xm_cn = {"FIX": "固定第b+h日收盘卖", "SW_H": "SW卖半保本(限h日)"}
    trig_cn = {"TOUCH": "盘中任意触价", "CLOSE": "尾盘确认未跌停"}
    line_cn = {"P4": "P4温和起势", "P1": "P1首板回踩", "P2": "P2跳空强势", "ALL": "主战三剑合集"}

    def fmt_b_desc(b: int) -> str:
        return f"T+{b}(第{b+1}天买)" if b > 1 else "T+1(隔日买)"

    def rank_candidates(filter_line=None, top_n=18):
        cands = []
        for ck, st in combo_stats.items():
            ln, em, xm, b, h = ck
            if filter_line is not None and ln != filter_line:
                continue
            if filter_line is None and ln == "ALL":
                continue
            ma, mtr, moo = st["all"], st["tr"], st["oo"]
            if ma["n"] < 50:
                continue
            score = (
                ma["daily_eff"] * 35.0
                + ma["avg_ret"] * 12.0
                + (ma["wilson95"] - 50.0) * 1.2
                + min(ma["pf"], 4.0) * 8.0
                + (12.0 if st["fdr_q"] <= 0.05 else -15.0)
                + (8.0 if mtr["avg_ret"] > 0.1 and mtr["n"] >= 20 else (-10.0 if mtr["n"] >= 20 and mtr["avg_ret"] <= 0 else 0.0))
                + (10.0 if moo["avg_ret"] > 0.2 and moo["n"] >= 15 else (-12.0 if moo["avg_ret"] <= 0 else 0.0))
                + (8.0 if st["flat_ok"] else -6.0)
                + (st["pos_years"] / max(1, st["valid_years"])) * 12.0
            )
            cands.append((score, st))
        cands.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in cands[:top_n]]

    def rank_deep_candidates(trig_filter=None, top_n=15):
        cands = []
        for dk, st in deep_main_stats.items():
            w, d, trig, xm, h = dk
            if trig_filter is not None and trig != trig_filter:
                continue
            ma, mtr, moo = st["all"], st["tr"], st["oo"]
            if ma["n"] < 50:
                continue
            score = (
                ma["daily_eff"] * 32.0
                + ma["avg_ret"] * 10.0
                + (ma["wilson95"] - 50.0) * 1.2
                + min(ma["pf"], 4.0) * 8.0
                - ma["heavy_loss_pct"] * 1.2
                + (12.0 if st["fdr_q"] <= 0.05 else -15.0)
                + (8.0 if mtr["avg_ret"] > 0.1 and mtr["n"] >= 20 else (-10.0 if mtr["n"] >= 20 and mtr["avg_ret"] <= 0 else 0.0))
                + (10.0 if moo["avg_ret"] > 0.2 and moo["n"] >= 15 else (-12.0 if moo["avg_ret"] <= 0 else 0.0))
                + (st["pos_years"] / max(1, st["valid_years"])) * 12.0
            )
            cands.append((score, st))
        cands.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in cands[:top_n]]

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    tot_sig = int(funnel_counts.get("tot_sig", 0))
    p1_sig_cnt = int(funnel_counts.get("p1_sig", 0))
    p2_sig_cnt = int(funnel_counts.get("p2_sig", 0))
    p4_sig_cnt = int(funnel_counts.get("p4_sig", 0))

    cov = coverage_stats or {}
    bars_cnt = int(cov.get("bars_cnt", 0))
    bars_sum = int(cov.get("bars_sum", 0))
    avg_bars = (bars_sum / bars_cnt) if bars_cnt > 0 else 0.0
    full6y_stocks = int(cov.get("full6y_stocks", 0))
    yr_p1 = cov.get("yr_p1_sig") or {}
    yr_p2 = cov.get("yr_p2_sig") or {}
    yr_p4 = cov.get("yr_p4_sig") or {}
    idx_min = str(cov.get("idx_min") or "N/A")
    idx_max = str(cov.get("idx_max") or "N/A")
    idx_days = int(cov.get("idx_days") or 0)
    peer_days = int(cov.get("peer_days") or 0)
    full6y_pct = (full6y_stocks / max(1, stock_cnt)) * 100.0
    yr_line_str = " | ".join(
        f"{y}:P1={int(yr_p1.get(y, 0))}/P2={int(yr_p2.get(y, 0))}/P4={int(yr_p4.get(y, 0))}"
        for y in ("2021", "2022", "2023", "2024", "2025", "2026")
    )

    lines = []
    lines.append("=" * 114)
    lines.append("🧮 V46.6 真·满血6年(2021~2026)全主板三剑 + P4深水全矩阵穷举终审战报")
    lines.append(f"生成时间: {now_str} | 合并分片: {shard_cnt}片 | 覆盖全主板: {stock_cnt}只 | 总信号: {tot_sig}笔 (P1:{p1_sig_cnt} / P2:{p2_sig_cnt} / P4:{p4_sig_cnt}) | 耗时: {elapsed:.1f}s")
    lines.append("数学铁律: 全6年逐日筹码+近压解锁 | 1:1对齐core_v98均价 | fqt=0判板+fqt=1算筹码 | 双边0.20%摩擦 | 零未来函数 | Wilson95+BH-FDR")
    lines.append("=" * 114)

    # ==================== 第零章：6年三剑数据完整度硬体检 ====================
    lines.append("\n【〇、6年全主板三剑完整度硬体检（防接口截断 / 防筹码尾段截断门禁）】")
    lines.append(f"  • 基准覆盖: 上证 {idx_min}~{idx_max} ({idx_days}日) · 中证1000基准 ({peer_days}日) | 个股均长: {avg_bars:.0f}根 | 满6年老股: {full6y_stocks}/{stock_cnt}只 ({full6y_pct:.1f}%)")
    lines.append(f"  • 2021~2026 三剑逐年信号: {yr_line_str}")

    # ==================== 第一章：全空间笛卡尔积冠军榜 ====================
    lines.append("\n【一、全空间笛卡尔积穷举 Top 18 数学终审冠军榜（640组穷举 · 满6年 · 硬筛 N>=50 · FDR q<=0.05）】")
    hdr_c = f"{'排':>2} | {'战线':<6} | {'买入时机':<12} | {'持仓→卖日':<10} | {'买法×卖法':<22} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'21-23熊震':>11} | {'24-26样本外':>11} | {'年正/FDR/平':>12}"
    lines.append(hdr_c)
    lines.append("-" * 154)
    top18_all = rank_candidates(None, 18)
    for rk, st in enumerate(top18_all, 1):
        ln, em, xm, b, h = st["ck"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"{st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "<.001"
        flt_s = "平✅" if st["flat_ok"] else "尖⚠️"
        lines.append(
            f"{rk:>2d} | {ln:<6} | {fmt_b_desc(b):<12} | h={h}(第{b+h+1}天) | {em_cn[em][:6]}×{xm[:4]:<4} | "
            f"{ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | {ma['avg_ret']:>+6.2f}% | "
            f"{ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | "
            f"{moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {st['pos_years']}/{st['valid_years']} {fdr_s} {flt_s}"
        )

    # ==================== 第二章：三大主战线 (b × h) 二维穷举 ====================
    lines.append("\n【二、三大主战线「隔几日买(b) × 持仓几日卖(h)」6年二维穷举全矩阵】")
    for ln_k in ("P4", "P1", "P2"):
        lines.append(f"\n  ▶▶ 【{line_cn[ln_k]} ({ln_k})】矩阵 A：水下/洗盘低吸(b=1用DIP / b>=2用WASH_DIP) × SW_h 卖半保本")
        lines.append("  买日 \\ 持仓h |      h=1 (持1日卖)       |      h=2 (持2日卖)       |      h=3 (持3日卖)       |      h=4 (持4日卖)       |      h=5 (持5日卖)")
        lines.append("  " + "-" * 140)
        for b in (1, 2, 3, 4):
            em_use = "DIP" if b == 1 else "WASH_DIP"
            cells = []
            for h in (1, 2, 3, 4, 5):
                st = combo_stats.get((ln_k, em_use, "SW_H", b, h))
                if st and st["all"]["n"] >= 10:
                    m = st["all"]
                    cells.append(f"{m['win_pct']:4.1f}%/{m['avg_ret']:+5.2f}%/日{m['daily_eff']:+4.2f}%(n={m['n']})")
                else:
                    n0 = st["all"]["n"] if st else 0
                    cells.append(f"样本少(n={n0})")
            lines.append(f"  b={b}(第{b+1}天买) | " + " | ".join(f"{c:<24}" for c in cells))

        lines.append(f"\n  ▶▶ 【{line_cn[ln_k]} ({ln_k})】矩阵 B：纯开盘直买(OPEN) × 固定第(b+h+1)天收盘卖(FIX)")
        lines.append("  买日 \\ 持仓h |      h=1 (持1日卖)       |      h=2 (持2日卖)       |      h=3 (持3日卖)       |      h=4 (持4日卖)       |      h=5 (持5日卖)")
        lines.append("  " + "-" * 140)
        for b in (1, 2, 3, 4):
            cells = []
            for h in (1, 2, 3, 4, 5):
                st = combo_stats.get((ln_k, "OPEN", "FIX", b, h))
                if st and st["all"]["n"] >= 10:
                    m = st["all"]
                    cells.append(f"{m['win_pct']:4.1f}%/{m['avg_ret']:+5.2f}%/日{m['daily_eff']:+4.2f}%(n={m['n']})")
                else:
                    n0 = st["all"]["n"] if st else 0
                    cells.append(f"样本少(n={n0})")
            lines.append(f"  b={b}(第{b+1}天买) | " + " | ".join(f"{c:<24}" for c in cells))

        top5_ln = rank_candidates(ln_k, 5)
        lines.append(f"  🏆 【{line_cn[ln_k]} 6年数学最优 Top 5 买卖节奏】：")
        for idx_t, st in enumerate(top5_ln, 1):
            _, em, xm, b, h = st["ck"]
            ma, mtr, moo = st["all"], st["tr"], st["oo"]
            lines.append(
                f"     #{idx_t} {fmt_b_desc(b)} → 持{h}日(第{b+h+1}天卖) [{em_cn[em]} + {xm_cn[xm]}] | "
                f"n={ma['n']} 胜率{ma['win_pct']:.1f}%(W95:{ma['wilson95']:.1f}%) · 均益{ma['avg_ret']:+.2f}% · 日均{ma['daily_eff']:+.2f}% · PF={ma['pf']:.2f} · "
                f"21-23:{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%(n={mtr['n']}) · 24-26:{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%(n={moo['n']}) · 年正:{st['pos_years']}/{st['valid_years']}"
            )

    # ==================== 第三章：P4 第2天 vs 第3天买第4天卖 ====================
    lines.append("\n【三、P4 6年节奏对照：第2天买 vs 第3天买 · 第4天卖】")
    p4_spotlight = [
        ("P4", "DIP", "SW_H", 1, 3, "现行基准：第2天(T+1)水下低吸 → SW3三日卖半保本"),
        ("P4", "DIP", "FIX", 1, 2, "对比1：第2天(T+1)水下低吸 → 第4天(T+3)收盘卖"),
        ("P4", "DIP", "FIX", 1, 3, "对比2：第2天(T+1)水下低吸 → 第5天(T+4)收盘卖"),
        ("P4", "OPEN", "FIX", 2, 1, "对比3：第3天(T+2)盲目开盘买 → 第4天(T+3)收盘卖"),
        ("P4", "WASH_OPEN", "FIX", 2, 1, "对比4：T+1洗盘不破位 → 第3天(T+2)开盘买 → 第4天(T+3)卖"),
        ("P4", "WASH_DIP", "FIX", 2, 1, "对比5：T+1洗盘不破位 → 第3天(T+2)水下/5日线吸 → 第4天(T+3)卖"),
        ("P4", "WASH_DIP", "SW_H", 2, 2, "对比6：T+1洗盘不破位 → 第3天(T+2)水下/5日线吸 → SW2两日卖半"),
        ("P4", "WASH_DIP", "SW_H", 2, 3, "对比7：T+1洗盘不破位 → 第3天(T+2)水下/5日线吸 → SW3三日卖半"),
        ("P4", "WASH_DIP", "SW_H", 3, 2, "对比8：连洗2日不破位 → 第4天(T+3)水下/5日线吸 → SW2两日卖半"),
    ]
    lines.append(f"{'P4 买卖组合':<54} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23训练':>12} | {'24-26样本外':>12}")
    lines.append("-" * 144)
    for ln, em, xm, b, h, desc in p4_spotlight:
        st = combo_stats.get((ln, em, xm, b, h))
        if not st:
            continue
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        lines.append(
            f"{desc:<54} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
        )

    # ==================== 第四章：水上 0~+2% 买点真伪盲测 ====================
    lines.append("\n【四、水上(0%~+2%)高分买点 5 大对照与真实踏空率（2021~2026全6年）】")
    if tot_sig > 0:
        h0925 = int(funnel_counts.get("hit_0925", 0))
        hpb = int(funnel_counts.get("hit_pb", 0))
        m02 = int(funnel_counts.get("miss_0_2", 0))
        mgt2 = int(funnel_counts.get("miss_gt2", 0))
        mnk = int(funnel_counts.get("miss_nuke", 0))
        lines.append(
            f"  • 总信号 {tot_sig} 笔 | 09:25直入水下 {h0925}({h0925/tot_sig*100:.1f}%) + 盘中回踩入带 {hpb}({hpb/tot_sig*100:.1f}%) = 水下可接 {(h0925+hpb)/tot_sig*100:.1f}% | "
            f"水上0~2%踏空 {m02}({m02/tot_sig*100:.1f}%) | >+2%飞走 {mgt2}({mgt2/tot_sig*100:.1f}%) | <-3.5%核免死 {mnk}({mnk/tot_sig*100:.1f}%)"
        )
    w_rows = [
        summarize_water_tag("A1_DIP0925", "A1. 现行 09:25 水下直买基准 (-3.5/-2.5%~-1%)"),
        summarize_water_tag("A2_DIPFULL", "A2. 现行水下全口径 (09:25入带 + 回踩入带)"),
        summarize_water_tag("B1_ALLW02", "B1. 全员放宽水上 0.0%~+2.0% 开盘直买 (无门槛)"),
        summarize_water_tag("B2_CHASE23", "B2. 高开 +2.0%~+3.5% 追高直买 (反面教材)"),
        summarize_water_tag("W_P1", "  ├─ P1 首板 水上 0.0%~+2.0% 开盘直买"),
        summarize_water_tag("W_P4", "  ├─ P4 起势 水上 0.0%~+2.0% 开盘直买"),
        summarize_water_tag("W_P2", "  └─ P2 跳空 水上 0.0%~+2.0% 开盘直买"),
        summarize_water_tag("C1_ELITE82", "C1. 顶配(R0>=82+距压>=9%+净流>0) 水上0~+2%"),
        summarize_water_tag("C2_NOP1_82", "C2. 顶配仅P2/P4(剔P1+R0>=82+距压>=9%+SCR<=16)"),
        summarize_water_tag("E_TRUEBULL", "E.  现行「🐂真牛随时买」6重共振 (84分+倍量1.8x)"),
    ]
    lines.append(f"{'实验方案':<48} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23训练':>12} | {'24-26样本外':>12}")
    lines.append("-" * 140)
    for wr in w_rows:
        ma, mtr, moo = wr["all"], wr["tr"], wr["oo"]
        lines.append(
            f"{wr['label']:<48} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
        )

    s_hold = summarize_water_tag("D1_HOLD_NG", "顶配水上全天站稳不翻绿")["all"]
    s_trap = summarize_water_tag("D2_TRAP_G", "顶配水上盘中砸绿跳水")["all"]
    if s_hold["n"] + s_trap["n"] > 0:
        tot_d = s_hold["n"] + s_trap["n"]
        lines.append(
            f"  👉 顶配水上0~+2%真伪拆解(共{tot_d}笔): 全天站稳不翻绿 {s_hold['n']}笔({s_hold['n']/tot_d*100:.1f}%, 胜{s_hold['win_pct']:.1f}%/均{s_hold['avg_ret']:+.2f}%) "
            f"vs 盘中砸绿跳水 {s_trap['n']}笔({s_trap['n']/tot_d*100:.1f}%, 胜{s_trap['win_pct']:.1f}%/均{s_trap['avg_ret']:+.2f}%)"
        )

    lines.append("\n  ▶ 水上 0.0%~+2.0% 参数邻域平坦度矩阵 (行=R0下限, 列=距压下限)：")
    lines.append("  R0 \\ 距压 |    >=6.0%             |    >=8.0%             |    >=9.0%             |    >=10.0%            |    >=12.0%")
    lines.append("  " + "-" * 124)
    for r0_th in (75, 78, 80, 82, 85):
        cells = []
        for rd_th in (6, 8, 9, 10, 12):
            m = metrics_from_acc(grid_acc.get(f"{r0_th}|{rd_th}"))
            if m["n"] >= 15:
                cells.append(f"胜{m['win_pct']:4.1f}%/均{m['avg_ret']:+4.2f}%(n={m['n']})")
            else:
                cells.append(f"样本不足(n={m['n']})")
        lines.append(f"  R0>={r0_th:<4d} | " + " | ".join(f"{c:<21}" for c in cells))

    # ==================== 第五章 & 第六章：605011审计 & 5股复盘 ====================
    aud_by_code = {a["code"]: a for a in audits if isinstance(a, dict) and a.get("code")}
    qfq_vs_raw_diff = [a for a in aud_by_code.values() if (a["raw_prev1_zt"] != a["qfq_prev1_zt"]) or (a["raw_today_zt"] != a["qfq_today_zt"]) or (a["raw_board_cnt"] != a["qfq_board_cnt"])]
    multi_boards = sorted([a for a in aud_by_code.values() if a["raw_board_cnt"] >= 2], key=lambda x: (-x["raw_board_cnt"], x["code"]))
    u5_by_code = {t["code"]: t for t in user5_traces if isinstance(t, dict) and t.get("code")}

    lines.append("\n【五、605011 杭州热电等重点标的 & 全场连板股双轨不复权分币核验】")
    for fc in ("605011", "000572", "603616", "603439", "600821", "002010"):
        a = aud_by_code.get(fc)
        if a:
            lines.append(
                f"  • {a['code']} {a['name']:<6} ({a['date']}): 前2日={a['raw_prev2_c']:.2f} -> 昨收={a['raw_prev1_c']:.2f}(raw板={a['raw_prev1_zt']}/qfq板={a['qfq_prev1_zt']}) "
                f"-> 今收={a['raw_c']:.2f}(真实{a['raw_board_cnt']}板/qfq{a['qfq_board_cnt']}板) | P1纯首板={'✅通过' if a['p1_mask_today'] else '⛔拦截'} | R0={a['r0']:.1f} 距压=+{a['rd']:.1f}%"
            )
    lines.append(f"  • 今日全市场真实 2板及以上连板股共 {len(multi_boards)} 只（全部禁止串入明日P1池）；前复权与不复权判板差异股 {len(qfq_vs_raw_diff)} 只")
    if multi_boards:
        lines.append("    连板清单: " + ", ".join(f"{x['name']}({x['code']}·{x['raw_board_cnt']}板)" for x in multi_boards[:20]))

    lines.append("\n【六、专项复盘：近两周实战5股（12月1日至今逐日信号、节奏与最新体检）】")
    for uc, un in USER_5_STOCKS.items():
        tr = u5_by_code.get(uc)
        if not tr:
            lines.append(f"  • {uc} {un}: 未获取到近期K线")
            continue
        lines.append(
            f"  ▶ {uc} {un} | 最新({tr['last_date']}) 收:{tr['last_c']:.2f}({tr['last_pct']:+.2f}%) | "
            f"R0:{tr['last_r0']:.1f} | 距压:+{tr['last_rd']:.1f}% | SCR:{tr['last_scr']:.1f} | 近套:{tr['last_ov05']:.1f}% | 连板:{tr['last_board']}板"
        )
        for dl in tr.get("recent_days", []):
            lines.append(f"      {dl}")

    # ==================== 第七章：P4 深水低吸全空间 6 年满血穷举终审报告 ====================
    lines.append("\n" + "=" * 114)
    lines.append("【七、专项穷举终审（真·满血6年 2021~2026）：P4 选出后「水下 -4%~-9% 任意时刻接针 / 尾盘低吸」全矩阵】")
    lines.append("严格打假口径：绝不事后剔除当天封死跌停的接针单；双边扣0.20%真实摩擦；同比拆分 21-23(含22大熊市) vs 24-26(量化新周期)！")
    lines.append("=" * 114)

    b_sw3 = deep_base_stats.get("P4_SW3")
    b_fx5 = deep_base_stats.get("P4_FIX5")
    if b_sw3:
        m, mtr, moo = b_sw3["all"], b_sw3["tr"], b_sw3["oo"]
        lines.append(
            f"  📌 现行基准[P4次日 -3.5%~-1.0% 低吸 → SW3卖半]: n={m['n']} | 胜率{m['win_pct']:.1f}%(W95:{m['wilson95']:.1f}%) | "
            f"均益{m['avg_ret']:+.2f}% | 日均{m['daily_eff']:+.2f}% | PF={m['pf']:.2f} | 重伤<-8%:{m['heavy_loss_pct']:.1f}% | 大肉>=5%:{m['big_win_pct']:.1f}% | "
            f"21-23:{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%(n={mtr['n']}) | 24-26:{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%(n={moo['n']})"
        )
    if b_fx5:
        m, mtr, moo = b_fx5["all"], b_fx5["tr"], b_fx5["oo"]
        lines.append(
            f"  📌 对照基准[P4次日 -3.5%~-1.0% 低吸 → 纯持5日卖]: n={m['n']} | 胜率{m['win_pct']:.1f}%(W95:{m['wilson95']:.1f}%) | "
            f"均益{m['avg_ret']:+.2f}% | 日均{m['daily_eff']:+.2f}% | PF={m['pf']:.2f} | 重伤<-8%:{m['heavy_loss_pct']:.1f}% | 大肉>=5%:{m['big_win_pct']:.1f}% | "
            f"21-23:{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%(n={mtr['n']}) | 24-26:{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%(n={moo['n']})"
        )

    top15_deep = rank_deep_candidates(None, 15)
    lines.append("\n  ▶ 7.1 P4 深水低吸 6 年全空间穷举 Top 15 冠军榜（W∈{1,3,5,8} × D∈{-4..-9%} × 触价/尾盘 × 4卖法 × h∈{1,2,3,5,7,10}）")
    lines.append(f"  {'排':>2} | {'窗口':<5} | {'深水':<4} | {'买法':<10} | {'卖法×持股':<14} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均':>6} | {'PF':>5} | {'重伤<-8%':>7} | {'大肉>=5%':>7} | {'21-23熊震':>11} | {'24-26样本外':>11} | {'年正/FDR':>10}")
    lines.append("  " + "-" * 156)
    for rk, st in enumerate(top15_deep, 1):
        w, d, trig, xm, h = st["dk"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"{st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "<.001"
        d_str = f"-{d}%"
        lines.append(
            f"  {rk:>2d} | T+1~{w:<1d} | {d_str:<4} | {trig_cn[trig][:6]:<10} | {xm:<7}×h={h:<2d} | "
            f"{ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | {ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+5.2f}% | "
            f"{ma['pf']:>5.2f} | {ma['heavy_loss_pct']:>6.1f}% | {ma['big_win_pct']:>6.1f}% | "
            f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {st['pos_years']}/{st['valid_years']} {fdr_s}"
        )

    for trig_k, xm_k, title_m in (
        ("TOUCH", "FIX_RAW", "7.2A 【盘中任意时刻触价接针 (W5=T+1~T+5内首次) × 纯持h日无止损】—— 6年纯弹性验证"),
        ("TOUCH", "DEEP_SW", "7.2B 【盘中任意时刻触价接针 (W5=T+1~T+5内首次) × 深水宽幅SW(+5%卖半/-8%核)】—— 6年实战风控版"),
        ("TOUCH", "SW_H",    "7.2C 【盘中任意时刻触价接针 (W5=T+1~T+5内首次) × 现行SW卖半(-3%砍)】—— 检验窄止损是否被震出局"),
        ("CLOSE", "FIX_RAW", "7.2D 【尾盘14:50确认收于水下且未封跌停 (W5) × 纯持h日无止损】—— 正面对决“盘中任意时间接飞刀”"),
        ("CLOSE", "DEEP_SW", "7.2E 【尾盘14:50确认收于水下且未封跌停 (W5) × 深水宽幅SW(+5%卖半/-8%核)】—— 6年尾盘反包实战版"),
    ):
        lines.append(f"\n  ▶ {title_m}")
        lines.append("  深水 \\ 持股h |       h=1日          |       h=2日          |       h=3日          |       h=5日          |       h=7日          |       h=10日")
        lines.append("  " + "-" * 144)
        for d in (4, 5, 6, 7, 8, 9):
            cells = []
            for h in (1, 2, 3, 5, 7, 10):
                st = deep_main_stats.get((5, d, trig_k, xm_k, h))
                if st and st["all"]["n"] >= 10:
                    m = st["all"]
                    cells.append(f"{m['win_pct']:4.1f}%/{m['avg_ret']:+5.2f}%(n={m['n']})")
                else:
                    n0 = st["all"]["n"] if st else 0
                    cells.append(f"少(n={n0})")
            lines.append(f"  水下 <= -{d}%  | " + " | ".join(f"{c:<20}" for c in cells))

    lines.append("\n  ▶ 7.3 潜伏窗口对比：选出后几天内砸到深水(-5%/-6%/-7%)有效？（盘中触价 TOUCH & 尾盘确认 CLOSE · 持5日）")
    lines.append(f"  {'窗口 × 深度 × 买法/卖法':<38} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均':>6} | {'PF':>5} | {'重伤<-8%':>7} | {'21-23熊震':>12} | {'24-26样本外':>12}")
    lines.append("  " + "-" * 134)
    for d in (5, 6, 7):
        for w in (1, 3, 5, 8):
            for trig_k, xm in (("TOUCH", "FIX_RAW"), ("TOUCH", "DEEP_SW"), ("CLOSE", "DEEP_SW")):
                st = deep_main_stats.get((w, d, trig_k, xm, 5))
                if not st or st["all"]["n"] < 5:
                    continue
                ma, mtr, moo = st["all"], st["tr"], st["oo"]
                lbl = f"W{w}(T+1~{w}) <=-{d}% [{trig_k[:3]}/{xm}]"
                lines.append(
                    f"  {lbl:<38} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                    f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+5.2f}% | {ma['pf']:>5.2f} | "
                    f"{ma['heavy_loss_pct']:>6.1f}% | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | "
                    f"{moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
                )

    lines.append("\n  ▶ 7.4 前置排雷分层 & 封跌停飞刀拆解（W5 窗口 · 盘中触价 TOUCH · 持5日 FIX_RAW）")
    lines.append(f"  {'分层条件':<42} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'PF':>5} | {'重伤<-8%':>7} | {'21-23熊震':>12} | {'24-26样本外':>12}")
    lines.append("  " + "-" * 124)
    flt_labels = [
        ("NO_FLY",     "前置1: 触发前未曾涨停/飞走>=8%(纯洗盘)"),
        ("NO_GAPNUKE", "前置2: 剔除开盘核(Open>-5%, 盘中急杀接针)"),
        ("OPEN_NUKE",  "反面3: 开盘直接核按钮(Open<=-5%, 接核弹)"),
        ("SPACE6",     "前置4: 满足现行距压>=6.0%双空间硬闸"),
        ("CLOSE_DT",   "诊断A: 接针当日收盘封死跌停(事后归因)"),
        ("NON_DT",     "诊断B: 接针当日未封死跌停(事后归因)"),
    ]
    for d in (5, 6):
        st_all = deep_main_stats.get((5, d, "TOUCH", "FIX_RAW", 5))
        if st_all and st_all["all"]["n"] >= 5:
            ma, mtr, moo = st_all["all"], st_all["tr"], st_all["oo"]
            lines.append(
                f"  [水下<=-{d}% 无过滤全样本 · 纯持5日]          | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                f"{ma['avg_ret']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['heavy_loss_pct']:>6.1f}% | "
                f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
            )
        for fk_code, flbl in flt_labels:
            st_f = deep_flt_stats.get((fk_code, 5, d, "TOUCH", "FIX_RAW", 5))
            if not st_f or st_f["all"]["n"] < 5:
                continue
            ma, mtr, moo = st_f["all"], st_f["tr"], st_f["oo"]
            lines.append(
                f"    ├─ -{d}% {flbl:<33} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                f"{ma['avg_ret']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['heavy_loss_pct']:>6.1f}% | "
                f"{mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
            )

    lines.append("\n  ▶ 7.5 补充对照：相对 P4 信号日收盘(T0)累计回撤跌破 -5%/-6%/-8%/-10% 低吸（W5=T+1~T+5内首次）")
    lines.append(f"  {'累计回撤档位 × 卖法 × 持股':<36} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均':>6} | {'PF':>5} | {'重伤<-8%':>7} | {'21-23熊震':>12} | {'24-26样本外':>12}")
    lines.append("  " + "-" * 126)
    for cd in (5, 6, 8, 10):
        for xm in ("FIX_RAW", "DEEP_SW"):
            for h in (3, 5, 7):
                st_c = deep_cum_stats.get((5, cd, xm, h))
                if not st_c or st_c["all"]["n"] < 10:
                    continue
                ma, mtr, moo = st_c["all"], st_c["tr"], st_c["oo"]
                lbl = f"距T0累跌<=-{cd}% · {xm} · h={h}日"
                lines.append(
                    f"  {lbl:<36} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
                    f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+5.2f}% | {ma['pf']:>5.2f} | "
                    f"{ma['heavy_loss_pct']:>6.1f}% | {mtr['win_pct']:>4.1f}%/{mtr['avg_ret']:>+5.2f}%(n={mtr['n']}) | "
                    f"{moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
                )

    lines.append("\n  ▶ 7.6 完整 6 年逐年牛熊拆解（2021 / 2022大熊 / 2023阴跌 / 2024反转 / 2025 / 2026）：")
    yr_watch_items = [
        ("现行基准 P4 次日浅水 → SW3", b_sw3),
        ("W5 水下<=-5% 盘中触价 × 纯持5日", deep_main_stats.get((5, 5, "TOUCH", "FIX_RAW", 5))),
        ("W5 水下<=-6% 盘中触价 × 纯持5日", deep_main_stats.get((5, 6, "TOUCH", "FIX_RAW", 5))),
        ("W5 水下<=-6% 盘中触价 × 深水SW5", deep_main_stats.get((5, 6, "TOUCH", "DEEP_SW", 5))),
        ("W3 水下<=-6% 尾盘未跌停 × 宽SW7", deep_main_stats.get((3, 6, "CLOSE", "DEEP_SW", 7))),
        ("W5 水下<=-6% 尾盘未跌停 × 纯持5日", deep_main_stats.get((5, 6, "CLOSE", "FIX_RAW", 5))),
        ("W5 距T0累跌<=-10% × 纯持5日", deep_cum_stats.get((5, 10, "FIX_RAW", 5))),
    ]
    for lbl_y, st_y in yr_watch_items:
        if not st_y:
            continue
        yr_segs = []
        for yr_k in ("2021", "2022", "2023", "2024", "2025", "2026"):
            ym_m = st_y["by_year"].get(yr_k)
            if ym_m and ym_m["n"] > 0:
                yr_segs.append(f"{yr_k}:胜{ym_m['win_pct']:.0f}%/均{ym_m['avg_ret']:+.2f}%(n={ym_m['n']})")
            else:
                yr_segs.append(f"{yr_k}:n=0")
        lines.append(f"  • {lbl_y:<30}: " + " | ".join(yr_segs))

    if p4_deep_samples:
        s_sorted = sorted(p4_deep_samples, key=lambda x: x.get("ret_fix5", 0.0), reverse=True)
        show_wins = s_sorted[:5]
        show_loss = list(reversed(s_sorted[-5:]))
        lines.append("\n  ▶ 7.7 真实抽样案例对照（W5 水下<=-6% 盘中接针 · 同步展示反包大肉与接飞刀大面）：")
        lines.append("    [反包盈利样本]")
        for sp in show_wins:
            lines.append(
                f"      ✅ {sp['code']} {sp['name']:<5} | P4信号:{sp['sig_date']} -> T+{sp['step']}({sp['buy_date']})接-6% (开{sp['open_pct']:+.1f}%/封跌停:{sp['close_dt']}) "
                f"| R0={sp['r0']:.0f} 距压+{sp['rd']:.1f}% | 纯持5日:{sp['ret_fix5']:+.2f}% / 深水SW5:{sp['ret_dsw5']:+.2f}%"
            )
        lines.append("    [接飞刀亏损样本]")
        for sp in show_loss:
            lines.append(
                f"      ❌ {sp['code']} {sp['name']:<5} | P4信号:{sp['sig_date']} -> T+{sp['step']}({sp['buy_date']})接-6% (开{sp['open_pct']:+.1f}%/封跌停:{sp['close_dt']}) "
                f"| R0={sp['r0']:.0f} 距压+{sp['rd']:.1f}% | 纯持5日:{sp['ret_fix5']:+.2f}% / 深水SW5:{sp['ret_dsw5']:+.2f}%"
            )

    lines.append("=" * 114)
    report_text = "\n".join(lines) + "\n"

    # ==================== 生成精简版 Release 摘要 ====================
    sum_lines = []
    sum_lines.append("# V46.6 真·满血6年(2021~2026)全主板三剑 + P4深水穷举战报摘要")
    sum_lines.append("")
    sum_lines.append(f"- **生成时间**：{now_str} | **合并分片**：{shard_cnt} 片 | **覆盖主板**：{stock_cnt} 只 | **总信号**：{tot_sig} 笔（P1:{p1_sig_cnt} / P2:{p2_sig_cnt} / P4:{p4_sig_cnt}）")
    sum_lines.append(f"- **6年完整度体检**：上证 `{idx_min}~{idx_max}`（{idx_days}日）· 中证1000 `{peer_days}`日 ｜ 个股均长 `{avg_bars:.0f}` 根 ｜ 满6年老股 `{full6y_stocks}/{stock_cnt}`（`{full6y_pct:.1f}%`）")
    sum_lines.append(f"- **逐年三剑信号**：{yr_line_str}")
    sum_lines.append("")
    sum_lines.append("## 一、P4 深水低吸（-4% ~ -9%）6年穿越牛熊终审结论")
    if b_sw3:
        m, mtr, moo = b_sw3["all"], b_sw3["tr"], b_sw3["oo"]
        sum_lines.append(
            f"- **现行 P4 基准（次日 -3.5%~-1.0% → SW3）**：`n={m['n']}` | 胜率 **{m['win_pct']:.1f}%** (W95:{m['wilson95']:.1f}%) | 均益 **{m['avg_ret']:+.2f}%** | PF `{m['pf']:.2f}` | 重伤<-8% `{m['heavy_loss_pct']:.1f}%` | 21-23 `{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%` | 24-26 `{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%`"
        )
    sum_lines.append("")
    sum_lines.append("### P4 深水低吸 6 年 Top 8 组合")
    sum_lines.append("| 排 | 窗口 | 深水 | 买法 | 卖法×持股 | 笔数 | 胜率/W95 | 均益 | PF | 重伤<-8% | 21-23熊震 | 24-26样本外 | 年正/FDR |")
    sum_lines.append("|---:|:---:|:---:|:---:|:---:|---:|:---:|---:|---:|---:|:---:|:---:|:---:|")
    for rk, st in enumerate(top15_deep[:8], 1):
        w, d, trig, xm, h = st["dk"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"{st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "<.001"
        sum_lines.append(
            f"| {rk} | T+1~{w} | -{d}% | {trig_cn[trig][:6]} | {xm}×h={h} | {ma['n']} | {ma['win_pct']:.1f}%/{ma['wilson95']:.1f}% | {ma['avg_ret']:+.2f}% | {ma['pf']:.2f} | {ma['heavy_loss_pct']:.1f}% | {mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}% | {moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}% | {st['pos_years']}/{st['valid_years']} {fdr_s} |"
        )
    sum_lines.append("")
    sum_lines.append("### 盘中任意触价 vs 尾盘确认未跌停（W5 · 持5日 · 6年全样本）")
    for d in (5, 6, 7):
        st_t = deep_main_stats.get((5, d, "TOUCH", "FIX_RAW", 5))
        st_td = deep_main_stats.get((5, d, "TOUCH", "DEEP_SW", 5))
        st_c = deep_main_stats.get((5, d, "CLOSE", "FIX_RAW", 5))
        seg = []
        if st_t and st_t["all"]["n"] >= 5:
            m = st_t["all"]
            seg.append(f"盘中触价纯持5日: 胜{m['win_pct']:.1f}%/均{m['avg_ret']:+.2f}%/重伤{m['heavy_loss_pct']:.1f}%(n={m['n']})")
        if st_td and st_td["all"]["n"] >= 5:
            m = st_td["all"]
            seg.append(f"盘中触价深水SW5: 胜{m['win_pct']:.1f}%/均{m['avg_ret']:+.2f}%/重伤{m['heavy_loss_pct']:.1f}%")
        if st_c and st_c["all"]["n"] >= 5:
            m = st_c["all"]
            seg.append(f"尾盘未跌停纯持5日: 胜{m['win_pct']:.1f}%/均{m['avg_ret']:+.2f}%/重伤{m['heavy_loss_pct']:.1f}%(n={m['n']})")
        if seg:
            sum_lines.append(f"- **水下 <= -{d}%**：" + " ｜ ".join(seg))

    sum_lines.append("")
    sum_lines.append("## 二、三主战线 6 年全空间笛卡尔积 Top 6 冠军")
    for rk, st in enumerate(top18_all[:6], 1):
        ln, em, xm, b, h = st["ck"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        sum_lines.append(
            f"{rk}. **{ln}** {fmt_b_desc(b)} → 持{h}日 [{em_cn[em]}×{xm}]：`n={ma['n']}` | 胜率 **{ma['win_pct']:.1f}%** | 均益 **{ma['avg_ret']:+.2f}%** | PF `{ma['pf']:.2f}` | 21-23 `{mtr['win_pct']:.1f}%/{mtr['avg_ret']:+.2f}%` | 24-26 `{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%`"
        )
    sum_lines.append("")
    sum_lines.append("> 完整 8 章 6 年牛熊明细请下载下方附件 `backtest_t1_6y_report.txt`。")
    summary_text = "\n".join(sum_lines) + "\n"

    print(report_text, flush=True)

    _, wf_rel_files, wf_sum_files = inspect_workflow_paths()

    report_targets = list(BASE_REPORT_OUTPUTS)
    for rf in wf_rel_files:
        if rf and rf not in report_targets and ".." not in rf and not rf.startswith(".github/") and "summary" not in rf.lower():
            report_targets.append(rf)
    if out_override and out_override not in report_targets:
        report_targets.append(out_override)

    summary_targets = list(BASE_SUMMARY_OUTPUTS)
    for sf in wf_sum_files:
        if sf and sf not in summary_targets and ".." not in sf and not sf.startswith(".github/"):
            summary_targets.append(sf)

    def _atomic_write_many(paths, content):
        for rp in paths:
            d_dir = os.path.dirname(rp)
            if d_dir:
                os.makedirs(d_dir, exist_ok=True)
            tmp_p = rp + ".tmp"
            with open(tmp_p, "w", encoding="utf-8") as f:
                f.write(content)
            os.replace(tmp_p, rp)

    _atomic_write_many(report_targets, report_text)
    _atomic_write_many(summary_targets, summary_text)
    print(f"✅ 完整6年战报已零依赖原子落盘 ({len(report_targets)}处): {', '.join(report_targets)}", flush=True)
    print(f"✅ 发行摘要已零依赖原子落盘 ({len(summary_targets)}处): {', '.join(summary_targets)}", flush=True)


def run_pure_merge(cli_cfg):
    t0 = time.time()
    skip_names = {
        "strategy_rules.json", "stock_pool.json", "holdings.json", "trade_ledger.json",
        "holdings_journal.json", "forward_5d_watch.json", "laowang_history.json",
        "data.json", "charts.json", "package.json",
    }
    root_scan = cli_cfg.get("in_dir") or "."
    found_files = []
    seen_real = set()
    for root, dirs, files in os.walk(root_scan):
        dirs[:] = [d for d in dirs if d not in (".git", "__pycache__", "node_modules")]
        for fn in files:
            if not fn.endswith(".json") or fn in skip_names:
                continue
            full_p = os.path.join(root, fn)
            rp = os.path.realpath(full_p)
            if rp in seen_real:
                continue
            try:
                with open(full_p, "r", encoding="utf-8", errors="ignore") as f:
                    head = f.read(240)
                if SHARD_MAGIC in head:
                    seen_real.add(rp)
                    found_files.append(full_p)
            except Exception:
                continue

    found_files.sort()
    print(f"🔗 [Pure-Stdlib Merge V7] 发现 {len(found_files)} 个满血6年三剑充分统计量分片 JSON！", flush=True)

    cartesian_acc, water_acc, grid_acc, p4_deep_acc = {}, {}, {}, {}
    p4_deep_samples = []
    funnel_counts = {"tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}
    coverage_stats = {
        "bars_cnt": 0, "bars_sum": 0, "full6y_stocks": 0,
        "yr_p1_sig": {}, "yr_p2_sig": {}, "yr_p4_sig": {},
        "idx_min": "", "idx_max": "", "idx_days": 0, "peer_days": 0,
    }
    audits, user5_traces = [], []
    seen_codes = set()
    seen_shards = set()
    used_files = 0

    for fp in found_files:
        try:
            with open(fp, "r", encoding="utf-8") as f:
                payload = json.load(f)
            if not isinstance(payload, dict) or payload.get("magic") != SHARD_MAGIC:
                continue
            s_id = payload.get("shard_idx")
            if s_id is not None and s_id in seen_shards:
                continue
            if s_id is not None:
                seen_shards.add(s_id)
            used_files += 1
            for c_s in payload.get("evaluated_codes", []):
                seen_codes.add(c_s)
            acc_merge_into(cartesian_acc, payload.get("cartesian_acc"))
            acc_merge_into(water_acc, payload.get("water_acc"))
            acc_merge_into(grid_acc, payload.get("grid_acc"))
            acc_merge_into(p4_deep_acc, payload.get("p4_deep_acc"))
            p4_deep_samples.extend(payload.get("p4_deep_samples", []))
            fc = payload.get("funnel_counts") or {}
            for fk in funnel_counts:
                funnel_counts[fk] += int(fc.get(fk, 0))
            cov = payload.get("coverage_stats") or {}
            coverage_stats["bars_cnt"] += int(cov.get("bars_cnt", 0))
            coverage_stats["bars_sum"] += int(cov.get("bars_sum", 0))
            coverage_stats["full6y_stocks"] += int(cov.get("full6y_stocks", 0))
            for ykey in ("yr_p1_sig", "yr_p2_sig", "yr_p4_sig"):
                for yk, yv in (cov.get(ykey) or {}).items():
                    coverage_stats[ykey][yk] = int(coverage_stats[ykey].get(yk, 0)) + int(yv)
            if int(cov.get("idx_days", 0)) > coverage_stats["idx_days"]:
                coverage_stats["idx_days"] = int(cov.get("idx_days", 0))
                coverage_stats["idx_min"] = str(cov.get("idx_min", ""))
                coverage_stats["idx_max"] = str(cov.get("idx_max", ""))
            if int(cov.get("peer_days", 0)) > coverage_stats["peer_days"]:
                coverage_stats["peer_days"] = int(cov.get("peer_days", 0))
            audits.extend(payload.get("audits", []))
            user5_traces.extend(payload.get("user5_traces", []))
        except Exception as e:
            print(f"⚠️ 分片读取跳过 {fp}: {e}", flush=True)

    if used_files == 0 or not seen_codes:
        print("⚠️ 未检测到上游 V7 满血6年分片产物，启动单机直跑模式（600主板分层抽样）...", flush=True)
        run_shard_or_standalone({
            "is_merge": False, "shard_idx": None, "total_shards": None,
            "workers": cli_cfg.get("workers", 24), "max_stocks": cli_cfg.get("max_stocks", 0),
            "out_file": cli_cfg.get("out_file"),
        })
        return

    render_final_report(
        cartesian_acc=cartesian_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        p4_deep_acc=p4_deep_acc,
        p4_deep_samples=p4_deep_samples,
        funnel_counts=funnel_counts,
        coverage_stats=coverage_stats,
        audits=audits,
        user5_traces=user5_traces,
        stock_cnt=len(seen_codes),
        shard_cnt=used_files,
        elapsed=time.time() - t0,
        out_override=cli_cfg.get("out_file"),
    )


def patch_v98_for_full6y(v98):
    """运行期热解锁 core_v98 全6年逐日筹码(calc_chip_metrics) + 全6年逐日近压(_ov_st_k=15)，不动线上源码文件"""
    import numpy as np

    def full6y_calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=2000, bins=240):
        n = len(C)
        start = max(0, n - max(lookback, 220))
        lo = max(0.01, float(np.min(L[start:])) * 0.995)
        hi = float(np.max(H[start:])) * 1.005
        if hi <= lo + 1e-6:
            return (
                np.full(n, 50.0, dtype=float),
                np.full(n, 30.0, dtype=float),
                np.full(n, np.nan, dtype=float),
                np.full(n, 30.0, dtype=float),
            )
        # 对数等比网格：即使 6 年跨越 10 倍大牛股，任意价位均保持 ~1% 高分辨率筹码精度
        use_bins = max(int(bins), 240)
        grid = np.geomspace(lo, hi, use_bins) if (hi / lo > 2.2) else np.linspace(lo, hi, use_bins)
        chips = np.zeros(use_bins, dtype=float)
        winners = np.full(n, 50.0, dtype=float)
        scr = np.full(n, 30.0, dtype=float)
        peak_up = np.full(n, np.nan, dtype=float)
        bot_support = np.full(n, 30.0, dtype=float)
        fallback_t = V / max(cap, 1.0)
        if turn_hist is not None:
            raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
        else:
            raw_t = fallback_t
        t_arr = np.clip(raw_t, 0.001, 0.95)
        m_len = n - start
        L_s, H_s, C_s, O_s, t_s = L[start:], H[start:], C[start:], O[start:], t_arr[start:]
        flat_bar = (H_s <= L_s + 1e-6)
        mid_s = (O_s + H_s + L_s + C_s) * 0.25
        G_row = grid[None, :]
        in_rng = (G_row >= L_s[:, None]) & (G_row <= H_s[:, None]) & (~flat_bar[:, None])
        denom_l = np.maximum(mid_s - L_s, 1e-6)[:, None]
        denom_r = np.maximum(H_s - mid_s, 1e-6)[:, None]
        w_mat = np.where(G_row <= mid_s[:, None], (G_row - L_s[:, None]) / denom_l, (H_s[:, None] - G_row) / denom_r)
        w_mat = np.where(in_rng, np.maximum(w_mat, 0.1), 0.0)
        w_sum = w_mat.sum(axis=1, keepdims=True)
        has_mask = (w_sum[:, 0] > 0.0)
        inj_mat = np.divide(w_mat * t_s[:, None], np.where(w_sum > 0.0, w_sum, 1.0))
        no_mask_idx = np.where(~has_mask)[0]
        if len(no_mask_idx):
            ref_pts = np.where(flat_bar[no_mask_idx], C_s[no_mask_idx], mid_s[no_mask_idx])
            pt_bins = np.clip(np.searchsorted(grid, ref_pts), 0, use_bins - 1)
            inj_mat[no_mask_idx, pt_bins] = t_s[no_mask_idx]

        idx_ci_arr = np.searchsorted(grid, C_s, side="right")
        idx_up_arr = np.searchsorted(grid, C_s * 1.015, side="right")
        idx_bot_arr = np.searchsorted(grid, C_s * 0.85, side="left")

        # 关键解锁：从第 60 根起逐日输出完整 6 年因果筹码（原版仅输出最后 80 根）
        tail_st = max(0, 60 - start)
        for k_rel in range(m_len):
            chips *= (1.0 - t_s[k_rel])
            chips += inj_mat[k_rel]
            if k_rel >= tail_st:
                i = start + k_rel
                tot = float(chips.sum())
                if tot > 0.0:
                    cs_chips = np.cumsum(chips)
                    inv_tot = 1.0 / tot
                    idx_ci = int(idx_ci_arr[k_rel])
                    winners[i] = (cs_chips[idx_ci - 1] if idx_ci > 0 else 0.0) * inv_tot * 100.0
                    c15 = grid[min(int(np.searchsorted(cs_chips, 0.15 * tot)), use_bins - 1)]
                    c85 = grid[min(int(np.searchsorted(cs_chips, 0.85 * tot)), use_bins - 1)]
                    scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
                    idx_up = int(idx_up_arr[k_rel])
                    if idx_up < use_bins:
                        up_sum = tot - (cs_chips[idx_up - 1] if idx_up > 0 else 0.0)
                        if up_sum * inv_tot >= 0.10:
                            peak_up[i] = grid[idx_up + int(np.argmax(chips[idx_up:]))]
                    idx_bot_lo = int(idx_bot_arr[k_rel])
                    bot_hi_sum = cs_chips[idx_up - 1] if idx_up > 0 else 0.0
                    bot_lo_sum = cs_chips[idx_bot_lo - 1] if idx_bot_lo > 0 else 0.0
                    bot_support[i] = max(0.0, bot_hi_sum - bot_lo_sum) * inv_tot * 100.0
        return winners, scr, peak_up, bot_support

    v98.calc_chip_metrics = full6y_calc_chip_metrics

    # 热解锁 compute_v10_series 内部 `_ov_st_k = max(15, n - 100)` -> `_ov_st_k = 15`，释放全 6 年 ov05_fast/ov60_fast/sup60_fast！
    ov_unlocked = False
    try:
        src = inspect.getsource(v98.compute_v10_series)
        patched_src = re.sub(r"_ov_st_k\s*=\s*max\(\s*15\s*,\s*n\s*-\s*100\s*\)", "_ov_st_k = 15", src)
        if patched_src != src:
            exec(compile(patched_src, "<v98_compute_v10_full6y>", "exec"), v98.__dict__)
            ov_unlocked = True
    except Exception as e:
        print(f"⚠️ compute_v10_series 热解锁告警: {e}", flush=True)
    print(f"🔓 core_v98 全6年引擎热解锁状态: full6y_chip=True | full6y_ov05={ov_unlocked}", flush=True)
    return ov_unlocked


def run_shard_or_standalone(cli_cfg):
    _ensure_scientific_deps()
    from datetime import datetime
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import numpy as np
    import pandas as pd
    import requests
    from requests.adapters import HTTPAdapter
    import core_v98 as v98

    t0 = time.time()
    shard_idx = cli_cfg.get("shard_idx")
    total_shards = cli_cfg.get("total_shards")
    workers = int(cli_cfg.get("workers") or 24)
    max_stocks = int(cli_cfg.get("max_stocks") or 0)
    out_file = cli_cfg.get("out_file")

    # 1) 热解锁 core_v98 全6年逐日筹码与近压计算
    patch_v98_for_full6y(v98)

    # 2) 满血 6 年腾讯 4 段重叠拼接器（1:1 严格对齐 core_v98.fetch_qq_kline 列名与 est_amt 公式！）
    tls = threading.local()

    def get_http_session():
        sess = getattr(tls, "sess", None)
        if sess is None:
            sess = requests.Session()
            adapter = HTTPAdapter(pool_connections=48, pool_maxsize=48, max_retries=0)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
            sess.headers.update({
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                "Accept": "*/*",
                "Connection": "keep-alive",
            })
            tls.sess = sess
        return sess

    def fetch_qq_chunk_raw(symbol: str, start_d: str, end_d: str, qfq: bool):
        fq_str = "qfq" if qfq else ""
        param = f"{symbol},day,{start_d},{end_d},640,{fq_str}"
        sess = get_http_session()
        for attempt in range(2):
            url = QQ_ENDPOINTS[attempt % len(QQ_ENDPOINTS)]
            try:
                resp = sess.get(url, params={"param": param}, timeout=(3.0, 6.0))
                if resp.status_code != 200:
                    continue
                js = resp.json()
                d_obj = (js.get("data") or {}).get(symbol)
                if not isinstance(d_obj, dict):
                    return []
                rows = d_obj.get("qfqday") if qfq else None
                if not rows:
                    rows = d_obj.get("day") or []
                return rows if isinstance(rows, list) else []
            except Exception:
                if attempt == 0:
                    time.sleep(0.15)
                continue
        return []

    orig_fetch_qq = v98.fetch_qq_kline

    def fetch_qq_full6y_df(symbol: str, days: int = 1900, qfq: bool = True):
        """1:1 严格对齐 core_v98.fetch_qq_kline 口径的满血 6 年（2019-06 ~ 2026-12）分段拉取器"""
        if days <= 550:
            return orig_fetch_qq(symbol, days=days, qfq=qfq)

        chunks_rows = []
        for s_dt, e_dt in QQ_CHUNKS_6Y:
            rows = fetch_qq_chunk_raw(symbol, s_dt, e_dt, qfq=qfq)
            if not rows:
                if chunks_rows:
                    break
                continue
            chunks_rows.append(rows)
            try:
                first_d = str(rows[0][0])[:10]
                if len(first_d) == 10:
                    d_first = datetime.strptime(first_d, "%Y-%m-%d")
                    d_start = datetime.strptime(s_dt, "%Y-%m-%d")
                    if (d_first - d_start).days > 50:
                        break
            except Exception:
                pass

        merged_rows = merge_qq_chunks_rows(chunks_rows, is_qfq=qfq)
        if not merged_rows:
            return pd.DataFrame()
        if days > 0 and len(merged_rows) > days:
            merged_rows = merged_rows[-days:]

        # 与 core_v98.fetch_qq_kline 逐字节对齐：est_amt = ((o + h + l + c) / 4.0) * v * 100.0, turn_hist = np.nan
        data = [
            (r[0], r[1], r[3], r[4], r[2], r[5], ((r[1] + r[3] + r[4] + r[2]) * 0.25) * r[5] * 100.0, np.nan)
            for r in merged_rows
        ]
        return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])

    # 热接管 core_v98.fetch_qq_kline，使上证指数(idx_map)与三大基准(sh000300/sh000905/sh000852)同步拉满 6 年！
    v98.fetch_qq_kline = fetch_qq_full6y_df

    v98.probe_em_once()
    all_syms = v98.gen_mainboard_symbols()
    quotes = v98.fetch_qt_batch(all_syms, allow_pre_open=True)
    sh_q = v98.fetch_qt_batch(["sh000001"], allow_pre_open=True).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_q, days=1900)
    v98.preload_peer_benchmarks(days=1900)

    idx_dates = sorted(str(k)[:10] for k in (idx_map or {}).keys())
    idx_min = idx_dates[0] if idx_dates else ""
    idx_max = idx_dates[-1] if idx_dates else ""
    idx_days = len(idx_dates)
    _, p1000_map = v98.get_peer_benchmark(50.0, days=1900)
    peer_days = len(p1000_map or {})
    print(f"📅 基准满血加载完成: 上证 {idx_min}~{idx_max}({idx_days}日) | 中证1000({peer_days}日)", flush=True)

    valid_quotes = []
    for _sym, q in quotes.items():
        nm = str(q.get("name") or "").upper()
        code = str(q.get("code") or "").strip()
        if not (code.startswith(("600", "601", "603", "605", "000", "001", "002", "003")) and len(code) == 6):
            continue
        if "ST" in nm or nm.startswith("S") or "退" in nm or q.get("close", 0) <= 0:
            continue
        valid_quotes.append(q)
    valid_quotes.sort(key=lambda x: str(x["code"]))

    if shard_idx is not None and total_shards and total_shards > 1:
        eff_idx = (shard_idx - 1) if shard_idx >= total_shards else shard_idx
        eval_quotes = [q for idx_q, q in enumerate(valid_quotes) if (idx_q % total_shards) == eff_idx]
        if max_stocks > 0 and len(eval_quotes) > max_stocks:
            eval_quotes = eval_quotes[:max_stocks]
        print(
            f"⚡ [分片 {shard_idx}/{total_shards} · workers={workers}] 分配主板 {len(eval_quotes)} / {len(valid_quotes)} 只"
            f"{f' (max_stocks={max_stocks}联调)' if max_stocks > 0 else ''}，开始真·满血6年三剑穷举...",
            flush=True,
        )
    else:
        max_sample = max_stocks if max_stocks > 0 else int(os.environ.get("BT_SAMPLE_N", "600"))
        must_codes = set(AUDIT_FOCUS_STOCKS.keys())
        for q in valid_quotes:
            zt_p = float(q.get("zt_price") or 0.0)
            cl_p = float(q.get("close") or 0.0)
            hi_p = float(q.get("high") or 0.0)
            if zt_p > 0 and cl_p >= zt_p - 1e-4 and abs(cl_p - hi_p) < 1e-4:
                must_codes.add(q["code"])
        must_list = [q for q in valid_quotes if q["code"] in must_codes]
        rem_list = [q for q in valid_quotes if q["code"] not in must_codes]
        if len(must_list) + len(rem_list) > max_sample and rem_list:
            need_rem = max(50, max_sample - len(must_list))
            step = max(1, len(rem_list) // need_rem)
            eval_quotes = (must_list + rem_list[::step][:need_rem])[:max_sample]
        else:
            eval_quotes = valid_quotes[:max_sample] if max_sample > 0 else valid_quotes
        print(f"⚡ [单机模式 · workers={workers}] 扫描主板样本 {len(eval_quotes)} 只，开始真·满血6年三剑穷举...", flush=True)

    p1_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P1_ZT_LOW") or {})
    p2_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P2_GAP_K3") or {})
    p4_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P4_QUAD_K3") or {})
    line_bands = {
        "P1": (float(p1_cfg.get("buy_lo_pct", -2.5)), float(p1_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4}),
        "P2": (float(p2_cfg.get("buy_lo_pct", -3.5)), float(p2_cfg.get("buy_hi_pct", 0.0)), {2, 3, 4, 5}),
        "P4": (float(p4_cfg.get("buy_lo_pct", -3.5)), float(p4_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4, 5}),
    }

    def fetch_dual_track(symbol: str, days: int = 1900):
        secid = v98.symbol_to_secid(symbol)
        df_qfq = pd.DataFrame()
        df_raw = pd.DataFrame()
        has_real_amt = False
        if not v98.is_em_disabled():
            df_qfq = v98.fetch_em_kline(secid, limit=days, fqt=1)
            if df_qfq is not None and not df_qfq.empty:
                df_raw = v98.fetch_em_kline(secid, limit=days, fqt=0)
                has_real_amt = (df_raw is not None and not df_raw.empty)
        if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
            df_qfq = fetch_qq_full6y_df(symbol, days=days, qfq=True)
            df_raw = fetch_qq_full6y_df(symbol, days=days, qfq=False)
            has_real_amt = False
        if df_qfq is None or df_raw is None or df_qfq.empty or df_raw.empty:
            return None, None, False
        raw_map = df_raw.drop_duplicates(subset=["date"], keep="last").set_index("date")
        df_qfq = df_qfq.drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
        df_qfq = df_qfq.loc[df_qfq["date"].isin(raw_map.index)].reset_index(drop=True)
        if len(df_qfq) < 120:
            return None, None, False
        df_raw_aligned = raw_map.loc[df_qfq["date"]].reset_index()
        return df_qfq, df_raw_aligned, has_real_amt

    def exact_raw_zt(df_raw):
        o = df_raw["open"].to_numpy(dtype=float)
        h = df_raw["high"].to_numpy(dtype=float)
        l = df_raw["low"].to_numpy(dtype=float)
        c = df_raw["close"].to_numpy(dtype=float)
        n = len(c)
        prev_c = np.zeros(n, dtype=float); prev_c[1:] = c[:-1]
        prev_h = np.zeros(n, dtype=float); prev_h[1:] = h[:-1]
        zt_px = np.floor(prev_c * 1.10 * 100.0 + 0.5 + 1e-8) / 100.0
        dt_px = np.floor(prev_c * 0.90 * 100.0 + 0.5 + 1e-8) / 100.0
        is_zt = (prev_c > 0) & (c >= zt_px - 1e-4) & (np.abs(c - h) < 1e-4)
        is_dt = (prev_c > 0) & (c <= dt_px + 1e-4) & (np.abs(c - l) < 1e-4)
        not_ow = np.abs(h - l) > np.maximum(0.01, c * 0.001)
        board_cnt = np.zeros(n, dtype=int)
        for k in range(n):
            if is_zt[k]:
                board_cnt[k] = (board_cnt[k - 1] + 1) if k > 0 else 1
        open_pct = np.where(prev_c > 0, (o - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        high_pct = np.where(prev_c > 0, (h - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        low_pct = np.where(prev_c > 0, (l - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        close_pct = np.where(prev_c > 0, (c - prev_c) / np.maximum(prev_c, 0.001) * 100.0, 0.0)
        raw_gap_pct = np.where(prev_h > 0, (o / np.maximum(prev_h, 0.001) - 1.0) * 100.0, 0.0)
        return {
            "c": c.tolist(),
            "is_zt": is_zt.tolist(),
            "is_dt": is_dt.tolist(),
            "not_ow": not_ow.tolist(),
            "board_cnt": board_cnt.tolist(),
            "open_pct": open_pct.tolist(),
            "high_pct": high_pct.tolist(),
            "low_pct": low_pct.tolist(),
            "close_pct": close_pct.tolist(),
            "raw_gap_pct": raw_gap_pct.tolist(),
        }

    wd_cache = {}

    def get_isoweekday(d_str: str) -> int:
        d10 = d_str[:10]
        v = wd_cache.get(d10)
        if v is None:
            try:
                v = datetime.strptime(d10, "%Y-%m-%d").isoweekday()
            except Exception:
                v = 2
            wd_cache[d10] = v
        return v

    def eval_one(q):
        code = str(q["code"]).strip()
        name = str(q.get("name") or code)
        df_qfq, df_raw, has_amt = fetch_dual_track(q["symbol"], days=1900)
        if df_qfq is None or df_raw is None:
            return None
        ri = exact_raw_zt(df_raw)
        mv = float(q.get("float_mv") or 50.0)
        peer_nm, peer_map = v98.get_peer_benchmark(mv, days=1900)
        # 传 chip_lookback=2000，确保 full6y_calc_chip_metrics 从第 0 根开始累积、第 60 根起逐日精准输出！
        s = v98.compute_v10_series(
            df=df_qfq, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_nm,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True,
            is_live_intraday=False, from_open=240, has_real_amount=has_amt, chip_lookback=2000,
        )
        n = s["n"]
        dates = list(s["dates"])
        O_q = s["O"].tolist()
        H_q = s["H"].tolist()
        L_q = s["L"].tolist()
        C_q = s["C"].tolist()
        V_q = s["V"].tolist()
        ma5_q = s["ma5"].tolist()
        r0_arr = s["r0_score_arr"].tolist()
        rd_arr = s["eff_res_dist_arr"].tolist()
        scr_arr = s["scr"].tolist()
        ov05_arr = s["ov05_fast"].tolist()
        vr5_arr = s["vr5"].tolist()
        nf_arr = s["net_flow"].tolist()
        gong_arr = s["has_gong_arr"].tolist()
        p2_mask = s["line_p2_gap_mask"].tolist()
        p4_mask = s["line_p4_quad_mask"].tolist()
        qfq_p1 = s["line_p1_zt_mask"].tolist()
        qfq_zt = s["zt"].tolist()
        qfq_bc = s["board_cnt"].tolist()

        raw_is_zt = ri["is_zt"]
        raw_is_dt = ri["is_dt"]
        raw_not_ow = ri["not_ow"]
        raw_gap = ri["raw_gap_pct"]
        open_pct = ri["open_pct"]
        high_pct = ri["high_pct"]
        low_pct = ri["low_pct"]
        raw_prev_zt = [False] + raw_is_zt[:-1]

        is_full6y = 1 if (dates and str(dates[0])[:10] <= "2020-07-01") else 0

        last_i = n - 1
        latest_audit = None
        if code in AUDIT_FOCUS_STOCKS or raw_is_zt[last_i] or bool(qfq_zt[last_i]):
            latest_audit = {
                "code": code, "name": name, "date": dates[last_i],
                "raw_prev2_c": float(ri["c"][last_i - 2]) if last_i >= 2 else 0.0,
                "raw_prev1_c": float(ri["c"][last_i - 1]) if last_i >= 1 else 0.0,
                "raw_c": float(ri["c"][last_i]),
                "raw_prev1_zt": bool(raw_is_zt[last_i - 1]) if last_i >= 1 else False,
                "qfq_prev1_zt": bool(qfq_zt[last_i - 1]) if last_i >= 1 else False,
                "raw_today_zt": bool(raw_is_zt[last_i]),
                "qfq_today_zt": bool(qfq_zt[last_i]),
                "raw_board_cnt": int(ri["board_cnt"][last_i]),
                "qfq_board_cnt": int(qfq_bc[last_i]),
                "p1_mask_today": bool(qfq_p1[last_i] and raw_is_zt[last_i] and (not raw_prev_zt[last_i])),
                "r0": float(r0_arr[last_i]), "rd": float(rd_arr[last_i]),
            }

        u5_trace = None
        if code in USER_5_STOCKS:
            rec_days = []
            for k in range(max(65, n - 11), n):
                if dates[k] < "2026-12-01":
                    continue
                hp2 = bool(p2_mask[k]) and (not raw_is_zt[k]) and (raw_gap[k] >= 1.0)
                hp4 = bool(p4_mask[k]) and (not raw_is_zt[k])
                hp1 = bool(qfq_p1[k]) and raw_is_zt[k] and (not raw_prev_zt[k]) and raw_not_ow[k]
                sig_tags = [nm_l for flg_l, nm_l in ((hp2, "P2跳空"), (hp4, "P4起势"), (hp1, "P1首板")) if flg_l]
                sig_str = "+".join(sig_tags) if sig_tags else ("连板" + str(ri["board_cnt"][k]) if ri["board_cnt"][k] >= 2 else "无信号")
                nxt_note = ""
                if sig_tags and k + 1 < n:
                    nxt_note = f" -> T+1开{open_pct[k+1]:+.1f}%收{ri['close_pct'][k+1]:+.1f}%"
                    if k + 2 < n:
                        nxt_note += f" / T+2收{ri['close_pct'][k+2]:+.1f}%"
                    if k + 3 < n:
                        nxt_note += f" / T+3收{ri['close_pct'][k+3]:+.1f}%"
                rec_days.append(
                    f"{dates[k]}: 收{ri['c'][k]:.2f}({ri['close_pct'][k]:+.2f}% | 开{open_pct[k]:+.2f}% 低{low_pct[k]:+.2f}%) | "
                    f"R0:{r0_arr[k]:.0f}分 距压:+{rd_arr[k]:.1f}% | [{sig_str}]{nxt_note}"
                )
            sc_l = scr_arr[last_i]
            ov_l = ov05_arr[last_i]
            u5_trace = {
                "code": code, "name": USER_5_STOCKS[code],
                "last_date": dates[last_i], "last_c": float(ri["c"][last_i]), "last_pct": float(ri["close_pct"][last_i]),
                "last_r0": float(r0_arr[last_i]), "last_rd": float(rd_arr[last_i]),
                "last_scr": float(sc_l) if sc_l == sc_l else 99.0,
                "last_ov05": float(ov_l) if ov_l == ov_l else 99.0,
                "last_board": int(ri["board_cnt"][last_i]),
                "recent_days": rec_days,
            }

        c_acc, w_acc, g_acc, d_acc = {}, {}, {}, {}
        d_samples = []
        fc = {"tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}
        yr_p1_one, yr_p2_one, yr_p4_one = {}, {}, {}

        for i in range(65, n - 11):
            if dates[i] < "2021-01-01":
                continue
            hit_p2 = bool(p2_mask[i]) and (not raw_is_zt[i]) and (raw_gap[i] >= 1.0)
            hit_p4 = bool(p4_mask[i]) and (not raw_is_zt[i])
            hit_p1 = bool(qfq_p1[i]) and raw_is_zt[i] and (not raw_prev_zt[i]) and raw_not_ow[i]
            if not (hit_p2 or hit_p4 or hit_p1):
                continue

            c0_q = C_q[i]
            if c0_q <= 0:
                continue

            d_t1 = dates[i + 1]
            yr = d_t1[:4]
            wd_t1 = get_isoweekday(d_t1)

            if hit_p1 and wd_t1 in line_bands["P1"][2]:
                fc["p1_sig"] += 1
                yr_p1_one[yr] = yr_p1_one.get(yr, 0) + 1
            if hit_p2 and wd_t1 in line_bands["P2"][2]:
                fc["p2_sig"] += 1
                yr_p2_one[yr] = yr_p2_one.get(yr, 0) + 1
            if hit_p4:
                fc["p4_sig"] += 1
                yr_p4_one[yr] = yr_p4_one.get(yr, 0) + 1
                if i + 19 < n:
                    eval_p4_deep_signal(
                        i, code, name, dates, ri, O_q, H_q, L_q, C_q, ma5_q,
                        float(rd_arr[i]), float(r0_arr[i]), d_acc, d_samples,
                    )

            line = "P2" if (hit_p2 and wd_t1 in line_bands["P2"][2]) else ("P4" if (hit_p4 and wd_t1 in line_bands["P4"][2]) else ("P1" if (hit_p1 and wd_t1 in line_bands["P1"][2]) else ""))
            if not line:
                continue

            fc["tot_sig"] += 1
            b_lo_pct, b_hi_pct, _ = line_bands[line]
            op1, hi1, lo1 = open_pct[i + 1], high_pct[i + 1], low_pct[i + 1]
            r0_v = r0_arr[i]
            rd_v = rd_arr[i]
            sc_v = scr_arr[i]; scr_v = sc_v if sc_v == sc_v else 99.0
            ov_v = ov05_arr[i]; ov05_v = ov_v if ov_v == ov_v else 99.0
            nf_x = nf_arr[i]; nf_v = nf_x if nf_x == nf_x else 0.0
            vr_x = vr5_arr[i + 1]; vr5_t1 = vr_x if vr_x == vr_x else 1.0
            gong_t1 = bool(gong_arr[i + 1])

            # ========== A. 水上买点 5 大对照 ==========
            dip_hit = False
            if b_lo_pct <= op1 <= b_hi_pct:
                fc["hit_0925"] += 1
                dip_hit = True
                rt, dy = sim_sw_h(O_q[i + 1], i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                if rt is not None:
                    acc_add(w_acc, f"A1_DIP0925|{yr}", rt, dy)
                    acc_add(w_acc, f"A2_DIPFULL|{yr}", rt, dy)
            elif b_hi_pct < op1 <= 2.5 and lo1 <= b_hi_pct:
                fc["hit_pb"] += 1
                dip_hit = True
                rt, dy = sim_sw_h(c0_q * (1.0 + b_hi_pct / 100.0), i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                if rt is not None:
                    acc_add(w_acc, f"A2_DIPFULL|{yr}", rt, dy)

            if not dip_hit:
                if 0.0 < op1 <= 2.0:
                    fc["miss_0_2"] += 1
                elif op1 > 2.0:
                    fc["miss_gt2"] += 1
            if op1 < -3.5:
                fc["miss_nuke"] += 1

            if 0.0 < op1 <= 2.0 and not (raw_is_zt[i + 1] and not raw_not_ow[i + 1]):
                rt_w, dy_w = sim_sw_h(O_q[i + 1], i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                if rt_w is not None:
                    acc_add(w_acc, f"B1_ALLW02|{yr}", rt_w, dy_w)
                    acc_add(w_acc, f"W_{line}|{yr}", rt_w, dy_w)
                    if r0_v >= 82.0 and rd_v >= 9.0 and nf_v > 0.0:
                        acc_add(w_acc, f"C1_ELITE82|{yr}", rt_w, dy_w)
                        if lo1 >= -0.3:
                            acc_add(w_acc, f"D1_HOLD_NG|{yr}", rt_w, dy_w)
                        else:
                            acc_add(w_acc, f"D2_TRAP_G|{yr}", rt_w, dy_w)
                        if line in ("P2", "P4") and scr_v <= 16.0:
                            acc_add(w_acc, f"C2_NOP1_82|{yr}", rt_w, dy_w)
                    if nf_v > 0.0:
                        for r0_th in (75, 78, 80, 82, 85):
                            if r0_v >= r0_th:
                                for rd_th in (6, 8, 9, 10, 12):
                                    if rd_v >= rd_th:
                                        acc_add(g_acc, f"{r0_th}|{rd_th}", rt_w, dy_w)

            if 2.0 < op1 <= 3.5 and not (raw_is_zt[i + 1] and not raw_not_ow[i + 1]):
                rt_c, dy_c = sim_sw_h(O_q[i + 1], i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                if rt_c is not None:
                    acc_add(w_acc, f"B2_CHASE23|{yr}", rt_c, dy_c)

            if (
                r0_v >= 84.0 and scr_v <= 12.5 and ov05_v <= 10.0 and rd_v >= 8.0
                and nf_v > 0.0 and (not gong_t1) and vr5_t1 >= 1.8
                and op1 <= 4.5 and hi1 >= 2.5 and lo1 >= min(0.0, op1 - 1.2)
            ):
                ep_tb = c0_q * (1.0 + max(op1, 2.5) / 100.0)
                rt_tb, dy_tb = sim_sw_h(ep_tb, i + 1, 3, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                if rt_tb is not None:
                    acc_add(w_acc, f"E_TRUEBULL|{yr}", rt_tb, dy_tb)

            # ========== B. 全空间笛卡尔积穷举 (b=1..4 × h=1..5) ==========
            for b in (1, 2, 3, 4):
                buy_idx = i + b
                if raw_is_zt[buy_idx] and not raw_not_ow[buy_idx]:
                    continue
                op_b = open_pct[buy_idx]
                lo_b = low_pct[buy_idx]
                prev_c_q = C_q[buy_idx - 1]
                if prev_c_q <= 0:
                    continue

                wash_ok = True
                if b >= 2:
                    for wk in range(i + 1, buy_idx):
                        rel_t0 = (C_q[wk] / c0_q - 1.0) * 100.0
                        if raw_is_zt[wk] or rel_t0 > 5.0 or rel_t0 < -4.5:
                            wash_ok = False
                            break
                    if wash_ok and V_q[buy_idx - 1] > V_q[i] * 1.05:
                        wash_ok = False

                ep_open = O_q[buy_idx]
                ep_dip = None
                if b == 1:
                    if b_lo_pct <= op_b <= b_hi_pct:
                        ep_dip = ep_open
                    elif b_hi_pct < op_b <= 2.5 and lo_b <= b_hi_pct:
                        ep_dip = prev_c_q * (1.0 + b_hi_pct / 100.0)
                else:
                    m5_p = ma5_q[buy_idx - 1]
                    m5_prev = m5_p if (m5_p is not None and m5_p == m5_p) else 0.0
                    if -3.5 <= op_b <= -1.0:
                        ep_dip = ep_open
                    elif -1.0 < op_b <= 2.0 and lo_b <= -1.0:
                        ep_dip = prev_c_q * 0.99
                    elif m5_prev > 0 and L_q[buy_idx] <= m5_prev * 1.004 and op_b >= -4.5 and ep_open <= m5_prev * 1.025:
                        ep_dip = min(ep_open, m5_prev * 1.002)

                for h in (1, 2, 3, 4, 5):
                    r_fix_o, d_fix_o = sim_fix_hold(ep_open, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=6.5)
                    r_sw_o, d_sw_o = sim_sw_h(ep_open, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                    for target_ln in (line, "ALL"):
                        if r_fix_o is not None:
                            acc_add(c_acc, f"{target_ln}|OPEN|FIX|b{b}|h{h}|{yr}", r_fix_o, d_fix_o)
                            if wash_ok:
                                acc_add(c_acc, f"{target_ln}|WASH_OPEN|FIX|b{b}|h{h}|{yr}", r_fix_o, d_fix_o)
                        if r_sw_o is not None:
                            acc_add(c_acc, f"{target_ln}|OPEN|SW_H|b{b}|h{h}|{yr}", r_sw_o, d_sw_o)
                            if wash_ok:
                                acc_add(c_acc, f"{target_ln}|WASH_OPEN|SW_H|b{b}|h{h}|{yr}", r_sw_o, d_sw_o)

                    if ep_dip is not None and ep_dip > 0:
                        r_fix_d, d_fix_d = sim_fix_hold(ep_dip, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt, stop_loss_pct=6.5)
                        r_sw_d, d_sw_d = sim_sw_h(ep_dip, buy_idx, h, O_q, H_q, L_q, C_q, ma5_q, raw_is_zt, raw_is_dt)
                        for target_ln in (line, "ALL"):
                            if r_fix_d is not None:
                                acc_add(c_acc, f"{target_ln}|DIP|FIX|b{b}|h{h}|{yr}", r_fix_d, d_fix_d)
                                if wash_ok:
                                    acc_add(c_acc, f"{target_ln}|WASH_DIP|FIX|b{b}|h{h}|{yr}", r_fix_d, d_fix_d)
                            if r_sw_d is not None:
                                acc_add(c_acc, f"{target_ln}|DIP|SW_H|b{b}|h{h}|{yr}", r_sw_d, d_sw_d)
                                if wash_ok:
                                    acc_add(c_acc, f"{target_ln}|WASH_DIP|SW_H|b{b}|h{h}|{yr}", r_sw_d, d_sw_d)

        return (code, n, is_full6y, yr_p1_one, yr_p2_one, yr_p4_one, c_acc, w_acc, g_acc, d_acc, d_samples, fc, latest_audit, u5_trace)

    cartesian_acc, water_acc, grid_acc, p4_deep_acc = {}, {}, {}, {}
    p4_deep_samples = []
    funnel_counts = {"tot_sig": 0, "p1_sig": 0, "p2_sig": 0, "p4_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}
    coverage_stats = {
        "bars_cnt": 0, "bars_sum": 0, "full6y_stocks": 0,
        "yr_p1_sig": {}, "yr_p2_sig": {}, "yr_p4_sig": {},
        "idx_min": idx_min, "idx_max": idx_max, "idx_days": idx_days, "peer_days": peer_days,
    }
    audits, user5_traces, evaluated_codes = [], [], []

    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(eval_one, q) for q in eval_quotes]
        for fut in as_completed(futs):
            try:
                res = fut.result()
            except Exception:
                continue
            if res is None:
                continue
            c_s, n_bars, is_f6, yp1, yp2, yp4, ca, wa, ga, da, ds, fc_one, aud, u5t = res
            evaluated_codes.append(c_s)
            coverage_stats["bars_cnt"] += 1
            coverage_stats["bars_sum"] += n_bars
            coverage_stats["full6y_stocks"] += is_f6
            for yk, yv in yp1.items():
                coverage_stats["yr_p1_sig"][yk] = coverage_stats["yr_p1_sig"].get(yk, 0) + yv
            for yk, yv in yp2.items():
                coverage_stats["yr_p2_sig"][yk] = coverage_stats["yr_p2_sig"].get(yk, 0) + yv
            for yk, yv in yp4.items():
                coverage_stats["yr_p4_sig"][yk] = coverage_stats["yr_p4_sig"].get(yk, 0) + yv
            acc_merge_into(cartesian_acc, ca)
            acc_merge_into(water_acc, wa)
            acc_merge_into(grid_acc, ga)
            acc_merge_into(p4_deep_acc, da)
            if ds and len(p4_deep_samples) < 20:
                p4_deep_samples.extend(ds[: max(1, 20 - len(p4_deep_samples))])
            for fk in funnel_counts:
                funnel_counts[fk] += fc_one[fk]
            if aud:
                audits.append(aud)
            if u5t:
                user5_traces.append(u5t)

    if shard_idx is not None and total_shards and total_shards > 1:
        shard_payload = {
            "magic": SHARD_MAGIC,
            "shard_idx": shard_idx,
            "total_shards": total_shards,
            "evaluated_codes": evaluated_codes,
            "cartesian_acc": cartesian_acc,
            "water_acc": water_acc,
            "grid_acc": grid_acc,
            "p4_deep_acc": p4_deep_acc,
            "p4_deep_samples": p4_deep_samples,
            "funnel_counts": funnel_counts,
            "coverage_stats": coverage_stats,
            "audits": audits,
            "user5_traces": user5_traces,
        }
        shard_targets = resolve_shard_output_paths(shard_idx, out_file=out_file)
        for sp in shard_targets:
            sd = os.path.dirname(sp)
            if sd:
                os.makedirs(sd, exist_ok=True)
            tmp_sp = sp + ".tmp"
            with open(tmp_sp, "w", encoding="utf-8") as f:
                json.dump(shard_payload, f, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp_sp, sp)
        avg_b = coverage_stats["bars_sum"] / max(1, coverage_stats["bars_cnt"])
        print(
            f"✅ [分片 {shard_idx}/{total_shards}] 满血6年三剑完成！主板 {len(evaluated_codes)} 只(均长{avg_b:.0f}根/老股{coverage_stats['full6y_stocks']}只) "
            f"| P1:{funnel_counts['p1_sig']} / P2:{funnel_counts['p2_sig']} / P4:{funnel_counts['p4_sig']} | 耗时 {time.time()-t0:.1f}s",
            flush=True,
        )
        return

    render_final_report(
        cartesian_acc=cartesian_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        p4_deep_acc=p4_deep_acc,
        p4_deep_samples=p4_deep_samples,
        funnel_counts=funnel_counts,
        coverage_stats=coverage_stats,
        audits=audits,
        user5_traces=user5_traces,
        stock_cnt=len(evaluated_codes),
        shard_cnt=1,
        elapsed=time.time() - t0,
        out_override=out_file,
    )


def main():
    cli_cfg = parse_cli_args(sys.argv)
    if cli_cfg["is_merge"]:
        run_pure_merge(cli_cfg)
    else:
        run_shard_or_standalone(cli_cfg)


if __name__ == "__main__":
    main()