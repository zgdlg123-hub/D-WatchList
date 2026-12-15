#!/usr/bin/env python3
"""
D-WatchList 全自动微信(PushPlus)战报与报错提醒脚本
- 纯 Python 标准库实现，0 外部依赖，~1秒跑完
- 复用仓库现有 Secret: PUSHPLUS_TOKEN（微信推送）
- 失败工作流自动反查失败步骤名并推送到微信，引导用户去 Gemini 说「看报告」
"""

import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone


def bj_now_str() -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S")


def bj_hour_min() -> tuple[int, int]:
    now = datetime.now(timezone.utc) + timedelta(hours=8)
    return now.hour, now.minute


def fetch_failed_steps(repo: str, run_id: str, gh_token: str) -> list[str]:
    if not (repo and run_id and gh_token):
        return []
    url = f"https://api.github.com/repos/{repo}/actions/runs/{run_id}/jobs"
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {gh_token}",
            "User-Agent": "D-WatchList-WeChat-Notifier",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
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


def send_pushplus(token: str, title: str, content: str) -> bool:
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
    """返回 (是否需要发送, title, markdown_content)"""
    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "zgdlg123-hub/D-WatchList")
    now_str = bj_now_str()

    # 场景 1：首次上线自动推送 / 手动测试
    if event_name in ("push", "workflow_dispatch"):
        custom_msg = os.environ.get("TEST_MSG", "").strip()
        if not custom_msg:
            custom_msg = (
                "V3 全自动双向中枢 + 微信提醒已彻底打通！\n\n"
                "- **何时提醒**：6年回测完成、安卓APP编译完成、手动/尾盘/盘后选股完成，以及**任意工作流报错**时立刻弹微信。\n"
                "- **盘中静默**：盘中例行刷数成功不打扰，报错秒推。\n"
                "- **下一步操作**：收到提醒后，直接打开 Gemini 发三个字 **「看报告」**，AI 自动读取全部报告并给出修改方案。"
            )
        title = "✅ D-WatchList 微信自动提醒已上线"
        content = (
            f"### 🎉 D-WatchList 全自动闭环连通成功\n\n"
            f"- **时间**：{now_str}\n"
            f"- **触发方式**：`{event_name}`\n\n"
            f"{custom_msg}\n"
        )
        return True, title, content

    # 场景 2：workflow_run 监听到三大核心工作流运行结束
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

    # 被新提交顶掉取消的运行不打扰
    if wf_conclusion == "cancelled":
        print(f"[skip] 工作流 {wf_name} #{wf_run_num} 为 cancelled，静默跳过。")
        return False, "", ""

    is_success = wf_conclusion == "success"
    is_system_wf = "三核实战选股与盯盘" in wf_name

    # system.yml 盘中定时刷数成功时防刷屏：仅在 14:20 之后（尾盘选股/盘后收盘）或手动触发时发微信；报错必发
    if is_system_wf and is_success and wf_event == "schedule":
        hh, mm = bj_hour_min()
        if (hh, mm) < (14, 20):
            print(f"[skip] 盘中定时保鲜成功 ({hh:02d}:{mm:02d})，防刷屏静默跳过。")
            return False, "", ""

    short_wf = wf_name.split("（")[0].strip()
    if is_success:
        title = f"✅ {short_wf} 已完成 (#{wf_run_num})"
        status_line = "✅ **运行成功**"
        action_tip = "最新战报与 TXT 报告将在几分钟内自动同步至云盘，直接打开 Gemini 说 **「看报告」** 即可自动解读。"
        fail_block = ""
    else:
        title = f"❌ {short_wf} 运行报错 (#{wf_run_num})"
        status_line = f"❌ **运行异常：`{wf_conclusion}`**"
        failed_steps = fetch_failed_steps(repo, wf_run_id, gh_token)
        if failed_steps:
            fail_lines = "\n".join(f"  - {s}" for s in failed_steps)
            fail_block = f"\n- **报错位置**：\n{fail_lines}\n"
        else:
            fail_block = ""
        action_tip = "完整报错日志已由 V3 中枢自动抓入云盘，**不用截图、不用翻网页**，直接去 Gemini 说 **「查报错」** 即可自动定位并修复！"

    content = (
        f"### {title}\n\n"
        f"- **结果**：{status_line}\n"
        f"- **工作流**：{wf_name}\n"
        f"- **时间**：{now_str}\n"
        f"- **触发方式**：`{wf_event or 'manual'}`\n"
        f"- **对应提交**：`{wf_sha}` {wf_msg}"
        f"{fail_block}\n\n"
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
        print("[warn] 仓库 Secrets 中未配置 PUSHPLUS_TOKEN，跳过微信发送（不影响任务正常结束）。")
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
