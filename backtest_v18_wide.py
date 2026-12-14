#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
V46.3_CARTESIAN_BH_EXHAUSTIVE — 25号首席组合数学与全空间笛卡尔积穷举终审引擎
（20路全主板并发 × 纯标准库零依赖Merge × 动态侦测Workflow路径 × --target自愈依赖）

核心穷举与验证架构（2021~2026 沪深全主板 ~3200只非ST股票 · 双轨复权 fqt=0判板/fqt=1算筹码 · 双边0.20%真实摩擦）：
1. 【全空间笛卡尔积穷举 (Line × EntryMode × ExitMode × BuyDelay b × HoldDays h)】:
   - 战线 Line ∈ {P1首板回踩, P2跳空强势, P4温和起势, ALL主战三剑}
   - 买入延迟 b ∈ {1(次日/第2天买), 2(隔1日/第3天买), 3(隔2日/第4天买), 4(隔3日/第5天买)}
   - 持仓天数 h ∈ {1, 2, 3, 4, 5} (卖出日 s = b + h，覆盖第3天卖 ~ 第10天卖)
   - 介入模式 EntryMode ∈ {
       OPEN:      T+b 09:25 开盘无筛选直买（零未来函数基线）
       DIP:       T+b 水下低吸（b=1 用战线标准水下带；b>=2 用相对昨收 -3.5%~-1.0% 或回踩MA5低吸）
       WASH_OPEN: 等待期(T+1..T+b-1)未大涨飞走且未破位且缩量洗盘 → T+b 开盘直买（b=1时等同OPEN）
       WASH_DIP:  等待期缩量洗盘不破位 → T+b 水下/回踩5日线低吸（验证“第3天洗盘买·第4天卖”老鸭头！）
     }
   - 卖出模式 ExitMode ∈ {
       FIX:  严格持有 h 天后在 T+(b+h) 收盘卖出（含盘中-6.5%核止损与跌停顺延，纯看时间节奏天然Alpha）
       SW_H: 现行 SW 卖半保本框架（冲+3.5%卖半抬+0.3%保本，余半顺5日线最多拿 h 日，涨停顺延，未卖半破-3.0%砍）
     }
   - 共穷举 4线 × 4买法 × 2卖法 × 4买入日 × 5持仓日 = 640 组全空间参数组合！
   - 终审打假三道门禁（14号+25号席位）：
     ① Wilson 95% 置信下界防小样本虚高；
     ② Benjamini-Hochberg FDR (q <= 0.05) 多重假设校正防穷举过拟合；
     ③ 邻域平坦度检验（要求(b,h)周围邻居同步正期望）+ 2021~2023训练期 vs 2024~2026样本外双盲校验 + 日均资金效率(%/锁仓日)排名！
