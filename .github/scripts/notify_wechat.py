#!/usr/bin/env python3
"""
D-WatchList 全自动微信(PushPlus)战报、APK直链与报错提醒脚本 (V2)
- 纯 Python 标准库实现，0 外部依赖，~1秒跑完
- 复用仓库现有 Secret: PUSHPLUS_TOKEN（微信推送）
- 升级能力：
  1. 安卓 APK 编译完成时，自动反查最新 Releases 里的 .apk 一键下载直链贴进微信
  2. 任意核心工作流/手机自动验收报错时，自动反查失败步骤名秒推微信
  3. 盘中例行刷数成功 & 日常手机验收通过静音防刷屏
"""

import json
import os
import sys
import urllib.error
import time
import urllib.request
from datetime import datetime, timedelta, timezone


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")


def bj_hour_min() -> tuple[int, int]:
    now = datetime.now(timezone.utc) + timedelta(hours=8)
    return now.hour, now.minute


def gh_get_json(url: str, gh_token: str):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "D-WatchList-WeChat-Notifier-V2",
    }
    if gh_token:
        headers["Authorization"] = f"Bearer {gh_token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=12) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def fetch_failed_steps(repo: str, run_id: str, gh_token: str) -> list[str]:
    if not (repo and run_id and gh_token):
        return []
    try:
        data = gh_get_json(f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/jobs", gh_token)
        failed = []
        for job in data.get("jobs", []):
            if job.get("conclusion") == "failure":
                steps = [
                    s.get("name", "")
                    for s in job.get("steps", [])
                    if s.get("conclusion") == "failure"
                ]
                if steps:
                    failed.append(f"{job.get('name', 'job')} -> {', '.join(steps)}")
                else:
                    failed.append(job.get("name", "job"))
        return failed
    except Exception as exc:
        print(f"[warn] 拉取失败步骤详情跳过: {exc}")
        return []


def fetch_latest_apk_link(repo: str, gh_token: str) -> tuple[str, str]:
    """查找最新发布的 .apk 附件直链，返回 (tag_name, download_url)"""
    if not repo:
        return "", ""
    try:
        releases = gh_get_json(f"https://api.github.com/repos/{repo}/releases?per_page=8", gh_token)
        if not isinstance(releases, list):
            return "", ""
        for rel in releases:
            for asset in rel.get("assets", []):
                if str(asset.get("name", "")).lower().endswith(".apk"):
                    return str(rel.get("tag_name", "")), str(asset.get("browser_download_url", ""))
    except Exception as exc:
        print(f"[warn] 查询最新 APK 链接跳过: {exc}")
    return "", ""


def send_pushplus(token: str, title: str, content: str) -> bool:
    for _att in range(3):
        if _send_pushplus_once(token, title, content):
            return True
        if _att < 2:
            print(f"[PushPlus] 第{_att + 1}次未返回200(疑似频控)，等待38秒后自动重试...", flush=True)
            time.sleep(38)
    return False


def _send_pushplus_once(token: str, title: str, content: str) -> bool:
    url = "https://www.pushplus.plus/send"
    payload = json.dumps(
        {
            "token": token.strip(),
            "title": title[:95],
            "content": content,
            "template": "markdown",
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            res = json.loads(body)
            code = res.get("code")
            msg = res.get("msg", "")
            print(f"[PushPlus] code={code} msg={msg}")
            return code == 200
    except urllib.error.HTTPError as exc:
        print(f"[PushPlus] HTTP 错误 {exc.code}: {exc.read().decode('utf-8', errors='replace')[:200]}")
        return False
    except Exception as exc:
        print(f"[PushPlus] 发送异常: {exc}")
        return False


def build_message() -> tuple[bool, str, str]:
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "zgdlg123-hub/D-WatchList")
    now_str = bj_now_str()

    if event_name == "push":
        print("[skip] notify_wechat 代码推送不发例行测试消息，静默跳过。")
        return False, "", ""
    if event_name == "workflow_dispatch":
        custom_msg = os.environ.get("TEST_MSG", "").strip()
        if not custom_msg:
            custom_msg = (
                "V4 阶段1自动化组件已成功上线！\n\n"
                "- **网页防炸保险丝**：发布前自动体检 DOM 与数据，坏包自动阻断保护线上旧版。\n"
                "- **手机真机模拟验收**：每次改网页自动模拟 390×844 手机点击四页面并截图归档。\n"
                "- **APK 微信直链**：以后编完安卓包，微信直接弹出 `.apk` 一键下载链接。"
            )
        title = "✅ D-WatchList V4 微信通知已升级"
        content = (
            f"### 🎉 D-WatchList V4 自动守护已就位\n\n"
            f"- **时间**：{now_str}\n"
            f"- **触发方式**：`{event_name}`\n\n"
            f"{custom_msg}\n"
        )
        return True, title, content

    wf_name = os.environ.get("WR_NAME", "未知工作流").strip()
    wf_conclusion = os.environ.get("WR_CONCLUSION", "unknown").strip().lower()
    wf_event = os.environ.get("WR_EVENT", "").strip().lower()
    wf_run_num = os.environ.get("WR_RUN_NUMBER", "").strip()
    wf_run_id = os.environ.get("WR_RUN_ID", "").strip()
    wf_sha = os.environ.get("WR_HEAD_SHA", "")[:7]
    raw_msg = (os.environ.get("WR_COMMIT_MSG") or "").strip()
    wf_msg = raw_msg.splitlines()[0][:80] if raw_msg else ""
    wf_url = os.environ.get("WR_HTML_URL", "")
    gh_token = os.environ.get("GH_TOKEN", "")

    if wf_conclusion in ("cancelled", "skipped", "neutral"):
        print(f"[skip] 工作流 {wf_name} #{wf_run_num} 为 {wf_conclusion}，静默跳过。")
        return False, "", ""

    is_success = wf_conclusion == "success"
    is_apk_wf = ("编译安卓" in wf_name) or ("APK" in wf_name.upper())
    is_lab_wf = any(k in wf_name for k in ("量化实验室", "回测", "盲测", "穷举", "压力测试", "grid"))

    # V49.8 微信推送彻底瘦身：
    # 日常所有定时/例行工作流(hold_monitor/market_vault_sync/auto_brief_and_review/system.yml/mobile_qa_guard)成功一律静音！
    # 仅 3 种情况放行微信：① 任何工作流报错/超时 ② 安卓APK编译完成发直链 ③ 手动触发量化回测实验室跑完发战报
    if is_success:
        allow_success_push = is_apk_wf or (is_lab_wf and wf_event == "workflow_dispatch")
        if not allow_success_push:
            print(f"[skip] V49.8瘦身静音：例行工作流 {wf_name} #{wf_run_num} ({wf_event}) 成功，不刷系统回执。")
            return False, "", ""

    short_wf = wf_name.split("（")[0].strip()
    extra_block = ""
    if is_success:
        title = f"✅ {short_wf} 已完成 (#{wf_run_num})"
        status_line = "✅ **运行成功**"
        if is_apk_wf:
            tag, apk_url = fetch_latest_apk_link(repo, gh_token)
            if apk_url:
                extra_block = f"\n- **📲 安卓安装包直链 ({tag})**：[点击直接下载 DualCockpit_Android.apk]({apk_url})\n"
        action_tip = "最新报告与截图将在几分钟内自动同步至云盘，直接回 Gemini 发 **「看报告」** 即可自动解读。"
    else:
        title = f"❌ {short_wf} 运行报错 (#{wf_run_num})"
        status_line = f"❌ **运行异常：`{wf_conclusion}`**"
        failed_steps = fetch_failed_steps(repo, wf_run_id, gh_token)
        if failed_steps:
            fail_lines = "\n".join(f"  - {s}" for s in failed_steps)
            extra_block = f"\n- **报错位置**：\n{fail_lines}\n"
        action_tip = "完整报错日志已自动抓入云盘，**不用截图、不用翻网页**，直接回 Gemini 发 **「查报错」** 即可自动定位并修复！"

    content = (
        f"### {title}\n\n"
        f"- **结果**：{status_line}\n"
        f"- **工作流**：{wf_name}\n"
        f"- **时间**：{now_str}\n"
        f"- **触发方式**：`{wf_event or 'manual'}`\n"
        f"- **对应提交**：`{wf_sha}` {wf_msg}"
        f"{extra_block}\n\n"
        f"> 👉 {action_tip}\n"
    )
    if wf_url:
        content += f"\n[查看 GitHub 运行详情]({wf_url})\n"

    return True, title, content


def main() -> int:
    should_send, title, content = build_message()
    if not should_send:
        return 0

    raw_token = os.environ.get("PUSHPLUS_TOKEN", "").strip()
    if not raw_token:
        print("[warn] 仓库 Secrets 中未配置 PUSHPLUS_TOKEN，跳过微信发送。")
        return 0

    tokens = [t.strip() for t in raw_token.replace(";", ",").split(",") if t.strip()]
    ok_any = False
    for tok in tokens:
        if send_pushplus(tok, title, content):
            ok_any = True

    print(f"[done] 微信推送结束，成功={ok_any}，标题={title}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
