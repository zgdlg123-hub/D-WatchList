import datetime
import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

ACTIVE_KEYS = ("突", "攻", "推", "吸")

# 东财多节点（国内IP或未限流时优先取原生行业与历史真实成交额）
EM_PUSH_HOSTS = [
    "https://82.push2.eastmoney.com",
    "https://29.push2.eastmoney.com",
    "https://79.push2.eastmoney.com",
    "https://push2.eastmoney.com",
]
EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]

# 24只腾讯100%稳定可拉的主流行业ETF（仅保留高专一词作客观相关性双重核验辅配）
SECTOR_ETFS = [
    ("sh512480", "半导体ETF", ("半导", "芯片", "微电", "晶圆", "光刻", "封测")),
    ("sh512660", "军工ETF", ("军工", "海防", "成飞", "航发", "航空", "航天", "兵器", "船舶", "防务", "中航")),
    ("sh512010", "医药ETF", ("医药", "药业", "制药", "中药", "疫苗", "国药", "同仁堂")),
    ("sh512170", "医疗ETF", ("医疗", "器械", "诊断", "医院", "口腔", "眼科", "体检")),
    ("sh512880", "证券ETF", ("证券", "期货", "券商")),
    ("sh512800", "银行ETF", ("银行", "农商行", "城商行")),
    ("sh512200", "地产ETF", ("地产", "置业", "万科", "保利", "蛇口", "大名城", "陆家嘴", "城建")),
    ("sh512400", "有色ETF", ("有色", "矿业", "黄金", "铜业", "铝业", "稀土", "钨业", "钼业", "锡业", "锌业", "铅锌", "锂业")),
    ("sh515220", "煤炭ETF", ("煤炭", "煤业", "焦煤", "焦化", "煤电", "神华", "陕煤", "兖矿")),
    ("sh515210", "钢铁ETF", ("钢铁", "特钢", "钢构", "轧钢", "宝钢", "鞍钢", "河钢")),
    ("sh516020", "化工ETF", ("化工", "化学", "石化", "化纤", "聚氨", "钛白", "氯碱", "农药", "化肥")),
    ("sh515790", "光伏ETF", ("光伏", "硅业", "硅片", "逆变器", "通威", "隆基")),
    ("sz159755", "电池ETF", ("电池", "锂电", "隔膜", "电解液", "宁德")),
    ("sh561560", "电力ETF", ("电力", "水电", "火电", "核电", "热电", "电网", "发电", "燃气")),
    ("sh516110", "汽车ETF", ("汽车", "客车", "重汽", "汽配", "轮胎", "车业")),
    ("sh515170", "食品饮料ETF", ("食品", "乳业", "肉业", "调味", "饮料", "零食", "烘焙", "伊利", "海天")),
    ("sh512690", "酒ETF", ("茅台", "五粮液", "老窖", "汾酒", "酒业", "啤酒", "黄酒", "洋河", "古井", "舍得", "水井坊", "酒鬼")),
    ("sh512980", "传媒ETF", ("传媒", "出版", "影视", "广电", "游戏", "广告", "报业", "院线")),
    ("sh512720", "计算机ETF", ("软件", "信安", "网安", "算力", "用友", "金山")),
    ("sh515880", "通信ETF", ("通信", "通讯", "光纤", "光缆", "联通", "移动", "电信")),
    ("sz159732", "消费电子ETF", ("立讯", "歌尔", "蓝思", "声学", "面板", "京东方")),
    ("sh516750", "建材ETF", ("建材", "水泥", "玻璃", "防水", "管业", "涂料", "陶瓷")),
    ("sh516970", "基建ETF", ("建筑", "建工", "路桥", "铁建", "交建", "电建", "中铁", "中建", "隧道", "港口", "高速")),
    ("sz159865", "农业ETF", ("农业", "农牧", "牧业", "养殖", "种业", "粮食", "饲料", "渔业", "畜牧", "糖业")),
]
BROAD_BENCHMARKS = [
    ("sh000905", "中证500基准"),
    ("sh000852", "中证1000基准"),
]

_TLS = threading.local()
_EM_LOCK = threading.Lock()
_EM_FAILS = 0
_EM_DISABLED = False
_ACTIVE_PUSH_HOST = None
_ACTIVE_HIS_IDX = 0
_HY_CACHE = {}

_ETF_LOCK = threading.Lock()
_ETF_LOADED = False
_ETF_CLOSE_MAP = {}
_ETF_RET_DF = None
_ETF_NAME_MAP = {sym: nm for sym, nm, _ in SECTOR_ETFS}
for _bsym, _bnm in BROAD_BENCHMARKS:
    _ETF_NAME_MAP[_bsym] = _bnm


def get_session():
    """线程隔离连接池，避免多线程并发抓取时共享 Session 产生争抢或异常"""
    sess = getattr(_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=20, pool_maxsize=20)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        sess.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": "https://quote.eastmoney.com/",
            "Accept": "*/*",
            "Accept-Language": "zh-CN,zh;q=0.9",
        })
        _TLS.session = sess
    return sess


def env_flag(name, default=True):
    val = os.environ.get(name, "").strip().lower()
    if val == "":
        return default
    return val in ("true", "1", "yes", "on")


def to_float(val, default=0.0):
    try:
        if val in ("", None, "-"):
            return default
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def clean_num(v, ndigits=2):
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return round(f, ndigits)
    except Exception:
        return None


def get_bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def calc_from_open(now_bj):
    """将 9:25-9:29 集合竞价纳入早盘排雷期（返回1，触发 EARLY_BAN）"""
    hm = now_bj.hour * 60 + now_bj.minute
    if hm < 9 * 60 + 25 or hm >= 15 * 60:
        return 240
    if hm < 9 * 60 + 30:
        return 1
    if hm <= 11 * 60 + 30:
        return max(1, hm - (9 * 60 + 30))
    if hm < 13 * 60:
        return 120
    return min(240, 120 + (hm - 13 * 60))


def get_time_phase(is_live_intraday, from_open):
    """交易时段状态机：EARLY_BAN(9:25-10:00) / INTRADAY(10:00-14:30) / TAIL_CONFIRM(14:30-15:00) / AFTER_HOURS"""
    if not is_live_intraday:
        return "AFTER_HOURS"
    if from_open < 30:
        return "EARLY_BAN"
    if from_open < 210:
        return "INTRADAY"
    return "TAIL_CONFIRM"


def expected_vol_ratio(m):
    if m <= 5:
        r = 0.0325 + 0.0125 * m
    elif m <= 15:
        r = 0.095 + (m - 5) * 0.01
    elif m <= 30:
        r = 0.195 + (m - 15) * 0.007
    elif m <= 60:
        r = 0.30 + (m - 30) * 0.005
    elif m <= 120:
        r = 0.45 + (m - 60) * 0.002833
    elif m <= 180:
        r = 0.62 + (m - 120) * 0.0025
    else:
        r = 0.77 + (m - 180) * 0.003833
    return max(r, 0.045)


def code_to_symbol(code):
    c = str(code).strip()
    if c.startswith(("sh", "sz")):
        return c.lower()
    return f"sh{c}" if c.startswith(("6", "9")) else f"sz{c}"


def symbol_to_secid(symbol):
    code = symbol[2:]
    return f"1.{code}" if symbol.startswith("sh") else f"0.{code}"


def gen_mainboard_symbols():
    """仅生成沪深主板 60xxxx / 00xxxx 股票代码（严格剔除创业板/科创板/北交所）"""
    syms = []
    for r in [(600000, 602000), (603000, 604000), (605000, 606000)]:
        syms.extend(f"sh{i:06d}" for i in range(r[0], r[1]))
    for r in [(1, 1000), (1200, 2000), (2001, 3000), (3000, 4000)]:
        syms.extend(f"sz{i:06d}" for i in range(r[0], r[1]))
    return syms


# ==================== 数据源层（东财优先 + 腾讯24行业ETF客观联动代理） ====================

def fetch_qt_batch(symbols):
    if not symbols:
        return {}
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    try:
        resp = get_session().get(url, timeout=10)
        text = resp.content.decode("gbk", errors="ignore")
    except Exception:
        return out
    for line in text.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.replace("v_", "").strip()
        body = right.rstrip('";')
        parts = body.split("~")
        if len(parts) < 48:
            continue
        price = to_float(parts[3])
        prev_c = to_float(parts[4])
        open_p = to_float(parts[5])
        vol = to_float(parts[6])
        high = to_float(parts[33])
        low = to_float(parts[34])
        amt = to_float(parts[37]) * 10000.0
        turnover = to_float(parts[38])
        pe_ttm = to_float(parts[39], default=1.0)
        float_mv = to_float(parts[44])
        zt_p = to_float(parts[47])
        ts = parts[30] if len(parts) > 30 else ""
        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else ""
        if price <= 0 or open_p <= 0 or vol <= 0:
            continue
        if turnover > 0:
            capital = vol / (turnover / 100.0)
        elif float_mv > 0:
            capital = (float_mv * 1e8 / price) / 100.0
        else:
            capital = 1.0
        if float_mv <= 0 and capital > 1.0:
            float_mv = capital * price / 1e6
        out[sym] = {
            "symbol": sym,
            "code": parts[2],
            "name": parts[1],
            "date": date_str,
            "open": open_p,
            "high": high,
            "low": low,
            "close": price,
            "prev_close": prev_c,
            "vol": vol,
            "amount": amt,
            "turnover": turnover,
            "float_mv": float_mv,
            "capital": max(capital, 1.0),
            "zt_price": zt_p,
            "is_loss": pe_ttm < 0,
        }
    return out


def fetch_qq_kline(symbol, days=280, qfq=True):
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
    ]
    sess = get_session()
    for url in urls:
        try:
            r = sess.get(url, timeout=9).json()
            node = r.get("data", {}).get(symbol, {})
            rows = node.get("qfqday") or node.get("day") or []
            if rows:
                data = []
                for row in rows:
                    if len(row) < 6:
                        continue
                    o, c, h, l, v = map(to_float, row[1:6])
                    if c <= 0:
                        continue
                    est_amt = ((o + h + l + c) / 4.0) * v * 100.0
                    data.append((row[0], o, h, l, c, v, est_amt, np.nan))
                return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    return pd.DataFrame()


def preload_etf_benchmarks():
    """并行加载 24 只行业 ETF + 中证500/1000 实时日K，并预构建向量化收益矩阵"""
    global _ETF_LOADED, _ETF_RET_DF
    with _ETF_LOCK:
        if _ETF_LOADED:
            return
    all_syms = [s for s, _, _ in SECTOR_ETFS] + [s for s, _ in BROAD_BENCHMARKS]
    sector_set = {s for s, _, _ in SECTOR_ETFS}
    live_qt = fetch_qt_batch(all_syms)

    def _load_one(sym):
        is_idx = sym in ("sh000905", "sh000852")
        df = fetch_qq_kline(sym, days=280, qfq=(not is_idx))
        if df.empty:
            return sym, {}, None
        q = live_qt.get(sym)
        if q and q.get("date") and q.get("close", 0) > 0:
            qd = q["date"]
            if df["date"].iloc[-1] == qd:
                df.iloc[-1, df.columns.get_loc("close")] = q["close"]
            elif qd > df["date"].iloc[-1]:
                df = pd.concat([df, pd.DataFrame([{
                    "date": qd, "open": q["open"], "high": q["high"],
                    "low": q["low"], "close": q["close"], "vol": q["vol"],
                    "amount": q["amount"], "turn_hist": np.nan,
                }])], ignore_index=True)
        cmap = {d: float(c) for d, c in zip(df["date"], df["close"]) if c > 0}
        ser = pd.Series(df["close"].to_numpy(dtype=float), index=df["date"]).pct_change().dropna()
        return sym, cmap, ser

    sector_ret_dict = {}
    loaded_cnt = 0
    with ThreadPoolExecutor(max_workers=8) as ex:
        for sym, cmap, ser in ex.map(_load_one, all_syms):
            if cmap and ser is not None and len(ser) >= 40:
                _ETF_CLOSE_MAP[sym] = cmap
                if sym in sector_set:
                    sector_ret_dict[sym] = ser
                loaded_cnt += 1

    with _ETF_LOCK:
        if sector_ret_dict:
            _ETF_RET_DF = pd.DataFrame(sector_ret_dict).sort_index()
        _ETF_LOADED = True
    print(f"腾讯实时行业ETF基准库加载完成：{loaded_cnt}/{len(all_syms)} 个在线", flush=True)


def match_stock_to_etf(code, name, dates, close_arr, float_mv=50.0):
    """
    客观联动优先的行业归类引擎：
    1) 向量化计算该股近60日收益率与24只行业ETF的客观相关系数
    2) 若股名命中高专一行业词 且 客观相关性 >= 0.30（双重核验防错配），选用该行业ETF
    3) 否则直接按近60日客观相关性最高者归类（要求 corr >= 0.42）
    4) 独立走势冷门股按流通市值归入中证500/中证1000宽基，绝不空缺
    """
    if not _ETF_LOADED:
        preload_etf_benchmarks()

    corr_map = {}
    if _ETF_RET_DF is not None and (not _ETF_RET_DF.empty) and len(dates) >= 30:
        s_ret = pd.Series(close_arr, index=dates, dtype=float).pct_change().dropna()
        common = _ETF_RET_DF.index.intersection(s_ret.index)[-60:]
        if len(common) >= 25:
            x = s_ret.loc[common].to_numpy(dtype=float)
            x_c = x - np.mean(x)
            x_norm = float(np.linalg.norm(x_c))
            if x_norm > 1e-8:
                sub_df = _ETF_RET_DF.loc[common].fillna(0.0)
                Y = sub_df.to_numpy(dtype=float)
                Y_c = Y - np.mean(Y, axis=0)
                Y_norm = np.linalg.norm(Y_c, axis=0)
                corrs = (x_c @ Y_c) / np.maximum(x_norm * Y_norm, 1e-12)
                for sym, val in zip(sub_df.columns, corrs):
                    if not math.isnan(val):
                        corr_map[sym] = float(val)

    nm = str(name or "")
    for sym, etf_nm, kws in SECTOR_ETFS:
        if sym in _ETF_CLOSE_MAP and any(kw in nm for kw in kws):
            c_val = corr_map.get(sym, 0.0)
            if c_val >= 0.30 or not corr_map:
                return f"{etf_nm}(行业)", _ETF_CLOSE_MAP[sym]

    if corr_map:
        best_sym, best_corr = max(corr_map.items(), key=lambda kv: kv[1])
        if best_corr >= 0.42 and best_sym in _ETF_CLOSE_MAP:
            return f"{_ETF_NAME_MAP[best_sym]}(联{best_corr:.2f})", _ETF_CLOSE_MAP[best_sym]

    b_sym = "sh000905" if (float_mv or 0) >= 100.0 else "sh000852"
    if b_sym in _ETF_CLOSE_MAP:
        return _ETF_NAME_MAP[b_sym], _ETF_CLOSE_MAP[b_sym]
    return "", {}


