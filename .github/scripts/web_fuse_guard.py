#!/usr/bin/env python3
"""
D-WatchList V4 网页防炸保险丝 & 数据新鲜度体检 (Module 5)
- 纯 Python 标准库，~0.3 秒完成
- 挂载在 system.yml 提交推送网页之前：
  1. 若 docs/index.html 体积异常、DOM 残缺或未闭合，立即熔断阻断推送，保住线上健康旧版
  2. 若 docs/data.json 损坏/空壳，立即熔断阻断推送
  3. 输出体检报告至 docs/fuse_guard_report.txt（自动同步至云盘报告池）
"""

import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def main() -> int:
    now_dt = bj_now()
    now_str = now_dt.strftime("%Y-%m-%d %H:%M:%S CST")
    html_path = Path("docs/index.html")
    data_path = Path("docs/data.json")
    report_path = Path("docs/fuse_guard_report.txt")

    errors: list[str] = []
    warnings: list[str] = []
    stats: list[str] = []

    # 1. 校验 docs/index.html 完整性与核心 DOM
    if not html_path.exists():
        errors.append("缺少编译产物 docs/index.html")
    else:
        html_size = html_path.stat().st_size
        stats.append(f"docs/index.html 体积: {html_size // 1024} KB")
        if html_size < 200 * 1024:
            errors.append(f"docs/index.html 体积异常过小 ({html_size // 1024} KB < 200 KB)，疑似编译截断")
        else:
            html_text = html_path.read_text(encoding="utf-8", errors="replace")
            tail_low = html_text[-1200:].lower()
            if "</html>" not in tail_low:
                errors.append("docs/index.html 尾部缺少 </html> 闭合标签，疑似写入中断")
            required_markers = [
                ("v49TopShell", "V49.0 极简高密度主控顶栏"),
                ("liveAlertRiskCabin", "第二顺位常驻实时提醒与持仓风控舱"),
                ("dualRowFilterCabin", "第三顺位双排条件总池筛选舱"),
                ("v49MainGrid", "第四顺位双栏独立视口"),
                ("rightDetailCabin", "右栏一屏固定全能详情舱"),
                ("shareExportModal", "左右独立4模式复制与2x高清截图中心"),
                ("ledgerDrawerModal", "页内整合账本与复盘三合一抽屉"),
                ("settingsToolboxModal", "页内整合7套主题与原子升级设置中心"),
            ]
            for marker, label in required_markers:
                if marker not in html_text:
                    errors.append(f"docs/index.html 缺少核心组件 {label} ({marker})")

    # 2. 校验 docs/data.json 合法性与数据量
    if not data_path.exists():
        errors.append("缺少核心数据文件 docs/data.json")
    else:
        data_size = data_path.stat().st_size
        stats.append(f"docs/data.json 体积: {data_size // 1024} KB")
        if data_size < 1024:
            errors.append(f"docs/data.json 体积过小 ({data_size} B)，疑似抓取空壳")
        else:
            try:
                raw_obj = json.loads(data_path.read_text(encoding="utf-8"))
                if not isinstance(raw_obj, (dict, list)) or len(raw_obj) == 0:
                    errors.append("docs/data.json 解析为空对象")
                elif isinstance(raw_obj, dict):
                    row_cnt = None
                    for k in ("rows", "stocks", "items", "watch_list", "pool", "data"):
                        val = raw_obj.get(k)
                        if isinstance(val, list):
                            row_cnt = len(val)
                            stats.append(f"docs/data.json 股票条目({k}): {row_cnt} 只")
                            break
                    if row_cnt is not None and row_cnt == 0:
                        warnings.append("docs/data.json 当前股票池条目数为 0（如为周末/空仓日属正常，盘中请留意数据源）")
                    upd = raw_obj.get("updated_at") or raw_obj.get("generated_at") or raw_obj.get("update_time") or ""
                    if upd:
                        stats.append(f"数据时间戳: {upd}")
            except Exception as exc:
                errors.append(f"docs/data.json JSON 解析失败: {exc}")

    # 3. 写入保险丝体检报告
    status_label = "PASS (安全放行)" if not errors else "BLOCKED (已熔断拦截，线上旧版受保护)"
    lines = [
        f"# D-WatchList 网页防炸保险丝体检报告",
        f"- 体检时间: {now_str}",
        f"- 最终结论: {status_label}",
        "",
        "## 核心指标",
    ]
    lines.extend(f"- {s}" for s in stats)
    if warnings:
        lines.append("\n## 提示/预警")
        lines.extend(f"- [WARN] {w}" for w in warnings)
    if errors:
        lines.append("\n## 致命拦截原因（已阻断发布）")
        lines.extend(f"- [FATAL] {e}" for e in errors)

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n".join(lines))
    if errors:
        print("\n❌ [FUSE_GUARD] 触发网页防炸熔断！本次 git push 已被阻断，线上旧版网页安全不受影响。")
        return 1

    print("\n✅ [FUSE_GUARD] 全部防炸保险丝校验通过，准予发布上线。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