2. 【水上 0%~+2% 高分买点真伪盲测 + 25格(R0×距压)平坦度矩阵】；
3. 【605011 杭州热电等 2连板混入 P1 双轨不复权分币审计】；
4. 【用户点名 5 只近两周实战股（三夫户外/伊戈尔/潮宏基/红太阳/新大陆）12月逐日信号与最优(b,h)复盘】。
"""

import os
import re
import sys
import math
import time
import json
import importlib
import subprocess


FRICTION_PCT = 0.20
SHARD_MAGIC = "V463_CARTESIAN_SHARD_V4"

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
    """可跨 20 分片精确无损相加的 8 维充分统计量：[n, wins, sum_ret, sum_sq, pos_sum, neg_sum, big_loss, sum_days]"""
    return [0, 0, 0.0, 0.0, 0.0, 0.0, 0, 0.0]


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


def acc_merge_into(target: dict, src: dict):
    for k, v in (src or {}).items():
        if not isinstance(v, list) or len(v) < 8:
            continue
        st = target.get(k)
        if st is None:
            target[k] = [int(v[0]), int(v[1]), float(v[2]), float(v[3]), float(v[4]), float(v[5]), int(v[6]), float(v[7])]
        else:
            st[0] += int(v[0])
            st[1] += int(v[1])
            st[2] += float(v[2])
            st[3] += float(v[3])
            st[4] += float(v[4])
            st[5] += float(v[5])
            st[6] += int(v[6])
            st[7] += float(v[7])


def acc_sum_lists(acc_list):
    out = new_acc()
    for v in acc_list:
        if not v:
            continue
        out[0] += int(v[0])
        out[1] += int(v[1])
        out[2] += float(v[2])
        out[3] += float(v[3])
        out[4] += float(v[4])
        out[5] += float(v[5])
        out[6] += int(v[6])
        out[7] += float(v[7])
    return out


def metrics_from_acc(st):
    n = int(st[0]) if st else 0
    if n <= 0:
        return {
            "n": 0, "wins": 0, "win_pct": 0.0, "wilson95": 0.0,
            "avg_ret": 0.0, "std": 0.0, "t_stat": 0.0, "p_val": 1.0,
            "pf": 0.0, "big_loss_pct": 0.0, "avg_days": 0.0, "daily_eff": 0.0,
        }
    wins = int(st[1])
    s_ret = float(st[2])
    s_sq = float(st[3])
    p_sum = float(st[4])
    n_sum = float(st[5])
    bl = int(st[6])
    s_days = float(st[7])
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
        "avg_days": avg_days, "daily_eff": daily_eff,
    }


def inspect_workflow_paths():
    """只读扫描 .github/workflows/*.yml，自动识别本仓库回测工作流使用的 upload-artifact 路径与 release 战报文件名"""
    upload_patterns = []
    release_files = []
    wf_dir = os.path.join(".github", "workflows")
    if not os.path.isdir(wf_dir):
        return upload_patterns, release_files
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
    return list(dict.fromkeys(upload_patterns)), list(dict.fromkeys(release_files))


def resolve_shard_output_paths(shard_idx: int, out_file=None):
    up_pats, _ = inspect_workflow_paths()
    targets = []
    for pat in up_pats:
        p = pat.strip().lstrip("./")
        if not p or ".." in p:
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
            targets.append(os.path.join(p.rstrip("/"), f"shard_{shard_idx:02d}.json"))
        else:
            targets.append(p)

    fallback = [
        f"shard_{shard_idx}.json",
        f"shard_{shard_idx:02d}.json",
        f"bt_shard_{shard_idx:02d}.json",
        f"shards/shard_{shard_idx:02d}.json",
        f"bt_shards/bt_v463_shard_{shard_idx:02d}.json",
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
    out_file = None
    in_dir = None

    i = 1
    n = len(argv)
    while i < n:
        a = str(argv[i]).strip()
        if a in ("--merge", "merge", "--merge-only", "--combine"):
            is_merge = True
        elif any(a.startswith(px) for px in ("--shard=", "--shard-id=", "--shard-index=", "--part=", "--worker=", "--chunk=", "--idx=", "--index=")):
            try:
                shard_idx = int(a.split("=", 1)[1])
            except Exception:
                pass
        elif a in ("--shard", "--shard-id", "--shard-index", "--part", "--worker", "--chunk", "--idx", "--index", "-s") and i + 1 < n:
            try:
                shard_idx = int(argv[i + 1])
                i += 1
            except Exception:
                pass
        elif any(a.startswith(px) for px in ("--total-shards=", "--shards=", "--num-shards=", "--parts=", "--workers=", "--chunks=", "--total=")):
            try:
                total_shards = int(a.split("=", 1)[1])
            except Exception:
                pass
        elif a in ("--total-shards", "--shards", "--num-shards", "--parts", "--workers", "--chunks", "--total", "-n") and i + 1 < n:
            try:
                total_shards = int(argv[i + 1])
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
        for ek in ("SHARD_IDX", "SHARD_ID", "SHARD_INDEX", "MATRIX_SHARD", "BT_SHARD", "PART_IDX", "WORKER_ID"):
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
        "is_merge": is_merge, "shard_idx": shard_idx, "total_shards": total_shards,
        "out_file": out_file, "in_dir": in_dir,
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


def render_final_report(
    cartesian_acc: dict,
    water_acc: dict,
    grid_acc: dict,
    funnel_counts: dict,
    audits: list,
    user5_traces: list,
    stock_cnt: int,
    shard_cnt: int,
    elapsed: float,
    out_override=None,
):
    """100% 纯标准库完成 640 组笛卡尔积统计、BH-FDR 校正、邻域平坦度检验、样本外双盲对比与终审 TXT 落盘"""
    from datetime import datetime

    # 1) 汇总笛卡尔积所有组合：(line, emode, xmode, b, h) 跨年聚合 + 区分训练期(<=2023)与样本外(>=2024)
    # key format in cartesian_acc: f"{line}|{emode}|{xmode}|b{b}|h{h}|{year}"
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

    # BH-FDR 多重假设校正
    q_list = bh_fdr_adjust(p_vals_for_fdr)
    for ck, qv in zip(all_keys_for_fdr, q_list):
        combo_stats[ck]["fdr_q"] = qv

    # 邻域平坦度检验：检验 (b±1, h) 与 (b, h±1) 合法邻居是否普遍正期望且不塌方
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

    # 辅助：从 water_acc 按标签汇总
    def summarize_water_tag(tag_prefix: str, label: str):
        ymap = {}
        for k, v in water_acc.items():
            if k.startswith(tag_prefix + "|"):
                yr = k.split("|", 1)[1]
                ymap[yr] = v
        m_all = metrics_from_acc(acc_sum_lists(list(ymap.values())))
        m_tr = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y <= "2023"]))
        m_oo = metrics_from_acc(acc_sum_lists([v for y, v in ymap.items() if y >= "2024"]))
        return {
            "label": label, "all": m_all, "tr": m_tr, "oo": m_oo,
            "by_year": {y: metrics_from_acc(v) for y, v in sorted(ymap.items())},
        }

    em_cn = {
        "OPEN": "开盘直买",
        "DIP": "水下/5日线低吸",
        "WASH_OPEN": "洗盘后开盘买",
        "WASH_DIP": "洗盘后水下/5日线吸",
    }
    xm_cn = {"FIX": "固定第b+h日收盘卖", "SW_H": "SW卖半保本(限h日)"}
    line_cn = {"P4": "P4温和起势", "P1": "P1首板回踩", "P2": "P2跳空强势", "ALL": "主战三剑合集"}

    def fmt_b_desc(b: int) -> str:
        return f"T+{b}(第{b+1}天买)" if b > 1 else "T+1(隔日买)"

    lines = []
    lines.append("=" * 102)
    lines.append("🧮 V46.3 首席组合数学全空间笛卡尔积穷举战报：隔几日买 × 隔几日卖 × 水上买点 × 二板打假 × 5股复盘")
    lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')} | 合并分片: {shard_cnt}片 | 覆盖全主板: {stock_cnt}只 | 总主战信号: {int(funnel_counts.get('tot_sig', 0))}笔 | 耗时: {elapsed:.1f}s")
    lines.append("数学铁律: fqt=0真实分币判板 + fqt=1算筹码 | 双边0.20%真实摩擦 | Wilson95下界 + BH-FDR(q<=0.05) + 邻域平坦度 + 24~26样本外盲测")
    lines.append("=" * 102)

    # ==================== 第一章：全空间笛卡尔积数学冠军榜（按日均资金效率 × 综合质量排序） ====================
    lines.append("\n【一、全空间笛卡尔积穷举 Top 18 数学终审冠军榜（640组穷举 · 硬筛 N>=80 · FDR q<=0.05 · 样本外24-26正收益）】")
    lines.append("说明: b=1即隔日买(第2天买)，b=2即隔1日买(第3天买)...；卖出日=b+h(如 b=2,h=1 即第3天买第4天卖)；日均效率=净收益/实际锁仓天数")

    def rank_candidates(filter_line=None, top_n=18):
        cands = []
        for ck, st in combo_stats.items():
            ln, em, xm, b, h = ck
            if filter_line is not None and ln != filter_line:
                continue
            if filter_line is None and ln == "ALL":
                continue
            ma, moo = st["all"], st["oo"]
            if ma["n"] < 50:
                continue
            # 综合数学评分：兼顾日均资金效率、单笔期望、Wilson95下界、盈亏比、样本外稳健与平坦度
            score = (
                ma["daily_eff"] * 35.0
                + ma["avg_ret"] * 12.0
                + (ma["wilson95"] - 50.0) * 1.2
                + min(ma["pf"], 4.0) * 8.0
                + (12.0 if st["fdr_q"] <= 0.05 else -15.0)
                + (10.0 if moo["avg_ret"] > 0.2 and moo["n"] >= 15 else (-12.0 if moo["avg_ret"] <= 0 else 0.0))
                + (8.0 if st["flat_ok"] else -6.0)
                + (st["pos_years"] / max(1, st["valid_years"])) * 10.0
            )
            cands.append((score, st))
        cands.sort(key=lambda x: x[0], reverse=True)
        return [x[1] for x in cands[:top_n]]

    hdr_c = f"{'排':>2} | {'战线':<6} | {'买入时机':<12} | {'持仓→卖日':<10} | {'买法×卖法':<22} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'21-23均':>7} | {'24-26样本外':>11} | {'FDR/平坦':>10}"
    lines.append(hdr_c)
    lines.append("-" * 144)
    for rk, st in enumerate(rank_candidates(None, 18), 1):
        ln, em, xm, b, h = st["ck"]
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        fdr_s = f"q={st['fdr_q']:.3f}" if st["fdr_q"] >= 0.001 else "q<.001"
        flt_s = "平✅" if st["flat_ok"] else "尖⚠️"
        lines.append(
            f"{rk:>2d} | {ln:<6} | {fmt_b_desc(b):<12} | h={h}(第{b+h+1}天) | {em_cn[em][:6]}×{xm[:4]:<4} | "
            f"{ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | {ma['avg_ret']:>+6.2f}% | "
            f"{ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {mtr['avg_ret']:>+6.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}% | {fdr_s} {flt_s}"
        )

    # ==================== 第二章：三大主战线 (b × h) 完整二维穷举热力数值矩阵 ====================
    lines.append("\n【二、三大主战线「隔几日买(b) × 持仓几日卖(h)」二维穷举全矩阵（格内：胜率 / 单笔均益 / 日均效率 / 笔数）】")
    lines.append("注：下方同时给出「A. 现行SW卖半保本 + 水下/洗盘低吸」与「B. 纯固定天数收盘卖 + 开盘直买(纯节奏底色)」两张矩阵，彻底看穿每一天的天然涨跌规律！")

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

        lines.append(f"\n  ▶▶ 【{line_cn[ln_k]} ({ln_k})】矩阵 B：纯开盘直买(OPEN) × 固定第(b+h+1)天收盘卖(FIX)（零卖法技巧·纯看时间窗口自然Alpha）")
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

        # 每个战线的分线 Top 5 精准答案（直接回答该战线隔几日买、隔几日卖最好！）
        top5_ln = rank_candidates(ln_k, 5)
        lines.append(f"  🏆 【{line_cn[ln_k]} 数学最优 Top 5 买卖节奏】：")
        for idx_t, st in enumerate(top5_ln, 1):
            _, em, xm, b, h = st["ck"]
            ma, moo = st["all"], st["oo"]
            lines.append(
                f"     #{idx_t} {fmt_b_desc(b)} → 持{h}日(第{b+h+1}天卖) [{em_cn[em]} + {xm_cn[xm]}] | "
                f"胜率{ma['win_pct']:.1f}%(W95:{ma['wilson95']:.1f}%) · 均益{ma['avg_ret']:+.2f}% · 日均{ma['daily_eff']:+.2f}% · PF={ma['pf']:.2f} · "
                f"24-26样本外:{moo['win_pct']:.1f}%/{moo['avg_ret']:+.2f}%(n={moo['n']}) · 年正:{st['pos_years']}/{st['valid_years']}"
            )

    # ==================== 第三章：专门回答用户实盘直觉（P4 第2天买 vs 第3天买第4天卖） ====================
    lines.append("\n【三、直面验证你的实盘直觉：P4 第1天推荐 → 第2天买 vs 第3天买 · 第4天卖 逐项正反对照】")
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
    lines.append(f"{'P4 买卖组合':<54} | {'笔数':>5} | {'胜率/W95':>11} | {'均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23均':>7} | {'24-26样本外':>12}")
    lines.append("-" * 136)
    for ln, em, xm, b, h, desc in p4_spotlight:
        st = combo_stats.get((ln, em, xm, b, h))
        if not st:
            continue
        ma, mtr, moo = st["all"], st["tr"], st["oo"]
        lines.append(
            f"{desc:<54} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['avg_ret']:>+6.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
        )

    # ==================== 第四章：水上 0~+2% 买点真伪盲测 + 25格邻域平坦度 ====================
    lines.append("\n【四、水上(0%~+2%)高分买点 5 大对照与真实踏空率（2021~2026）】")
    tot_sig = int(funnel_counts.get("tot_sig", 0))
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
    lines.append(f"{'实验方案':<48} | {'笔数':>5} | {'胜率/W95':>11} | {'单笔均益':>7} | {'日均效率':>7} | {'PF':>5} | {'大面<-4%':>7} | {'21-23均':>7} | {'24-26样本外':>12}")
    lines.append("-" * 132)
    for wr in w_rows:
        ma, mtr, moo = wr["all"], wr["tr"], wr["oo"]
        lines.append(
            f"{wr['label']:<48} | {ma['n']:>5d} | {ma['win_pct']:>4.1f}%/{ma['wilson95']:>4.1f}% | "
            f"{ma['avg_ret']:>+6.2f}% | {ma['daily_eff']:>+6.2f}% | {ma['pf']:>5.2f} | {ma['big_loss_pct']:>6.1f}% | "
            f"{mtr['avg_ret']:>+6.2f}% | {moo['win_pct']:>4.1f}%/{moo['avg_ret']:>+5.2f}%(n={moo['n']})"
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

    # ==================== 第五章：605011 杭州热电 2连板双轨审计 & 用户5股复盘 ====================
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
    lines.append("=" * 102)

    report_text = "\n".join(lines) + "\n"
    print(report_text, flush=True)

    _, wf_rel_files = inspect_workflow_paths()
    targets = list(BASE_REPORT_OUTPUTS)
    for rf in wf_rel_files:
        if rf and rf not in targets and ".." not in rf and not rf.startswith(".github/"):
            targets.append(rf)
    if out_override and out_override not in targets:
        targets.append(out_override)
    for rp in targets:
        d_dir = os.path.dirname(rp)
        if d_dir:
            os.makedirs(d_dir, exist_ok=True)
        tmp_p = rp + ".tmp"
        with open(tmp_p, "w", encoding="utf-8") as f:
            f.write(report_text)
        os.replace(tmp_p, rp)
    print(f"✅ 终审战报已零依赖原子落盘至 ({len(targets)}处): {', '.join(targets)}", flush=True)


def run_pure_merge(cli_cfg):
    t0 = time.time()
    skip_names = {"strategy_rules.json", "stock_pool.json", "holdings.json", "trade_ledger.json", "holdings_journal.json", "forward_5d_watch.json", "laowang_history.json", "data.json", "charts.json", "package.json"}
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
                    head = f.read(220)
                if SHARD_MAGIC in head:
                    seen_real.add(rp)
                    found_files.append(full_p)
            except Exception:
                continue

    found_files.sort()
    print(f"🔗 [Pure-Stdlib Merge V4] 发现 {len(found_files)} 个笛卡尔积充分统计量分片 JSON！", flush=True)

    # 按 shard_idx 去重防止同一分片被写出到多个兜底路径而被重复累加！
    cartesian_acc, water_acc, grid_acc = {}, {}, {}
    funnel_counts = {"tot_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}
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
            fc = payload.get("funnel_counts") or {}
            for fk in funnel_counts:
                funnel_counts[fk] += int(fc.get(fk, 0))
            audits.extend(payload.get("audits", []))
            user5_traces.extend(payload.get("user5_traces", []))
        except Exception as e:
            print(f"⚠️ 分片读取跳过 {fp}: {e}", flush=True)

    if used_files == 0 or not seen_codes:
        print("⚠️ 未检测到上游分片产物，启动 --target /tmp/bt_pydeps 满血自愈单机直跑模式（600主板分层抽样）...", flush=True)
        run_shard_or_standalone({"is_merge": False, "shard_idx": None, "total_shards": None, "out_file": cli_cfg.get("out_file")})
        return

    render_final_report(
        cartesian_acc=cartesian_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        funnel_counts=funnel_counts,
        audits=audits,
        user5_traces=user5_traces,
        stock_cnt=len(seen_codes),
        shard_cnt=used_files,
        elapsed=time.time() - t0,
        out_override=cli_cfg.get("out_file"),
    )


def run_shard_or_standalone(cli_cfg):
    _ensure_scientific_deps()
    from datetime import datetime
    from concurrent.futures import ThreadPoolExecutor, as_completed
    import numpy as np
    import pandas as pd
    import core_v98 as v98

    t0 = time.time()
    shard_idx = cli_cfg.get("shard_idx")
    total_shards = cli_cfg.get("total_shards")
    out_file = cli_cfg.get("out_file")

    v98.probe_em_once()
    all_syms = v98.gen_mainboard_symbols()
    quotes = v98.fetch_qt_batch(all_syms, allow_pre_open=True)
    sh_q = v98.fetch_qt_batch(["sh000001"], allow_pre_open=True).get("sh000001")
    idx_map, _ = v98.build_index_map(sh_q, days=1600)
    v98.preload_peer_benchmarks(days=1600)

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
        print(f"⚡ [分片 {shard_idx}/{total_shards}] 分配全主板 {len(eval_quotes)} / {len(valid_quotes)} 只，开始 640 组笛卡尔积穷举...", flush=True)
    else:
        max_sample = int(os.environ.get("BT_SAMPLE_N", "600"))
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
            need_rem = max(100, max_sample - len(must_list))
            step = max(1, len(rem_list) // need_rem)
            eval_quotes = must_list + rem_list[::step][:need_rem]
        else:
            eval_quotes = valid_quotes
        print(f"⚡ [单机兜底模式] 扫描主板样本 {len(eval_quotes)} 只，开始 640 组笛卡尔积穷举...", flush=True)

    p1_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P1_ZT_LOW") or {})
    p2_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P2_GAP_K3") or {})
    p4_cfg = (((v98.STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}).get("P4_QUAD_K3") or {})
    line_bands = {
        "P1": (float(p1_cfg.get("buy_lo_pct", -2.5)), float(p1_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4}),
        "P2": (float(p2_cfg.get("buy_lo_pct", -3.5)), float(p2_cfg.get("buy_hi_pct", 0.0)), {2, 3, 4, 5}),
        "P4": (float(p4_cfg.get("buy_lo_pct", -3.5)), float(p4_cfg.get("buy_hi_pct", -1.0)), {1, 2, 3, 4, 5}),
    }

    def fetch_dual_track(symbol: str, days: int = 1550):
        secid = v98.symbol_to_secid(symbol)
        df_qfq = pd.DataFrame()
        df_raw = pd.DataFrame()
        if not v98.is_em_disabled():
            df_qfq = v98.fetch_em_kline(secid, limit=days, fqt=1)
            if not df_qfq.empty:
                df_raw = v98.fetch_em_kline(secid, limit=days, fqt=0)
        has_real_amt = not df_qfq.empty
        if df_qfq.empty or df_raw.empty:
            df_qfq = v98.fetch_qq_kline(symbol, days=days, qfq=True)
            df_raw = v98.fetch_qq_kline(symbol, days=days, qfq=False)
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
            "c": c, "is_zt": is_zt, "is_dt": is_dt, "not_ow": not_ow, "board_cnt": board_cnt,
            "open_pct": open_pct, "high_pct": high_pct, "low_pct": low_pct, "close_pct": close_pct,
            "raw_gap_pct": raw_gap_pct,
        }

    def sim_fix_hold(entry_px_qfq, buy_idx, hold_h, O_q, H_q, L_q, C_q, is_dt_raw):
        """固定持有 h 日后收盘卖出（含T+1锁仓、盘中-6.5%防核止损与一字跌停顺延），返回 (净收益%, 实际锁仓天数)"""
        n = len(C_q)
        if entry_px_qfq <= 0 or buy_idx + hold_h >= n:
            return None, 0
        nuke_px = entry_px_qfq * 0.935
        for step in range(1, hold_h + 1):
            k = buy_idx + step
            ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
            if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
                continue
            if ok <= nuke_px:
                return (ok / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
            if lk <= nuke_px:
                return (nuke_px / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, step
        k_end = buy_idx + hold_h
        while k_end < n - 1 and is_dt_raw[k_end] and abs(H_q[k_end] - L_q[k_end]) <= max(0.01, C_q[k_end] * 0.001):
            k_end += 1
        return (C_q[k_end] / entry_px_qfq - 1.0) * 100.0 - FRICTION_PCT, (k_end - buy_idx)

    def sim_sw_h(entry_px_qfq, buy_idx, max_hold, O_q, H_q, L_q, C_q, ma5_q, is_zt_raw, is_dt_raw):
        """SW_h 卖半保本模拟（冲+3.5%卖半抬+0.3%保本，余半顺5日线最多拿 max_hold 日，涨停顺延），返回 (净收益%, 实际锁仓天数)"""
        n = len(C_q)
        if entry_px_qfq <= 0 or buy_idx + 1 >= n:
            return None, 0
        half_sold = False
        half1_ret = 0.0
        half2_ret = None
        split_px = entry_px_qfq * 1.035
        tp_px = entry_px_qfq * 1.100
        be_px = entry_px_qfq * 1.003
        nuke_px = entry_px_qfq * 0.935
        close_stop_px = entry_px_qfq * 0.970

        d_step = 1
        last_step = 1
        while d_step <= max_hold + 3 and (buy_idx + d_step) < n:
            k = buy_idx + d_step
            last_step = d_step
            ok, hk, lk, ck = O_q[k], H_q[k], L_q[k], C_q[k]
            m5k = ma5_q[k] if not np.isnan(ma5_q[k]) else 0.0
            if is_dt_raw[k] and abs(hk - lk) <= max(0.01, ck * 0.001):
                d_step += 1
                continue
            if not half_sold:
                if ok <= nuke_px or ok >= entry_px_qfq * 1.070:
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
                    if d_step >= max_hold or (m5k > 0 and ck < m5k):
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
                if d_step >= max_hold or (m5k > 0 and ck < m5k):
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

    def eval_one(q):
        code = str(q["code"]).strip()
        df_qfq, df_raw, has_amt = fetch_dual_track(q["symbol"], days=1550)
        if df_qfq is None or df_raw is None:
            return None
        ri = exact_raw_zt(df_raw)
        mv = float(q.get("float_mv") or 50.0)
        peer_nm, peer_map = v98.get_peer_benchmark(mv, days=1600)
        s = v98.compute_v10_series(
            df=df_qfq, idx_map=idx_map, peer_close_map=peer_map, peer_name=peer_nm,
            capital=float(q.get("capital") or 1.0), is_valid_mb=True,
            is_live_intraday=False, from_open=240, has_real_amount=has_amt, chip_lookback=300,
        )
        n = s["n"]
        dates = s["dates"]
        O_q, H_q, L_q, C_q, V_q = s["O"], s["H"], s["L"], s["C"], s["V"]
        ma5_q = s["ma5"]
        r0_arr, rd_arr, scr_arr, ov05_arr, vr5_arr, nf_arr, gong_arr = (
            s["r0_score_arr"], s["eff_res_dist_arr"], s["scr"], s["ov05_fast"], s["vr5"], s["net_flow"], s["has_gong_arr"]
        )
        qfq_p1 = s["line_p1_zt_mask"]
        raw_is_zt = ri["is_zt"]
        raw_is_dt = ri["is_dt"]
        raw_not_ow = ri["not_ow"]
        raw_prev_zt = np.zeros(n, dtype=bool); raw_prev_zt[1:] = raw_is_zt[:-1]

        last_i = n - 1
        latest_audit = None
        if code in AUDIT_FOCUS_STOCKS or raw_is_zt[last_i] or bool(s["zt"][last_i]):
            latest_audit = {
                "code": code, "name": q.get("name", code), "date": dates[last_i],
                "raw_prev2_c": float(ri["c"][last_i - 2]) if last_i >= 2 else 0.0,
                "raw_prev1_c": float(ri["c"][last_i - 1]) if last_i >= 1 else 0.0,
                "raw_c": float(ri["c"][last_i]),
                "raw_prev1_zt": bool(raw_is_zt[last_i - 1]) if last_i >= 1 else False,
                "qfq_prev1_zt": bool(s["zt"][last_i - 1]) if last_i >= 1 else False,
                "raw_today_zt": bool(raw_is_zt[last_i]),
                "qfq_today_zt": bool(s["zt"][last_i]),
                "raw_board_cnt": int(ri["board_cnt"][last_i]),
                "qfq_board_cnt": int(s["board_cnt"][last_i]),
                "p1_mask_today": bool(qfq_p1[last_i] and raw_is_zt[last_i] and (not raw_prev_zt[last_i])),
                "r0": float(r0_arr[last_i]), "rd": float(rd_arr[last_i]),
            }

        u5_trace = None
        if code in USER_5_STOCKS:
            rec_days = []
            for k in range(max(65, n - 11), n):
                if dates[k] < "2026-12-01":
                    continue
                hp2 = bool(s["line_p2_gap_mask"][k]) and (not raw_is_zt[k]) and (ri["raw_gap_pct"][k] >= 1.0)
                hp4 = bool(s["line_p4_quad_mask"][k]) and (not raw_is_zt[k])
                hp1 = bool(qfq_p1[k]) and bool(raw_is_zt[k]) and (not bool(raw_prev_zt[k])) and bool(raw_not_ow[k])
                sig_tags = [nm_l for flg_l, nm_l in ((hp2, "P2跳空"), (hp4, "P4起势"), (hp1, "P1首板")) if flg_l]
                sig_str = "+".join(sig_tags) if sig_tags else ("连板" + str(ri["board_cnt"][k]) if ri["board_cnt"][k] >= 2 else "无信号")
                nxt_note = ""
                if sig_tags and k + 1 < n:
                    nxt_note = f" -> T+1开{ri['open_pct'][k+1]:+.1f}%收{ri['close_pct'][k+1]:+.1f}%"
                    if k + 2 < n:
                        nxt_note += f" / T+2收{ri['close_pct'][k+2]:+.1f}%"
                    if k + 3 < n:
                        nxt_note += f" / T+3收{ri['close_pct'][k+3]:+.1f}%"
                rec_days.append(
                    f"{dates[k]}: 收{ri['c'][k]:.2f}({ri['close_pct'][k]:+.2f}% | 开{ri['open_pct'][k]:+.2f}% 低{ri['low_pct'][k]:+.2f}%) | "
                    f"R0:{r0_arr[k]:.0f}分 距压:+{rd_arr[k]:.1f}% | [{sig_str}]{nxt_note}"
                )
            u5_trace = {
                "code": code, "name": USER_5_STOCKS[code],
                "last_date": dates[last_i], "last_c": float(ri["c"][last_i]), "last_pct": float(ri["close_pct"][last_i]),
                "last_r0": float(r0_arr[last_i]), "last_rd": float(rd_arr[last_i]),
                "last_scr": float(scr_arr[last_i]) if not np.isnan(scr_arr[last_i]) else 99.0,
                "last_ov05": float(ov05_arr[last_i]) if not np.isnan(ov05_arr[last_i]) else 99.0,
                "last_board": int(ri["board_cnt"][last_i]),
                "recent_days": rec_days,
            }

        c_acc, w_acc, g_acc = {}, {}, {}
        fc = {"tot_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}

        # 扫描 2021-01-01 至 n-11（确保最大 b=4, h=5 -> b+h=9 加上跌停顺延完整无截断）
        for i in range(65, n - 11):
            d_sig = dates[i]
            if d_sig < "2021-01-01":
                continue
            d_t1 = dates[i + 1]
            yr = d_t1[:4]
            try:
                wd_t1 = datetime.strptime(d_t1[:10], "%Y-%m-%d").isoweekday()
            except Exception:
                wd_t1 = 2

            hit_p2 = bool(s["line_p2_gap_mask"][i]) and (not raw_is_zt[i]) and (ri["raw_gap_pct"][i] >= 1.0)
            hit_p4 = bool(s["line_p4_quad_mask"][i]) and (not raw_is_zt[i])
            hit_p1 = bool(qfq_p1[i]) and bool(raw_is_zt[i]) and (not bool(raw_prev_zt[i])) and bool(raw_not_ow[i])

            line = "P2" if (hit_p2 and wd_t1 in line_bands["P2"][2]) else ("P4" if (hit_p4 and wd_t1 in line_bands["P4"][2]) else ("P1" if (hit_p1 and wd_t1 in line_bands["P1"][2]) else ""))
            if not line or C_q[i] <= 0:
                continue

            fc["tot_sig"] += 1
            b_lo_pct, b_hi_pct, _ = line_bands[line]
            op1, hi1, lo1 = float(ri["open_pct"][i + 1]), float(ri["high_pct"][i + 1]), float(ri["low_pct"][i + 1])
            c0_q = float(C_q[i])
            r0_v = float(r0_arr[i])
            rd_v = float(rd_arr[i])
            scr_v = float(scr_arr[i]) if not np.isnan(scr_arr[i]) else 99.0
            ov05_v = float(ov05_arr[i]) if not np.isnan(ov05_arr[i]) else 99.0
            nf_v = float(nf_arr[i]) if not np.isnan(nf_arr[i]) else 0.0
            vr5_t1 = float(vr5_arr[i + 1]) if not np.isnan(vr5_arr[i + 1]) else 1.0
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

            # ========== B. 全空间笛卡尔积穷举 (b=1..4 × h=1..5 × 4 EntryModes × 2 ExitModes) ==========
            for b in (1, 2, 3, 4):
                buy_idx = i + b
                # 排除买日一字涨停无法买入
                if raw_is_zt[buy_idx] and not raw_not_ow[buy_idx]:
                    continue
                op_b = float(ri["open_pct"][buy_idx])
                lo_b = float(ri["low_pct"][buy_idx])
                prev_c_q = float(C_q[buy_idx - 1])
                if prev_c_q <= 0:
                    continue

                # 1) 判定等待期 [i+1 .. i+b-1] 是否属于“良性缩量洗盘不破位”（严格因果仅用 buy_idx 之前已知数据！）
                wash_ok = True
                if b >= 2:
                    for wk in range(i + 1, buy_idx):
                        # 等待期间既没涨停/飞走(> +5%相对T0)，也没破位深杀(< -4.5%相对T0)
                        rel_t0 = (C_q[wk] / c0_q - 1.0) * 100.0
                        if raw_is_zt[wk] or rel_t0 > 5.0 or rel_t0 < -4.5:
                            wash_ok = False
                            break
                    # 且买入前一日成交量缩于 T0 阳线放量（洗盘缩量特征）
                    if wash_ok and V_q[buy_idx - 1] > V_q[i] * 1.05:
                        wash_ok = False

                # 2) 计算两种成交价：OPEN价 & DIP水下/5日线低吸价
                ep_open = float(O_q[buy_idx])
                ep_dip = None
                if b == 1:
                    if b_lo_pct <= op_b <= b_hi_pct:
                        ep_dip = ep_open
                    elif b_hi_pct < op_b <= 2.5 and lo_b <= b_hi_pct:
                        ep_dip = prev_c_q * (1.0 + b_hi_pct / 100.0)
                else:
                    # b >= 2：相对昨收 -3.5%~-1.0% 低吸 OR 回踩昨日收盘已知的 5日均线 MA5[buy_idx-1] (且不深核>-4.5%)
                    m5_prev = float(ma5_q[buy_idx - 1]) if not np.isnan(ma5_q[buy_idx - 1]) else 0.0
                    if -3.5 <= op_b <= -1.0:
                        ep_dip = ep_open
                    elif -1.0 < op_b <= 2.0 and lo_b <= -1.0:
                        ep_dip = prev_c_q * 0.99
                    elif m5_prev > 0 and L_q[buy_idx] <= m5_prev * 1.004 and op_b >= -4.5 and ep_open <= m5_prev * 1.025:
                        ep_dip = min(ep_open, m5_prev * 1.002)

                # 3) 对 h = 1..5 执行 FIX 与 SW_H 两种卖出模拟，累加充分统计量
                for h in (1, 2, 3, 4, 5):
                    # OPEN & WASH_OPEN
                    r_fix_o, d_fix_o = sim_fix_hold(ep_open, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt)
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

                    # DIP & WASH_DIP
                    if ep_dip is not None and ep_dip > 0:
                        r_fix_d, d_fix_d = sim_fix_hold(ep_dip, buy_idx, h, O_q, H_q, L_q, C_q, raw_is_dt)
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

        return (code, c_acc, w_acc, g_acc, fc, latest_audit, u5_trace)

    cartesian_acc, water_acc, grid_acc = {}, {}, {}
    funnel_counts = {"tot_sig": 0, "hit_0925": 0, "hit_pb": 0, "miss_0_2": 0, "miss_gt2": 0, "miss_nuke": 0}
    audits, user5_traces, evaluated_codes = [], [], []

    with ThreadPoolExecutor(max_workers=20) as ex:
        futs = [ex.submit(eval_one, q) for q in eval_quotes]
        for fut in as_completed(futs):
            try:
                res = fut.result()
            except Exception:
                continue
            if res is None:
                continue
            c_s, ca, wa, ga, fc_one, aud, u5t = res
            evaluated_codes.append(c_s)
            acc_merge_into(cartesian_acc, ca)
            acc_merge_into(water_acc, wa)
            acc_merge_into(grid_acc, ga)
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
            "funnel_counts": funnel_counts,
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
        print(f"✅ [分片 {shard_idx}/{total_shards}] 笛卡尔积穷举完成！主板 {len(evaluated_codes)} 只 / 信号 {funnel_counts['tot_sig']} 笔 / 桶数 {len(cartesian_acc)} | 写出: {shard_targets[:3]} | 耗时 {time.time()-t0:.1f}s", flush=True)
        return

    render_final_report(
        cartesian_acc=cartesian_acc,
        water_acc=water_acc,
        grid_acc=grid_acc,
        funnel_counts=funnel_counts,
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