def _em_push_get(params, timeout=5):
    global _ACTIVE_PUSH_HOST
    with _EM_LOCK:
        cur_host = _ACTIVE_PUSH_HOST
    hosts = ([cur_host] + [h for h in EM_PUSH_HOSTS if h != cur_host]) if cur_host else EM_PUSH_HOSTS
    sess = get_session()
    last_err = None
    for host in hosts:
        try:
            r = sess.get(f"{host}/api/qt/clist/get", params=params, timeout=timeout)
            j = r.json()
            if isinstance(j, dict) and j.get("data"):
                with _EM_LOCK:
                    _ACTIVE_PUSH_HOST = host
                return j
        except Exception as e:
            last_err = e
            continue
    if last_err:
        raise last_err
    return {}


def fetch_em_industry_maps():
    """优先拉取东财原生行业映射；同步预加载腾讯24行业ETF库保证100%在线"""
    board_name_to_bk = {}
    stock_to_hy = {}
    try:
        r1 = _em_push_get({
            "pn": 1, "pz": 200, "po": 1, "np": 1, "fltt": 2, "invt": 2,
            "fid": "f3", "fs": "m:90+t:2+f:!50", "fields": "f12,f14",
        }, timeout=5)
        for item in (r1.get("data") or {}).get("diff") or []:
            bk = str(item.get("f12", "")).strip()
            nm = str(item.get("f14", "")).strip()
            if bk and nm:
                board_name_to_bk[nm] = bk
        if board_name_to_bk:
            for pn in range(1, 10):
                r2 = _em_push_get({
                    "pn": pn, "pz": 500, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                    "fid": "f12", "fs": "m:1+t:2,m:0+t:6", "fields": "f12,f100",
                }, timeout=5)
                diffs = (r2.get("data") or {}).get("diff") or []
                if not diffs:
                    break
                for item in diffs:
                    code = str(item.get("f12", "")).strip()
                    hy_name = str(item.get("f100", "")).strip()
                    if code and hy_name and hy_name in board_name_to_bk:
                        stock_to_hy[code] = (hy_name, board_name_to_bk[hy_name])
                if len(diffs) < 500:
                    break
            print(f"东财原生行业映射加载成功：{len(board_name_to_bk)} 个行业，覆盖 {len(stock_to_hy)} 只主板股", flush=True)
    except Exception as e:
        print(f"东财海外节点受限({e})，自动启用腾讯24行业ETF客观联动基准！", flush=True)

    preload_etf_benchmarks()
    return stock_to_hy


def fetch_em_kline(secid, limit=280, fqt=1):
    global _EM_FAILS, _EM_DISABLED, _ACTIVE_HIS_IDX
    if _EM_DISABLED:
        return pd.DataFrame()
    with _EM_LOCK:
        start_idx = _ACTIVE_HIS_IDX
    params = {
        "secid": secid, "klt": 101, "fqt": fqt, "lmt": limit, "end": "20500101",
        "fields1": "f1,f2,f3,f4,f5,f6",
        "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    }
    sess = get_session()
    for step in range(len(EM_HIS_HOSTS)):
        idx = (start_idx + step) % len(EM_HIS_HOSTS)
        host = EM_HIS_HOSTS[idx]
        try:
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=5).json()
            klines = (r.get("data") or {}).get("klines") or []
            if not klines:
                continue
            rows = []
            for line in klines:
                p = line.split(",")
                if len(p) < 11:
                    continue
                d = p[0]
                o, c, h, l = to_float(p[1]), to_float(p[2]), to_float(p[3]), to_float(p[4])
                v, amt, turn = to_float(p[5]), to_float(p[6]), to_float(p[10])
                if c <= 0:
                    continue
                rows.append((d, o, h, l, c, v, amt, turn))
            if rows:
                with _EM_LOCK:
                    _ACTIVE_HIS_IDX = idx
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    with _EM_LOCK:
        _EM_FAILS += 1
        if _EM_FAILS >= 6:
            _EM_DISABLED = True
            print("东财K线连续超时，已切腾讯K线 + 24行业ETF实时基准。", flush=True)
    return pd.DataFrame()


def fetch_daily_kline(symbol, days=280, qfq=True):
    df = fetch_em_kline(symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
    if not df.empty:
        return df, "东财全真源", True
    df2 = fetch_qq_kline(symbol, days=days, qfq=qfq)
    return df2, "腾讯+ETF行业基准", False


def get_board_close_map(bk_code):
    if not bk_code:
        return {}
    with _EM_LOCK:
        if bk_code in _HY_CACHE:
            return _HY_CACHE[bk_code]
    df = fetch_em_kline(f"90.{bk_code}", limit=280, fqt=0)
    mp = {}
    if not df.empty:
        for d, c in zip(df["date"], df["close"]):
            mp[d] = float(c)
    with _EM_LOCK:
        _HY_CACHE[bk_code] = mp
    return mp


# ==================== 通达信函数 1:1 数学算子 ====================

def ref(arr, n=1):
    if arr.dtype == bool:
        out = np.zeros(len(arr), dtype=bool)
    else:
        out = np.full(len(arr), np.nan, dtype=float)
    if n < len(arr):
        out[n:] = arr[:-n]
    return out


def ma(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).mean().to_numpy()


def rstd(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).std(ddof=1).to_numpy()


def rsum(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).sum().to_numpy()


def hhv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).max().to_numpy()


def llv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).min().to_numpy()


def ema(arr, n):
    return pd.Series(arr, dtype=float).ewm(span=n, adjust=False).mean().to_numpy()


def tdx_sma(arr, n, m=1):
    out = np.full(len(arr), np.nan, dtype=float)
    val = np.nan
    for i, x in enumerate(arr):
        if np.isnan(x):
            continue
        val = x if np.isnan(val) else (m * x + (n - m) * val) / n
        out[i] = val
    return out


def cross(a, b):
    return (a > b) & (ref(a, 1) <= ref(b, 1))


def count_cond(cond, n):
    return pd.Series(cond.astype(int)).rolling(n, min_periods=1).sum().to_numpy()


def barslast(cond):
    out = np.full(len(cond), 9999, dtype=int)
    last = -1
    for i, f in enumerate(cond):
        if f:
            last = i
        if last != -1:
            out[i] = i - last
    return out


def valuewhen(cond, arr):
    out = np.full(len(arr), np.nan, dtype=float)
    last = np.nan
    for i in range(len(arr)):
        if cond[i]:
            last = arr[i]
        out[i] = last
    return out


def tdx_filter(cond, n):
    out = np.zeros(len(cond), dtype=bool)
    skip = -1
    for i, f in enumerate(cond):
        if i <= skip:
            continue
        if bool(f):
            out[i] = True
            skip = i + n
    return out


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=250, bins=160):
    """250日高精度三角衰减筹码分布（优先使用真实历史换手率）"""
    n = len(C)
    start = max(0, n - lookback)
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return np.full(n, 50.0, dtype=float), np.full(n, 30.0, dtype=float)
    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=float)
    winners = np.full(n, 50.0, dtype=float)
    scr = np.full(n, 30.0, dtype=float)
    fallback_t = V / max(cap, 1.0)
    if turn_hist is not None:
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
    else:
        raw_t = fallback_t
    t_arr = np.clip(raw_t, 0.001, 0.95)
    for i in range(start, n):
        t = t_arr[i]
        chips *= (1.0 - t)
        li, hi_i, ci = L[i], H[i], C[i]
        if hi_i <= li + 1e-6:
            idx = int(np.clip(np.searchsorted(grid, ci), 0, bins - 1))
            chips[idx] += t
        else:
            mid = (O[i] + hi_i + li + ci) / 4.0
            mask = (grid >= li) & (grid <= hi_i)
            if np.any(mask):
                g = grid[mask]
                w = np.where(
                    g <= mid,
                    (g - li) / max(mid - li, 1e-6),
                    (hi_i - g) / max(hi_i - mid, 1e-6),
                )
                w = np.maximum(w, 0.1)
                chips[mask] += t * (w / np.sum(w))
            else:
                idx = int(np.clip(np.searchsorted(grid, mid), 0, bins - 1))
                chips[idx] += t
        tot = np.sum(chips)
        if tot > 0:
            winners[i] = np.sum(chips[grid <= ci]) / tot * 100.0
            cdf = np.cumsum(chips) / tot
            c15 = grid[int(np.clip(np.searchsorted(cdf, 0.15), 0, bins - 1))]
            c85 = grid[int(np.clip(np.searchsorted(cdf, 0.85), 0, bins - 1))]
            scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
    return winners, scr


def build_index_map(sh_quote):
    df, src, _ = fetch_daily_kline("sh000001", days=280, qfq=False)
    if df.empty:
        return {}, None
    if sh_quote and sh_quote["date"]:
        qd = sh_quote["date"]
        row = {
            "date": qd,
            "open": sh_quote["open"],
            "high": sh_quote["high"],
            "low": sh_quote["low"],
            "close": sh_quote["close"],
            "vol": sh_quote["vol"],
            "amount": sh_quote["amount"] if sh_quote["amount"] > 0 else sh_quote["vol"],
            "turn_hist": np.nan,
        }
        if df["date"].iloc[-1] == qd:
            for k, v in row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    c = df["close"].to_numpy(dtype=float)
    a = df["amount"].to_numpy(dtype=float)
    if np.all(a <= 0):
        a = df["vol"].to_numpy(dtype=float)
    ma_c20 = ma(c, 20)
    ma_a20 = ma(a, 20)
    ma_a5 = ma(a, 5)
    valid = (c > 0) & (a > 0) & (np.nan_to_num(ma_c20) > 0) & (np.nan_to_num(ma_a20) > 0)
    bull = np.where(valid, c >= ma_c20, True)
    has_vol = np.where(valid, (a >= ma_a20 * 0.92) | (a >= ma_a5 * 0.95), True)
    freeze = valid & (~bull) & (~has_vol)
    diverge = valid & ((bull & (~has_vol)) | ((~bull) & has_vol))
    pct = np.where(
        valid,
        (c - ref(c, 1)) / np.maximum(np.nan_to_num(ref(c, 1), nan=0.001), 0.001) * 100.0,
        0.0,
    )
    pct = np.nan_to_num(pct, nan=0.0)
    idx_map = {}
    for i, d in enumerate(df["date"]):
        idx_map[d] = (bool(valid[i]), bool(freeze[i]), bool(diverge[i]), float(pct[i]), float(c[i]))
    last_info = {
        "date": df["date"].iloc[-1],
        "close": float(c[-1]),
        "pct": float(pct[-1]),
        "freeze": bool(freeze[-1]),
        "diverge": bool(diverge[-1]),
        "crash": bool(valid[-1] and pct[-1] <= -1.5),
        "src": src,
    }
    return idx_map, last_info


# ==================== V9.9 封板严格引擎 ====================

