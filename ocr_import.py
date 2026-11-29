import datetime
import glob
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
import requests
from rapidocr_onnxruntime import RapidOCR

INBOX_DIR = "ocr_inbox"
POOL_FILE = "stock_pool.json"
RESULT_FILE = "ocr_last_result.json"
BJ_TZ = datetime.timezone(datetime.timedelta(hours=8))

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "Mozilla/5.0"})


def build_stock_dict():
    syms = []
    for r in [(600000, 602000), (603000, 604000), (605000, 606000)]:
        syms.extend(f"sh{i:06d}" for i in range(r[0], r[1]))
    for r in [(1, 1000), (1200, 1400), (2001, 3000), (3001, 3100), (300001, 301700)]:
        syms.extend(f"sz{i:06d}" for i in range(r[0], r[1]))

    batches = [syms[i:i + 100] for i in range(0, len(syms), 100)]
    code_to_name = {}
    name_to_code = {}

    def fetch_batch(batch):
        out = []
        try:
            resp = SESSION.get("https://qt.gtimg.cn/q=" + ",".join(batch), timeout=8)
            text = resp.content.decode("gbk", errors="ignore")
            for line in text.strip().splitlines():
                if '="' not in line:
                    continue
                parts = line.split('="', 1)[1].rstrip('";').split("~")
                if len(parts) > 4 and parts[1] and parts[2]:
                    out.append((parts[2].strip(), parts[1].strip()))
        except Exception:
            pass
        return out

    with ThreadPoolExecutor(max_workers=12) as ex:
        for pairs in ex.map(fetch_batch, batches):
            for code, name in pairs:
                code_to_name[code] = name
                clean_name = re.sub(r"\s+", "", name)
                name_to_code[clean_name] = code

    return code_to_name, name_to_code


def main():
    os.makedirs(INBOX_DIR, exist_ok=True)
    imgs = []
    for ext in ("*.jpg", "*.jpeg", "*.png", "*.webp"):
        imgs.extend(glob.glob(os.path.join(INBOX_DIR, ext)))

    if not imgs:
        print("ocr_inbox 中暂无待识别截图，跳过 OCR。")
        return

    print(f"发现 {len(imgs)} 张截图，正在启动免费中文 OCR...", flush=True)
    code_to_name, name_to_code = build_stock_dict()
    sorted_names = sorted(name_to_code.keys(), key=len, reverse=True)
    ocr = RapidOCR()

    found = {}
    for img_path in sorted(imgs):
        try:
            result, _ = ocr(img_path)
            lines = [str(item[1]).strip() for item in (result or []) if len(item) >= 2]
            print(f"截图 {os.path.basename(img_path)} 识别到 {len(lines)} 行文字", flush=True)

            for raw_line in lines:
                line = re.sub(r"\s+", "", raw_line)
                for m in re.findall(r"(?<!\d)((?:60[0135]|00[0123]|30[01])\d{3})(?!\d)", line):
                    if m in code_to_name:
                        found[m] = code_to_name[m]

                for nm in sorted_names:
                    if len(nm) >= 3:
                        if nm in line:
                            found[name_to_code[nm]] = nm
                    elif len(nm) == 2 and line == nm:
                        found[name_to_code[nm]] = nm
        except Exception as e:
            print(f"识别 {img_path} 异常：{e}", flush=True)
        finally:
            try:
                os.remove(img_path)
            except Exception:
                pass

    today_str = datetime.datetime.now(BJ_TZ).strftime("%Y-%m-%d")
    try:
        with open(POOL_FILE, "r", encoding="utf-8") as f:
            pool = json.load(f)
    except Exception:
        pool = []

    exist_codes = {str(x.get("code", "")).strip() for x in pool}
    added = []
    for code, name in found.items():
        if code not in exist_codes:
            pool.insert(0, {
                "code": code,
                "name": name,
                "group": "截图导入",
                "source": "manual",
                "added_date": today_str,
            })
            exist_codes.add(code)
            added.append(f"{name}({code})")

    with open(POOL_FILE, "w", encoding="utf-8") as f:
        json.dump(pool, f, ensure_ascii=False, indent=2)

    summary = {
        "recognized": [f"{n}({c})" for c, n in found.items()],
        "added": added,
        "time": datetime.datetime.now(BJ_TZ).strftime("%H:%M:%S"),
    }
    with open(RESULT_FILE, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)

    print(f"✅ OCR 完成：共认出 {len(found)} 只，新入池 {len(added)} 只 -> {added}", flush=True)


if __name__ == "__main__":
    main()