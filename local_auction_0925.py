#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
local_auction_0925.py — Windows 本机零延迟 09:25 竞价秒报 + 09:32 V50.0 防出货复核
彻底摆脱 GitHub Actions 早盘排队晚点（如 10:08 才推送），2~3 秒在本机直出完整战报！
纯 Python 标准库，0 外部依赖。
"""

import argparse
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def bj_now() -> datetime:
    return datetime.now(timezone.utc) + timedelta(hours=8)


def safe_git_pull() -> None:
    print("🔄 [1/3] 正在同步 GitHub 最新选股底池 (git pull --ff-only origin main)...", flush=True)
    try:
        proc = subprocess.run(
            ["git", "pull", "--ff-only", "origin", "main"],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=15,
        )
        msg = (proc.stdout or proc.stderr or "").strip()
        if proc.returncode == 0:
            print(f"✅ 仓库已同步: {msg or 'Already up to date.'}", flush=True)
        else:
            print(f"⚠️ 同步跳过（保留本地文件继续运行）: {msg[:200]}", flush=True)
    except Exception as exc:
        print(f"⚠️ 同步异常（继续使用本地最新数据运行）: {exc}", flush=True)


def resolve_pushplus_token() -> str:
    tok = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if tok:
        return tok
    tok_file = BASE_DIR / "local_pushplus_token.txt"
    if tok_file.is_file():
        try:
            return tok_file.read_text(encoding="utf-8").strip()
        except Exception:
            return ""
    return ""


def run_once(stage_label: str, dry_run: bool, force_v50: bool) -> int:
    script_path = BASE_DIR / ".github" / "scripts" / "auction_brief_0926.py"
    env = os.environ.copy()
    env["GITHUB_EVENT_NAME"] = "local_windows"
    env["PYTHONUTF8"] = "1"
    if dry_run:
        env["AUCTION_DRY_RUN"] = "1"
    if force_v50:
        env["FORCE_V50_LOCK_CHECK"] = "1"
    tok = resolve_pushplus_token()
    if tok:
        env["PUSHPLUS_TOKEN"] = tok

    t0 = time.perf_counter()
    print(f"\n⚡ [{stage_label}] 开始拉取腾讯实时五档盘口并执行风控扫描...", flush=True)
    proc = subprocess.run(
        [sys.executable, str(script_path)],
        cwd=str(BASE_DIR),
        env=env,
    )
    dt = time.perf_counter() - t0
    print(f"⏱️ [{stage_label}] 执行完成，耗时 {dt:.2f} 秒 (exit={proc.returncode})", flush=True)
    return int(proc.returncode)


def open_report_in_notepad() -> None:
    rep = BASE_DIR / "docs" / "auction_brief_0926_latest.txt"
    if rep.is_file() and os.name == "nt":
        try:
            subprocess.Popen(["notepad.exe", str(rep)])
        except Exception:
            pass


def main() -> int:
    parser = argparse.ArgumentParser(description="D-WatchList Windows 本机零延迟 09:25 竞价与 09:32 出货锁秒报")
    parser.add_argument("--mode", choices=["auto", "0925", "0932"], default="auto", help="运行模式: auto/0925/0932")
    parser.add_argument("--wait-0932", action="store_true", help="若当前在 09:25~09:32 之间，跑完 09:25 后自动等到 09:32:05 复核出货锁")
    parser.add_argument("--no-pull", action="store_true", help="跳过 git pull 同步")
    parser.add_argument("--dry-run", action="store_true", help="仅终端预演打印，不覆盖报告文件也不推送微信")
    parser.add_argument("--open-report", action="store_true", help="完成后用记事本打开战报")
    args = parser.parse_args()

    now_dt = bj_now()
    print("=" * 72)
    print(f"🚀 D-WatchList 本机零延迟竞价引擎 | 北京时间 {now_dt.strftime('%Y-%m-%d %H:%M:%S')} | mode={args.mode}")
    print("=" * 72)

    if not args.no_pull:
        safe_git_pull()

    force_v50 = args.mode == "0932"
    stage_label = "09:32 V50.0放量破均复核" if force_v50 else ("09:25 竞价直入带" if args.mode == "0925" else "本机即时扫描")
    rc = run_once(stage_label, dry_run=args.dry_run, force_v50=force_v50)

    if args.wait_0932 and rc == 0:
        cur = bj_now()
        target = cur.replace(hour=9, minute=32, second=5, microsecond=0)
        if cur < target and (cur.hour == 9 and cur.minute >= 24):
            wait_sec = (target - cur).total_seconds()
            print(f"\n⏳ 已开启 --wait-0932：将在 {wait_sec:.0f} 秒后（09:32:05）自动复核 V50.0 放量破均出货锁...", flush=True)
            time.sleep(wait_sec)
            rc = run_once("09:32 V50.0放量破均复核", dry_run=args.dry_run, force_v50=True)

    if args.open_report and not args.dry_run:
        open_report_in_notepad()

    return rc


if __name__ == "__main__":
    sys.exit(main())