def analyze_stock_v98(
    q,
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    force_detail=False,
    pick_flags=None,
):
    if pick_flags is None:
        pick_3_active = env_flag("PICK_3_ACTIVE", True)
        pick_2_active = env_flag("PICK_2_ACTIVE", True)
        pick_3_di = env_flag("PICK_3_DI", True)
        pick_2_di = env_flag("PICK_2_DI", True)
    else:
        pick_3_active, pick_2_active, pick_3_di, pick_2_di = pick_flags

    df, data_src, has_real_amount = fetch_daily_kline(q["symbol"], days=280, qfq=True)
    if df.empty:
        return None
    qd = q["date"]
    if qd:
        live_row = {
            "date": qd,
            "open": q["open"],
            "high": q["high"],
            "low": q["low"],
            "close": q["close"],
            "vol": q["vol"],
            "amount": q["amount"],
            "turn_hist": q["turnover"] if q["turnover"] > 0 else np.nan,
        }
        if df["date"].iloc[-1] == qd:
            for k, v in live_row.items():
                df.iloc[-1, df.columns.get_loc(k)] = v
        elif qd > df["date"].iloc[-1]:
            df = pd.concat([df, pd.DataFrame([live_row])], ignore_index=True)

    n = len(df)
    if n < 60:
        return None

    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    V = df["vol"].to_numpy(dtype=float)
    A = df["amount"].to_numpy(dtype=float)
    T_hist = df["turn_hist"].to_numpy(dtype=float)
    dates = df["date"].tolist()

    nm = q["name"].upper()
    is_valid_mb = (
        (q["code"].startswith("60") or q["code"].startswith("00"))
        and ("ST" not in nm)
        and (not nm.startswith("S"))
        and ("退" not in nm)
    )
    bars_cnt = np.arange(1, n + 1)
    normal_mb = (bars_cnt >= 60) & is_valid_mb

    ref_c1 = ref(C, 1)
    zt_price = np.floor(np.nan_to_num(ref_c1) * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    zt = normal_mb & (C >= zt_price - 1e-4) & (np.abs(C - H) < 1e-4) & (zt_price > 0)
    touch_fail = normal_mb & (H >= zt_price - 1e-4) & (C < zt_price - 1e-4) & (zt_price > 0)
    amp_diff = np.maximum(H - L, 0.001)
    pct = (C - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    open_pct = (O - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0

    intraday_arr = np.zeros(n, dtype=bool)
    intraday_arr[-1] = is_live_intraday
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    est_vol = np.where(intraday_arr, V / ratio, V)
    est_amt = np.where(intraday_arr, A / ratio, A)

    time_phase = get_time_phase(is_live_intraday, from_open)
    early_ban = (time_phase == "EARLY_BAN")
    am_attack = is_live_intraday and (30 <= from_open <= 120)
    pm_turn = is_live_intraday and (120 < from_open < 210)
    intraday_obs = am_attack or pm_turn
    vol_stable = (~intraday_arr) | (from_open >= 30)

    ma_v5 = ma(V, 5)
    ma_v20 = ma(V, 20)
    ref_mav5 = ref(ma_v5, 1)
    steady_vol = np.where(
        intraday_arr & (from_open < 30),
        np.where(np.isnan(ref_mav5), V, ref_mav5),
        est_vol,
    )

    liq15 = zt | (est_amt >= 150000000.0)
    liq10 = zt | (est_amt >= 100000000.0)
    liq08 = zt | (est_amt >= 80000000.0)
    liq06 = zt | (est_amt >= 60000000.0)
    low_price_mine = C < 2.2

    # --- 大盘 + 行业板块（优先东财原生，受限时切客观相关性ETF基准）---
    idx_valid = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[0] for d in dates], dtype=bool)
    mkt_freeze = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[1] for d in dates], dtype=bool)
    mkt_diverge = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[2] for d in dates], dtype=bool)
    idx_pct = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[3] for d in dates], dtype=float)
    idx_c_raw = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[4] for d in dates], dtype=float)
    idx_c = pd.Series(idx_c_raw).ffill().bfill().to_numpy(dtype=float)

    hy_name, bk_code = stock_to_hy.get(q["code"], ("", ""))
    hy_close_map = get_board_close_map(bk_code) if bk_code else {}
    hy_is_proxy = False
    if not hy_close_map:
        hy_name, hy_close_map = match_stock_to_etf(q["code"], q["name"], dates, C, q.get("float_mv", 50.0))
        hy_is_proxy = bool(hy_close_map)

    if hy_close_map:
        hy_raw = np.array([hy_close_map.get(d, np.nan) for d in dates], dtype=float)
        hy_c = pd.Series(hy_raw).ffill(limit=3).to_numpy(dtype=float)
        hy_valid = (
            (~np.isnan(hy_c)) & (hy_c > 0)
            & (~np.isnan(ref(hy_c, 1))) & (np.nan_to_num(ref(hy_c, 1)) > 0)
            & (~np.isnan(ref(hy_c, 5))) & (np.nan_to_num(ref(hy_c, 5)) > 0)
            & (~np.isnan(ref(hy_c, 20))) & (np.nan_to_num(ref(hy_c, 20)) > 0)
        )
        hy_pct_raw = np.where(
            hy_valid,
            (hy_c - ref(hy_c, 1)) / np.maximum(np.nan_to_num(ref(hy_c, 1), nan=0.001), 0.001) * 100.0,
            np.nan,
        )
    else:
        hy_c = np.full(n, np.nan, dtype=float)
        hy_valid = np.zeros(n, dtype=bool)
        hy_pct_raw = np.full(n, np.nan, dtype=float)

    hy_pct = np.where(hy_valid, hy_pct_raw, idx_pct)
    alpha_day = pct - idx_pct
    alpha_hy = pct - hy_pct
    not_lag = (pct >= np.minimum(idx_pct, 2.5) - 0.6) & (
        (hy_pct <= 2.0) | (pct >= np.minimum(hy_pct, 5.0) * 0.45)
    )
    sys_crash = (idx_valid & (idx_pct <= -1.5)) | (hy_valid & (hy_pct <= -2.5))

    raw_vwap = np.where((V > 0) & (A > 0), A / np.maximum(V * 100.0, 1e-6), -1.0)
    vwap = np.where((raw_vwap >= L * 0.99) & (raw_vwap <= H * 1.01), raw_vwap, (H + L + O + C) / 4.0)
    hold_rate = (C - L) / amp_diff
    vwap_hold = np.where(has_real_amount | (bars_cnt == n), C >= vwap, (C >= vwap) & (hold_rate >= 0.60))

    tp = (H + L + C * 2.0) / 4.0
    rel_vol = np.minimum(steady_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001), 4.0)
    c20_raw = rsum(tp * rel_vol, 20) / np.maximum(np.nan_to_num(rsum(rel_vol, 20), nan=0.001), 0.001)
    cost20 = np.where((bars_cnt >= 20) & (~np.isnan(c20_raw)), c20_raw, C)
    c60_raw = rsum(tp * rel_vol, 60) / np.maximum(np.nan_to_num(rsum(rel_vol, 60), nan=0.001), 0.001)
    cost60 = np.where((bars_cnt >= 60) & (~np.isnan(c60_raw)), c60_raw, cost20)

    bbi = (ma(C, 3) + ma(C, 6) + ma(C, 12) + ma(C, 24)) / 4.0
    ma5, ma10, ma20, ma60 = ma(C, 5), ma(C, 10), ma(C, 20), ma(C, 60)
    m120 = np.where(bars_cnt >= 120, np.nan_to_num(ma(C, 120), nan=0.0), 0.0)
    m250 = np.where(bars_cnt >= 250, np.nan_to_num(ma(C, 250), nan=0.0), 0.0)
    eh25 = ema(ema(H, 25), 25)
    el25 = ema(ema(L, 25), 25)
    up_rail = eh25 + (eh25 - el25)
    dn_rail = el25 - (eh25 - el25)

    cap = q["capital"]
    t_hist_est = T_hist.copy()
    if is_live_intraday and (not np.isnan(t_hist_est[-1])) and (not zt[-1]):
        t_hist_est[-1] = t_hist_est[-1] / ratio
    winner, scr = calc_chip_metrics(O, H, L, C, est_vol, cap, turn_hist=t_hist_est, lookback=250, bins=160)
    win_chg = winner - ref(winner, 1)

    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr14 = ma(tr1, 14)
    atr20 = ma(tr1, 20)
    atr_y = np.where(bars_cnt >= 15, ref(atr14, 1), ref(H - L, 1))
    vol_rate = atr14 / np.maximum(C, 0.01) * 100.0
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)

    upper_shd = (H - np.maximum(O, C)) / amp_diff
    body_rate = (C - O) / amp_diff
    solid_yang = zt | ((upper_shd < 0.30) & (hold_rate >= 0.65) & (body_rate >= 0.45))

    llv60 = llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    vr5 = est_vol / np.maximum(np.nan_to_num(ref_mav5, nan=0.001), 0.001)
    vr20 = est_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001)
    real_turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, V / max(cap, 1.0) * 100.0)
    turn = np.where(intraday_arr, real_turn / ratio, real_turn)

    base_def = np.where(C > bbi + 1.8 * atr14, np.maximum(bbi, hhv(C, 5) - 1.8 * atr14), bbi)
    today_def = np.where(ref_c1 >= ref(bbi, 1), ref(base_def, 1), ref(L, 1))
    tom_def = np.where(C >= bbi, base_def, L)
    today_def_final = np.where((open_pct >= 4.0) & vwap_hold, np.maximum(today_def, np.minimum(O, vwap)), today_def)

    big_press = (
        ((m120 > C) & (m120 < ref(m120, 5)) & ((m120 - C) < atr14 * 1.2))
        | ((m250 > C) & (m250 < ref(m250, 5)) & ((m250 - C) < atr14 * 1.2))
    )

    def min_above(arrays, thresh):
        res = np.full(n, 999999.0, dtype=float)
        for arr in arrays:
            a_clean = np.nan_to_num(arr, nan=-1.0)
            cand = np.where(a_clean > thresh, a_clean, 999999.0)
            res = np.minimum(res, cand)
        return res

    h10 = hhv(H, 10)
    h20, h60, h120 = hhv(H, 20), hhv(H, 60), hhv(H, 120)
    ref_h10 = ref(h10, 1)
    ref_h20 = ref(h20, 1)

    t_thresh = ref_c1 + np.maximum(atr_y * 0.8, ref_c1 * 0.03)
    t_real_res = min_above(
        [
            ref(bbi, 1), ref(ma20, 1), ref(ma60, 1), ref(m120, 1), ref(m250, 1),
            ref_h20, ref(h60, 1), ref(h120, 1),
            ref(cost20, 1), ref(cost60, 1),
        ],
        t_thresh,
    )
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + atr_y),
    )

    m_thresh = C + np.maximum(atr14 * 0.8, C * 0.03)
    m_real_res = min_above([bbi, ma20, ma60, m120, m250, h20, h60, h120, cost20, cost60], m_thresh)
    tom_res = np.where(m_real_res < 900000.0, m_real_res, np.maximum(2.0 * (H + L + C) / 3.0 - L, C + atr14))

    mr_val = float(tom_res[-1])
    if m_real_res[-1] >= 900000.0:
        tom_res_name = "短压"
    elif abs(mr_val - ma60[-1]) < 0.003:
        tom_res_name = "60线"
    elif abs(mr_val - m120[-1]) < 0.003 or abs(mr_val - m250[-1]) < 0.003:
        tom_res_name = "半年年线"
    elif abs(mr_val - cost20[-1]) < 0.003 or abs(mr_val - cost60[-1]) < 0.003:
        tom_res_name = "套牢成本"
    elif abs(mr_val - h20[-1]) < 0.003 or abs(mr_val - h60[-1]) < 0.003 or abs(mr_val - h120[-1]) < 0.003:
        tom_res_name = "前高"
    else:
        tom_res_name = "均线"

    # ================= 图 3：六灯排座体检仪 V9.4 =================
    diff = ema(C, 8) - ema(C, 13)
    dea = ema(diff, 5)
    rsv = (C - llv(L, 8)) / np.maximum(np.nan_to_num(hhv(H, 8) - llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = tdx_sma(rsv, 3, 1)
    d1 = tdx_sma(k1, 3, 1)
    high_open_dump = normal_mb & (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)

    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (real_turn < 15.0) & (turn < 15.0) & (upper_shd < 0.35) & (vr5 < 6.0)
    vol_hot = (~zt) & ((real_turn >= 18.0) | (vol_stable & ((turn >= 20.0) | ((vr5 >= 4.0) & (~good_vol)))))
    vol_shrink = liq10 & (~vol_hot) & (vr20 < 0.85)
    l3 = liq10 & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)

    # ================= 全套风控排雷防线（1:1 严格还原，永不降级） =================
    brk = normal_mb & (cross(bbi, C) | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def)))
    nuke = normal_mb & (ref_c1 >= ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)
    good_bomb = touch_fail & vwap_hold & ((H - C) / np.maximum(H, 0.001) < 0.035) & (turn < 22.0) & (gain60 < 50.0)
    bad_bomb = touch_fail & (~good_bomb)
    ho_brk = normal_mb & (~zt) & (~touch_fail) & (open_pct >= 4.0) & (C < O) & (C < vwap)
    fake_bo = normal_mb & (~zt) & (~touch_fail) & (H > today_res * 1.005) & (C < today_res) & (C < vwap)
    stag3 = (
        normal_mb & (~zt) & vol_stable & (rsum(turn, 3) >= 40.0)
        & ((C - ref(C, 3)) / np.maximum(np.nan_to_num(ref(C, 3), nan=0.001), 0.001) * 100.0 < 5.0)
    )
    div1 = vol_stable & (turn >= 20.0) & ((C < O) | (upper_shd >= 0.38) | (pct < 3.0))
    div2 = vol_stable & (
        (((H - L) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0 >= 4.5)
         & (upper_shd >= 0.48) & (C < vwap) & (vr5 >= 1.5))
        | ((C < O) & (pct <= -2.5) & (est_vol >= ref(V, 1) * 1.4) & (C < vwap))
    )
    mine_core = normal_mb & (~zt) & (~touch_fail) & (
        high_open_dump | ((L <= ref_c1 * 0.955) & (turn >= 15.0)) | div1 | div2
    )
    mine_all = mine_core | ho_brk | fake_bo | stag3
    bleed = (
        normal_mb & (~zt)
        & (count_cond((C < vwap) & ((C < ref_c1) | (C < O)), 3) == 3)
        & (C < ma5) & (ma5 < ref(ma5, 1)) & (C < ref(C, 3) * 0.985) & (~brk)
    )
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 92.0) & (
        (real_turn >= 15.0) | (vol_stable & ((turn >= 16.0) | ((turn >= 12.0) & (upper_shd >= 0.38))))
    )
    p_rush = (
        (H >= today_res * 0.992)
        & ((H - C) / np.maximum(H, 0.001) >= 0.020)
        & ((upper_shd >= 0.40) | (C < vwap))
        & ((~intraday_arr) | (from_open < 30) | (est_vol >= ref_mav5 * 1.15))
    )
    p_vol = vol_stable & (H / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) >= 1.045) & (C < vwap) & (est_vol >= ref_mav5 * 1.4)
    touch_sell = normal_mb & (~zt) & (~touch_fail) & (p_rush | p_vol)
    reduce = normal_mb & (
        (cross(ma5, C) & (lights <= 3))
        | ((ref(lights.astype(float), 1) >= 5) & (lights <= 3) & (C < ref_c1))
    )
    stop_dist = np.maximum((C - tom_def) / np.maximum(C, 0.001) * 100.0, np.minimum(np.maximum(vol_rate * 1.35, 3.2), 5.5))
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)

    # ================= 图 1：V9.8 融通主图 =================
    strong_gene = count_cond(zt | ((pct >= 4.0) & (vr5 >= 1.25) & vwap_hold), 8) >= 1
    yang_days = barslast(~((C >= O) & (C > ref_c1)))
    ma5_safe = np.maximum(np.nan_to_num(ma5, nan=0.001), 0.001)
    llv10_safe = np.maximum(np.nan_to_num(llv(L, 10), nan=0.001), 0.001)
    box_amp10 = (h10 - llv(L, 10)) / llv10_safe * 100.0
    tie60 = (C >= ma60 * 0.92) & (C <= ma60 * 1.10) & (np.abs(C - ma5) / ma5_safe <= 0.06)
    box_coil = ref(count_cond(tie60, 10) >= 7, 1) & (ref(box_amp10, 1) <= 22.0) & (ma60 >= ref(ma60, 10) * 0.985)

    xi_clean = (
        normal_mb & (H > L) & (C >= 2.2) & (~mkt_freeze) & (~sys_crash)
        & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~touch_sell) & (~high_win_dump)
    )
    base_clean = xi_clean & (~reduce)

    tu_raw = (
        base_clean & liq10 & vol_stable & l2 & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & box_coil & (C > ref_h10) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.0) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.30) & (vr5 <= 6.0)
        & (winner >= 45.0) & (winner <= 92.0) & (gain60 < 45.0) & (H < up_rail * 1.02) & (rr >= 0.9)
    )
    gong_raw = (
        base_clean & liq15 & vol_stable & l1 & l2 & l4 & (l5 | l6) & (~vol_hot)
        & (C >= cost20) & (~big_press) & (C > ref_c1) & (C > O) & (upper_shd < 0.35)
        & (pct >= 2.8) & (pct <= 7.8) & not_lag & (vr5 >= 1.10) & (vr5 <= 3.8)
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 92.0) & (H < up_rail * 1.01)
        & (gain60 < 65.0) & (dev5 <= 1.85) & (rr >= 0.9) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & vol_stable & l1 & l2 & l4 & (~vol_hot)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.5) & (upper_shd < 0.32) & (L >= ref_c1 * 0.985)
        & (vr5 >= 0.85) & (vr5 <= 2.2) & (turn < 13.0) & (winner <= 92.0)
        & (H < up_rail * 1.01) & (dev5 <= 1.25) & (gain60 < 55.0) & (rr >= 0.9)
        & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & liq08 & vol_stable & l1 & l2 & (~vol_hot) & (~big_press) & strong_gene
        & (est_vol < ref(V, 1) * 0.85) & (turn < 15.0) & (winner <= 90.0) & (gain60 < 65.0)
        & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.5) & (pct <= 2.5) & (rr >= 0.75) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )

    dc = np.nan_to_num(C - ref_c1, nan=0.0)
    tsi = 100.0 * ema(ema(dc, 6), 6) / np.maximum(ema(ema(np.abs(dc), 6), 6), 1e-4)
    tsi_rev = (llv(tsi, 2) == llv(tsi, 7)) & (count_cond(tsi < 0.0, 2) >= 1) & cross(tsi, ma(tsi, 2))
    ctrl_core = ema(ema(C, 9), 9)
    ctrl = (ctrl_core - ref(ctrl_core, 1)) / np.maximum(np.nan_to_num(ref(ctrl_core, 1), nan=0.001), 0.001) * 1000.0
    ctrl_ma = ema(np.nan_to_num(ctrl, nan=0.0), 5)

    m_di = tdx_filter(
        normal_mb
        & (((winner <= 25.0) & (llv(L, 5) <= llv(L, 20) * 1.03)) | ((L <= dn_rail) & (winner <= 30.0)))
        & (((ctrl < 0.0) & (ctrl > ref(ctrl, 1)) & ((ref(ctrl, 1) <= ref(ctrl, 2)) | (llv(ctrl, 5) > llv(ctrl, 20) + 1.0))) | tsi_rev)
        & ((C > O) | (hold_rate >= 0.55)) & (C >= vwap * 0.99) & ((C > O) | (est_vol <= ma_v20 * 1.2)),
        6,
    )
    ctrl_turn = (
        (ctrl > ref(ctrl, 1)) & (ctrl > ctrl_ma)
        & (cross(ctrl, np.zeros(n)) | ((ctrl > 0.0) & (ref(ctrl, 1) <= 3.0)) | ((ctrl > -4.0) & ((ctrl - ref(ctrl, 1)) >= 3.0)))
    )
    m_qi = tdx_filter(
        normal_mb & vol_stable & (~touch_fail) & (C >= ma5) & (C >= ma10) & ((C >= bbi) | (C >= ma20))
        & ctrl_turn & (tsi > ref(tsi, 1)) & (tsi > -15.0) & (C > O) & vwap_hold & (pct >= 1.8)
        & solid_yang & (vr5 >= 1.15) & (turn < 18.0) & liq06
        & (count_cond((winner <= 35.0) | (ctrl < 0.0) | (L <= dn_rail), 20) >= 5)
        & (winner < 88.0) & (H < up_rail * 1.02),
        8,
    )
    m_qiju = barslast(m_qi)
    m_luo = tdx_filter(
        normal_mb & (~zt) & (~m_qi) & ((ctrl > 0.0) | ((m_qiju >= 1) & (m_qiju <= 25)))
        & (
            ((winner >= 90.0) & (touch_fail | (turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap)))))
            | ((hhv(ctrl, 10) >= 6.0) & cross(ctrl_ma, ctrl) & ((C < ma5) | (C < vwap)))
            | ((winner >= 70.0) & (C < O) & (C < vwap) & (vr5 >= 1.5) & (pct <= -2.0))
        ),
        4,
    )
    m_qilow = valuewhen(m_qi, L)
    m_che = tdx_filter(
        normal_mb & (~zt) & (m_qiju >= 1) & (m_qiju <= 6)
        & ((C < np.nan_to_num(m_qilow, nan=0.0)) | ((C < bbi) & (ctrl < ref(ctrl, 1)))),
        6,
    )
    m_tu = tdx_filter(tu_raw, 5)
    m_gong = tdx_filter(gong_raw, 3) & (~m_tu)
    m_tui = tdx_filter(tui_raw, 4) & (~(m_tu | m_gong))
    m_xi = tdx_filter(xi_raw, 3) & (~(m_tu | m_gong | m_tui))
    m_po = tdx_filter(brk, 3) & (~(m_luo | m_che))
    m_right = m_tu | m_gong | m_tui | m_xi

    # ================= 图 2：真量资庄控 V9.8 =================
    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = rsum(net_flow * est_vol, 10) / np.maximum(np.nan_to_num(rsum(est_vol, 10), nan=1.0), 1.0) * 100.0
    zj_flow = ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = ema(zj_flow, 8)
    elasticity = pct / np.maximum(turn, 0.5)

    zj_break = (
        (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (cross(zj_flow, np.zeros(n)) | ((zj_flow > 0.0) & (ref(zj_flow, 1) <= 10.0)) | ((zj_flow > -10.0) & ((zj_flow - ref(zj_flow, 1)) >= 8.0)))
    )
    zj_in = (net_flow >= 0.25) & ((C > O) | zt) & vwap_hold & (pct >= 1.5) & (zt | (hold_rate >= 0.60)) & (vr5 >= 1.12) & (turn < 18.0) & liq06
    zj_lock = ((scr <= 26.0) & (winner >= 45.0)) | (elasticity >= 0.65) | ((count_cond((winner <= 35.0) | (zj_flow < 0.0), 20) >= 5) & (winner < 88.0))

    zj_tu_raw = (
        normal_mb & vol_stable & (~touch_fail) & (scr <= 26.0) & (zj_flow > 0.0) & (zj_flow > ref(zj_flow, 1))
        & (net_flow >= 0.20) & (ref(winner, 1) >= 28.0) & (winner >= 45.0) & (winner <= 92.0) & (win_chg >= 8.0)
        & ((C > O) | zt) & vwap_hold & (vr5 >= 1.25) & (turn < 16.0) & (zt | (est_amt >= 100000000.0))
    )
    zj_gong_raw = (
        normal_mb & vol_stable & (~touch_fail) & (zj_flow >= 5.0) & (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (net_flow >= 0.30) & ((elasticity >= 0.60) | (vr5 >= 1.25)) & (pct >= 2.8) & (C > O) & vwap_hold
        & (turn < 18.0) & (winner >= 50.0) & (winner <= 92.0) & (zt | (est_amt >= 120000000.0)) & (~zj_tu_raw)
    )
    zj_tui_raw = (
        normal_mb & vol_stable & (~touch_fail)
        & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
        & (net_flow >= 0.15) & (scr <= 28.0) & (pct >= 0.5) & (pct <= 3.5) & (C >= O) & vwap_hold
        & (turn < 14.0) & (winner <= 92.0) & (zt | (est_amt >= 80000000.0)) & (~zj_tu_raw) & (~zj_gong_raw)
    )
    zj_xi_raw = (
        normal_mb & vol_stable & (~touch_fail) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 10.0)
        & (est_vol < ref(V, 1) * 0.85) & (net_flow >= -0.10) & (pct >= -3.5) & (pct <= 2.5)
        & ((C >= O) | (hold_rate >= 0.48)) & (turn < 15.0) & (winner <= 90.0) & (est_amt >= 70000000.0)
        & (~zj_tu_raw) & (~zj_gong_raw) & (~zj_tui_raw)
    )

    zj_tu = tdx_filter(zj_tu_raw, 5)
    zj_gong = tdx_filter(zj_gong_raw, 3) & (~zj_tu)
    zj_tui = tdx_filter(zj_tui_raw, 4) & (~(zj_tu | zj_gong))
    zj_xi = tdx_filter(zj_xi_raw, 3) & (~(zj_tu | zj_gong | zj_tui))
    zj_right = zj_tu | zj_gong | zj_tui | zj_xi
    zj_qi = tdx_filter(normal_mb & vol_stable & (~touch_fail) & zj_break & zj_in & zj_lock & (winner < 90.0), 8)
    zj_buy = zj_qi | zj_right
    zj_di = tdx_filter(
        normal_mb & (winner <= 30.0) & (llv(L, 5) <= llv(L, 20) * 1.03)
        & (zj_flow < 8.0) & (zj_flow > ref(zj_flow, 1))
        & ((ref(zj_flow, 1) <= ref(zj_flow, 2)) | ((llv(L, 5) <= llv(L, 20) * 1.02) & (llv(zj_flow, 5) > llv(zj_flow, 20) + 5.0)))
        & (net_flow >= 0.15) & ((C > O) | (hold_rate >= 0.55)),
        6,
    ) & (~zj_buy)

    zj_buyju = barslast(zj_qi | zj_tu | zj_gong)
    zj_top_div = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(zj_flow, 15) >= 18.0) & (zj_flow < hhv(zj_flow, 15) * 0.65) & (net_flow < 0.0) & ((C < vwap) | (C < O))
    zj_high_dump = (winner >= 90.0) & (touch_fail | ((turn >= 15.0) & (net_flow < 0.15)) | ((turn >= 12.0) & (net_flow < -0.20)))
    zj_escape = (hhv(zj_flow, 10) >= 12.0) & (cross(np.zeros(n), zj_flow) | (cross(zj_ma, zj_flow) & (net_flow < -0.25) & (C < vwap)))
    zj_luo = tdx_filter(normal_mb & (~zt) & (~zj_buy) & ((zj_flow > 0.0) | ((zj_buyju >= 1) & (zj_buyju <= 25))) & (zj_top_div | zj_high_dump | zj_escape), 4)
    zj_po = tdx_filter(normal_mb & (~zt) & (~zj_buy) & (~zj_luo) & cross(np.zeros(n), zj_flow) & (net_flow <= -0.20) & (zj_flow < zj_ma), 4)
    zj_buylow = valuewhen(zj_qi | zj_tu | zj_gong, L)
    zj_luoju = barslast(zj_luo)
    zj_unluo = (count_cond(zj_luo, 6) == 0) | (zj_luoju > zj_buyju)
    zj_che = tdx_filter(
        normal_mb & (~zt) & (~zj_buy) & (~zj_luo) & (~zj_po) & (zj_buyju >= 1) & (zj_buyju <= 6) & zj_unluo
        & (((zj_flow < ref(zj_flow, 1)) & (net_flow <= -0.25) & (C < vwap)) | (C < np.nan_to_num(zj_buylow, nan=0.0) * 0.995)),
        6,
    )
    zj_blue = (zj_flow < 0.0) & (zj_flow <= ref(zj_flow, 1))
    zj_good_zt = zt & (gain60 < 45.0) & (count_cond(zt, 5) <= 2) & (real_turn >= 2.0) & (real_turn <= 15.0) & (zj_flow > 0.0) & (scr <= 26.0)

    # ================= 图 4：RS 结构风控雷达 V9.9（修正冷却顺序防假信号静音真启动） =================
    pan_ratio = np.where(idx_valid & (idx_c > 0), C / np.maximum(idx_c, 0.001) * 1000.0, 1.0)
    hy_ratio = np.where(hy_valid & (hy_c > 0), C / np.maximum(hy_c, 0.001) * 1000.0, pan_ratio)
    rs_pan = (pan_ratio / np.maximum(np.nan_to_num(ma(pan_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    rs_hy = (hy_ratio / np.maximum(np.nan_to_num(ma(hy_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    ref_ic5 = ref(idx_c, 5)
    rs_pan5 = np.where(
        idx_valid & (np.nan_to_num(ref_ic5, nan=0.0) > 0),
        (C / np.maximum(np.nan_to_num(ref(C, 5), nan=1.0), 0.001) - idx_c / np.maximum(np.nan_to_num(ref_ic5, nan=1.0), 0.001)) * 100.0,
        0.0,
    )
    bb_w = 2.0 * rstd(C, 20)
    squeeze = bb_w <= 1.65 * atr20
    squeeze_bo = ref(count_cond(squeeze, 8) >= 4, 1) & (bb_w > ref(bb_w, 1)) & (C > ma20 + bb_w * 0.60) & (C > ref(hhv(H, 8), 1))
    rs_top_div = (
        normal_mb & (~zt) & (~touch_fail) & (hhv(H, 3) >= hhv(H, 15) * 0.99)
        & (hhv(rs_pan, 15) >= 5.0) & (rs_pan < hhv(rs_pan, 15) * 0.65)
        & (alpha_hy <= -1.0) & ((C < vwap) | (C < O))
    )
    rs_luo_raw = high_win_dump | rs_top_div
    rs_weak = normal_mb & (~zt) & (ref(rs_pan, 1) > 0.0) & cross(np.zeros(n), rs_pan) & (alpha_hy <= -1.5)
    good_zt = (
        zt & hy_valid & (gain60 < 45.0) & (count_cond(zt, 5) <= 2) & (real_turn >= 2.0) & (real_turn <= 15.0)
        & (lights >= 5) & (alpha_day >= 3.0) & (alpha_hy >= 0.0) & (~big_press) & (~mkt_freeze) & (~sys_crash) & (~stag3)
    )
    momentum_over = (
        ((C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 1.85)
        | ((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 3.0)
        | (H >= up_rail * 1.01)
        | (((C - ref_c1) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 2.2) & (~zt))
    )
    alert_raw = rs_luo_raw | (
        normal_mb & (~zt) & (~touch_fail) & (
            (vol_stable & (lights >= 4) & (
                (((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 3.5) & (vr5 >= 2.0) & ((C < O) | (upper_shd >= 0.40)))
                | ((gain60 >= 75.0) & (C < O))
            ))
            | ((C >= bbi) & (H >= hhv(H, 15)) & (diff > 0.0) & (diff < hhv(diff, 15) * 0.90))
        )
    )

    radar_clean = normal_mb & hy_valid & (H > L) & vol_stable & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~rs_luo_raw)

    tu_draft = (
        radar_clean & (~touch_sell) & (~reduce) & (real_turn < 15.0) & (turn < 15.0) & (~big_press)
        & squeeze_bo & (alpha_day >= 1.0) & (alpha_hy >= 0.0) & (C > O) & vwap_hold
        & (pct >= 2.8) & (pct <= 8.5) & (upper_shd < 0.35) & (vr5 >= 1.25) & (H < up_rail * 1.02)
    )
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (~vol_hot) & (~big_press)
        & (pan_ratio >= hhv(pan_ratio, 20) * 0.995)
        & ((hy_ratio >= hhv(hy_ratio, 20) * 0.995) | (alpha_hy >= 1.0))
        & (alpha_day >= 1.5) & (alpha_hy >= 0.5) & (rs_pan5 >= 2.0) & (C > O) & vwap_hold
        & (pct >= 2.8) & (pct <= 8.2) & (upper_shd < 0.35) & (vr5 >= 1.10) & (turn < 18.0)
        & (winner <= 92.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (~vol_hot) & (rs_pan > 0.0) & (rs_hy >= 0.0)
        & (count_cond(rs_pan > ref(rs_pan, 1), 3) == 3) & (count_cond(rs_hy >= ref(rs_hy, 1), 2) == 2)
        & (rs_pan5 >= 2.5) & (C >= O) & vwap_hold & (pct >= 0.5) & (pct <= 3.5) & (upper_shd < 0.35)
        & (turn < 13.0) & (winner <= 92.0) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    anti_fall = (
        (((idx_pct <= 0.2) | (hy_pct <= 0.2)) & (alpha_day >= 0.8) & (alpha_hy >= 0.5))
        | ((rs_pan > 0.0) & (rs_pan >= ma(rs_pan, 5)) & (est_vol < ref(V, 1) * 0.85))
    )
    xi_draft = (
        radar_clean & (~touch_sell) & l2 & (~vol_hot) & (~big_press) & (rs_pan5 >= 1.5) & anti_fall
        & (turn < 15.0) & (winner <= 90.0) & ((C >= O) | (hold_rate >= 0.52)) & (pct >= -3.0) & (pct <= 2.8)
        & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash) & (rr >= 0.75)

    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi

    # 修正冷却顺序：先过位置与4道硬锁，最后才对真正生效的【底启】【中启】做 8 日冷却
    rs_qi_cond = (
        radar_clean & liq06 & (~low_price_mine)
        & (count_cond(rs_pan < 0.0, 15) >= 6)
        & (rs_pan > ref(rs_pan, 1))
        & (cross(rs_pan, np.zeros(n)) | (rs_pan5 >= 2.5))
        & (alpha_day >= 1.0) & (alpha_hy >= 0.0)
        & (C > O) & vwap_hold & (pct >= 1.8) & solid_yang
        & (vr5 >= 1.15) & (turn < 18.0) & (winner < 88.0) & (H < up_rail * 1.02)
    )
    zone_bottom = (((~l1) & (winner <= 60.0)) | (winner <= 45.0)) & (gain60 < 30.0)
    zone_middle = (~zone_bottom) & l2 & (winner <= 78.0) & (gain60 < 55.0)

    mid_qi_base_locks = (
        liq10 & l2 & l4 & (lights >= 4)
        & (~big_press) & (~touch_sell) & (~reduce)
        & (~mkt_freeze) & (~sys_crash) & (rr >= 0.85)
    )
    mid_qi_hy_locks = hy_valid & (alpha_hy >= 0.5) & (rs_hy >= 0.0)

    rs_di_qi_cond = rs_qi_cond & zone_bottom & (~touch_sell) & (~big_press) & (~sys_crash)
    rs_zhong_qi_cond = rs_qi_cond & zone_middle & mid_qi_base_locks & mid_qi_hy_locks

    rs_di_qi = tdx_filter(rs_di_qi_cond, 8)
    rs_zhong_qi = tdx_filter(rs_zhong_qi_cond, 8) & (~rs_di_qi)
    rs_qi = rs_di_qi | rs_zhong_qi
    rs_qi_blocked = rs_qi_cond & (~rs_di_qi_cond) & (~rs_zhong_qi_cond)

    rs_di = tdx_filter(
        normal_mb & hy_valid & (H > L) & (~brk) & (~nuke) & (~bad_bomb) & (~mine_all)
        & (winner <= 35.0) & (llv(L, 5) <= llv(L, 20) * 1.03)
        & (rs_pan < 0.0) & (rs_pan > ref(rs_pan, 1))
        & ((llv(rs_pan, 5) > llv(rs_pan, 20) + 1.5) | ((alpha_day >= 1.0) & (alpha_hy >= 0.5)))
        & ((C > O) | (hold_rate >= 0.52)),
        6,
    ) & (~(rs_right | rs_qi))

    rs_qiju = barslast(rs_qi)
    rs_che_raw = reduce | rs_weak | (
        normal_mb & (~zt) & (rs_qiju >= 1) & (rs_qiju <= 6)
        & (C < np.nan_to_num(valuewhen(rs_qi, L), nan=0.0) * 0.995)
    )

    # 雷达下半区 7 个风控柱（1:1 互斥）
    r_po = tdx_filter(brk, 2)
    r_zha = tdx_filter((nuke | bad_bomb) & (~r_po), 2)
    r_lei = tdx_filter(mine_all & (~r_po) & (~r_zha), 2)
    r_luo = tdx_filter(rs_luo_raw & (~r_po) & (~r_zha) & (~r_lei), 3)
    r_yin = tdx_filter(bleed & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo), 5)
    r_ya = tdx_filter((touch_sell | good_bomb) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin), 2)
    r_che = tdx_filter(rs_che_raw & (~rs_xi) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin) & (~r_ya), 3)

    # ================= 严格无放水多图共振路由 =================
    i = n - 1
    ln = int(lights[i])
    need_active = pick_3_active or pick_2_active
    need_di = pick_3_di or pick_2_di

    has_fatal_risk = bool(
        brk[i] or nuke[i] or touch_fail[i] or mine_all[i] or bleed[i] or touch_sell[i]
        or m_luo[i] or m_che[i] or zj_luo[i] or zj_po[i] or zj_che[i] or zj_blue[i]
        or rs_luo_raw[i] or r_po[i] or r_zha[i] or r_lei[i] or r_luo[i] or r_yin[i]
        or (rs_che_raw[i] and not (m_xi[i] or zj_xi[i] or rs_xi[i]))
    )

    # 龙头强板（彻底移除 strong_gene 恒真白送票，主图必须出真破冰启/箱体破/放量破20日高）
    low_dragon_base = bool(
        zt[i] and (not has_fatal_risk) and (gain60[i] < 45.0) and (count_cond(zt, 5)[i] <= 2)
        and (2.0 <= real_turn[i] <= 16.0) and (not big_press[i]) and (not sys_crash[i]) and (not stag3[i])
    )
    m_dragon_ok = bool(
        m_qi[i]
        or (box_coil[i] and (not np.isnan(ref_h10[i])) and (C[i] > ref_h10[i]) and l1[i])
        or (l1[i] and l2[i] and (not np.isnan(ref_h20[i])) and (C[i] > ref_h20[i]) and (vr5[i] >= 1.20) and (H[i] < up_rail[i] * 1.02))
    )
    dragon_cs = []
    if low_dragon_base:
        if m_dragon_ok:
            dragon_cs.append("主图")
        if zj_good_zt[i] or zj_qi[i] or zj_tu[i]:
            dragon_cs.append("资金")
        if good_zt[i] or rs_di_qi[i] or rs_zhong_qi[i]:
            dragon_cs.append("RS强板")
    low_dragon_zt = bool(low_dragon_base and len(dragon_cs) >= 2)
    not_zt_buyable = (not zt[i]) and (pct[i] < 8.8)

    pool = None
    hit_cnt = 0
    hit_word = ""
    hit_charts = []
    lamp_exempt = False
    blocked_reason = ""

    if (not has_fatal_risk) and need_active:
        # 0) 龙头强板分流（严格服从 3图/2图 开关）
        d_cnt = len(dragon_cs)
        if low_dragon_zt and ((d_cnt == 3 and pick_3_active) or (d_cnt == 2 and pick_2_active)):
            pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "DRAGON_BOARD", d_cnt, "强板", dragon_cs, (ln < 5)

        # 1) 底部启动【底启】（非涨停、0灯豁免、严守大顶/急跌/不跑输行业护栏）
        elif (
            not_zt_buyable and zone_bottom[i] and (not big_press[i]) and (not sys_crash[i])
            and (upper_shd[i] < 0.35) and (net_flow[i] >= 0.05)
            and ((not hy_valid[i]) or (alpha_hy[i] >= 0.0))
        ):
            q_cs = []
            if m_qi[i]:
                q_cs.append("主图")
            if zj_qi[i]:
                q_cs.append("资金")
            if rs_di_qi[i]:
                q_cs.append("RS底启")
            q_cnt = len(q_cs)
            if (q_cnt == 3 and pick_3_active) or (q_cnt == 2 and pick_2_active):
                pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "BOTTOM_START", q_cnt, "底启", q_cs, True

        # 2) 中部启动【中启】（非涨停、严卡4锁 + 真实行业超额）
        elif (
            not_zt_buyable and zone_middle[i] and mid_qi_base_locks[i] and mid_qi_hy_locks[i]
            and (upper_shd[i] < 0.35) and (net_flow[i] >= 0.05)
        ):
            q_cs = []
            if m_qi[i]:
                q_cs.append("主图")
            if zj_qi[i]:
                q_cs.append("资金")
            if rs_zhong_qi[i]:
                q_cs.append("RS中启")
            q_cnt = len(q_cs)
            if (q_cnt == 3 and pick_3_active) or (q_cnt == 2 and pick_2_active):
                pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "MID_START", q_cnt, "中启", q_cs, False

        # 3) 右侧四阳【突/攻/推/吸】（非涨停、严守真2/3图同字共振）
        if pool is None and not_zt_buyable and (H[i] < up_rail[i] * 1.02):
            c1_m = {"突": m_tu[i], "攻": m_gong[i], "推": m_tui[i], "吸": m_xi[i]}
            c2_m = {"突": zj_tu[i], "攻": zj_gong[i], "推": zj_tui[i], "吸": zj_xi[i]}
            c4_m = {"突": rs_tu[i], "攻": rs_gong[i], "推": rs_tui[i], "吸": rs_xi[i]}
            matches = []
            for k in ACTIVE_KEYS:
                if k == "吸":
                    lamp_ok = (ln >= 5) or (ln >= 4 and bool(l1[i] and l2[i]) and bool(l3[i] or vol_shrink[i]))
                    if (not lamp_ok) or upper_shd[i] >= 0.45:
                        continue
                else:
                    if ln < 5 or upper_shd[i] >= 0.35 or net_flow[i] < 0.05:
                        continue
                    if hy_valid[i] and alpha_hy[i] < 0.0:
                        continue
                cs = []
                if c1_m[k]:
                    cs.append("主图")
                if c2_m[k]:
                    cs.append("资金")
                if c4_m[k]:
                    cs.append("RS雷达")
                if len(cs) < 2:
                    continue
                matches.append((len(cs), int("RS雷达" in cs), k, cs))
            if matches:
                matches.sort(key=lambda x: (x[0], x[1]), reverse=True)
                hc, _, hw, cs = matches[0]
                if (hc == 3 and pick_3_active) or (hc == 2 and pick_2_active):
                    pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "RIGHT", hc, hw, cs, False

    # 4) 底部见底苗头【底】（完全豁免六灯，独立潜伏观察，不与启动票抢可买Top3）
    if pool is None and need_di and (not zt[i]):
        di_veto = bool(
            brk[i] or nuke[i] or touch_fail[i] or mine_all[i] or bleed[i] or touch_sell[i]
            or m_luo[i] or zj_luo[i] or zj_po[i] or zj_blue[i] or rs_luo_raw[i]
            or (est_amt[i] < 40000000.0) or (upper_shd[i] >= 0.45)
        )
        if not di_veto:
            dcs = []
            if m_di[i]:
                dcs.append("主图")
            if zj_di[i]:
                dcs.append("资金")
            if rs_di[i]:
                dcs.append("RS底")
            dcnt = len(dcs)
            if (dcnt == 3 and pick_3_di) or (dcnt == 2 and pick_2_di):
                pool, hit_cnt, hit_word, hit_charts, lamp_exempt = "BOTTOM_SEED", dcnt, "底", dcs, True

    if (pool is None) and (not force_detail):
        return None
    if pool is None:
        pool = "DIAG"
        if zt[i] and (not low_dragon_zt):
            blocked_reason = "高位/弱板或共振不足已过滤"
        elif not hy_valid[i]:
            blocked_reason = "缺行业基准数据(RS阳已锁)"
        elif big_press[i]:
            blocked_reason = "头顶紧贴半年/年线大顶死压"
        elif rs_qi_blocked[i]:
            if winner[i] > 78.0 or gain60[i] >= 55.0:
                blocked_reason = f"高位伪启已拦截(获利{winner[i]:.0f}%/60日涨{gain60[i]:.0f}%)"
            else:
                blocked_reason = "中部启动未过4道加严锁"

    if pool == "BOTTOM_SEED":
        has_fatal_risk = False

    # ================= 1:1 完整还原 36 状态码、价位、仓位与四图大白话 =================
    trend_ok = bool(
        normal_mb[i] and l1[i] and l2[i] and liq10[i] and (not low_price_mine[i])
        and (not mkt_freeze[i]) and (not brk[i]) and (not nuke[i])
        and (not bad_bomb[i]) and (not mine_all[i]) and (not bleed[i])
    )
    eff_bo = bool(
        intraday_obs and trend_ok and hy_valid[i] and vol_stable[i] and (C[i] > today_res[i]) and vwap_hold[i]
        and (vr5[i] >= 1.20) and (turn[i] < 18.0) and (upper_shd[i] < 0.32) and (pct[i] <= 7.8)
        and (not zt[i]) and (not touch_fail[i]) and (not big_press[i]) and (not momentum_over[i])
        and (alpha_day[i] >= 0.5) and (alpha_hy[i] >= 0.0)
    )
    near_res = bool(
        normal_mb[i] and (not zt[i]) and (not touch_fail[i])
        and (today_res[i] * 0.985 <= C[i] <= today_res[i] * 1.008)
        and vwap_hold[i] and (not touch_sell[i]) and (not eff_bo)
    )
    weak_reason = (
        "破BBI趋势坏" if not l2[i] else (
            "破5线盘口弱" if C[i] < ma5[i] else (
                "压均价下抛压重" if not vwap_hold[i] else (
                    "明显跑输板块偏弱" if alpha_hy[i] < -1.5 else "缺超额资金推动"
                )
            )
        )
    )
    has_draft = bool(tu_draft[i] or gong_draft[i] or tui_draft[i] or xi_draft[i])
    liq_short = bool(
        (tu_draft[i] and not liq10[i])
        or (gong_draft[i] and not liq15[i])
        or (tui_draft[i] and not liq10[i])
        or (xi_draft[i] and not liq08[i])
    )
    prev_plan = bool(rs_tu[i - 1] or rs_gong[i - 1] or rs_tui[i - 1] or rs_xi[i - 1] or rs_qi[i - 1]) if i > 0 else False

    def_code = (
        1 if brk[i] else 2 if nuke[i] else 3 if bad_bomb[i] else 4 if ho_brk[i] else
        5 if fake_bo[i] else 6 if mine_core[i] else 7 if stag3[i] else 8 if bleed[i] else
        9 if good_bomb[i] else 36 if low_dragon_zt else 10 if zt[i] else 11 if touch_sell[i] else
        12 if (near_res and not rs_qi[i]) else 13 if (rs_che_raw[i] and not rs_xi[i]) else
        14 if (alert_raw[i] and not rs_tu[i]) else 0
    )
    disc_code = (
        15 if ((low_price_mine[i] and has_draft) or liq_short) else
        16 if (mkt_freeze[i] and has_draft) else
        17 if (sys_crash[i] and (has_draft or eff_bo)) else
        18 if (early_ban and (prev_plan or (lights[i] >= 5 and vwap_hold[i]))) else
        19 if ((tu_draft[i] and rr[i] < 0.85) or (gong_draft[i] and rr[i] < 0.85) or (tui_draft[i] and rr[i] < 0.85) or (xi_draft[i] and rr[i] < 0.75)) else
        20 if (intraday_obs and (rs_tu[i] or rs_gong[i] or rs_tui[i] or rs_qi[i]) and not eff_bo) else 0
    )
    off_code = (
        21 if eff_bo else 33 if rs_tu[i] else 22 if rs_gong[i] else 23 if rs_tui[i] else
        24 if (rs_xi[i] and intraday_obs) else 25 if rs_xi[i] else 34 if rs_qi[i] else 0
    )
    norm_code = (
        35 if rs_di[i] else 26 if not l2[i] else 27 if not l1[i] else 28 if big_press[i] else
        29 if momentum_over[i] else 30 if (squeeze[i] and l1[i] and l2[i]) else 31 if trend_ok else 32
    )
    status_code = 0 if not normal_mb[i] else (
        def_code if def_code > 0 else (
            disc_code if disc_code > 0 else (
                off_code if off_code > 0 else norm_code
            )
        )
    )

    env_k = (
        (0.7 if (rs_qi[i] or pool in ("BOTTOM_START", "MID_START", "DRAGON_BOARD")) else 0.0) if (mkt_freeze[i] or sys_crash[i]) else (
            0.85 if (mkt_diverge[i] and rs_pan[i] > 0 and rs_hy[i] >= 0) else (
                0.65 if mkt_diverge[i] else 1.0
            )
        )
    )
    base_pos = (
        25.0 if (rs_gong[i] or eff_bo) else (
            20.0 if (rs_tu[i] or rs_xi[i] or rs_zhong_qi[i] or pool == "MID_START") else (
                15.0 if (rs_tui[i] or rs_di_qi[i] or pool in ("BOTTOM_START", "DRAGON_BOARD") or status_code == 36) else (
                    10.0 if (rs_di[i] or pool == "BOTTOM_SEED") else 0.0
                )
            )
        )
    )
    rr_k = 1.1 if rr[i] >= 2.0 else (0.75 if rr[i] < 1.2 else 1.0)
    raw_pos = min(base_pos * env_k * rr_k, 1.5 / max(stop_dist[i], 0.1) * 100.0) * (
        0.5 if status_code == 24 else (0.7 if status_code == 21 else 1.0)
    )
    pos_pct = int(min(max(int(raw_pos // 5) * 5, 10 if base_pos > 0 else 0), 25)) if base_pos > 0 else 0

    struct_sell = min(today_res[i], up_rail[i]) if up_rail[i] > C[i] * 1.015 else today_res[i]
    price_xi = (
        (min(C[i], max(today_def[i], min(ma5[i], vwap[i]))) if is_live_intraday else min(C[i], max(tom_def[i], ma5[i])))
        if (trend_ok or rs_right[i] or pool in ("BOTTOM_START", "MID_START", "BOTTOM_SEED", "DRAGON_BOARD")) else 0.0
    )
    price_bo = (today_res[i] if is_live_intraday else tom_res[i]) if (trend_ok or rs_right[i] or pool in ("BOTTOM_START", "MID_START", "DRAGON_BOARD")) else 0.0
    if zt[i]:
        price_sell = zt_price[i]
    elif C[i] < vwap[i]:
        price_sell = vwap[i]
    elif C[i] >= today_res[i]:
        cand_hi = min(tom_res[i], up_rail[i]) if up_rail[i] > C[i] * 1.015 else tom_res[i]
        price_sell = min(zt_price[i], max(today_res[i] + atr_y[i] * 1.2, cand_hi))
    else:
        price_sell = min(zt_price[i], struct_sell)

    is_bottom_track = pool in ("BOTTOM_START", "BOTTOM_SEED") or bool(rs_di_qi[i])
    price_stop = L[i] if (is_bottom_track or status_code == 34) else (today_def_final[i] if is_live_intraday else tom_def[i])

    # 客观技术基础分（0~65分，不偏向追高、不给涨停白送分）
    tech_score = 0.0
    if pool in ("DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED"):
        tech_score += 15.0 if scr[i] <= 14.0 else (11.0 if scr[i] <= 20.0 else (6.0 if scr[i] <= 26.0 else 2.0))
        tech_score += 15.0 if gain60[i] < 15.0 else (11.0 if gain60[i] < 30.0 else (6.0 if gain60[i] < 45.0 else 2.0))
        tech_score += 13.0 if hit_cnt >= 3 else 7.0
        if hy_valid[i]:
            tech_score += max(0.0, min(float(alpha_hy[i]), 6.0)) * 2.0
        tech_score += min(max(float(rr[i]), 0.0), 2.5) * 4.0
    focus_score = int(min(max(round(tech_score), 0), 65))

    # 图 1~4 大白话
    c1_risk = bool(
        (brk[i] or nuke[i] or touch_fail[i] or mine_all[i] or bleed[i] or touch_sell[i]
         or reduce[i] or high_win_dump[i] or m_luo[i] or m_che[i])
        and (not zt[i]) and (not (m_right[i] or m_qi[i]))
    )
    if low_dragon_zt:
        c1_cmd = "指令:【强板】低位优质首/二板(盘中可排/盘后次日接)"
    elif zt[i]:
        c1_cmd = "指令:【高位/弱板】持仓格局(空仓慎排)"
    elif m_right[i] and m_qi[i]:
        c1_cmd = "指令:【共振】底部启动+右侧突破"
    elif m_tu[i]:
        c1_cmd = "指令:【突】低位平台首破"
    elif m_gong[i]:
        c1_cmd = "指令:【攻】强势突破"
    elif m_tui[i]:
        c1_cmd = "指令:【推】连阳推升"
    elif m_xi[i]:
        c1_cmd = "指令:【吸】缩量回踩"
    elif m_qi[i]:
        c1_cmd = "指令:【底启】底部启动(破今低撤)" if zone_bottom[i] else ("指令:【中启】中部再启" if zone_middle[i] else "指令:【高位伪启】慎追")
    elif m_luo[i]:
        c1_cmd = "指令:【落】高位派发/退潮止盈"
    elif m_che[i]:
        c1_cmd = "指令:【撤】假启动触发止损"
    elif c1_risk and pool != "BOTTOM_SEED":
        c1_cmd = "指令:【避险/兑现】触发风控看雷达"
    elif m_di[i]:
        c1_cmd = "指令:【底】低位衰竭观察(待老王验资)"
    elif C[i] >= bbi[i]:
        c1_cmd = "指令:【持股】守止盈/生命线"
    else:
        c1_cmd = "指令:【空仓观望】弱势区"

    z_state = (
        "红柱加速流入｜" if (zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1]) else (
            "黄柱流入减速｜" if zj_flow[i] >= 0 else (
                "青柱水下暗吸｜" if zj_flow[i] > zj_flow[i - 1] else "蓝柱持续流出｜"
            )
        )
    )
    s_state = "筹码高度锁仓" if scr[i] <= 15 else ("筹码较集中" if scr[i] <= 24 else "筹码较分散")
    e_state = (
        "(轻筹易拉)" if (elasticity[i] >= 0.65 and pct[i] >= 2.5) else (
            "(高换对倒)" if (turn[i] >= 18 and net_flow[i] < 0.15) else ""
        )
    )
    c2_top = z_state + s_state + e_state

    if not normal_mb[i]:
        c2_bot = "非沪深主板或次新股,不适用本套资金模型"
    elif zj_good_zt[i] or low_dragon_zt:
        c2_bot = "资金结论:【强板锁仓】低位筹码健康!盘中可排板/回封跟，盘后看次日接力"
    elif zt[i]:
        c2_bot = "资金结论:高位/爆量涨停!持仓格局防炸,空仓切勿盲排"
    elif zj_qi[i] and zj_right[i]:
        c2_bot = "资金结论:【共振】破冰点火+右侧穿峰强攻!主力主升"
    elif zj_qi[i]:
        c2_bot = "资金结论:【启】真资破冰点火!待老王暗盘终验"
    elif zj_tu[i]:
        c2_bot = "资金结论:【突】放量穿筹码峰解放!真资突破信号"
    elif zj_gong[i]:
        c2_bot = "资金结论:【攻】高弹性锁仓强攻!主力真金主升"
    elif zj_tui[i]:
        c2_bot = "资金结论:【推】资金连红递增推升!筹码稳步上移"
    elif zj_xi[i]:
        c2_bot = "资金结论:【吸】缩量洗盘资金未出!健康锁仓回踩"
    elif zj_po[i]:
        c2_bot = "资金结论:【破】资金放量破零轴转空!坚决清仓避险"
    elif zj_luo[i]:
        c2_bot = "资金结论:【落】资金偷跑/高位派发!逢高分批落袋"
    elif zj_che[i]:
        c2_bot = "资金结论:【撤】资金断流或破买低!短线假启快撤"
    elif zj_di[i]:
        c2_bot = "资金结论:【底】低位暗吸现底背离,待老王暗盘确认"
    elif zj_top_div[i] or zj_high_dump[i]:
        c2_bot = "资金结论:获利盘松动/暗中出货,别追高防砸盘"
    elif zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1] and net_flow[i] >= 0:
        c2_bot = "资金结论:主力持续净流入,资金面健康持股为主"
    elif zj_flow[i] >= 0 and zj_flow[i] >= zj_flow[i - 1]:
        c2_bot = "资金结论:虽处红柱但今日盘口分歧,切勿盲目追"
    elif zj_flow[i] >= 0:
        c2_bot = "资金结论:红转黄流入减速,防冲高回落先控仓"
    elif zj_flow[i] > zj_flow[i - 1]:
        c2_bot = "资金结论:水下青柱暗吸试探,未翻红前先观望"
    else:
        c2_bot = "资金结论:蓝柱持续净流出,弱势抽血期管住手"

    l3_txt = "3量能亮" if l3[i] else ("3量能缩" if vol_shrink[i] else ("3量能热" if vol_hot[i] else "3量能冷"))
    c3_top = (
        f"{'1大势亮' if l1[i] else '1大势灭'} {'2多空亮' if l2[i] else '2多空灭'} {l3_txt} "
        f"{'4承接亮' if l4[i] else '4承接灭'} {'5动能亮' if l5[i] else '5动能灭'} {'6拐点亮' if l6[i] else '6拐点灭'}"
    )
    prev_ln = int(lights[i - 1]) if i > 0 else 0
    if not normal_mb[i]:
        c3_suffix = "非沪深主板/次新股不适用"
    elif lamp_exempt:
        c3_suffix = f"底部赛道豁免绿灯({ln}灯也认·油门限轻仓)，核心看老王暗盘"
    elif ln == 6 and prev_ln < 6:
        c3_suffix = "首日六灯全亮转强!优先看共振买点"
    elif ln == 6:
        c3_suffix = "持续六灯全亮多头强!持股守防线勿追高"
    elif ln == 5:
        c3_suffix = "五灯达标偏强!配合同字共振可做"
    elif ln == 4:
        c3_suffix = "四灯震荡分化!中部启动/缩量低吸可用"
    else:
        c3_suffix = "三灯及以下弱势区!仅底部豁免赛道看，右侧坚决管住手"
    c3_bot = f"{ln}亮{6 - ln}灭｜{c3_suffix}"

    loss_tag = "[亏查F10]" if q.get("is_loss") else ""
    s_jun = f"{vwap[i]:.2f}"
    s_xi = f"{price_xi:.2f}"
    s_tu = f"{today_res[i]:.2f}"
    s_pao = f"{price_sell:.2f}"
    s_fang = f"{price_stop:.2f}"
    s_mya = f"{tom_res[i]:.2f}"
    s_mfang = f"{tom_def[i]:.2f}"
    s_low = f"{L[i]:.2f}"

    top_map = {
        0: "今天不买｜非主板/次新股,直接跳过",
        1: f"今天不买(破清)｜破防守{s_fang},立刻全清别扛",
        2: f"今天不买(快清)｜低开核按,不过{s_jun}全清",
        3: f"今天不买(快清)｜恶性炸板!立刻清,反抽不过{s_jun}走",
        4: f"今天不买(止盈)｜高开破均价{s_jun},立刻锁利走",
        5: f"今天不买(减清)｜假突破回落,破均{s_jun}先减/清",
        6: f"今天不买(有坑)｜砸盘/高换分歧!不过{s_jun}快走",
        7: f"今天不买(出货)｜3日爆量滞涨!持仓破{s_jun}先走",
        8: f"今天不买(阴跌)｜3连阴割肉!不过{s_jun}先撤",
        9: f"今天不追(卖半)｜良性炸板先卖半,剩半守{s_jun}",
        10: "高位/弱板慎排｜持仓封死格局,炸板破均价立刻走",
        11: f"今天不买(卖半)｜撞压{s_tu}回落先卖半,破{s_jun}清",
        12: f"今天不追｜顶压{s_tu},持仓破{s_jun}卖半",
        13: f"今天不买(撤退)｜{weak_reason},先减半破{s_fang}清",
        14: f"今天不买(落袋)｜高获利派发/RS背离,冲{s_pao}卖半破{s_jun}清",
        15: "今天不买｜股价<2.2或成交额不足,冷门放弃",
        16: "今天不买｜大盘缩量冰点期,空仓休息",
        17: f"今天慎买｜大盘/板块急跌防补跌!持仓破{s_fang}清",
        18: f"10点前排雷期不买｜持仓冲{s_pao}抛半,破{s_fang}清",
        19: f"今天不买｜离{tom_res_name}{s_mya}太近,赚少亏多不做",
        20: f"盘中参考｜守{s_jun}可试半仓｜尾盘确认｜破{s_fang}清",
        21: f"RS双强破｜踩{s_tu}跟｜冲{s_pao}抛半(待老王验资)",
        22: f"RS龙头攻｜RS新高{s_jun}上{loss_tag}｜抛{s_pao}(待验资)",
        23: f"RS抱团推｜RS爬坡{s_jun}上{loss_tag}｜防{s_fang}(待验资)",
        24: f"RS抗跌试半｜{s_xi}吸｜破{s_fang}清(待验资)",
        25: f"RS抗跌低吸｜踩{s_xi}吸{loss_tag}｜防{s_fang}(待验资)",
        26: f"今天不买｜破BBI趋势坏,持仓反抽{s_pao}减/清",
        27: f"60线下观察｜若出【底/底启】看老王暗盘｜防{s_fang}",
        28: f"今天不买｜紧贴{tom_res_name}{s_mya},冲{s_pao}先卖半",
        29: f"今天不追｜触上轨/离5线远!冲{s_pao}卖半破{s_fang}清",
        30: f"波动率挤压蓄势｜盯放量过{s_tu}跟｜破{s_fang}清",
        31: (
            f"跑输行业属跟风｜勿追高!持仓守{s_fang}防分歧" if (hy_valid[i] and alpha_hy[i] < 0) else
            f"趋势健康·勿追｜踩{s_xi}吸或过{s_tu}跟｜破{s_fang}清"
        ),
        32: f"今天不买｜{weak_reason},持仓破{s_fang}清",
        33: f"RS挤压突｜{s_jun}上{loss_tag}｜抛{s_pao}(待验资)",
        34: (
            f"RS底部启动(免六灯)｜破今低{s_low}撤{loss_tag}｜待老王验资" if rs_di_qi[i] else
            f"RS中部启动(4锁全过)｜防{s_fang}{loss_tag}｜待老王验资"
        ),
        35: f"RS大底苗头(免六灯)｜先于行业止跌｜防今低{s_low}｜待老王验资",
        36: (
            f"龙头强板可排({pos_pct}%)｜盘中可排板/回封跟,破均{s_jun}撤" if is_live_intraday else
            f"龙头强板({pos_pct}%)｜已封板看明日接力预案,防{s_mfang}"
        ),
    }
    bot_map = {
        0: "明日[不适用]:仅限沪深主板非ST满60日个股",
        1: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        2: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        3: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        4: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        5: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        6: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        7: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        8: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        9: f"明日[分歧待确认]:明平高开翻红看反包,低开破今均{s_jun}立刻清",
        10: f"明日[防兑现]:空仓勿盲追!高开破均价兑现,不破守{s_mfang}",
        11: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        12: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        13: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        14: f"明日[分歧震荡]:先看承接!过{s_mya}转强,破{s_mfang}清",
        15: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        16: "明日[待确认]:大盘冰点或太冷门,明天继续空仓观望",
        17: f"明日[待确认]:板块大跌防补跌!明企稳过{s_mya}再看,破{s_mfang}走",
        18: f"盘中预案:10点后看承接!过{s_tu}放量跟,破{s_fang}立刻清",
        19: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        20: f"盘中预案:14:30守均{s_jun}确认加仓｜破{s_fang}清",
        21: f"明日[领涨延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        22: f"明日[领涨延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        23: f"明日[抱团延续]:慢牛平开跟｜急拉>4%不追｜破{s_mfang}弃",
        24: f"明日[抗跌待认]:不破今低+强于行业低吸｜破{s_mfang}放弃",
        25: f"明日[抗跌待认]:不破今低+强于行业低吸｜破{s_mfang}放弃",
        26: f"明日[惯性走弱]:禁抄底!反抽不过{s_mya}走,破{s_mfang}必清",
        27: f"明日[待确认]:60线{ma60[i]:.2f}下方，无【底/底启】+真暗吸不买",
        28: f"明日[待确认]:卡{tom_res_name}{s_mya},明放量过再买,破{s_mfang}清",
        29: f"明日[分歧震荡]:不追高!持仓冲{s_pao}分批卖,空仓等踩5线",
        30: f"明日[变盘在即]:弹簧已压紧!放量破{s_mya}直接跟,破{s_mfang}弃",
        31: f"明日[待确认]:放量站稳{tom_res_name}{s_mya}可跟,持仓破{s_mfang}清",
        32: f"明日[待确认]:多看少动!明过{s_mya}转强,破{s_mfang}清",
        33: f"明日[领涨延续]:平~+2%跟｜高开>3.5%不追｜破{s_mfang}弃",
        34: f"明日[启动验证]:不破{s_low}且强于行业轻试｜破{s_low}必撤",
        35: "明日[底部潜伏]:老王真暗吸留池埋伏，等放量出【底启】加仓",
        36: f"明日[强板接力]:平~+3%承接强可轻追/回封排｜高开>6%不追｜防{s_mfang}",
    }

    c4_top_txt = top_map.get(status_code, "")
    if not hy_valid[i]:
        c4_top_txt = f"[缺行业·RS已锁阳] {c4_top_txt}"
    elif blocked_reason:
        c4_top_txt = f"[{blocked_reason}] {c4_top_txt}"

    # 打包最近 75 个交易日四联图完整绘图序列
    w = min(75, n)
    st = n - w
    c1_marks, c2_marks, c4_pos_bars, c4_neg_bars = [], [], [], []
    c2_bars = []
    l_rows = [[] for _ in range(6)]

    for k in range(st, n):
        idx_k = k - st
        for flag, lbl, col, pos in [
            (m_tu[k], "突", "#0088ff", "low"),
            (m_gong[k], "攻", "#ff3b30", "low"),
            (m_tui[k], "推", "#00e5ff", "low"),
            (m_xi[k], "吸", "#ffd60a", "low"),
            (m_qi[k], "启", "#ff2df7", "low"),
            (m_di[k], "底", "#ffd60a", "low"),
            (m_luo[k], "落", "#ff4dff", "high"),
            (m_che[k], "撤", "#00d966", "high"),
            (m_po[k], "破", "#00b34d", "high"),
        ]:
            if flag:
                c1_marks.append([idx_k, clean_num(L[k] * 0.985 if pos == "low" else H[k] * 1.015), lbl, col, pos])

        zf = float(zj_flow[k])
        zf_p = float(zj_flow[k - 1]) if k > 0 else zf
        zcol = "#ff3b30" if (zf >= 0 and zf >= zf_p) else ("#ffd60a" if zf >= 0 else ("#00e5ff" if zf > zf_p else "#2f7cff"))
        c2_bars.append({"value": clean_num(zf, 1), "itemStyle": {"color": zcol}})

        for flag, lbl, col, side in [
            (zj_tu[k], "突", "#0088ff", 1),
            (zj_gong[k], "攻", "#ff3b30", 1),
            (zj_tui[k], "推", "#00e5ff", 1),
            (zj_xi[k], "吸", "#ffd60a", 1),
            (zj_qi[k], "启", "#ff2df7", 1),
            (zj_luo[k], "落", "#ff4dff", 1),
            (zj_po[k], "破", "#00d966", -1),
            (zj_che[k], "撤", "#00aa44", -1),
            (zj_di[k], "底", "#ffd60a", -1),
        ]:
            if flag:
                yv = max(zf, 0) + 6 if side > 0 else min(zf, 0) - 6
                c2_marks.append([idx_k, clean_num(yv, 1), lbl, col])

        l3c = "#ff3b30" if l3[k] else ("#00e5ff" if vol_shrink[k] else ("#ffd60a" if vol_hot[k] else "#555555"))
        row_cols = [
            "#ff3b30" if l1[k] else "#00a844",
            "#ff3b30" if l2[k] else "#00a844",
            l3c,
            "#ff3b30" if l4[k] else "#00a844",
            "#ff3b30" if l5[k] else "#00a844",
            "#ff3b30" if l6[k] else "#00a844",
        ]
        for r_i in range(6):
            l_rows[r_i].append(row_cols[r_i])

        p_val, p_lbl, p_col = 0, "", "#444"
        if rs_tu[k]:
            p_val, p_lbl, p_col = 4.8, "突", "#0088ff"
        elif rs_gong[k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif rs_tui[k]:
            p_val, p_lbl, p_col = 4.2, "推", "#ffd60a"
        elif rs_xi[k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#00e5ff"
        elif rs_di_qi[k]:
            p_val, p_lbl, p_col = 4.6, "底启", "#ff2df7"
        elif rs_zhong_qi[k]:
            p_val, p_lbl, p_col = 4.6, "中启", "#c084fc"
        elif rs_di[k]:
            p_val, p_lbl, p_col = 2.6, "底", "#ffd60a"
        c4_pos_bars.append({"value": p_val, "lbl": p_lbl, "itemStyle": {"color": p_col}})

        n_val, n_lbl, n_col = 0, "", "#444"
        if r_po[k]:
            n_val, n_lbl, n_col = -5.0, "破", "#00d966"
        elif r_zha[k]:
            n_val, n_lbl, n_col = -4.5, "炸", "#00dd00"
        elif r_lei[k]:
            n_val, n_lbl, n_col = -4.0, "雷", "#00aa00"
        elif r_luo[k]:
            n_val, n_lbl, n_col = -3.6, "落", "#ff4dff"
        elif r_yin[k]:
            n_val, n_lbl, n_col = -3.2, "阴", "#008800"
        elif r_ya[k]:
            n_val, n_lbl, n_col = -2.7, "压", "#008cff"
        elif r_che[k]:
            n_val, n_lbl, n_col = -2.2, "撤", "#64d2ff"
        c4_neg_bars.append({"value": n_val, "lbl": n_lbl, "itemStyle": {"color": n_col}})

    chart_data = {
        "dates": [d[5:] for d in dates[st:]],
        "ohlc": [[clean_num(O[k]), clean_num(C[k]), clean_num(L[k]), clean_num(H[k])] for k in range(st, n)],
        "ma5": [clean_num(x) for x in ma5[st:]],
        "life": [clean_num(base_def[k]) if C[k] >= bbi[k] else None for k in range(st, n)],
        "brk_line": [clean_num(bbi[k]) if C[k] < bbi[k] else None for k in range(st, n)],
        "ma60": [clean_num(x) for x in ma60[st:]],
        "up_rail": [clean_num(x) for x in up_rail[st:]],
        "dn_rail": [clean_num(x) for x in dn_rail[st:]],
        "c1_marks": c1_marks,
        "c2_bars": c2_bars,
        "c2_ma": [clean_num(x, 1) for x in zj_ma[st:]],
        "c2_marks": c2_marks,
        "l_rows": l_rows,
        "c4_pos": c4_pos_bars,
        "c4_neg": c4_neg_bars,
        "squeeze": [1 if squeeze[k] else 0 for k in range(st, n)],
    }

    if pool == "DRAGON_BOARD":
        v98_tag = f"{hit_cnt}图[强板]｜{ln}灯"
    elif pool == "BOTTOM_START":
        v98_tag = f"{hit_cnt}图[底启]｜{ln}灯(豁免)"
    elif pool == "MID_START":
        v98_tag = f"{hit_cnt}图[中启]｜{ln}灯"
    elif pool == "RIGHT":
        v98_tag = f"{hit_cnt}图[{hit_word}]｜{ln}灯"
    elif pool == "BOTTOM_SEED":
        v98_tag = f"{hit_cnt}图[底]｜{ln}灯(潜伏)"
    else:
        v98_tag = f"未过共振｜{ln}灯·码{status_code}"

    return {
        "pool": pool,       # DRAGON_BOARD / BOTTOM_START / MID_START / RIGHT / BOTTOM_SEED / DIAG
        "pool_type": pool,
        "tech_date": dates[i],
        "v98_tag": v98_tag,
        "data_src": data_src,
        "hy_name": hy_name if hy_valid[i] else "缺行业(RS已锁)",
        "hy_ok": bool(hy_valid[i]),
        "hy_is_proxy": hy_is_proxy,
        "is_zt": bool(zt[i]),
        "is_good_zt": low_dragon_zt,
        "time_phase": time_phase,
        "vol_ratio": round(float(ratio), 4),
        "vwap_hold": bool(vwap_hold[i]),
        "hit_cnt": hit_cnt,
        "hit_word": hit_word,
        "hit_charts": "+".join(hit_charts) if hit_charts else "未达真共振",
        "lamp_exempt": lamp_exempt,
        "has_fatal_risk": has_fatal_risk,
        "blocked_reason": blocked_reason,
        "focus_score": focus_score,
        "lights": ln,
        "scr": clean_num(scr[i], 1),
        "rr": clean_num(rr[i], 2),
        "code": q["code"],
        "name": q["name"],
        "mv": clean_num(q["float_mv"], 0),
        "close": clean_num(C[i], 2),
        "pct": clean_num(pct[i], 2),
        "turn": clean_num(real_turn[i] if zt[i] else turn[i], 1),
        "amt_yi": clean_num(est_amt[i] / 1e8, 2),
        "raw_amt_wan": clean_num(A[i] / 10000.0, 1),
        "amt_wan": clean_num(A[i] / 10000.0, 1),
        "winner": clean_num(winner[i], 1),
        "gain60": clean_num(gain60[i], 1),
        "alpha": clean_num(alpha_day[i], 2),
        "alpha_hy": clean_num(alpha_hy[i], 2) if hy_valid[i] else None,
        "rs_pan": clean_num(rs_pan[i], 2),
        "rs_hy": clean_num(rs_hy[i], 2) if hy_valid[i] else None,
        "vwap_tag": "均线上" if vwap_hold[i] else "均线下",
        "status_code": status_code,
        "pos_pct": pos_pct,
        "price_xi": clean_num(price_xi, 2),
        "price_bo": clean_num(price_bo, 2),
        "price_sell": clean_num(price_sell, 2),
        "price_stop": clean_num(price_stop, 2),
        "tom_def": clean_num(L[i] if is_bottom_track else tom_def[i], 2),
        "def_label": "撤位(今低)" if is_bottom_track else "明防",
        "tom_res": clean_num(tom_res[i], 2),
        "c1_cmd": c1_cmd,
        "c2_top": c2_top,
        "c2_bot": c2_bot,
        "c3_top": c3_top,
        "c3_bot": c3_bot,
        "c4_top": c4_top_txt,
        "c4_bot": bot_map.get(status_code, ""),
        "chart": chart_data,
    }


def run_full_screener(idx_map, stock_to_hy, is_live_intraday, from_open, pick_flags=None, mv_min=None, mv_max=None):
    """严格扫描沪深主板（放宽至 15~800 亿覆盖机构中军，支持 MV_MIN/MV_MAX 环境变量）"""
    if mv_min is None:
        mv_min = to_float(os.environ.get("MV_MIN"), 15.0)
    if mv_max is None:
        mv_max = to_float(os.environ.get("MV_MAX"), 800.0)
    if pick_flags is None:
        pick_flags = (
            env_flag("PICK_3_ACTIVE", True),
            env_flag("PICK_2_ACTIVE", True),
            env_flag("PICK_3_DI", True),
            env_flag("PICK_2_DI", True),
        )
    p3a, p2a, p3d, p2d = pick_flags
    if not any(pick_flags):
        return [], [], {"scanned": 0, "candidates": 0}

    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 80] for i in range(0, len(all_syms), 80)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            quotes.update(res)

    candidates = []
    need_di = p3d or p2d
    min_amt_pre = 35000000.0 if need_di else 55000000.0
    min_pct_pre = -4.5 if need_di else -3.8

    for q in quotes.values():
        nm = q["name"].upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        if q["close"] < 2.2 or q["prev_close"] <= 0:
            continue
        mv = q["float_mv"]
        if mv > 0 and (mv < mv_min or mv > mv_max):
            continue
        pct_v = (q["close"] - q["prev_close"]) / q["prev_close"] * 100.0
        if pct_v < min_pct_pre:
            continue
        is_zt_now = q["zt_price"] > 0 and q["close"] >= q["zt_price"] - 1e-4 and abs(q["close"] - q["high"]) < 1e-4
        if q["zt_price"] > 0 and q["high"] >= q["zt_price"] - 1e-4 and not is_zt_now:
            continue
        est_amt = q["amount"] / ratio if is_live_intraday else q["amount"]
        if (not is_zt_now) and est_amt < min_amt_pre:
            continue
        est_turn = q["turnover"] / ratio if is_live_intraday else q["turnover"]
        if (not is_zt_now) and q["turnover"] > 0 and est_turn >= 19.0:
            continue
        candidates.append(q)

    print(f"V9.9封板引擎扫主板(市值{mv_min:.0f}-{mv_max:.0f}亿) | 有效:{len(quotes)} | 进入精算:{len(candidates)}", flush=True)
    active_list, di_list = [], []
    with ThreadPoolExecutor(max_workers=10) as ex:
        futs = [
            ex.submit(analyze_stock_v98, q, idx_map, stock_to_hy, is_live_intraday, from_open, False, pick_flags)
            for q in candidates
        ]
        for fut in as_completed(futs):
            res = fut.result()
            if not res:
                continue
            if res["pool"] in ("DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT"):
                active_list.append(res)
            elif res["pool"] == "BOTTOM_SEED":
                di_list.append(res)

    active_list.sort(
        key=lambda x: (
            x.get("focus_score") or 0,
            x["hit_cnt"],
            x["rr"] or 0,
            -(x["gain60"] or 50),
        ),
        reverse=True,
    )
    di_list.sort(
        key=lambda x: (x.get("focus_score") or 0, x["hit_cnt"], -(x["winner"] or 50)),
        reverse=True,
    )
    return active_list, di_list, {"scanned": len(quotes), "candidates": len(candidates)}


# ==================== 客观综合打分（技术65分 + 老王真金35分，总净流出封顶） ====================

def calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan):
    """满分100：技术65分 + 老王L2真金35分；低占比噪音微加分，总净流出封顶"""
    base = float(focus_score or 0.0)
    if lw_mp_wan is None and lw_ap_wan is None:
        return int(round(base))

    mp = float(lw_mp_wan or 0.0)
    ap = float(lw_ap_wan or 0.0)
    tot = mp + ap
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0

    lw_score = 0.0
    if mp > 0 and ap > 0:
        if has_amt and tot_pct < 1.2:
            lw_score = min(tot_pct * 4.0, 5.0)
        else:
            lw_score = 15.0 + (min(tot_pct * 3.0, 20.0) if has_amt else min(tot / 200.0, 20.0))
    elif ap > 0 and mp <= 0:
        if has_amt and ap_pct < 1.2:
            lw_score = min(ap_pct * 3.0, 4.0)
        elif tot >= 0:
            lw_score = 12.0 + (min(ap_pct * 2.5, 18.0) if has_amt else min(ap / 200.0, 18.0))
        elif ap >= abs(mp) * 0.65:
            lw_score = min(4.0 + (ap_pct * 1.2 if has_amt else ap / 400.0), 12.0)
        else:
            lw_score = -10.0
    elif mp > 0 and ap < 0:
        lw_score = -20.0
    else:
        lw_score = -15.0

    return int(min(max(round(base + lw_score), 0), 100))


# ==================== 严格终筛裁决（AND双卡 + 跨日过期隔离 + 手动免踢） ====================

def combine_v98_and_laowang(
    pool_type,
    hit_word,
    hit_cnt,
    lights,
    pos_pct,
    has_fatal_risk,
    blocked_reason,
    lw_mp_wan,
    lw_ap_wan,
    is_manual=False,
    raw_amt_wan=None,
    time_phase="AFTER_HOURS",
    vol_ratio=1.0,
    vwap_hold=True,
    is_stale_tech=False,
):
    """
    终筛裁决（与前端 JS 1:1 严格同源）：
    - 跨日未重算四图(is_stale_tech=True) 时强制拦截，绝不拿昨日形态配今日老王出买点
    - 老王真资金改用 AND 双卡：绝对金额与占当日累计成交额比例(>=1.2%)必须同时达标
    - 手动自选(is_manual=True) 永久免踢
    """
    if is_stale_tech:
        if is_manual:
            return "📌 自选·昨日图待重算", "新交易日已开盘，请点「☁️ 云端重算」更新今日四图后再判", True, 0
        return "⏳ 昨日图过期·待重算", "新交易日严禁拿昨日形态配今日老王，请点「☁️ 云端重算」", True, 0

    has_lw = (lw_mp_wan is not None) or (lw_ap_wan is not None)
    mp = float(lw_mp_wan or 0.0) if has_lw else 0.0
    ap = float(lw_ap_wan or 0.0) if has_lw else 0.0
    tot = mp + ap

    r_scale = max(min(float(vol_ratio or 1.0), 1.0), 0.25)
    min_res_wan = max(100.0, 250.0 * r_scale)
    min_xi_wan = max(100.0, 250.0 * r_scale)

    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0

    # AND 双卡门槛：同时过滤大票微弱噪音与小票微小资金
    if has_amt:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= min_res_wan) and (tot_pct >= 1.2)
        lw_xi = (
            has_lw and (ap > 0 and mp <= 0)
            and (ap >= min_xi_wan)
            and (ap >= abs(mp) * 0.65)
            and (ap_pct >= 1.2)
        )
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    else:
        lw_res = has_lw and (mp > 0 and ap > 0) and (tot >= min_res_wan)
        lw_xi = has_lw and (ap > 0 and mp <= 0) and (ap >= min_xi_wan) and (ap >= abs(mp) * 0.65)
        lw_weak_noise = has_lw and (ap > 0) and (not lw_res) and (not lw_xi)
    lw_trap = has_lw and (mp > 0 and ap < 0)

    if has_fatal_risk:
        if is_manual:
            return "📌 自选保留·风控预警", "手动自选不自动踢｜触发破/炸/雷/落/阴/撤，注意防险", True, 0
        return "❌ 踢出·风控排雷", "触发破/炸/雷/落/阴/撤，无条件淘汰", False, 0

    valid_pools = ("DRAGON_BOARD", "BOTTOM_START", "MID_START", "RIGHT", "BOTTOM_SEED")
    if pool_type not in valid_pools:
        tip = blocked_reason if blocked_reason else "未通过严格多图共振验证"
        if is_manual:
            if lw_res or lw_xi:
                lw_txt = "老王真明暗双入" if lw_res else "老王真明砸暗吸"
                return "📌 自选保留·暗盘观察", f"手动自选不自动踢｜未过买点但{lw_txt}，继续盯盘", True, 0
            if lw_trap:
                return "📌 自选保留·防诱多", "手动自选不自动踢｜未过买点且老王明拉暗砸，防回落", True, 0
            return "📌 自选保留·观望体检", f"手动自选不自动踢｜{tip}", True, 0
        return "❌ 踢出·未过验证", f"{tip}，不进入实操池", False, 0

    tag = hit_word or pool_type

    if time_phase == "EARLY_BAN":
        return f"🔍 早盘异动·{tag}(10点后定)", "9:25-10:00竞价与早盘失真期，只盯不急买，等10点后确认", True, 0

    if not has_lw:
        if pool_type == "DRAGON_BOARD":
            return "⏳ 待老王验资·强板", f"{hit_cnt}图[强板]({lights}灯)·需老王确认真封单", True, 0
        if pool_type == "BOTTOM_START":
            return "⏳ 待老王验资·底启", f"{hit_cnt}图[底启](0灯豁免)·需暗盘真吸才可买", True, 0
        if pool_type == "BOTTOM_SEED":
            return "⏳ 待老王验资·底", f"{hit_cnt}图[底](0灯豁免)·需真暗吸防接飞刀", True, 0
        if pool_type == "MID_START":
            return "⏳ 待老王验资·中启", f"{hit_cnt}图[中启]+4锁全过·需老王验资防派发", True, 0
        return f"⏳ 待老王验资·{tag}", f"{hit_cnt}图[{tag}]({lights}灯)·点去老王终审", True, 0

    def _reject(title_auto, title_manual, reason):
        if is_manual:
            return f"📌 自选保留·{title_manual}", f"手动自选不自动踢｜{reason}", True, 0
        return f"❌ 踢出·{title_auto}", reason, False, 0

    def _cap_intraday(p):
        if time_phase == "INTRADAY":
            return max(5, int((p * 0.5) // 5) * 5)
        return p

    # 赛道 0：低位优质龙头强板
    if pool_type == "DRAGON_BOARD":
        if lw_res or lw_xi:
            mode = "明暗共振" if lw_res else "真暗盘承接"
            p = min(max(pos_pct, 10), 15)
            if time_phase in ("INTRADAY", "TAIL_CONFIRM"):
                return f"🚀 龙头强板·可排板({p}%)", f"{hit_cnt}图优质板 + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%)｜可排/回封跟，破均撤", True, p
            return f"🚀 龙头强板·明日接力({p}%)", f"已封死强板 + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%)｜明平~+3%跟，高开>6%不追", True, p
        if lw_trap:
            return _reject("诱多烂板", "强板防炸", "涨停但老王明拉暗砸，空仓慎排防次日低开")
        if lw_weak_noise:
            return _reject("板资偏弱", "强板量弱", f"资金未过双卡(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("板资净出", "强板分歧", "涨停但老王双线净出，不建议排板")

    # 赛道 1：大底苗头【底】（独立潜伏池，不抢启动可买Top3）
    if pool_type == "BOTTOM_SEED":
        if lw_xi or lw_res:
            mode = "明暗双入" if lw_res else "真明砸暗吸"
            p = _cap_intraday(10)
            pfx = "🟡 盘中潜伏" if time_phase == "INTRADAY" else "🟡 潜伏埋伏"
            return f"{pfx}·底+暗吸({p}%)", f"{hit_cnt}图[底] + 老王{mode}(暗占{ap_pct:.1f}%)，轻仓潜伏等底启", True, p
        if lw_trap:
            return _reject("假底诱多", "底防诱多", "老王明拉暗砸，防二次探底")
        if lw_weak_noise:
            return _reject("假暗吸/量小", "底资不足", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·暗占{ap_pct:.1f}%)")
        return _reject("底无真资", "底待资金", "老王双线净出无吸筹，严防接飞刀")

    # 盘中非强板必须守住分时均价才允许试错
    if time_phase == "INTRADAY" and (not vwap_hold):
        return _reject("盘中破均", "盘中破均价", "盘中跌破分时均价，暂不试错防回落")

    # 赛道 2：底部启动【底启】
    if pool_type == "BOTTOM_START":
        if lw_res or lw_xi:
            mode = "明暗共振" if lw_res else "真明砸暗吸"
            base_p = 15 if hit_cnt >= 3 else 10
            p = _cap_intraday(base_p)
            if time_phase == "INTRADAY":
                return f"⚡ 盘中试错·底启({p}%)", f"{hit_cnt}图[底启] + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%)｜限半仓防回落，破今低撤", True, p
            return f"✅ 实操可买·底启({p}%)", f"{hit_cnt}图[底启](免六灯) + 老王{mode}(占{max(tot_pct, ap_pct):.1f}%)，破今低必撤", True, p
        if lw_trap:
            return _reject("底部诱多", "底启诱多", "底部拉阳但老王明拉暗砸，防一日游假启")
        if lw_weak_noise:
            return _reject("假暗吸/量弱", "底启资弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("假启无资", "底启无资", "老王双线净出无真金点火，淘汰")

    # 赛道 3：中部启动【中启】
    if pool_type == "MID_START":
        if lw_res:
            p = _cap_intraday(min(max(pos_pct, 15), 20))
            if time_phase == "INTRADAY":
                return f"⚡ 盘中试错·中启({p}%)", f"{hit_cnt}图[中启]+4锁 + 老王明暗双入(占{tot_pct:.1f}%)｜限半仓防回落", True, p
            return f"🔥 实操优选·中启({p}%)", f"{hit_cnt}图[中启]+4锁 + 老王明暗双入(占{tot_pct:.1f}%)", True, p
        if lw_xi:
            p = _cap_intraday(15)
            if time_phase == "INTRADAY":
                return f"⚡ 盘中试错·中启({p}%)", f"{hit_cnt}图[中启]+4锁 + 老王真暗吸(占{ap_pct:.1f}%)｜限半仓防回落", True, p
            return f"✅ 实操可买·中启({p}%)", f"{hit_cnt}图[中启]+4锁 + 老王真暗吸承接(占{ap_pct:.1f}%)", True, p
        if lw_trap:
            return _reject("中部派发", "中部诱多", "中部再启遇老王明拉暗砸，坚决不接盘")
        if lw_weak_noise:
            return _reject("中部资弱", "中部量不足", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
        return _reject("中部无资", "中部背离", "老王双线净出，中部无承接淘汰")

    # 赛道 4：右侧共振【突/攻/推/吸】
    if lw_res:
        p = _cap_intraday(min(max(pos_pct, 15), 25))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%)｜限半仓防回落", True, p
        return f"🔥 满血共振·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王明暗双入(占{tot_pct:.1f}%)", True, p
    if lw_xi:
        p = _cap_intraday(min(max(pos_pct, 10), 20))
        if time_phase == "INTRADAY":
            return f"⚡ 盘中试错·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王真暗吸(占{ap_pct:.1f}%)｜限半仓防回落", True, p
        return f"✅ 暗吸共振·{tag}({p}%)", f"{hit_cnt}图[{tag}]({lights}灯) + 老王真明砸暗吸(占{ap_pct:.1f}%)", True, p
    if lw_trap:
        return _reject("高位诱多", "防诱多", "形态好看但老王明拉暗砸，严防追高被套")
    if lw_weak_noise:
        return _reject("假暗吸/量弱", "资金偏弱", f"未过双卡门槛(明{mp:+.0f}/暗{ap:+.0f}万·占{max(tot_pct, ap_pct):.1f}%)")
    return _reject("资金背离", "资金背离", "技术达标但老王双线净出，淘汰")