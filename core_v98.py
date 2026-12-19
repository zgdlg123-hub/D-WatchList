import random
import time
import datetime
import math
import json
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

# ==============================================================================
# V25.2 三核实战系统唯一真源核心底座（25人投研、组合数学与终端工程委员会定版）
# 统一对齐 V25.2 全站口径（向下 100% 兼容旧模块导入，零报错）：
# 1) 🏆 四核波段精锐战线（PRIME_QI / LOW_QI / DI_TO_QI / GONG_6L / TU_DEEP，已剔除旧水滴吸/毒药倍量/启突打架）
# 2) ⚡ 老王明暗盘占比归一化定量诊断（按占当日成交额 % 定标，告别绝对金额一刀切，正常洗盘入黄灯不误杀）
# 3) 🛡️ 基本面科学分层：ST/退市/排雷红牌一票否决；普通主板财报亏损不再一刀切毙掉，改为扣分+警示控仓快打
# 4) 🧊 策略备选池双向状态机：形态过关但老王暂弱转入 LW_STANDBY 保活，盘中翻红自动复活
# ==============================================================================

SYSTEM_VERSION = "V48.0"

# ==============================================================================
# V28.3 全站唯一配置真源加载器 (优先读根目录 strategy_rules.json，缺文件优雅兜底)
# ==============================================================================
DEFAULT_STRATEGY_RULES = {'version': 'V48.0_CLEAN_SLATE_M1_CHAMPION_SSOT', 'updated_at': '2026-12-17 16:12:00', 'description': 'V48.0 全栈净仓重构正式版（方案A·M1+满火力总冠军）：①彻底废除大盘破20日线/涨家<35%冰点一刀切红锁与P3冰点休战锁，升级M1+科学情绪总闸（仅拦截连续3日高潮接棒PF0.42与跌停>=30家极端股灾，弱市分歧照常水下低吸，6年严苛滑点+492.9%/MaxDD-15.4%/6年全红）；②彻底废除P2(K>=3)/P3(K>=2)同日共振死锁(need_k=0)；③基于354组盲测科学松绑并提纯三线（P1近套放宽至22%/60日涨35%/废60日新高锁与涨停基因锁；P2近套18%/20日均额8000万；P3废20日均振4%&剔[攻]锁/保留SCR>=14去死水真护城河/20日均额8000万）；④统一全栈单一因果压力位口径与动态读取阈值，根治左手选入右手误杀；⑤物理删除历史废弃脚本与14块旧版冗余配置块。', 'macro_gate_v48': {'enabled': True, 'mode': 'M1_CLIMAX3_ONLY_CRASH30_WARN', 'require_index_ma20': False, 'freeze_hard_stop': False, 'retreat_hard_stop': False, 'climax3_hard_stop': True, 'climax_up_ratio_min': 58.0, 'climax_zt_cnt_min': 60, 'crash_dt_hard_stop': False, 'crash_dt_warn_min': 30, 'crash_dt_red_min': 999, 'ice_break_boost': True}, 'pools': {'S1A': {'name': '四核精锐·狙击主战', 'role': 'main_sniper', 'enabled': True, 'pool_types': ['LOW_QI', 'DI_TO_QI', 'TU_DEEP', 'TU_6L', 'PRIME_QI'], 'buy_floor_pct': -3.5, 'limit_buy_pct': 0.0, 'direct_buy_hi_pct': 1.0, 'chase_ban_pct': 1.5, 'stop_pct': -3.0, 't1_close_stop_pct': -3.0, 'nuke_stop_pct': -6.5, 'be_arm_pct': 3.5, 'be_px_pct': 0.3, 'auc_tp_pct': 2.0, 'quick_tp_pct': 3.5, 'split_half_pct': 3.5, 'dragon_day_pct': 5.0, 'trail_dd_pct': -3.0, 'tp_cap_pct': 5.5, 'max_hold_days': 3, 'dragon_max_days': 12, 'has_t1_buf': True, 'avoid_weekday': 'FRI', 'vr5_sweet_min': 0.9, 'vr5_sweet_max': 3.0, 'pos_pct_default': 40, 'max_upper_shd': 0.35}, 'S1B': {'name': '正交高频启·四核2级', 'role': 'main_freq', 'enabled': True, 'pool_types': ['ORTHO_QI'], 'buy_floor_pct': -3.5, 'limit_buy_pct': -1.2, 'direct_buy_hi_pct': -0.8, 'chase_ban_pct': 1.5, 'rel_sh_min_pct': -2.0, 'min_turn_pct': 2.0, 'stop_pct': -3.0, 't1_close_stop_pct': -3.0, 'nuke_stop_pct': -6.5, 'be_arm_pct': 3.5, 'be_px_pct': 0.3, 'auc_tp_pct': 2.0, 'quick_tp_pct': 3.5, 'split_half_pct': 3.5, 'dragon_day_pct': 5.0, 'trail_dd_pct': -3.0, 'tp_cap_pct': 5.5, 'max_hold_days': 3, 'dragon_max_days': 10, 'has_t1_buf': True, 'avoid_weekday': 'FRI', 'pos_pct_default': 25}, 'S2': {'name': '首板纯锁·兼容持仓轨', 'role': 'sniper_bonus_room_only', 'enabled': True, 'buy_floor_pct': -3.5, 'limit_buy_pct': -2.5, 'direct_buy_hi_pct': -2.5, 'chase_ban_pct': 0.5, 'stop_pct': -3.0, 't1_close_stop_pct': -3.0, 'nuke_stop_pct': -6.5, 'be_arm_pct': 3.5, 'be_px_pct': 0.3, 'auc_tp_pct': 2.0, 'quick_tp_pct': 3.5, 'split_half_pct': 3.5, 'dragon_day_pct': 4.5, 'trail_dd_pct': -3.0, 'tp_cap_pct': 6.0, 'max_hold_days': 3, 'dragon_max_days': 10, 'has_t1_buf': True, 'avoid_weekday': 'MON', 'pos_pct_default': 20, 'quota_top_n': 4, 'hide_from_home_featured': False, 'rel_sh_max_pct': 0.5}, 'S3': {'name': '超短圣杯·历史持仓兼容轨', 'role': 'backup_purified', 'enabled': False, 'sweet_min': 80, 'sweet_max': 85, 'require_stable': False, 'max_ov05_pct': 22.0, 'require_vwap_or_yang': False, 'buy_floor_pct': -3.5, 'limit_buy_pct': -1.5, 'direct_buy_hi_pct': -0.5, 'diamond_lo_pct': -2.5, 'diamond_hi_pct': -1.0, 'chase_ban_pct': 0.0, 'mkt_open_ban_pct': 0.4, 'stop_pct': -3.0, 't1_close_stop_pct': -3.0, 'nuke_stop_pct': -6.5, 'be_arm_pct': 3.5, 'be_px_pct': 0.3, 'auc_tp_pct': 2.0, 'quick_tp_pct': 3.5, 'split_half_pct': 3.5, 'dragon_day_pct': 4.5, 'trail_dd_pct': -3.0, 'tp_cap_pct': 5.5, 'max_hold_days': 3, 'dragon_max_days': 10, 'has_t1_buf': True, 'avoid_weekday': 'NONE', 'pos_pct_default': 25, 'min_avg_amt20_wan': 3000.0, 'quota_top_n': 8}}, 'sentiment_gate': {'breadth_green_min': 45.0, 'breadth_yellow_min': 35.0, 'breadth_freeze_max': 0.0, 'zt_prem_yellow_min': -1.0, 'dt_cnt_yellow_min': 12, 'dt_cnt_red_min': 999, 'sec_big5_hot_min': 4, 'sec_zt_hot_min': 2}, 'risk_modes': {'conservative': {'max_pos': 3, 'weights': {'SS': 35, 'S': 33, 'A': 33, 'B': 25}}, 'balanced_pair': {'max_pos': 3, 'weights': {'SS': 35, 'S': 33, 'A': 33, 'B': 25}}, 'aggressive': {'max_pos': 2, 'weights': {'SS': 50, 'S': 25, 'A': 40, 'B': 25}}}, 'filters': {'near_res_max_pct': 4.0, 'min_avg_amt20_wan': 3000.0, 'loss_score_cap': None, 'fatal_risk_score_cap': 55, 's1_win_cap_pct': 78.0, 's23_ov05_max_pct': 25.0, 'bull_ov05_max_pct': 8.0, 'bull_pos250_max_pct': 45.0, 'bull_mv_max_yi': 80.0, 'loss_policy': 'warn_only', 'dip_real_space_min_pct': 6.0}, 'vwap_guard': {'enabled': True, 'start_hm': '10:30', 'drop_pct': 0.8, 'loss_only': True, 'exempt_zt': True}, 'lw_noise_filter': {'mode': 'extreme_veto_only', 'require_lw_before_buy': False, 'extreme_outflow_pct': -6.0, 'extreme_ap_outflow_pct': -5.5, 'extreme_trap_mp_pct': 5.0, 'extreme_trap_ap_pct': -4.5, 'extreme_trap_div_pct': -9.0, 'soft_wash_no_penalty': True, 'strict_ap_negative_veto': True, 't0_strict_ap_negative_veto': True, 'dip_wash_exempt_enabled': True, 'dip_wash_max_ap_outflow_pct': -4.5, 'dip_wash_max_tot_outflow_pct': -5.5, 'dip_wash_max_tot_outflow_wan': -1800.0, 'dip_wash_trap_mp_pct': 4.0, 'dip_wash_trap_ap_pct': -3.5, 'dip_wash_trap_div_pct': -7.5}, 'em_flow_veto': {'enabled': True, 'dump_pct': -5.0, 'huge_dump_wan': -2000.0, 'huge_dump_pct': -4.0, 'dual_neg_ban_crown': True, 'crown_ban_unrescued_outflow': True, 'dark_rescue_enabled': True, 'dark_rescue_max_em_outflow_pct': -4.0, 'dark_rescue_min_ap_pct': 8.0, 'dark_rescue_min_tot_pct': 10.0, 'dark_rescue_require_5d_pos': True, 'dark_rescue_require_vwap_hold': True, 'overheat_pct': 15.0, 'overheat_turn_pct': 15.0, 'dip_crown_protect_enabled': True, 'dip_crown_max_chg_pct': 0.5, 'dip_crown_max_em_outflow_pct': -3.8, 'dip_crown_require_5d_pos': True}, 'gap_sanctuary': {'enabled': True, 'name': '跳空不补·五金圣杯', 'min_gap_pct': 1.0, 'hold_prev_high_tol_pct': 0.0, 'ov05_max_pct': 18.0, 'res_dist_min_pct': 4.0, 'pos250_max_pct': 50.0, 'winner_max_pct': 70.0, 'turn_min_pct': 2.0, 'turn_max_pct': 8.0, 'vr5_min': 1.05, 'vr5_max': 2.1, 'open_min_pct': -3.5, 'open_max_pct': 0.0, 'close_stop_pct': -3.0, 'hard_nuke_pct': -6.5, 'auc_sell_pct': 2.0, 'tp_pct': 4.0, 'max_hold_days': 3, 'pos_pct_default': 33, 'pos_pct_2slot': 50}, 'four_lines': {'enabled': True, 'slots_default': 2, 'slots_focused': 2, 'ranking_mode': 'R0_V480_TOP3_GOLDEN_MONOTONIC_100', 'ranking_note': 'V48.0 分排合一唯一0~100战力总分：纯三线6年354组盲测总冠军参数(+492.9%/6年全红)，零K共振死锁，列表排最前=分最高=前3名锁定👑黄金1~3仓', 'exits': {'E4_30_50_2D': {'name': 'E4收盘止损快刀(+5%冠军)', 'auc_sell_pct': 2.5, 'tp_pct': 5.0, 'hard_nuke_pct': -6.5, 'close_stop_pct': -3.0, 'max_hold_days': 2, 'zt_extend': True, 'rule_cn': '次日竞价>=+2.5%跑 / 盘中+5.0%止盈 / 盘中只防-6.5%核 / 14:55收盘破-3.0%砍 / 满2日清(涨停顺延)'}, 'E3_45_45_2D': {'name': 'E3防假摔宽损快刀', 'auc_sell_pct': 2.0, 'tp_pct': 4.5, 'hard_nuke_pct': -4.5, 'close_stop_pct': None, 'max_hold_days': 2, 'zt_extend': True, 'rule_cn': '次日竞价>=+2.0%跑 / 盘中+4.5%止盈 / 盘中-4.5%宽损 / 满2日清(涨停顺延)'}, 'SW5_MA5_H35': {'name': 'SW5卖半骑龙小波段(140万K实测冠军)', 'auc_sell_pct': 7.0, 'tp_pct': 12.0, 'split_half_pct': 3.5, 'trail_ma5': True, 'hard_nuke_pct': -6.5, 'close_stop_pct': -3.0, 'max_hold_days': 5, 'zt_extend': True, 'rule_cn': '冲+3.5%卖半抬保本 / 余半顺5日线拿5~10日小波段 / 盘中防-6.5%核 / 14:55收破-3.0%砍(涨停顺延)'}, 'SW3_MA5_H35': {'name': 'SW3三日快卖半保本(高胜零堵槽)', 'mech_full_tp_pct': 7.0, 'early_low_open_pct': -3.0, 'early_break_open_pct': -0.5, 'auc_sell_pct': 7.0, 'tp_pct': 10.0, 'split_half_pct': 3.5, 'trail_ma5': True, 'hard_nuke_pct': -6.5, 'close_stop_pct': -3.0, 'max_hold_days': 3, 'zt_extend': True, 'rule_cn': '冲+3.5%卖半抬保本(+0.3%) / 冲+7.0%机械挂单全清(涨停锁仓) / 低开<-3.0%且破开盘价-0.5%提前砍 / 余半最多拿3日(破5日线清) / 盘中防-6.5%核 / 14:55收破-3.0%砍'}, 'SW2_MA5_H35': {'name': 'SW2两日快卖半保本(T+2洗盘替补专仓)', 'mech_full_tp_pct': 7.0, 'early_low_open_pct': -3.0, 'early_break_open_pct': -0.5, 'auc_sell_pct': 7.0, 'tp_pct': 10.0, 'split_half_pct': 3.5, 'trail_ma5': True, 'hard_nuke_pct': -6.5, 'close_stop_pct': -3.0, 'max_hold_days': 2, 'zt_extend': True, 'rule_cn': 'T+2替补专仓：冲+3.5%卖半抬保本(+0.3%) / 冲+7.0%机械全清(涨停锁仓) / 低开<-3.0%破开盘价-0.5%提前砍 / 余半顺5日线最多拿2日 / 盘中防-6.5%核 / 14:55收破-3.0%砍'}, 'FAST_T1': {'name': 'FAST_T1次日快刀(低位大阴反包/高开接力专属)', 'auc_sell_pct': 2.0, 'tp_pct': 4.0, 'mech_full_tp_pct': 4.0, 'split_half_pct': 2.0, 'trail_ma5': False, 'hard_nuke_pct': -6.5, 'close_stop_pct': -3.0, 'max_hold_days': 1, 'zt_extend': True, 'rule_cn': '次日竞价>=+2.0%直接止盈 / 盘中冲+4.0%机械全清 / 次日收盘未封涨停清仓 / 盘中防-6.5%核 / 14:55破-3.0%砍(封涨停顺延)'}}, 'lines': {'P1_ZT_LOW': {'priority': 3, 'role': 'main', 'role_cn': '主力3线·首板回踩', 'badge': 'P1 首板回踩', 'name': '首板低开四金', 'buy_lo_pct': -2.5, 'buy_hi_pct': -1.0, 'weekdays': [1, 2, 3, 4], 'weekday_cn': '周一~周四主战(周五让槽P2)', 'need_k': 0, 'exit_code': 'SW3_MA5_H35', 'win_cn': 'V48.0科学松绑版：纯首板+水下吃肉>=6%(收盘距压>=4%)+近套<=22%+60日涨<=35%(放行箱顶首板突破) · 6/6年全正', 't0_cn': '纯首板(board_cnt=1且昨涨<9.5%且近3日仅1板·零二板混入) + 水下低吸真实距压>=6.0%(收盘距压>=4.0%) + 60日涨<=35% + 近套<=22% + 换手3~10% + 20日均额>=5000万', 'buy_cn': '周一~周四 09:25浅绿 -2.5%~-1.0% 🟢主战直买(10:15硬关窗)；微绿>-1%~0%仅10:15前🟡浅回踩可选，红开>+0.5%跳水禁接', 'win_pct': 72.5, 'elite_win_pct': 74.4, 'dd_pct': -7.2, 'dd_cn': '水下真实吃肉空间>=6.0%(2:1盈亏比) + 松绑60日新高首板主升 · ⚡SW3三日卖半保本', 'play_style': '⚡3日卖半', 'play_cls': 'ps-fast', 'screener': {'min_price': 2.5, 'min_avg_amt20_wan': 5000.0, 'min_amt_wan': 4000.0, 'gain60_max': 35.0, 'ov05_max': 22.0, 'turn_min': 3.0, 'turn_max': 10.0, 'quota_top_n': 12, 'min_zt90': 0, 'ban_new_high60': False, 'near_res_min_pct': 4.0, 'dip_real_space_min_pct': 6.0, 'allow_scr_breakout_zt0': True, 'breakout_scr_max': 22.0, 'strict_pure_first_board': True, 'ban_prev_pct_ge': 9.5, 'max_zt_cnt3': 1}, 'sweet_lo_pct': -2.5, 'sweet_hi_pct': -1.0, 'near_res_veto_pct': 4.0, 'dip_real_space_min_pct': 6.0}, 'P2_GAP_K3': {'priority': 1, 'role': 'main', 'role_cn': '主力1线·跳空强势', 'badge': 'P2 跳空强势', 'name': '跳空不补圣杯', 'buy_lo_pct': -3.5, 'buy_hi_pct': 0.0, 'sweet_lo_pct': -3.0, 'sweet_hi_pct': -0.5, 'weekdays': [2, 3, 4, 5], 'weekday_cn': '周二~周五(避周一)', 'need_k': 0, 'elite_weekdays': [4, 5], 'elite_turn_max': 6.0, 'exit_code': 'SW3_MA5_H35', 'win_cn': 'V48.0零K锁高流动版：废除K>=3死锁 + 20日均额>=8000万 + 近套<=18% · 周四五极品82.1% · 6/6年正', 't0_cn': '跳空>=1.0%严不补昨高 + 强收盘>=0.60(前40%) + 水下真实距压>=6.0%(收盘距压>=4.0%) + 剔当日[攻]/[突]透支 + 年线<=50% + 获利<=70% + 近套<=18% + 20日均额>=8000万', 'buy_cn': '周二~周五 09:25绿开 -3.5%~0.0% 🟢主战直买(单票达标直买·零K共振死锁)；平开0~+0.5%仅10:30前🟡浅回踩可选，高开>+0.5%跳水禁接', 'win_pct': 78.0, 'elite_win_pct': 82.1, 'dd_pct': -8.0, 'dd_cn': '高流动8000万提纯 + 周四五极品实胜82.1% · ⚡SW3三日卖半保本', 'play_style': '⚡3日卖半', 'play_cls': 'ps-swing', 'elite_only_main': True, 'screener': {'min_price': 2.5, 'min_avg_amt20_wan': 8000.0, 'min_amt_wan': 6000.0, 'gap_min_pct': 1.0, 'pos250_max': 50.0, 'winner_max': 70.0, 'ov05_max': 18.0, 'turn_min': 2.0, 'turn_max': 8.0, 'quota_top_n': 12, 'near_res_min_pct': 4.0, 'ban_gong_tu_today': True, 'close_pos_min': 0.6, 'dip_real_space_min_pct': 6.0}, 'di5_elite_weekdays': [3, 4, 5], 'near_res_veto_pct': 4.0, 'dip_real_space_min_pct': 6.0}, 'P4_QUAD_K3': {'priority': 2, 'role': 'main', 'role_cn': '主力2线·P3起势', 'badge': 'P3 起势', 'name': 'P3纯血起势', 'buy_lo_pct': -3.5, 'buy_hi_pct': -1.0, 'weekdays': [1, 2, 3, 4, 5], 'weekday_cn': '全周全天候主战(仅高潮第3天/30跌停停手)', 'need_k': 0, 'exit_code': 'SW3_MA5_H35', 'win_cn': 'V48.0满火力版：解除冰点死锁&K>=2死锁&均振4%假门槛 · 保留SCR>=14去死水真护城河 + 20日均额>=8000万(盲测PF1.71)', 't0_cn': '阳线站均价(3.6~8.8%) + 强收盘>=0.55 + 换手2.5~6.8% + 20日均额>=8000万 + 净流>=0 + 水下吃肉>=6%(距压>=4%) + 3~4灯 + SCR>=14 + 量1.05~2.0x（叠近套<=12%标💎P3轻套四核）', 'buy_cn': '全周 09:25深浅绿 -3.5%~-1.0% 🟢主战直买(单票达标直买·零冰点/K锁)；微绿/平开≤+0.5%仅10:30前🟡浅回踩可选，高开>+0.5%跳水禁接', 'win_pct': 77.2, 'elite_win_pct': 78.7, 'dd_pct': -6.0, 'dd_cn': 'SCR>=14去死水真护城河 + 8000万高流动提纯 + 💎轻套四核 · ⚡SW3三日卖半', 'play_style': '⚡3日卖半', 'play_cls': 'ps-swing', 'screener': {'min_price': 2.5, 'min_avg_amt20_wan': 8000.0, 'min_amt_wan': 6000.0, 'pos250_max': 60.0, 'gain60_max': 38.0, 'pct_min': 3.6, 'pct_max': 8.8, 'scr_min': 14.0, 'lights_min': 3, 'lights_max': 4, 'vr5_min': 1.05, 'vr5_max': 2.0, 'turn_min': 2.5, 'turn_max': 6.8, 'quota_top_n': 12, 'near_res_min_pct': 4.0, 'ban_gong_today': False, 'require_pos_net_flow': True, 'dip_real_space_min_pct': 6.0, 'amp20_min': 0.0, 'elite_ov05_max': 12.0, 'close_pos_min': 0.55}, 'sweet_lo_pct': -3.5, 'sweet_hi_pct': -1.0, 'near_res_veto_pct': 4.0, 'require_non_freeze': False, 'dip_real_space_min_pct': 6.0}}, 'weekday_schema': 'ISO_1_TO_5', 'near_res_veto_pct': 4.0, 'dual_order_plan': {'enabled': False, 'mode': 'SINGLE_LIMIT_030', 'first_leg_pct': 100, 'second_leg_pct': 0, 'dip_offset_pct': 0.0, 'max_slip_pct': 0.3, 'rule_cn': 'V48.0实盘定案：默认2主仓(或黄金3仓)掐尖；09:25竞价直入带🟢主战一次性限价挂单(滑点≤+0.3%)，平开≤+0.5%早盘浅回踩🟡不满仓可选接，高开>+0.5%跳水禁接，空槽顺延T+2洗盘替补(SW2两日)'}, 'dip_real_space_min_pct': 6.0}, 'indicators_bible': [{'code': 'LOW_QI', 'badge': '❖ 四核1·低灯启', 'win_pct': 60.3, 'win_cn': '60.3%~67.1%', 'dd_cn': '回撤-5.0% · PF 2.81', 'role': '叠加极强共振标', 'rule': '3~4灯升灯 + 2~3图[启] + 温和量1.1~2.0x + 无近底'}, {'code': 'DI_TO_QI', 'badge': '❖ 四核1·底转启', 'win_pct': 60.3, 'win_cn': '60.3%~67.1%', 'dd_cn': '回撤-5.0% · PF 2.81', 'role': '叠加极强共振标', 'rule': '近5日多图[底]后接力3~4灯[启] + 温和量1.1~2.0x'}, {'code': 'ORTHO_QI', 'badge': '❖ 四核2·正交启', 'win_pct': 65.1, 'win_cn': '65.1% (5日骑龙+67%)', 'dd_cn': '回撤-8.8% · 6/6年正', 'role': '正交高频共振', 'rule': '独立四图≥2图共振[启] + 换手≥2% + 上套≤16%(必挂-1.2%低吸)'}, {'code': 'TU_DEEP', 'badge': '❖ 四核3·强突', 'win_pct': 60.4, 'win_cn': '60.4%', 'dd_cn': '回撤-5.0% · PF 2.30', 'role': '强突深水回踩', 'rule': '2~3图升灯[突] + 避开2~3.2x毒药倍量 + 剔昨3↗今6突'}, {'code': 'PRIME_QI', 'badge': '❖ 四核4·纯启', 'win_pct': 67.1, 'win_cn': '67.1%', 'dd_cn': '回撤-5.0% · PF 2.69', 'role': '纯启补位精锐', 'rule': '3图满血纯[启] + 3~4灯升灯 + 换手≤5% + 获利≤65%光头阳'}, {'code': 'F05_LOCK', 'badge': '🔒 首板锁', 'win_pct': 54.2, 'win_cn': '54.2%', 'dd_cn': '回撤-3.3% · PF 3.95', 'role': 'P1底层首板引擎', 'rule': '非一字纯首板 + 换手3~10% + 10日吸筹量比≥1.25 + 60日涨≤35%'}, {'code': 'S3_GRAIL', 'badge': '💎 圣杯80+', 'win_pct': 62.1, 'win_cn': '62.1%~67.3%', 'dd_cn': '回撤-4.9~-5.7%', 'role': '低位抗跌叠加标', 'rule': '验前80~85分 + 低位安全垫 + 近套轻 + 非僵尸(财报亏损仅提醒不排除)'}, {'code': 'ORTHO_12', 'badge': '🧩独立四图12单字', 'win_pct': 0.0, 'win_cn': '正6字/负6字', 'dd_cn': '零跨图抄作业', 'role': '全站图表语言', 'rule': '正6字(底/启/吸/推/突/攻)主攻 · 负6字(压/撤/落/雷/炸/破)排雷'}], 'pre_launch_pool': {'enabled': True, 'name': '🔭 预启动池（差一步进启动区）', 'max_items': 16, 'near_pct_gap_max': 3.5, 'near_vr5_gap_max': 0.45, 'near_lights_gap_max': 1}, 'intraday_auto_screen': {'enabled': True, 'interval_mins': 15, 'start_hm': '09:35', 'end_hm': '15:10', 'keep_dropped_with_old_tag': True, 'protect_prev_day_pool': True}, 'unified_scoring_v43': {'enabled': True, 'veto_score_cap': 49, 'hard_red_score_cap': 39, 'top1_badge': '👑黄金1仓', 'top2_badge': '🥈黄金2仓', 'top3_badge': '🥉黄金3仓', 'line_prior_bonus': {'P2_GAP_K3': 6.0, 'P4_QUAD_K3': 3.5, 'P1_ZT_LOW': 1.5}, 'dual_sword_bonus': 2.5, 'thu_fri_p2_bonus': 2.0, 'dark_suck_bonus': 3.5, 'sweet_zone_bonus': 2.5, 'em_inflow_bonus': 2.0, 'scr_dense_optimal_max': 12.0, 'scr_medium_max': 16.5, 'top_direct_pick_n': 5, 'p2p4_dual_bonus': 3.5, 'p1p2_dual_bonus': 2.0, 'p4_elite_ov10_bonus': 2.5, 'golden_slot_ov05_max': 15.0, 'golden_slot_max_per_industry': 1}, 'diag_6dim_v43': {'enabled': True, 'scale_max': 100, 'single_track_100': True, 'veto_red_cap': 39, 'veto_defect_cap': 49, 'grades': {'A_min': 82, 'B_min': 68, 'C_min': 50}, 'dims_max': {'pos': 20, 'chip': 20, 'trend': 15, 'vol': 15, 'fund': 15, 'risk': 15}}, 'buy_clock_lock_v431': {'enabled': True, 'golden_start_hm': '09:25', 'golden_end_hm': '09:45', 'p1_cutoff_hm': '10:15', 'p2_p4_cutoff_hm': '10:30', 'diag_dip_cutoff_hm': '10:30', 'dead_water_veto_score_cap': 49, 'true_bull_anytime': {'enabled': False, 'window_start_hm': '09:30', 'window_end_hm': '14:30', 'min_score_100': 84, 'max_scr': 12.5, 'max_ov05_pct': 10.0, 'min_up_space_pct': 8.0, 'min_vr5': 1.8, 'min_chg_pct': 2.0, 'max_chg_pct': 6.8, 'require_above_vwap': True, 'max_vwap_chase_pct': 1.2, 'require_positive_dark_or_em': True, 'badge': '🐂真牛随时买·爆量破压'}, 'settlement_modes': [{'id': 'GOLD_0925', 'name': '👑 09:25~09:45 黄金窗实盘价', 'tag': '09:25实盘定调 · 零水分主视角'}, {'id': 'PB_1030', 'name': '🔔 09:46~10:30 尾段回踩轻仓价', 'tag': '方案B尾段轻仓 · 避红开砸绿'}, {'id': 'DEAD_AFTER', 'name': '☠️ 10:30后 过时死水对照档', 'tag': '反面教材 · 验证过时阴跌必亏'}, {'id': 'LOW_THEORY', 'name': '📐 今日最低价低吸(理论上限)', 'tag': '最低价低吸 · 理论值'}]}, 'v451_cloud_turbo_detail': {'gh_actions_direct_qq': True, 'em_fast_timeout_sec': 1.3, 'em_fail_circuit_breaker': 3, 'reuse_series_zero_copy': True, 'four_lines_three_account_ui': True}, 'v454_dynamic_push_engine': {'enabled': True, 'push_state_transitions': False, 'dip_zones': {'upper_zone_ratio': 0.5, 'sweet_deep_zone_ratio': 0.5, 'break_below_tol_pct': -0.15, 'v_recover_require_vwap': True, 'surge_leave_band_pct': 1.2}, 'true_bull_multi_push': {'enabled': False, 'max_rounds_per_day': 4, 'repeat_interval_mins': 8, 'step_up_chg_pct': 0.8}, 'hold_tiered_push': {'warn_loss_pct': -2.3, 'vwap_loss_hm': '10:30', 'split_half_pct': 3.5, 'high_tp_pct': 7.0, 'mech_full_tp_pct': 7.0, 'early_low_open_pct': -3.0, 'early_break_open_pct': -0.5, 'nuke_stop_pct': -6.5, 'tail_review_hm': '14:48', 'deepen_loss_pierce_step_pct': 0.8, 'deepen_loss_pierce_floor_pct': -1.5}, 'post_close_tomorrow_brief': {'enabled': True, 'push_after_hm': '15:00', 'top_n': 6}, 'inject_eastmoney_flow': True, 'same_tick_batch_merge': True}, 'v457_avatar_auto_apk': {'enabled': True, 'schema': 'DWL_CUSTOM_ICON_V457', 'repo_icon_json': 'app_custom_icon.json', 'web_icon_json': 'docs/custom_app_icon.json', 'adaptive_canvas_dp': 108, 'safe_zone_dp': 72, 'separate_status_bar_small_icon': True, 'monotonic_version_code': True, 'android_app_version': '2.1.0'}, 'v469_compromise_2slot_engine': {'enabled': True, 'gate_version': 'Gate-V48.0', 'mode': 'MAIN_AUCTION_OPT_MILD_PB_T2_BACKUP', 'primary_slots': 2, 'per_slot_pos_pct': 50, 'backup_slots': 3, 'auction_green_direct_priority': 1, 'mild_open_pullback_opt_max_pct': 0.3, 'red_open_jump_hard_ban_pct': 0.5, 't2_wash_backup': {'enabled': True, 'strict_after_t1': True, 't1_rel_close_min_pct': -4.5, 't1_rel_close_max_pct': 5.0, 't1_vol_ratio_t0_max': 1.05, 't2_buy_lo_pct': -3.5, 't2_buy_hi_pct': -1.0, 'allow_ma5_support_dip': True, 'exit_code': 'SW2_MA5_H35', 'max_hold_days': 2}, 'p2p4_dual_bonus': 3.5, 'p1p2_gap_first_board_bonus': 2.0, 'p1p2_strict_band': [-2.5, -1.0], 'true_bull_retired': True}, 'v480_clean_slate_ssot': {'enabled': True, 'gate_version': 'Gate-V48.0', 'macro_plan': 'PLAN_A_M1_PLUS_CHAMPION', 'zero_ice_hard_stop': True, 'zero_ma20_hard_stop': True, 'zero_k_resonance_deadlock': True, 'unified_causal_resistance': True, 'retired_legacy_blocks_purged': 14, 'pages_dom_signature': 'v476StickyDualBar'}, 'v490_push_and_hunter_ssot': {'enabled': True, 'three_line_fixed_push_nodes': ['09:26_AUCTION_BRIEF_ONLY', '15:05_POST_CLOSE_TOMORROW_BRIEF_AND_1520_REVIEW'], 'intraday_three_line_zone_push_retired': True, 'true_bull_multi_round_push_retired': True, 'android_legacy_sys1_sys2_push_retired': True, 'android_is_loss_erroneous_filter_purged': True, 'intraday_background_dual_duty': ['DUTY_1_HOLDING_SW3_SW2_VWAP_DARKFLOW_BLACKSWAN_WITH_LOSS_PIERCE', 'DUTY_2_FULL_MAINBOARD_NON_ST_RIGHT_SIDE_HUNTER_4GATE_FALLBACK'], 'deepen_loss_pierce_step_pct': 0.8, 'expanded_dilution_swan_keywords': ['定增股上市', '限售股上市', '大额解禁', '限售解禁', '龙虎榜机构净卖', '折价定增'], 'radar_rules_ssot': 'radar_rules_v1.json'}, 'v51_unified_combat_ssot': {'enabled': True, 'pos_tier_low_max_g60': 15.0, 'pos_tier_mid_max_g60': 35.0, 'ov05_light_max': 15.0, 'p1_high_open_min_pct': 1.0, 'p1_high_open_max_pct': 5.5, 'p1_confirm_mult': 1.015, 'p1_confirm_max_chg_pct': 6.2, 'p1_warm_zt_min': 45, 'p1_warm_dt_max': 15, 'p1_relay_start_hm': '09:35', 'p1_relay_end_hm': '10:15', 'p1_relay_weekdays': [1, 2, 3, 4], 'plan_b_golden_start_hm': '09:25', 'plan_b_golden_end_hm': '09:45', 'p1_cutoff_hm': '10:15', 'p2_p3_cutoff_hm': '10:30', 'p2_tail_start_hm': '14:45', 'p2_tail_end_hm': '14:56', 'p2_tail_chg_min_pct': -4.0, 'p2_tail_chg_max_pct': 0.0, 'p2_tail_shrink_max_ratio': 0.95, 'p3_lights_min': 3, 'p3_lights_max': 4, 'p3_high_pos_ban_g60': 35.0, 'vol_dump_lock_hm': '09:32', 'vol_dump_vr_min': 1.8, 'vol_dump_vwap_ratio': 0.996, 'vol_dump_outer_max': 50.0, 'high_open_outer_min': 52.0, 'high_open_hsl_max': 10.0, 'red_open_jump_ban_pct': 0.5, 'empty_hard_nuke_pct': -6.5, 'empty_close_stop_pct': -3.0}}

def _deep_merge_rules(base_d: dict, over_d: dict) -> dict:
    out = dict(base_d)
    for k, v in (over_d or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge_rules(out[k], v)
        else:
            out[k] = v
    return out


def load_strategy_rules(path: str = "strategy_rules.json") -> dict:
    cands = [
        path,
        os.path.join(os.path.dirname(os.path.abspath(__file__)), os.path.basename(path)),
    ]
    for p in cands:
        try:
            if p and os.path.exists(p):
                with open(p, "r", encoding="utf-8") as fp:
                    loaded = json.load(fp)
                if isinstance(loaded, dict) and isinstance(loaded.get("pools"), dict):
                    return _deep_merge_rules(DEFAULT_STRATEGY_RULES, loaded)
        except Exception:
            continue
    return _deep_merge_rules(DEFAULT_STRATEGY_RULES, {})


STRATEGY_RULES = load_strategy_rules()


def reload_strategy_rules(path: str = "strategy_rules.json") -> dict:
    """支持运行时或自动化门禁热重载 strategy_rules.json"""
    global STRATEGY_RULES
    STRATEGY_RULES = load_strategy_rules(path)
    _sync_runtime_configs_from_rules()
    return STRATEGY_RULES


def get_pool_rule(pool_key: str) -> dict:
    return STRATEGY_RULES["pools"][pool_key]


def get_vwap_guard() -> dict:
    return dict(STRATEGY_RULES.get("vwap_guard") or DEFAULT_STRATEGY_RULES.get("vwap_guard") or {})


def get_lw_noise_filter() -> dict:
    return dict(STRATEGY_RULES.get("lw_noise_filter") or DEFAULT_STRATEGY_RULES.get("lw_noise_filter") or {})


def get_em_flow_veto() -> dict:
    return dict(STRATEGY_RULES.get("em_flow_veto") or DEFAULT_STRATEGY_RULES.get("em_flow_veto") or {})


def get_v51_combat_ssot() -> dict:
    """V51.2 全栈唯一实战参数真源（前后端/竞价/持仓守护/微信推送 100% 共用）"""
    base = dict(DEFAULT_STRATEGY_RULES.get("v51_unified_combat_ssot") or {})
    live = STRATEGY_RULES.get("v51_unified_combat_ssot") or {}
    if isinstance(live, dict):
        base.update(live)
    return base


def classify_pos_tier_v51(g60) -> dict:
    """V51.2 统一位置档位标签（基于 6 年全主板回测实证阈值：15% / 35%）"""
    v51 = get_v51_combat_ssot()
    low_max = float(v51.get("pos_tier_low_max_g60", 15.0))
    mid_max = float(v51.get("pos_tier_mid_max_g60", 35.0))
    try:
        gv = float(g60 if g60 is not None else 0.0)
    except Exception:
        gv = 0.0
    if gv < low_max:
        return {"tier": "LOW", "badge": "🟢低位", "short": "低位", "range": f"<{low_max:.0f}%"}
    if gv < mid_max:
        return {"tier": "MID", "badge": "🟡中位", "short": "中位", "range": f"{low_max:.0f}~{mid_max:.0f}%"}
    return {"tier": "HIGH", "badge": "🔴高位", "short": "高位", "range": f"≥{mid_max:.0f}%"}


def get_four_line_screener_params(line_key: str) -> dict:
    """V40.0 单一真源：从 strategy_rules.json.four_lines.lines[line_key].screener 读取四线选股阈值"""
    fl_now = (STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}
    fl_def = (DEFAULT_STRATEGY_RULES.get("four_lines") or {}).get("lines") or {}
    base = dict((fl_def.get(line_key) or {}).get("screener") or {})
    over = dict((fl_now.get(line_key) or {}).get("screener") or {})
    base.update(over)
    return base


def _pct_to_ratio(pct_val: float) -> float:
    return 1.0 + float(pct_val) / 100.0

ACTIVE_KEYS = ("启", "突")
# V26.2 6年453万根日线实测定版：彻底淘汰0期望的GONG_6L，全量纳入四核1~4级(低灯/底转启 · 正交高频启 · 强突深水 · 封神纯启)
V25_CORE_POOLS = ("LOW_QI", "DI_TO_QI", "ORTHO_QI", "TU_DEEP", "PRIME_QI")
V23_CORE_POOLS = V25_CORE_POOLS  # 向下兼容别名
V19_CORE_POOLS = V25_CORE_POOLS  # 向下兼容 watch_dashboard.py 与回测调用
V17_CORE_POOLS = V25_CORE_POOLS
V156_ELITE_POOLS = ("LOW_QI", "DI_TO_QI", "ORTHO_QI", "TU_DEEP", "TU_6L", "PRIME_QI", "KW_RES", "BOX_BREAK", "GAP_BREAK")

# V26.2 三大系统直白优先级名牌 + 6年实测胜率与回撤率（全站统一真源）
S1_PRIORITY_META = {
    "LOW_QI":   {"rank": 1, "badge": "❖ 四核1", "short": "四核1级", "win": "64.7%~69.5%", "dd": "回撤-5.0% · 卡玛2.01", "pf": "2.81", "note": "低灯启(温和1.2~2x)·09:25直买·2日吃一口+3.5%或竞价+2%跑/大阳顺5日线骑龙"},
    "DI_TO_QI": {"rank": 1, "badge": "❖ 四核1", "short": "四核1级", "win": "67.1%~69.5%", "dd": "回撤-5.0% · PF2.81", "pf": "2.81", "note": "底转启(温和1.2~2x)·09:25直买·2日吃一口+3.5%或竞价+2%跑/大阳顺5日线骑龙"},
    "ORTHO_QI": {"rank": 2, "badge": "❖ 四核2", "short": "四核2级", "win": "48.6%~53.5%", "dd": "去死水+卖半回撤3%", "pf": "1.41", "note": "正交启(换手>=2%)·必挂-1.2%低吸·2日+4.5%/卖半回撤3%"},
    "TU_DEEP":  {"rank": 3, "badge": "❖ 四核3", "short": "四核3级", "win": "60.4%", "dd": "回撤-5.0% · PF2.30", "pf": "2.30", "note": "强突深水·2日+4.5%快刀/卖半骑龙"},
    "TU_6L":    {"rank": 3, "badge": "❖ 四核3", "short": "四核3级", "win": "60.4%", "dd": "回撤-5.0% · PF2.30", "pf": "2.30", "note": "强突深水·2日+4.5%快刀/卖半骑龙"},
    "PRIME_QI": {"rank": 4, "badge": "❖ 四核4", "short": "四核4级", "win": "67.1%", "dd": "回撤-5.0% · PF2.69", "pf": "2.69", "note": "封神纯启·前3级买完补位"},
}
V17_PURE_SCAN = os.environ.get("V17_PURE_SCAN", "true").strip().lower() in ("true", "1", "yes", "on")
V25_RISK_MODE = (os.environ.get("V25_RISK_MODE") or os.environ.get("V19_RISK_MODE") or "conservative").strip().lower()
V19_RISK_MODE = V25_RISK_MODE

LIGHT_SHORT_CN = ("势", "空", "量", "承", "动", "拐")

# 稳健 / 激进 双版本配置（供前后端及双系统融合层一键切换）
V25_MODE_PROFILES = {
    "conservative": {
        "key": "conservative",
        "name": "🛡️ V29.0 稳健3仓·快刀骑龙",
        "max_pos": 3,
        "weights": {"SS": 40, "S": 25, "A": 25, "B": 20},
        "sell_mode": "V290_FAST_DRAGON",
        "dip_ratio": 0.988,
        "dip_deep_ratio": 0.965,
        "stop_ratio": 0.970,
        "streak_cut_n": 3,
        "desc": "最多3仓(1级40%/2级25%/3级25%/4级20%) · S1A精锐开-3.5~+1%直买 / S1B正交启(换手>=2%)挂-1.2% · 2日吃一口+3.5%或竞价+2%跑/大阳顺5日线骑龙",
    },
    "balanced_pair": {
        "key": "balanced_pair",
        "name": "🎯 V29.0 均衡3仓·分池智配",
        "max_pos": 3,
        "weights": {"SS": 45, "S": 30, "A": 25, "B": 20},
        "sell_mode": "V290_FAST_DRAGON",
        "dip_ratio": 0.988,
        "dip_deep_ratio": 0.965,
        "stop_ratio": 0.970,
        "streak_cut_n": 3,
        "desc": "最多3仓分池智配(6年+332%·卡玛1.46)：四核精锐2日吃一口+3.5%或竞价+2%跑/大阳顺5日线骑龙、首板+4.5%卖半高点回撤3%、圣杯强留弱走",
    },
    "aggressive": {
        "key": "aggressive",
        "name": "🚀 V29.0 激进2仓·集中火力",
        "max_pos": 2,
        "weights": {"SS": 55, "S": 35, "A": 35, "B": 25},
        "sell_mode": "V290_FAST_DRAGON",
        "dip_ratio": 0.988,
        "dip_deep_ratio": 0.965,
        "stop_ratio": 0.970,
        "streak_cut_n": 3,
        "desc": "最多2仓集中1级精锐与首板强龙(1级55%/2级35%/3级35%) · 严守情绪三色总闸与-3.0%/-3.5%硬止损",
    },
}

POOL_TO_TIER = {
    "LOW_QI": "SS",
    "DI_TO_QI": "SS",
    "ORTHO_QI": "S",
    "TU_DEEP": "A",
    "TU_6L": "A",
    "PRIME_QI": "B",
    "GONG_6L": "WEAK",
    "XI_4L": "WEAK",
    "DRAGON": "SUB_ZT2",
    "KW_RES": "WEAK",
    "BOX_BREAK": "WEAK",
    "GAP_BREAK": "WEAK",
    "COIL_PREP": "PREP",
    "DIAG": "NONE",
}

# V26.2 各自验前裸分最低合格线（S1精锐形态命中即留，绝不误杀<50或<80；正交高频启>=46）
POOL_MIN_TECH_SCORE = {
    "LOW_QI": 30,
    "DI_TO_QI": 30,
    "ORTHO_QI": 46,
    "TU_DEEP": 30,
    "TU_6L": 30,
    "PRIME_QI": 30,
    "GONG_6L": 99,
    "XI_4L": 99,
    "KW_RES": 54,
    "BOX_BREAK": 54,
    "GAP_BREAK": 54,
    "DRAGON": 54,
    "COIL_PREP": 46,
}
POOL_MIN_TOTAL_SCORE = {
    "LOW_QI": 48,
    "DI_TO_QI": 48,
    "ORTHO_QI": 50,
    "TU_DEEP": 48,
    "TU_6L": 48,
    "PRIME_QI": 48,
    "GONG_6L": 99,
    "XI_4L": 99,
    "KW_RES": 62,
    "BOX_BREAK": 62,
    "GAP_BREAK": 62,
    "DRAGON": 65,
    "COIL_PREP": 46,
}
ENGINE_CN = {
    "LOW_QI": "❖ 四核1·低灯启",
    "DI_TO_QI": "❖ 四核1·底转启",
    "ORTHO_QI": "❖ 四核2·正交启",
    "TU_DEEP": "❖ 四核3·强突",
    "TU_6L": "❖ 四核3·强突",
    "PRIME_QI": "❖ 四核4·纯启",
    "GONG_6L": "已下线·真龙6灯攻(历史兼容)",
    "XI_4L": "已下线·旧水滴吸(历史兼容)",
    "KW_RES": "普通共振(仅观察)",
    "BOX_BREAK": "箱体倍阳(已下线)",
    "GAP_BREAK": "突破缺口",
    "DRAGON": "低位龙头(仅观察)",
    "COIL_PREP": "蓄势预备(已下线)",
    "DIAG": "自选体检",
}

V19_MODE_PROFILES = V25_MODE_PROFILES  # 向下兼容旧模块
FEATURED_MIN_SCORE = 66
LW_WARN_TRADE_MINS = 60
LW_EXPIRE_TRADE_MINS = 90
TECH_WARN_TRADE_MINS = 45
SCAN_WARN_TRADE_MINS = 60
BREADTH_FREEZE_UP_RATIO = 28.0
BREADTH_FREEZE_DT_CNT = 15
BREADTH_DIVERGE_UP_RATIO = 45.0
RR_WEAK_MOM = 1.20
RR_NORMAL_OK = 0.75
HARD_RES_WARN_PCT = 2.0
EM_HIS_HOSTS = [
    "https://push2his.eastmoney.com",
    "https://82.push2his.eastmoney.com",
    "https://91.push2his.eastmoney.com",
]
PEER_BENCHMARKS = [
    ("sh000300", "沪深300(精准)"),
    ("sh000905", "中证500(精准)"),
    ("sh000852", "中证1000(精准)"),
]
_TLS = threading.local()
_EM_LOCK = threading.Lock()
_EM_FAILS = 0
_EM_DISABLED = False
_EM_PROBED = False
_ACTIVE_HIS_IDX = 0
_PEER_LOCK = threading.Lock()
_PEER_LOADED = False
_PEER_CLOSE_MAP = {}
_PEER_NAME_MAP = {sym: nm for sym, nm in PEER_BENCHMARKS}


def get_mode_profile(mode=None):
    k = str(mode or V19_RISK_MODE or "conservative").strip().lower()
    return V19_MODE_PROFILES.get(k, V19_MODE_PROFILES["conservative"])


def get_v19_position_pct(pool, mode="conservative", hit_word=""):
    prof = get_mode_profile(mode)
    tier = POOL_TO_TIER.get(pool, "NONE")
    if tier in prof["weights"]:
        return int(prof["weights"][tier])
    if pool == "DRAGON" and hit_word == "二板副攻":
        return 15
    return 0


def get_recommended_sell_mode(pool, mode="conservative"):
    """V23.0 一词一策专属卖法：启/底→启走E1(+3.5%卖半顺5日线)，攻走M3(全仓阶梯锁利)，强突走M2(+5%卖半)"""
    pt = str(pool or "")
    if pt == "GONG_6L":
        return "M3_TRAIL_KILL"
    if pt in ("TU_DEEP", "TU_6L"):
        return "M2_HALF5_MA5"
    return "E1_HALF35_MA5"


def get_session():
    sess = getattr(_TLS, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=64, pool_maxsize=64)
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


def _sf(v, default=0.0):
    try:
        f = float(v)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except Exception:
        return default


def get_bj_now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))


def _dt_to_trade_min(dt_bj):
    hm = dt_bj.hour * 60 + dt_bj.minute
    if hm <= 9 * 60 + 30:
        return 0
    if hm <= 11 * 60 + 30:
        return hm - (9 * 60 + 30)
    if hm < 13 * 60:
        return 120
    if hm < 15 * 60:
        return 120 + (hm - 13 * 60)
    return 240


def parse_bj_datetime(ts_val):
    tz_bj = datetime.timezone(datetime.timedelta(hours=8))
    if ts_val is None or ts_val == "":
        return None
    try:
        if isinstance(ts_val, datetime.datetime):
            return ts_val.astimezone(tz_bj) if ts_val.tzinfo else ts_val.replace(tzinfo=tz_bj)
        if isinstance(ts_val, (int, float)):
            sec = float(ts_val) / 1000.0 if float(ts_val) > 1e11 else float(ts_val)
            return datetime.datetime.fromtimestamp(sec, tz=tz_bj)
        s = str(ts_val).strip()
        if s.isdigit():
            sec = float(s) / 1000.0 if len(s) >= 12 else float(s)
            return datetime.datetime.fromtimestamp(sec, tz=tz_bj)
        s = s.replace("Z", "+00:00").replace("/", "-")
        dt = datetime.datetime.fromisoformat(s)
        return dt.astimezone(tz_bj) if dt.tzinfo else dt.replace(tzinfo=tz_bj)
    except Exception:
        return None


def calc_trading_minutes_between(past_ts, now_bj=None):
    if now_bj is None:
        now_bj = get_bj_now()
    dt = parse_bj_datetime(past_ts)
    if dt is None:
        return None
    if dt.date() != now_bj.date():
        return 9999
    return max(0, _dt_to_trade_min(now_bj) - _dt_to_trade_min(dt))


def calc_from_open(now_bj):
    hm = now_bj.hour * 60 + now_bj.minute
    if hm < 9 * 60 + 25 or hm >= 15 * 60:
        return 240
    if hm < 9 * 60 + 30:
        return 0
    if hm <= 11 * 60 + 30:
        return max(1, hm - (9 * 60 + 30))
    if hm < 13 * 60:
        return 120
    return min(240, 120 + (hm - 13 * 60))


def get_time_phase(is_live_intraday, from_open):
    if not is_live_intraday:
        return "AFTER_HOURS"
    if from_open <= 0:
        return "CALL_AUCTION"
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


# ==================== 数据源层（腾讯高可用 + 东财历史探活） ====================
def fetch_qt_batch(symbols, allow_pre_open=False, _depth=0):
    if not symbols:
        return {}
    if len(symbols) > 100 and _depth == 0:
        merged_out = {}
        for _i in range(0, len(symbols), 90):
            merged_out.update(fetch_qt_batch(symbols[_i:_i + 90], allow_pre_open=allow_pre_open, _depth=1))
        return merged_out
    url = "https://qt.gtimg.cn/q=" + ",".join(symbols)
    out = {}
    text = ""
    _timeouts = (4.0, 5.5, 7.5)
    for _att, _to in enumerate(_timeouts):
        try:
            resp = get_session().get(url, timeout=_to)
            if resp.status_code == 200:
                _txt = resp.content.decode("gbk", errors="ignore")
                if '="' in _txt:
                    text = _txt
                    break
        except Exception:
            pass
        if _att < len(_timeouts) - 1:
            time.sleep(0.18 * (_att + 1) + random.uniform(0.02, 0.12))
    if not text:
        if len(symbols) > 20 and _depth < 2:
            _mid = len(symbols) // 2
            out.update(fetch_qt_batch(symbols[:_mid], allow_pre_open=allow_pre_open, _depth=_depth + 1))
            out.update(fetch_qt_batch(symbols[_mid:], allow_pre_open=allow_pre_open, _depth=_depth + 1))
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
        pe_ttm = to_float(parts[39], default=0.0)
        float_mv = to_float(parts[44])
        pb = to_float(parts[46], default=0.0)
        zt_p = to_float(parts[47])
        dt_p = to_float(parts[48]) if len(parts) > 48 else 0.0
        ts = parts[30] if len(parts) > 30 else ""
        date_str = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 and ts[:8].isdigit() else ""
        is_pre_open = (price <= 0 or open_p <= 0 or vol <= 0)
        if is_pre_open:
            if not allow_pre_open:
                continue
            eff_c = price if price > 0 else prev_c
            if eff_c <= 0:
                continue
            price = eff_c
            if prev_c <= 0:
                prev_c = eff_c
            if open_p <= 0:
                open_p = eff_c
            if high <= 0:
                high = eff_c
            if low <= 0:
                low = eff_c
        if turnover > 0 and vol > 0:
            capital = vol / (turnover / 100.0)
        elif float_mv > 0 and price > 0:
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
            "dt_price": dt_p,
            "pe_ttm": round(pe_ttm, 1),
            "pb": round(pb, 2),
            "is_loss": pe_ttm < 0,
            "is_low_val": (0.0 < pe_ttm <= 35.0) and (0.0 < pb <= 3.5),
            "is_pre_open": is_pre_open,
        }
    return out


def fetch_qq_kline(symbol, days=280, qfq=True):
    fq = "qfq" if qfq else ""
    urls = [
        f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
        f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,,,{days},{fq}",
    ]
    sess = get_session()
    _timeouts = (2.8, 4.5)
    for _att, _to in enumerate(_timeouts):
        for url in urls:
            try:
                r = sess.get(url, timeout=_to).json()
                node = (r.get("data") or {}).get(symbol) or {}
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
                    if data:
                        return pd.DataFrame(data, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
            except Exception:
                continue
        if _att < len(_timeouts) - 1:
            time.sleep(0.08 * (_att + 1) + random.uniform(0.01, 0.05))
    return pd.DataFrame()


def probe_em_once():
    global _EM_PROBED, _EM_DISABLED
    with _EM_LOCK:
        if _EM_PROBED:
            return
        _EM_PROBED = True
    _turbo_cfg = STRATEGY_RULES.get("v451_cloud_turbo_detail") or {}
    if (
        bool(_turbo_cfg.get("gh_actions_direct_qq", True))
        and os.environ.get("GITHUB_ACTIONS", "").strip().lower() == "true"
        and (not env_flag("FORCE_EM_KLINE", False))
    ):
        with _EM_LOCK:
            _EM_DISABLED = True
        print("⚡ [V45.1 云端极速] GitHub海外节点直通腾讯零封锁高速通道（跳过东财并发限流撞墙）。", flush=True)
        return
    try:
        r = get_session().get(
            f"{EM_HIS_HOSTS[0]}/api/qt/stock/kline/get",
            params={
                "secid": "1.000001", "klt": 101, "fqt": 0, "lmt": 5, "end": "20500101",
                "fields1": "f1,f2", "fields2": "f51,f53",
            },
            timeout=0.7,
        ).json()
        if (r.get("data") or {}).get("klines"):
            print("东财历史K线探活畅通，优先使用真实历史成交额与换手率。", flush=True)
            return
    except Exception:
        pass
    with _EM_LOCK:
        _EM_DISABLED = True
    print("海外节点东财接口受限，已极速切换腾讯通道。", flush=True)


def is_em_disabled():
    with _EM_LOCK:
        return bool(_EM_DISABLED)


def fetch_fast_market_breadth():
    """~2秒并发拉取全沪深主板腾讯快照（平滑并发+退避重试零漏票），计算实时真实涨跌广度"""
    all_syms = gen_mainboard_symbols()
    batches = [all_syms[i:i + 100] for i in range(0, len(all_syms), 100)]
    quotes = {}
    with ThreadPoolExecutor(max_workers=24) as ex:
        for res in ex.map(fetch_qt_batch, batches):
            if res:
                quotes.update(res)
    return calc_market_breadth(quotes)


def preload_peer_benchmarks(days=280):
    global _PEER_LOADED
    with _PEER_LOCK:
        if _PEER_LOADED and days <= 280:
            return
    syms = [s for s, _ in PEER_BENCHMARKS]
    live_qt = fetch_qt_batch(syms)

    def _load_one(sym):
        df = fetch_qq_kline(sym, days=days, qfq=False)
        if df.empty:
            return sym, {}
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
        return sym, cmap

    ok_cnt = 0
    with ThreadPoolExecutor(max_workers=3) as ex:
        for sym, cmap in ex.map(_load_one, syms):
            if cmap:
                _PEER_CLOSE_MAP[sym] = cmap
                ok_cnt += 1
    with _PEER_LOCK:
        _PEER_LOADED = True
    print(f"V25.2 精准市值对标指数就绪：{ok_cnt}/3（days={days}）", flush=True)


def get_peer_benchmark(float_mv, days=280):
    if not _PEER_LOADED:
        preload_peer_benchmarks(days=days)
    mv = float(float_mv or 0.0)
    sym = "sh000300" if mv >= 300.0 else ("sh000905" if mv >= 100.0 else "sh000852")
    if sym in _PEER_CLOSE_MAP:
        return _PEER_NAME_MAP[sym], _PEER_CLOSE_MAP[sym]
    for fallback_sym, nm in PEER_BENCHMARKS:
        if fallback_sym in _PEER_CLOSE_MAP:
            return nm, _PEER_CLOSE_MAP[fallback_sym]
    return "", {}


def fetch_em_industry_maps(days=280):
    probe_em_once()
    preload_peer_benchmarks(days=days)
    return {}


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
            _em_to = float((STRATEGY_RULES.get("v451_cloud_turbo_detail") or {}).get("em_fast_timeout_sec", 1.3))
            r = sess.get(f"{host}/api/qt/stock/kline/get", params=params, timeout=_em_to).json()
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
                    _EM_FAILS = 0
                return pd.DataFrame(rows, columns=["date", "open", "high", "low", "close", "vol", "amount", "turn_hist"])
        except Exception:
            continue
    with _EM_LOCK:
        _EM_FAILS += 1
        _cb_lim = int((STRATEGY_RULES.get("v451_cloud_turbo_detail") or {}).get("em_fail_circuit_breaker", 3))
        if _EM_FAILS >= max(1, _cb_lim):
            _EM_DISABLED = True
    return pd.DataFrame()


_LOCAL_VAULT_CACHE = {"init": False, "vault": None}


def get_local_vault():
    if _LOCAL_VAULT_CACHE["init"]:
        return _LOCAL_VAULT_CACHE["vault"]
    _LOCAL_VAULT_CACHE["init"] = True
    try:
        import market_data_vault as _mdv
        lv = _mdv.LocalMarketVault.auto_discover()
        if lv is not None:
            lv.load_metadata_and_benchmarks()
            _LOCAL_VAULT_CACHE["vault"] = lv
    except Exception:
        _LOCAL_VAULT_CACHE["vault"] = None
    return _LOCAL_VAULT_CACHE["vault"]


def get_local_fundamental(code):
    lv = get_local_vault()
    return lv.get_stock_fundamental(code) if lv is not None else {}


def fetch_daily_kline(symbol, days=280, qfq=True):
    _lv = get_local_vault()
    if _lv is not None:
        try:
            _df_lv, _has_amt_lv, _src_lv = _lv.get_fresh_daily_kline(symbol, days=days, qfq=qfq, qq_fetcher=fetch_qq_kline)
            if _df_lv is not None and not _df_lv.empty:
                return _df_lv, _src_lv, bool(_has_amt_lv)
        except Exception:
            pass
    if not _EM_PROBED:
        probe_em_once()
    df = fetch_em_kline(symbol_to_secid(symbol), limit=days, fqt=1 if qfq else 0)
    if not df.empty:
        return df, "东财全真+精准宽基", True
    df2 = fetch_qq_kline(symbol, days=days, qfq=qfq)
    return df2, "腾讯全真+精准宽基", False


# ==================== 严格因果数学算子（零未来函数） ====================
def ref(arr, n=1):
    out = np.zeros(len(arr), dtype=bool) if arr.dtype == bool else np.full(len(arr), np.nan, dtype=float)
    if n < len(arr):
        out[n:] = arr[:-n]
    return out


def ma(arr, n):
    a = np.asarray(arr, dtype=float)
    m = len(a)
    if m < n or n <= 0:
        return np.full(m, np.nan, dtype=float)
    if not np.isnan(a).any():
        cs = np.empty(m + 1, dtype=float)
        cs[0] = 0.0
        np.cumsum(a, out=cs[1:])
        out = np.full(m, np.nan, dtype=float)
        out[n - 1:] = (cs[n:] - cs[:-n]) / float(n)
        return out
    return pd.Series(a, dtype=float).rolling(n, min_periods=n).mean().to_numpy()


def rstd(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).std(ddof=1).to_numpy()


def rsum(arr, n):
    a = np.asarray(arr, dtype=float)
    m = len(a)
    if m < n or n <= 0:
        return np.full(m, np.nan, dtype=float)
    if not np.isnan(a).any():
        cs = np.empty(m + 1, dtype=float)
        cs[0] = 0.0
        np.cumsum(a, out=cs[1:])
        out = np.full(m, np.nan, dtype=float)
        out[n - 1:] = cs[n:] - cs[:-n]
        return out
    return pd.Series(a, dtype=float).rolling(n, min_periods=n).sum().to_numpy()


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
    c_arr = np.asarray(cond, dtype=float)
    m = len(c_arr)
    if m == 0:
        return np.array([], dtype=float)
    cs = np.empty(m + 1, dtype=float)
    cs[0] = 0.0
    np.cumsum(c_arr, out=cs[1:])
    idx = np.arange(1, m + 1)
    st = np.maximum(0, idx - n)
    return cs[idx] - cs[st]


def barslast(cond):
    c_bool = np.asarray(cond, dtype=bool)
    m = len(c_bool)
    if m == 0:
        return np.array([], dtype=int)
    idx = np.arange(m, dtype=int)
    last_idx = np.maximum.accumulate(np.where(c_bool, idx, -1))
    return np.where(last_idx >= 0, idx - last_idx, 9999)


def valuewhen(cond, arr):
    c_bool = np.asarray(cond, dtype=bool)
    a_flt = np.asarray(arr, dtype=float)
    m = len(a_flt)
    if m == 0:
        return np.array([], dtype=float)
    idx = np.arange(m, dtype=int)
    last_idx = np.maximum.accumulate(np.where(c_bool, idx, -1))
    out = np.full(m, np.nan, dtype=float)
    valid = last_idx >= 0
    out[valid] = a_flt[last_idx[valid]]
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


def calc_chip_metrics(O, H, L, C, V, cap, turn_hist=None, lookback=300, bins=160):
    """严格因果三角衰减筹码分布：获利比、筹峰集中度(scr)、头顶主峰(peak_up)、脚下底峰承接率(bot_support)"""
    n = len(C)
    start = max(0, n - max(lookback, 220))
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return (
            np.full(n, 50.0, dtype=float),
            np.full(n, 30.0, dtype=float),
            np.full(n, np.nan, dtype=float),
            np.full(n, 30.0, dtype=float),
        )
    grid = np.linspace(lo, hi, bins)
    chips = np.zeros(bins, dtype=float)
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
        pt_bins = np.clip(np.searchsorted(grid, ref_pts), 0, bins - 1)
        inj_mat[no_mask_idx, pt_bins] = t_s[no_mask_idx]

    tail_st = max(0, n - 80 - start)
    for k_rel in range(m_len):
        chips *= (1.0 - t_s[k_rel])
        chips += inj_mat[k_rel]
        if k_rel >= tail_st:
            i = start + k_rel
            ci = C_s[k_rel]
            tot = float(chips.sum())
            if tot > 0.0:
                cs_chips = np.cumsum(chips)
                inv_tot = 1.0 / tot
                idx_ci = int(np.searchsorted(grid, ci, side="right"))
                winners[i] = (cs_chips[idx_ci - 1] if idx_ci > 0 else 0.0) * inv_tot * 100.0
                cdf = cs_chips * inv_tot
                c15 = grid[min(int(np.searchsorted(cdf, 0.15)), bins - 1)]
                c85 = grid[min(int(np.searchsorted(cdf, 0.85)), bins - 1)]
                scr[i] = (c85 - c15) / max(c85 + c15, 0.01) * 100.0
                idx_up = int(np.searchsorted(grid, ci * 1.015, side="right"))
                if idx_up < bins:
                    up_sum = tot - (cs_chips[idx_up - 1] if idx_up > 0 else 0.0)
                    if up_sum * inv_tot >= 0.10:
                        peak_up[i] = grid[idx_up + int(np.argmax(chips[idx_up:]))]
                idx_bot_lo = int(np.searchsorted(grid, ci * 0.85, side="left"))
                bot_hi_sum = cs_chips[idx_up - 1] if idx_up > 0 else 0.0
                bot_lo_sum = cs_chips[idx_bot_lo - 1] if idx_bot_lo > 0 else 0.0
                bot_support[i] = max(0.0, bot_hi_sum - bot_lo_sum) * inv_tot * 100.0
    _TLS.last_chip_state = (n, round(float(C[-1]), 4), round(float(V[-1]), 2), grid, chips.copy())
    return winners, scr, peak_up, bot_support


def build_index_map(sh_quote, days=280):
    probe_em_once()
    df, src, _ = fetch_daily_kline("sh000001", days=days, qfq=False)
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
    ma_c60 = ma(c, 60)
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
    last_ma20 = round(float(ma_c20[-1]), 2) if not np.isnan(ma_c20[-1]) else round(float(c[-1]), 2)
    last_ma60 = round(float(ma_c60[-1]), 2) if not np.isnan(ma_c60[-1]) else round(float(c[-1]), 2)
    last_info = {
        "date": df["date"].iloc[-1],
        "close": float(c[-1]),
        "ma20": last_ma20,
        "ma60": last_ma60,
        "above20": bool(float(c[-1]) >= last_ma20),
        "above60": bool(float(c[-1]) >= last_ma60),
        "pct": float(pct[-1]),
        "freeze": bool(freeze[-1]),
        "diverge": bool(diverge[-1]),
        "crash": bool(valid[-1] and pct[-1] <= -1.5),
        "src": src,
    }
    return idx_map, last_info


def check_g3_macro_gate(idx_info=None, z1000_close_map=None, market_breadth=None, now_bj=None):
    """
    V29.0 情绪赚钱效应三色总闸（双指数MA20 + 广度 + 昨日涨停今日溢价 + 全市场跌停家数，全参数读取 strategy_rules.json）：
    - 🔴 红锁停手：双指数跌破20日线 / 市场冰点(涨<30%) / 跌停>=21家情绪崩盘
    - 🟡 黄灯减半仓可做：双指数在60日线下方 / 广度35~45% / 跌停9~20家(阴跌退潮) / 昨涨停溢价<-1.0%(接力核按钮) / 星期限行
    - 🟢 绿灯满仓：无红锁、无黄灯，情绪暖盘正常火力执行
    """
    if now_bj is None:
        now_bj = get_bj_now()
    sg = STRATEGY_RULES.get("sentiment_gate") or {}
    brd_green = float(sg.get("breadth_green_min", 45.0))
    brd_yellow = float(sg.get("breadth_yellow_min", 35.0))
    brd_freeze = float(sg.get("breadth_freeze_max", 30.0))
    zt_prem_min = float(sg.get("zt_prem_yellow_min", -1.0))
    dt_yellow = int(sg.get("dt_cnt_yellow_min", 9))
    dt_red = int(sg.get("dt_cnt_red_min", 21))

    sh_above20 = bool((idx_info or {}).get("above20", True))
    sh_above60 = bool((idx_info or {}).get("above60", True))

    z_map = z1000_close_map
    if z_map is None:
        if not _PEER_LOADED:
            preload_peer_benchmarks(days=120)
        z_map = _PEER_CLOSE_MAP.get("sh000852") or {}

    z_above20 = sh_above20
    z_above60 = sh_above60
    z_close = z_ma20 = z_ma60 = None
    if isinstance(z_map, dict) and len(z_map) >= 20:
        z_closes = [float(z_map[d]) for d in sorted(z_map.keys()) if float(z_map[d] or 0) > 0]
        if len(z_closes) >= 20:
            z_close = round(z_closes[-1], 2)
            z_ma20 = round(sum(z_closes[-20:]) / 20.0, 2)
            z_above20 = bool(z_close >= z_ma20)
        if len(z_closes) >= 60:
            z_ma60 = round(sum(z_closes[-60:]) / 60.0, 2)
            z_above60 = bool(z_close >= z_ma60)

    dual_ma20_ok = bool(sh_above20 and z_above20)
    above60_any = bool(sh_above60 or z_above60)
    g3_ok = bool(dual_ma20_ok and above60_any)

    mb = market_breadth or {}
    up_ratio = to_float(mb.get("up_ratio"), 50.0)
    ma3_up = to_float(mb.get("ma3_up_ratio"), up_ratio)
    dt_cnt = int(mb.get("dt_cnt") or 0)
    zt_prev_prem = mb.get("zt_prev_prem")
    has_zt_prem = (zt_prev_prem is not None)
    zt_prem_val = to_float(zt_prev_prem, 0.0)
    is_hard_freeze = bool((bool(mb.get("is_freeze", False)) and up_ratio < brd_yellow) or (up_ratio < brd_freeze))
    nuke_crash = bool(dt_cnt >= dt_red)
    is_diverge = bool(mb.get("is_diverge", False))
    breadth_full_ok = bool((not is_hard_freeze) and (not is_diverge) and (up_ratio >= brd_green) and (ma3_up >= brd_green))

    wd = now_bj.weekday()
    is_monday = (wd == 0)
    is_friday = (wd == 4)
    weekday_ok = not is_friday

    # 1) 🔴 硬红锁原因（真停手）
    hard_reasons = []
    if not sh_above20:
        hard_reasons.append("上证跌破20日线") if bool((STRATEGY_RULES.get("macro_gate_v48") or {}).get("require_index_ma20", False)) else None
    if not z_above20:
        hard_reasons.append("中证1000跌破20日线") if bool((STRATEGY_RULES.get("macro_gate_v48") or {}).get("require_index_ma20", False)) else None
    if is_hard_freeze:
        hard_reasons.append(f"市场冰点普跌(仅涨{up_ratio:.1f}%)") if bool((STRATEGY_RULES.get("macro_gate_v48") or {}).get("freeze_hard_stop", False)) else None
    if nuke_crash:
        hard_reasons.append(f"跌停达{dt_cnt}家情绪崩盘")

    # 2) 🟡 软黄灯原因（V28.5 情绪赚钱效应总闸：跌停9~20家/昨涨停溢价<-1%/广度<45%/60日线下/周五）
    s1_warn_reasons = []
    if dual_ma20_ok and (not above60_any):
        s1_warn_reasons.append("双指数在60日线下方(建议半仓)")
    if (not is_hard_freeze) and (not breadth_full_ok):
        s1_warn_reasons.append(f"广度{up_ratio:.1f}%<{brd_green:.0f}%暖盘线(建议半仓)")
    if (not nuke_crash) and (dt_cnt >= dt_yellow):
        s1_warn_reasons.append(f"⚠️冰点防炸警示(跌停{dt_cnt}家·水下低吸照常·控仓)" if dt_cnt >= int((STRATEGY_RULES.get("macro_gate_v48") or {}).get("crash_dt_warn_min", 30)) else f"跌停{dt_cnt}家处退潮警戒(建议半仓)")
    if has_zt_prem and zt_prem_val < zt_prem_min:
        s1_warn_reasons.append(f"昨涨停今日溢价{zt_prem_val:+.1f}%接力核按钮(建议半仓)")
    if is_friday:
        s1_warn_reasons.append("周五四核胜率偏低(建议半仓快进快出)")

    s3_warn_reasons = []
    if (not is_hard_freeze) and (up_ratio < brd_green):
        s3_warn_reasons.append(f"广度{up_ratio:.1f}%<{brd_green:.0f}%(圣杯建议轻仓)")
    if (not nuke_crash) and (dt_cnt >= dt_yellow):
        s3_warn_reasons.append(f"跌停{dt_cnt}家退潮期(圣杯防回撤减半)")
    if has_zt_prem and zt_prem_val < zt_prem_min:
        s3_warn_reasons.append(f"昨涨停溢价{zt_prem_val:+.1f}%接力走弱(圣杯轻仓)")

    s1_level = "RED" if hard_reasons else ("YELLOW" if s1_warn_reasons else "GREEN")
    s3_level = "RED" if (not dual_ma20_ok or is_hard_freeze or nuke_crash) else ("YELLOW" if s3_warn_reasons else "GREEN")

    s2_hard = []
    if not sh_above20:
        s2_hard.append("上证跌破20日线") if bool((STRATEGY_RULES.get("macro_gate_v48") or {}).get("require_index_ma20", False)) else None
    if is_hard_freeze:
        s2_hard.append(f"市场冰点普跌(仅涨{up_ratio:.1f}%)") if bool((STRATEGY_RULES.get("macro_gate_v48") or {}).get("freeze_hard_stop", False)) else None
    if nuke_crash:
        s2_hard.append(f"跌停达{dt_cnt}家情绪崩盘")
    s2_warn = []
    if sh_above20 and (not sh_above60):
        s2_warn.append("上证未站稳60日线(首板建议半仓)")
    if (not is_hard_freeze) and (not breadth_full_ok):
        s2_warn.append(f"广度{up_ratio:.1f}%略低(建议半仓)")
    if (not nuke_crash) and (dt_cnt >= dt_yellow):
        s2_warn.append(f"跌停{dt_cnt}家局部退潮(建议半仓)")
    if has_zt_prem and zt_prem_val < zt_prem_min:
        s2_warn.append(f"昨涨停溢价{zt_prem_val:+.1f}%偏弱(建议半仓)")
    if is_monday:
        s2_warn.append("周一首板接力偏弱(建议半仓)")
    s2_level = "RED" if s2_hard else ("YELLOW" if s2_warn else "GREEN")

    s1_allow_open = (s1_level != "RED")
    s2_allow_open = (s2_level != "RED")
    s3_allow_open = (s3_level != "RED")

    return {
        "allow_open": s1_allow_open,
        "gate_level": s1_level,
        "s1_gate_level": s1_level,
        "s2_gate_level": s2_level,
        "s3_gate_level": s3_level,
        "pos_scale": 1.0 if s1_level == "GREEN" else (0.5 if s1_level == "YELLOW" else 0.0),
        "s1_allow_open": s1_allow_open,
        "s2_allow_open": s2_allow_open,
        "s3_allow_open": s3_allow_open,
        "g3_ok": g3_ok,
        "dual_ma20_ok": dual_ma20_ok,
        "breadth_ok": breadth_full_ok,
        "s3_breadth_ok": (not is_hard_freeze and up_ratio >= brd_green),
        "zt_prev_prem": round(zt_prem_val, 2) if has_zt_prem else None,
        "dt_cnt": dt_cnt,
        "weekday_ok": weekday_ok,
        "is_monday": is_monday,
        "is_friday": is_friday,
        "sh_above20": sh_above20,
        "z1000_above20": z_above20,
        "sh_above60": sh_above60,
        "z1000_above60": z_above60,
        "z1000_close": z_close,
        "z1000_ma20": z_ma20,
        "up_ratio": up_ratio,
        "ma3_up_ratio": ma3_up,
        "hard_reasons": hard_reasons,
        "warn_reasons": s1_warn_reasons,
        "s3_warn_reasons": s3_warn_reasons,
        "s2_hard_reasons": s2_hard,
        "s2_warn_reasons": s2_warn,
        "lock_reasons": hard_reasons if hard_reasons else s1_warn_reasons,
    }


def calc_dynamic_liq_floor(float_mv):
    """动态流动性门槛：按流通市值缩放，释放20~50亿小盘真龙，严控中盘僵尸股"""
    mv = float(float_mv or 50.0)
    return max(50000000.0, min(150000000.0, mv * 1e8 * 0.015))


def calc_dynamic_turn_cap(float_mv):
    """动态首板/进攻换手上限"""
    mv = float(float_mv or 50.0)
    if mv <= 80.0:
        return 20.0
    if mv <= 200.0:
        return 17.0
    return 14.0


# ==================== V19.0 终极核心算子（零未来函数 · 100%可译通达信） ====================
def compute_v10_series(
    df,
    idx_map,
    peer_close_map,
    peer_name,
    capital,
    is_valid_mb=True,
    is_live_intraday=False,
    from_open=240,
    has_real_amount=False,
    chip_lookback=300,
):
    n = len(df)
    O = df["open"].to_numpy(dtype=float)
    H = df["high"].to_numpy(dtype=float)
    L = df["low"].to_numpy(dtype=float)
    C = df["close"].to_numpy(dtype=float)
    V = df["vol"].to_numpy(dtype=float)
    A = df["amount"].to_numpy(dtype=float)
    T_hist = df["turn_hist"].to_numpy(dtype=float)
    dates = df["date"].tolist()
    bars_cnt = np.arange(1, n + 1)
    normal_mb = (bars_cnt >= 60) & bool(is_valid_mb)
    ref_c1 = ref(C, 1)
    zt_price = np.floor(np.nan_to_num(ref_c1) * 1.1 * 100.0 + 0.5 + 1e-8) / 100.0
    zt = normal_mb & (C >= zt_price - 1e-4) & (np.abs(C - H) < 1e-4) & (zt_price > 0)
    _pct_raw_zt = np.where(np.nan_to_num(ref_c1, nan=0.0) > 1e-6, (C - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=1.0), 1e-6) * 100.0, 0.0)
    _zt_like_strict = zt | (normal_mb & (_pct_raw_zt >= 9.5) & (np.abs(C - H) <= np.maximum(0.02, C * 0.002)))
    zt_cnt5 = count_cond(_zt_like_strict, 5)
    zt_cnt3 = count_cond(_zt_like_strict, 3)
    board_cnt = np.zeros(n, dtype=int)
    for k in range(n):
        if bool(_zt_like_strict[k]):
            board_cnt[k] = (board_cnt[k - 1] + 1) if k > 0 else 1
    touch_fail = normal_mb & (H >= zt_price - 1e-4) & (C < zt_price - 1e-4) & (zt_price > 0)
    amp_diff = np.maximum(H - L, 0.001)
    pct = (C - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    open_pct = (O - ref_c1) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0
    intraday_arr = np.zeros(n, dtype=bool)
    intraday_arr[-1] = bool(is_live_intraday)
    auction_arr = intraday_arr & (from_open <= 0)
    early_arr = intraday_arr & (from_open > 0) & (from_open < 30)
    ratio = expected_vol_ratio(from_open) if is_live_intraday else 1.0
    ratio_turn = max(ratio, 0.22) if (is_live_intraday and from_open < 30) else ratio
    est_vol = np.where(intraday_arr, V / ratio, V)
    est_amt = np.where(intraday_arr, A / ratio, A)
    mine_vol_stable = (~intraday_arr) | (from_open >= 30)
    xi_vol_ready = (~intraday_arr) | (from_open >= 10)
    ma_v5 = ma(V, 5)
    ma_v20 = ma(V, 20)
    ref_mav5 = ref(ma_v5, 1)
    steady_vol = np.where(early_arr | auction_arr, np.where(np.isnan(ref_mav5), V, ref_mav5), est_vol)
    liq15 = zt | (est_amt >= 150000000.0)
    liq10 = zt | (est_amt >= 100000000.0)
    liq08 = zt | (est_amt >= 80000000.0)
    low_price_mine = C < 2.2

    idx_valid = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[0] for d in dates], dtype=bool)
    mkt_freeze = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[1] for d in dates], dtype=bool)
    mkt_diverge = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[2] for d in dates], dtype=bool)
    idx_pct = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[3] for d in dates], dtype=float)
    idx_c_raw = np.array([idx_map.get(d, (False, False, False, 0.0, np.nan))[4] for d in dates], dtype=float)
    idx_c = pd.Series(idx_c_raw).ffill().bfill().to_numpy(dtype=float)
    if peer_close_map:
        peer_raw = np.array([peer_close_map.get(d, np.nan) for d in dates], dtype=float)
        peer_c = pd.Series(peer_raw).ffill(limit=3).to_numpy(dtype=float)
        peer_valid = (
            (~np.isnan(peer_c)) & (peer_c > 0)
            & (~np.isnan(ref(peer_c, 1))) & (np.nan_to_num(ref(peer_c, 1)) > 0)
            & (~np.isnan(ref(peer_c, 5))) & (np.nan_to_num(ref(peer_c, 5)) > 0)
            & (~np.isnan(ref(peer_c, 20))) & (np.nan_to_num(ref(peer_c, 20)) > 0)
        )
        peer_pct = np.where(
            peer_valid,
            (peer_c - ref(peer_c, 1)) / np.maximum(np.nan_to_num(ref(peer_c, 1), nan=0.001), 0.001) * 100.0,
            idx_pct,
        )
    else:
        peer_c = idx_c.copy()
        peer_valid = idx_valid.copy()
        peer_pct = idx_pct.copy()
        peer_name = "上证基准"

    r_i = np.nan_to_num(pct / 100.0, nan=0.0)
    r_m = np.nan_to_num(peer_pct / 100.0, nan=0.0)
    s_ri = pd.Series(r_i, dtype=float)
    s_rm = pd.Series(r_m, dtype=float)
    cov20 = s_ri.rolling(20, min_periods=10).cov(s_rm).to_numpy()
    var20 = s_rm.rolling(20, min_periods=10).var().to_numpy()
    raw_beta = np.where((~np.isnan(var20)) & (var20 > 1e-7), cov20 / np.maximum(var20, 1e-7), 1.0)
    beta20_raw = np.clip(np.nan_to_num(raw_beta, nan=1.0), 0.35, 2.20)
    beta20 = np.nan_to_num(ref(beta20_raw, 1), nan=1.0)
    alpha_id = (r_i - beta20 * r_m) * 100.0
    alpha_day = pct - idx_pct
    is_peer_dn_b = peer_valid & (peer_pct <= -0.15)
    dn_cnt25 = pd.Series(is_peer_dn_b.astype(float)).rolling(25, min_periods=1).sum().to_numpy()
    dn_ri25 = pd.Series(np.where(is_peer_dn_b, np.nan_to_num(pct, nan=0.0), 0.0), dtype=float).rolling(25, min_periods=1).sum().to_numpy()
    dn_rm25 = pd.Series(np.where(is_peer_dn_b, np.nan_to_num(peer_pct, nan=0.0), 0.0), dtype=float).rolling(25, min_periods=1).sum().to_numpy()
    raw_db = np.where((dn_cnt25 >= 3.0) & (dn_rm25 < -0.5), dn_ri25 / np.minimum(dn_rm25, -0.5), beta20_raw)
    down_beta20 = np.clip(np.nan_to_num(ref(raw_db, 1), nan=1.0), -0.5, 2.2)
    pan_ratio = np.where(idx_valid & (idx_c > 0), C / np.maximum(idx_c, 0.001) * 1000.0, 1.0)
    peer_ratio = np.where(peer_valid & (peer_c > 0), C / np.maximum(peer_c, 0.001) * 1000.0, pan_ratio)
    rs_pan = (pan_ratio / np.maximum(np.nan_to_num(ma(pan_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    rs_peer = (peer_ratio / np.maximum(np.nan_to_num(ma(peer_ratio, 20), nan=1.0), 0.001) - 1.0) * 100.0
    ref_pc5 = ref(peer_c, 5)
    rs_peer5 = np.where(
        peer_valid & (np.nan_to_num(ref_pc5, nan=0.0) > 0),
        (C / np.maximum(np.nan_to_num(ref(C, 5), nan=1.0), 0.001) - peer_c / np.maximum(np.nan_to_num(ref_pc5, nan=1.0), 0.001)) * 100.0,
        0.0,
    )
    is_peer_dn = peer_valid & (peer_pct <= -0.20)
    dn_excess = np.where(is_peer_dn, pct - peer_pct, 0.0)
    dn_cnt15 = pd.Series(is_peer_dn.astype(float)).rolling(15, min_periods=1).sum().to_numpy()
    dn_sum15 = pd.Series(dn_excess, dtype=float).rolling(15, min_periods=1).sum().to_numpy()
    down_res15 = np.nan_to_num(np.where(dn_cnt15 >= 2.0, dn_sum15 / np.maximum(dn_cnt15, 1.0), rs_peer5 / 3.0), nan=0.0)
    not_lag = (pct >= np.minimum(idx_pct, 2.5) - 0.6) & (
        (peer_pct <= 2.0) | (pct >= np.minimum(peer_pct, 5.0) * 0.45)
    )
    sys_crash = (idx_valid & (idx_pct <= -1.5)) | (peer_valid & (peer_pct <= -2.0))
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
    cost_ratio = C / np.maximum(np.nan_to_num(cost60, nan=0.001), 0.001)
    bbi = (ma(C, 3) + ma(C, 6) + ma(C, 12) + ma(C, 24)) / 4.0
    ma5, ma10, ma20, ma60 = ma(C, 5), ma(C, 10), ma(C, 20), ma(C, 60)
    m120 = np.where(bars_cnt >= 120, np.nan_to_num(ma(C, 120), nan=0.0), 0.0)
    m250 = np.where(bars_cnt >= 250, np.nan_to_num(ma(C, 250), nan=0.0), 0.0)
    eh25 = ema(ema(H, 25), 25)
    el25 = ema(ema(L, 25), 25)
    up_rail = eh25 + (eh25 - el25)
    dn_rail = el25 - (eh25 - el25)
    h250 = pd.Series(H, dtype=float).rolling(250, min_periods=60).max().to_numpy()
    l250 = pd.Series(L, dtype=float).rolling(250, min_periods=60).min().to_numpy()
    pos_250 = np.clip(np.nan_to_num((C - l250) / np.maximum(h250 - l250, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    ma_hi4 = np.maximum(np.maximum(ma5, ma10), np.maximum(ma20, ma60))
    ma_lo4 = np.minimum(np.minimum(ma5, ma10), np.minimum(ma20, ma60))
    ma_glue = np.nan_to_num((ma_hi4 - ma_lo4) / np.maximum(np.nan_to_num(ma60, nan=0.001), 0.001) * 100.0, nan=20.0)
    t_hist_est = T_hist.copy()
    if is_live_intraday and (not np.isnan(t_hist_est[-1])) and (not zt[-1]):
        t_hist_est[-1] = t_hist_est[-1] / ratio_turn
    winner, scr, chip_up, bot_support = calc_chip_metrics(
        O, H, L, C, est_vol, capital, turn_hist=t_hist_est, lookback=chip_lookback, bins=160
    )
    win_chg = winner - ref(winner, 1)
    tr1 = np.maximum(np.maximum(H - L, np.abs(H - ref_c1)), np.abs(L - ref_c1))
    atr5 = ma(tr1, 5)
    atr14 = ma(tr1, 14)
    atr20 = ma(tr1, 20)
    atr_y = np.where(bars_cnt >= 15, ref(atr14, 1), ref(H - L, 1))
    vol_rate = atr14 / np.maximum(C, 0.01) * 100.0
    dev5 = (C - ma5) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01)
    upper_shd = (H - np.maximum(O, C)) / amp_diff
    lower_shd = (np.minimum(O, C) - L) / amp_diff
    atr_pct = np.nan_to_num(vol_rate, nan=3.0)
    cross_prev_h = C > np.nan_to_num(ref(H, 1), nan=999999.0)
    weak_bar = (C < O) | (upper_shd >= 0.35) | (~vwap_hold) | (pct < 3.0)
    llv60 = llv(L, 60)
    gain60 = (C - llv60) / np.maximum(np.nan_to_num(llv60, nan=0.001), 0.001) * 100.0
    vr5 = est_vol / np.maximum(np.nan_to_num(ref_mav5, nan=0.001), 0.001)
    vr20 = est_vol / np.maximum(np.nan_to_num(ref(ma_v20, 1), nan=0.001), 0.001)
    real_turn = np.where((~np.isnan(T_hist)) & (T_hist > 0), T_hist, V / max(capital, 1.0) * 100.0)
    turn = np.where(intraday_arr, real_turn / ratio_turn, real_turn)
    avg_t20 = np.nan_to_num(ref(ma(real_turn, 20), 1), nan=3.0)
    rel_t_boom = mine_vol_stable & (avg_t20 < 3.5) & (turn >= np.maximum(avg_t20 * 3.2, 5.5))
    h10 = hhv(H, 10)
    h20, h60, h120 = hhv(H, 20), hhv(H, 60), hhv(H, 120)
    l20 = llv(L, 20)
    ref_h10 = ref(h10, 1)
    ref_h20 = ref(h20, 1)
    llv10_safe = np.maximum(np.nan_to_num(llv(L, 10), nan=0.001), 0.001)
    box_amp10 = (h10 - llv(L, 10)) / llv10_safe * 100.0
    box_amp20 = (h20 - l20) / np.maximum(np.nan_to_num(l20, nan=0.001), 0.001) * 100.0
    box_pos20 = np.clip(np.nan_to_num((C - l20) / np.maximum(h20 - l20, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    box_amp20_q35 = pd.Series(box_amp20, dtype=float).rolling(120, min_periods=30).quantile(0.35).to_numpy()
    vcr = np.nan_to_num(atr5 / np.maximum(np.nan_to_num(atr20, nan=0.01), 0.01), nan=1.0)
    bb_w = 2.0 * rstd(C, 20)
    squeeze = bb_w <= 1.65 * atr20
    amp_q35 = pd.Series(box_amp10, dtype=float).rolling(120, min_periods=30).quantile(0.35).to_numpy()
    vol_dry = ma_v5 <= np.maximum(np.nan_to_num(ma_v20, nan=1.0), 1.0) * 0.82
    vcp_tight = (vcr <= 0.78) & ((box_amp10 <= np.maximum(np.nan_to_num(amp_q35, nan=16.0), 10.0)) | (box_amp10 <= 16.0))
    vcp_dot = vcp_tight | (squeeze & vol_dry)
    vcp_coil = ref(count_cond(vcp_tight | squeeze, 10) >= 4, 1) & (ref(count_cond(vol_dry, 10), 1) >= 2)
    vcp_bo = vcp_coil & (C > ref_h10) & (bb_w >= ref(bb_w, 1) * 0.98)
    dc = np.nan_to_num(C - ref_c1, nan=0.0)
    path10 = rsum(np.abs(dc), 10)
    er10 = np.clip(
        np.nan_to_num(np.where(path10 > 1e-6, (C - ref(C, 10)) / np.maximum(path10, 1e-6), 0.0), nan=0.0),
        -1.0,
        1.0,
    )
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

    gap_res = np.full(n, np.nan, dtype=float)
    active_gaps = []
    for k in range(1, n):
        if H[k] < L[k - 1] * 0.997:
            active_gaps.append((L[k - 1], k))
        if active_gaps:
            active_gaps = [(gp, idx) for gp, idx in active_gaps if H[k] < gp and (k - idx) <= 60]
            if active_gaps:
                gap_res[k] = min(gp for gp, _ in active_gaps)
    t_hard = min_above(
        [ref(m120, 1), ref(m250, 1), ref(h60, 1), ref(h120, 1), ref(chip_up, 1), ref(gap_res, 1)],
        ref_c1 * 1.018,
    )
    t_soft = min_above(
        [ref(ma60, 1), ref_h20, ref(cost60, 1)],
        ref_c1 + np.maximum(np.nan_to_num(atr_y, nan=0.0) * 0.85, ref_c1 * 0.038),
    )
    t_real_res = np.minimum(t_hard, t_soft)
    today_res = np.where(
        t_real_res < 900000.0,
        t_real_res,
        np.maximum(2.0 * ref((H + L + C) / 3.0, 1) - ref(L, 1), ref_c1 + np.maximum(np.nan_to_num(atr_y, nan=0.0) * 1.25, ref_c1 * 0.045)),
    )
    m_hard_tight = min_above([m120, m250, h60, h120, chip_up, gap_res], C * 1.005)
    m_hard = min_above([m120, m250, h60, h120, chip_up, gap_res], C * 1.018)
    m_soft = min_above([ma60, h20, cost60], C + np.maximum(np.nan_to_num(atr14, nan=0.0) * 0.85, C * 0.038))
    m_real_res = np.minimum(m_hard, m_soft)
    res_is_hard = (m_hard < 900000.0) & (m_hard <= m_soft + 1e-4)
    hard_res = np.where(m_hard_tight < 900000.0, m_hard_tight, np.nan)
    hard_dist_pct = np.where(~np.isnan(hard_res), (hard_res - C) / np.maximum(C, 0.001) * 100.0, 99.0)
    tom_res = np.where(
        m_real_res < 900000.0,
        m_real_res,
        np.maximum(2.0 * (H + L + C) / 3.0 - L, C + np.maximum(np.nan_to_num(atr14, nan=0.0) * 1.25, C * 0.045)),
    )

    # ================= 六灯排座体检仪 =================
    diff = ema(C, 8) - ema(C, 13)
    dea = ema(diff, 5)
    rsv = (C - llv(L, 8)) / np.maximum(np.nan_to_num(hhv(H, 8) - llv(L, 8), nan=0.001), 0.001) * 100.0
    k1 = tdx_sma(rsv, 3, 1)
    d1 = tdx_sma(k1, 3, 1)
    high_open_dump = normal_mb & (~zt) & (open_pct >= 3.5) & (C < vwap) & ((H - C) / np.maximum(H, 0.001) >= 0.025)
    l1 = C >= ma60
    l2 = C >= bbi
    good_vol = (C > O) & vwap_hold & (real_turn < 15.0) & (turn < 15.0) & (upper_shd < 0.35) & (early_arr | (vr5 < 6.0))
    vol_hot = (~zt) & (
        (real_turn >= 18.0)
        | (early_arr & (real_turn >= 10.0))
        | (mine_vol_stable & ((turn >= 20.0) | ((vr5 >= 4.0) & (~good_vol))))
    )
    vol_shrink = xi_vol_ready & liq10 & (~vol_hot) & (vr20 < 0.85)
    l3 = liq10 & (~vol_hot) & (~vol_shrink)
    l4 = zt | ((C >= vwap) & (upper_shd < 0.40) & (L >= ref_c1 * 0.96) & (~high_open_dump))
    l5 = diff >= dea
    l6 = k1 >= d1
    lights = l1.astype(int) + l2.astype(int) + l3.astype(int) + l4.astype(int) + l5.astype(int) + l6.astype(int)

    # ================= 日线估算资金流 =================
    pos_flow = np.where(H > L, ((C - L) - (H - C)) / amp_diff, np.where(C >= ref_c1, 1.0, -1.0))
    vwap_flow = np.where(H > L, np.clip((C - vwap) / amp_diff * 2.0, -1.0, 1.0), np.where(C >= ref_c1, 1.0, -1.0))
    net_flow = pos_flow * 0.6 + vwap_flow * 0.4
    zj_raw = rsum(net_flow * est_vol, 10) / np.maximum(np.nan_to_num(rsum(est_vol, 10), nan=1.0), 1.0) * 100.0
    zj_flow = ema(np.nan_to_num(zj_raw, nan=0.0), 3)
    zj_ma = ema(zj_flow, 8)

    # ================= 提纯排雷底座 =================
    eff_brk_bar = (C < O) & ((pct <= -2.0) | ((C < bbi * 0.982) & (vr5 >= 1.35)))
    brk = normal_mb & (
        (cross(bbi, C) & eff_brk_bar)
        | ((ref_c1 >= ref(bbi, 1)) & (ref_c1 >= today_def) & (C < today_def) & eff_brk_bar)
    )
    auction_nuke = auction_arr & (ref_c1 >= ref(bbi, 1)) & (open_pct <= -3.5)
    nuke = normal_mb & (((ref_c1 >= ref(bbi, 1)) & (open_pct <= -2.5) & (C < vwap) & (C < ref_c1 * 0.985)) | auction_nuke)
    good_bomb = touch_fail & vwap_hold & ((H - C) / np.maximum(H, 0.001) < 0.035) & (turn < 22.0) & (gain60 < 50.0)
    bad_bomb = touch_fail & (~good_bomb)
    ho_brk = normal_mb & (~zt) & (~touch_fail) & (open_pct >= 4.0) & (C < O) & (C < vwap)
    fake_bo = normal_mb & (~zt) & (~touch_fail) & (H > today_res * 1.005) & (C < today_res) & (C < vwap)
    gain3 = (C - ref(C, 3)) / np.maximum(np.nan_to_num(ref(C, 3), nan=0.001), 0.001) * 100.0
    turn3 = rsum(turn, 3)
    rel_stag3 = (
        (avg_t20 < 4.5) & ((winner >= 70.0) | (gain60 >= 30.0))
        & (turn3 >= np.maximum(avg_t20 * 7.5, 18.0)) & (gain3 < 3.5)
    )
    stag3 = normal_mb & (~zt) & mine_vol_stable & (((turn3 >= 40.0) & (gain3 < 5.0)) | rel_stag3)
    div1 = mine_vol_stable & ((turn >= 20.0) | rel_t_boom) & ((C < O) | (upper_shd >= 0.38) | (pct < 3.0))
    div2 = mine_vol_stable & (
        (((H - L) / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) * 100.0 >= 4.5)
         & (upper_shd >= 0.48) & (C < vwap) & (vr5 >= 1.5))
        | ((C < O) & (pct <= -2.5) & (est_vol >= ref(V, 1) * 1.4) & (C < vwap))
    )
    mine_pos_ok = (winner >= 35.0) | (pos_250 >= 35.0)
    mine_core = normal_mb & (~zt) & (~touch_fail) & mine_pos_ok & (
        high_open_dump | ((L <= ref_c1 * 0.955) & (turn >= 15.0)) | div1 | div2
    )
    mine_all = stag3 | mine_core | ((ho_brk | fake_bo) & (winner >= 60.0) & (vr5 >= 1.25))
    bleed = (
        normal_mb & (~zt)
        & (count_cond((C < vwap) & ((C < ref_c1) | (C < O)), 3) == 3)
        & (C < ma5) & (ma5 < ref(ma5, 1)) & (C < ref(C, 3) * 0.985) & (~brk)
    )
    high_win_dump = normal_mb & (~zt) & (~touch_fail) & (winner >= 90.0) & weak_bar & (
        (real_turn >= 15.0)
        | (mine_vol_stable & ((turn >= 16.0) | ((turn >= 12.0) & (upper_shd >= 0.38)) | rel_t_boom))
    )
    p_rush = (
        (H >= today_res * 0.992) & ((H - C) / np.maximum(H, 0.001) >= 0.020)
        & ((upper_shd >= 0.40) | (C < vwap)) & ((~intraday_arr) | (from_open < 30) | (est_vol >= ref_mav5 * 1.15))
    )
    p_vol = mine_vol_stable & (H / np.maximum(np.nan_to_num(ref_c1, nan=0.001), 0.001) >= 1.045) & (C < vwap) & (est_vol >= ref_mav5 * 1.4)
    touch_sell = normal_mb & (~zt) & (~touch_fail) & (p_rush | p_vol)
    reduce = normal_mb & (
        (cross(ma5, C) & (lights <= 3))
        | ((ref(lights.astype(float), 1) >= 5) & (lights <= 3) & (C < ref_c1))
    )
    stop_dist = np.maximum(
        (C - tom_def) / np.maximum(C, 0.001) * 100.0,
        np.minimum(np.maximum(np.nan_to_num(vol_rate, nan=2.5) * 1.10, 2.5), 4.5),
    )
    rr = np.maximum((tom_res - C) / np.maximum(C, 0.001) * 100.0, 0.0) / np.maximum(stop_dist, 0.001)
    pre_bad_core = brk | mine_all | high_win_dump | nuke | bad_bomb
    bars_since_bad = barslast(pre_bad_core)

    # ================= 图 1：主图关键词 =================
    strong_gene = count_cond(zt | ((pct >= 4.0) & (vr5 >= 1.25) & vwap_hold), 8) >= 1
    yang_days = barslast(~((C >= O) & (C > ref_c1)))
    ma5_safe = np.maximum(np.nan_to_num(ma5, nan=0.001), 0.001)
    tie60 = (C >= ma60 * 0.92) & (C <= ma60 * 1.10) & (np.abs(C - ma5) / ma5_safe <= 0.06)
    box_coil = ref(count_cond(tie60, 10) >= 7, 1) & (ref(box_amp10, 1) <= 22.0) & (ma60 >= ref(ma60, 10) * 0.985)
    xi_clean = (
        normal_mb & (H > L) & (C >= 2.2) & (~mkt_freeze) & (~sys_crash)
        & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~touch_sell) & (~high_win_dump)
    )
    base_clean = xi_clean & (~reduce)
    di_raw = (
        normal_mb & (C >= 2.2) & (~zt) & (winner <= 25.0) & (pos_250 <= 45.0)
        & (C <= ma60 * 0.99) & ((C <= dn_rail * 1.03) | (dev5 <= -1.1) | (box_pos20 <= 22.0))
        & (pct >= -4.8) & ((C >= O) | (lower_shd >= 0.28) | (vr5 <= 0.95))
    )
    m_di = tdx_filter(di_raw, 5)
    m_prev_di5 = ref(count_cond(m_di, 5) >= 1, 1)
    tu_raw = (
        base_clean & liq10 & l2 & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (real_turn < 8.0) & (turn < 8.0) & (~big_press)
        & box_coil & (C > ref_h10) & (C >= ma60) & (C > O) & vwap_hold
        & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30) & (dev5 >= 1.15)
        & (vr5 >= 1.65) & (early_arr | (vr5 <= 6.0))
        & (winner >= 45.0) & (winner <= 94.0) & (gain60 < 45.0) & (H < up_rail * 1.02)
    )
    gong_raw = (
        base_clean & liq15 & l1 & l2 & l4 & (l5 | l6) & (lights >= 5) & (~vol_hot)
        & (scr <= 15.0) & (pos_250 >= 45.0) & (bars_since_bad >= 10) & (C >= cost20) & (~big_press)
        & (C > ref_c1) & (C > O) & (upper_shd < 0.30)
        & (pct >= 4.5) & (pct <= 7.5) & not_lag & (vr5 >= 2.25) & (early_arr | (vr5 <= 5.8))
        & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0) & (H < up_rail * 1.02)
        & (gain60 < 60.0) & (dev5 >= 1.35) & (dev5 <= 2.35) & (~tu_raw)
    )
    tui_raw = (
        base_clean & liq10 & l1 & l2 & l4 & (lights >= 4) & (~vol_hot) & (bars_since_bad >= 5)
        & (ma10 >= ma20) & (ma5 >= ref(ma5, 1)) & (yang_days >= 2) & (yang_days <= 4)
        & (pct >= 0.6) & (pct <= 3.8) & (upper_shd < 0.28) & (L >= ref_c1 * 0.985)
        & (vr5 >= 1.12) & (early_arr | (vr5 <= 3.2)) & (turn < 7.0)
        & (winner >= 62.0) & (winner <= 90.0) & (scr <= 15.5)
        & (H < up_rail * 1.01) & (dev5 >= 0.65) & (dev5 <= 2.20) & (gain60 < 55.0) & (~tu_raw) & (~gong_raw)
    )
    xi_raw = (
        xi_clean & xi_vol_ready & liq08 & l1 & l2 & (lights >= 4) & (~vol_hot) & (~big_press) & strong_gene
        & (bars_since_bad >= 3) & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 8.0)
        & (net_flow >= -0.10) & (est_vol < ref(V, 1) * 0.88) & (vr5 <= 1.85)
        & (turn >= 2.5) & (turn <= 8.0) & (scr <= 15.0) & (winner >= 70.0) & (winner <= 90.0) & (gain60 < 65.0)
        & (dev5 >= 0.25) & ((L <= ma5 * 1.02) | (L <= dn_rail * 1.01)) & ((C >= O) | (hold_rate >= 0.48))
        & (pct >= -3.2) & (pct <= 1.8) & (~tu_raw) & (~gong_raw) & (~tui_raw)
    )
    m_tu = tdx_filter(tu_raw, 5)
    m_gong = tdx_filter(gong_raw, 3) & (~m_tu)
    m_tui = tdx_filter(tui_raw, 4) & (~(m_tu | m_gong))
    m_xi = tdx_filter(xi_raw, 3) & (~(m_tu | m_gong | m_tui))
    m_right = m_tu | m_gong | m_tui | m_xi

    has_bot_env = (pos_250 <= 55.0) & (gain60 < 35.0) & (winner <= 70.0) & (scr <= 15.0) & (
        ((lights >= 3) & (lights <= 4)) | (m_prev_di5 & (lights >= 3))
    )
    qi_pct_ok = np.where(m_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    qi_raw = (
        normal_mb & (~brk) & (~nuke) & (~mine_all) & (~bleed) & has_bot_env
        & (C > O) & (C > ref_c1) & vwap_hold & qi_pct_ok & (turn >= 2.0)
        & (vr5 >= 1.15) & (upper_shd < 0.20) & ((C >= ma5) | (C >= ma10) | cross_prev_h)
    )
    m_qi = tdx_filter(qi_raw, 4) & (~m_tu) & (~m_gong)
    m_luo = tdx_filter(
        normal_mb & (~zt) & (~m_right) & (
            ((winner >= 90.0) & (touch_fail | (weak_bar & ((turn >= 18.0) | ((turn >= 12.0) & ((upper_shd >= 0.38) | (C < vwap))) | rel_t_boom))))
            | ((winner >= 70.0) & (C < O) & (C < vwap) & (vr5 >= 1.5) & (pct <= -2.0))
        ),
        4,
    )
    m_po = tdx_filter(brk, 3) & (~m_luo)

    # ================= 图 2：日线估算资金流 =================
    zj_di_raw = (
        normal_mb & (~auction_arr) & (winner <= 28.0) & (pos_250 <= 48.0)
        & (zj_flow < 0.0) & ((zj_flow > ref(zj_flow, 1)) | (net_flow >= -0.05) | (vr20 <= 0.85))
        & (pct >= -4.8)
    )
    zj_di = tdx_filter(zj_di_raw, 5)
    zj_prev_di5 = ref(count_cond(zj_di, 5) >= 1, 1)
    zj_tu_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (C > ref_h10) & (dev5 >= 1.15) & (zj_flow > 0.0) & (zj_flow > ref(zj_flow, 1))
        & (net_flow >= 0.25) & (ref(winner, 1) >= 30.0) & (winner >= 48.0) & (winner <= 94.0) & (win_chg >= 8.0)
        & ((C > O) | zt) & vwap_hold & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30)
        & (vr5 >= 1.85) & (turn < 8.0) & (zt | (est_amt >= 100000000.0))
    )
    zj_gong_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 10) & (zj_flow >= 5.0) & (zj_flow > ref(zj_flow, 1)) & (zj_flow > zj_ma)
        & (net_flow >= 0.30) & (vr5 >= 2.25) & (pct >= 4.5) & (pct <= 7.5) & (C > O) & vwap_hold
        & (upper_shd < 0.30) & (dev5 >= 1.35) & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0)
        & (zt | (est_amt >= 120000000.0)) & (~zj_tu_raw)
    )
    zj_tui_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (lights >= 4) & (bars_since_bad >= 5)
        & (count_cond((zj_flow > 0.0) & (zj_flow >= ref(zj_flow, 1)), 3) == 3)
        & (net_flow >= 0.15) & (scr <= 15.5) & (pct >= 0.6) & (pct <= 3.8) & (C >= O) & vwap_hold
        & (upper_shd < 0.28) & (vr5 >= 1.12) & (dev5 >= 0.65) & (dev5 <= 2.20)
        & (turn < 7.0) & (winner >= 62.0) & (winner <= 90.0)
        & (zt | (est_amt >= 80000000.0)) & (~zj_tu_raw) & (~zj_gong_raw)
    )
    zj_xi_raw = (
        normal_mb & (~auction_arr) & xi_vol_ready & (~touch_fail) & (lights >= 4) & (bars_since_bad >= 3)
        & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 10.0)
        & (est_vol < ref(V, 1) * 0.88) & (vr5 <= 1.85)
        & (net_flow >= -0.10) & (pct >= -3.2) & (pct <= 1.8) & (dev5 >= 0.25)
        & ((C >= O) | (hold_rate >= 0.48)) & (turn >= 2.5) & (turn <= 8.0)
        & (scr <= 15.0) & (winner >= 70.0) & (winner <= 90.0) & (est_amt >= 70000000.0)
        & (~zj_tu_raw) & (~zj_gong_raw) & (~zj_tui_raw)
    )
    zj_tu = tdx_filter(zj_tu_raw, 5)
    zj_gong = tdx_filter(zj_gong_raw, 3) & (~zj_tu)
    zj_tui = tdx_filter(zj_tui_raw, 4) & (~(zj_tu | zj_gong))
    zj_xi = tdx_filter(zj_xi_raw, 3) & (~(zj_tu | zj_gong | zj_tui))
    zj_right = zj_tu | zj_gong | zj_tui | zj_xi
    zj_qi_pct = np.where(zj_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    zj_qi_raw = (
        normal_mb & (~auction_arr) & (~touch_fail) & (gain60 < 38.0) & (pos_250 <= 55.0)
        & (winner <= 70.0) & (scr <= 15.0) & (((lights >= 3) & (lights <= 4)) | (zj_prev_di5 & (lights >= 3)))
        & ((C >= ma5) | (C >= ma10)) & (zj_flow > ref(zj_flow, 1))
        & ((zj_flow > zj_ma) | cross(zj_flow, zj_ma) | (zj_flow >= 0.0))
        & (net_flow >= 0.18) & ((C > O) | zt) & vwap_hold & zj_qi_pct & (upper_shd < 0.20)
        & (turn >= 2.0) & (vr5 >= 1.15) & (~zj_tu) & (~zj_gong)
    )
    zj_qi = tdx_filter(zj_qi_raw, 4)
    zj_buyju = barslast(zj_tu | zj_gong)
    zj_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(zj_flow, 15) >= 18.0) & (zj_flow < hhv(zj_flow, 15) * 0.65)
    zj_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(zj_flow, 40) >= 22.0) & (zj_flow < hhv(zj_flow, 40) * 0.55) & (zj_flow < ref(zj_flow, 1))
    zj_top_div = (zj_top_div15 | zj_top_div40) & (net_flow < 0.0) & ((C < vwap) | (C < O))
    zj_high_dump = (winner >= 90.0) & (touch_fail | (weak_bar & (((turn >= 15.0) | rel_t_boom) & (net_flow < 0.15))) | ((turn >= 12.0) & (net_flow < -0.20)))
    zj_escape = (hhv(zj_flow, 10) >= 12.0) & (cross(np.zeros(n), zj_flow) | (cross(zj_ma, zj_flow) & (net_flow < -0.25) & (C < vwap)))
    zj_luo_vol_ok = (winner >= 70.0) & (vr5 >= 1.00) & ((vr5 >= 1.40) | (pct <= -2.0) | touch_fail | (turn >= 12.0))
    zj_luo = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & zj_luo_vol_ok & ((zj_flow > 0.0) | ((zj_buyju >= 1) & (zj_buyju <= 25)))
        & (zj_top_div | zj_high_dump | zj_escape),
        4,
    )
    zj_po = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & (~zj_luo) & cross(np.zeros(n), zj_flow)
        & (net_flow <= -0.25) & (zj_flow < zj_ma) & (C < O) & (pct <= -2.0) & (vr5 >= 1.05),
        4,
    )
    zj_buylow = valuewhen(zj_tu | zj_gong, L)
    zj_luoju = barslast(zj_luo)
    zj_unluo = (count_cond(zj_luo, 6) == 0) | (zj_luoju > zj_buyju)
    zj_che = tdx_filter(
        normal_mb & (~zt) & (~zj_right) & (~zj_luo) & (~zj_po) & (zj_buyju >= 1) & (zj_buyju <= 6) & zj_unluo
        & (C < O) & (pct <= -2.0) & (pos_250 >= 35.0) & (winner >= 40.0)
        & (((zj_flow < ref(zj_flow, 1)) & (net_flow <= -0.25) & (C < vwap)) | (C < np.nan_to_num(zj_buylow, nan=0.0) * 0.995)),
        6,
    )
    zj_blue = (zj_flow < 0.0) & (zj_flow <= ref(zj_flow, 1))
    zj_good_zt = zt & (gain60 < 45.0) & (zt_cnt5 <= 2) & (real_turn >= 2.0) & (real_turn <= 16.0) & (zj_flow > 0.0) & (scr <= 26.0)

    # ================= 图 4：右侧共振与风控雷达 =================
    rs_top_div15 = (hhv(H, 3) >= hhv(H, 15) * 0.99) & (hhv(rs_peer, 15) >= 5.0) & (rs_peer < hhv(rs_peer, 15) * 0.65)
    rs_top_div40 = (hhv(H, 3) >= hhv(H, 40) * 0.99) & (hhv(rs_peer, 40) >= 8.0) & (rs_peer < hhv(rs_peer, 40) * 0.55) & (rs_peer < ref(rs_peer, 1))
    rs_top_div = normal_mb & (~zt) & (~touch_fail) & (rs_top_div15 | rs_top_div40) & (alpha_id <= -1.2) & ((C < vwap) | (C < O))
    rs_luo_raw = high_win_dump | (rs_top_div & (winner >= 70.0) & (vr5 >= 1.00) & ((vr5 >= 1.40) | (pct <= -2.0) | (turn >= 12.0)))
    rs_weak = normal_mb & (~zt) & (ref(rs_peer, 1) > 0.0) & cross(np.zeros(n), rs_peer) & (alpha_id <= -1.5)
    good_zt = (
        zt & peer_valid & (gain60 < 45.0) & (zt_cnt5 <= 2) & (real_turn >= 2.0) & (real_turn <= 16.0)
        & (lights >= 5) & (alpha_id >= 3.5) & (alpha_day >= 3.0) & (~big_press) & (~sys_crash) & (~stag3)
    )
    momentum_over = (
        (dev5 > 1.85)
        | ((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) > 3.0)
        | (H >= up_rail * 1.01)
        | (((C - ref_c1) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 2.2) & (~zt))
    )
    alert_raw = rs_luo_raw | (
        normal_mb & (~zt) & (~touch_fail) & (
            (mine_vol_stable & (lights >= 4) & (
                (((C - bbi) / np.maximum(np.nan_to_num(atr14, nan=0.01), 0.01) >= 3.5) & (vr5 >= 2.0) & ((C < O) | (upper_shd >= 0.40)))
                | ((gain60 >= 75.0) & (C < O))
            ))
            | ((C >= bbi) & (H >= hhv(H, 15)) & (diff > 0.0) & (diff < hhv(diff, 15) * 0.90))
            | ((C >= bbi) & (H >= hhv(H, 40) * 0.995) & (diff > 0.0) & (diff < hhv(diff, 40) * 0.78) & (diff < ref(diff, 1)))
        )
    )
    radar_clean = normal_mb & (~auction_arr) & peer_valid & (H > L) & (~brk) & (~nuke) & (~touch_fail) & (~mine_all) & (~bleed) & (~rs_luo_raw)
    rs_di_raw = (
        normal_mb & peer_valid & (winner <= 28.0) & (pos_250 <= 48.0)
        & (rs_peer < 0.0) & ((rs_peer > ref(rs_peer, 1)) | (alpha_id >= 0.3)) & (pct >= -4.5)
    )
    rs_di = tdx_filter(rs_di_raw, 5)
    rs_prev_di5 = ref(count_cond(rs_di, 5) >= 1, 1)
    tu_draft = (
        radar_clean & (~touch_sell) & (~reduce) & (lights >= 5) & (scr <= 15.0) & (pos_250 >= 45.0)
        & (bars_since_bad >= 3) & (real_turn < 8.0) & (turn < 8.0) & (~big_press) & (dev5 >= 1.15)
        & vcp_bo & (alpha_id >= 1.2) & (C > O) & vwap_hold
        & (pct >= 3.8) & (pct <= 7.5) & (upper_shd < 0.30) & (vr5 >= 1.65) & (gain60 < 50.0) & (H < up_rail * 1.02)
    )
    tu_pass = tu_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    gong_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l2 & (lights >= 5) & (~vol_hot) & (~big_press)
        & (scr <= 15.0) & (pos_250 >= 45.0) & (bars_since_bad >= 10)
        & (peer_ratio >= hhv(peer_ratio, 20) * 0.995)
        & (alpha_id >= 1.8) & (rs_peer5 >= 2.5) & (er10 >= 0.35)
        & (C > O) & vwap_hold & (pct >= 4.5) & (pct <= 7.5) & (upper_shd < 0.30)
        & (vr5 >= 2.25) & (dev5 >= 1.35) & (turn < 7.8) & (winner >= 50.0) & (winner <= 88.0) & (H < up_rail * 1.02) & (~tu_pass)
    )
    gong_pass = gong_draft & liq15 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    tui_draft = (
        radar_clean & (~touch_sell) & (~reduce) & l1 & l2 & (lights >= 4) & (~vol_hot) & (bars_since_bad >= 5)
        & (rs_peer > 0.0) & (count_cond(rs_peer > ref(rs_peer, 1), 3) == 3)
        & (rs_peer5 >= 2.0) & (er10 >= 0.45) & (alpha_id >= 0.3) & (zj_flow > 0.0)
        & (C >= O) & vwap_hold & (pct >= 0.6) & (pct <= 3.8) & (upper_shd < 0.28)
        & (vr5 >= 1.12) & (dev5 >= 0.65) & (dev5 <= 2.20) & (turn < 7.0)
        & (winner >= 62.0) & (winner <= 90.0) & (scr <= 15.5) & (H < up_rail * 1.01) & (~tu_pass) & (~gong_pass)
    )
    tui_pass = tui_draft & liq10 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    anti_fall = (
        ((peer_pct <= 0.2) & (alpha_id >= 0.8))
        | ((down_res15 >= 0.4) & (rs_peer > 0.0) & (est_vol < ref(V, 1) * 0.88))
    )
    xi_draft = (
        radar_clean & xi_vol_ready & (~touch_sell) & l2 & (lights >= 4) & (~vol_hot) & (~big_press)
        & (bars_since_bad >= 3) & (pos_250 >= 32.0) & (zj_flow > 0.0) & (ref(hhv(zj_flow, 8), 1) >= 8.0)
        & (net_flow >= -0.10) & (rs_peer5 >= 1.5) & anti_fall & (vr5 <= 1.85)
        & (er10 >= 0.20) & (turn >= 2.5) & (turn <= 8.0) & (scr <= 15.0)
        & (winner >= 70.0) & (winner <= 90.0) & (dev5 >= 0.25) & ((C >= O) | (hold_rate >= 0.52))
        & (pct >= -3.0) & (pct <= 1.8) & (~tu_pass) & (~gong_pass) & (~tui_pass)
    )
    xi_pass = xi_draft & liq08 & (~low_price_mine) & (~mkt_freeze) & (~sys_crash)
    rs_tu = tdx_filter(tu_pass, 5)
    rs_gong = tdx_filter(gong_pass, 3) & (~rs_tu)
    rs_tui = tdx_filter(tui_pass, 4) & (~(rs_tu | rs_gong))
    rs_xi = tdx_filter(xi_pass, 3) & (~(rs_tu | rs_gong | rs_tui))
    rs_right = rs_tu | rs_gong | rs_tui | rs_xi
    rs_qi_pct = np.where(rs_prev_di5, pct >= 3.6, pct >= 4.0) & (pct <= 9.5)
    rs_di_qi_raw = (
        radar_clean & (gain60 < 38.0) & (pos_250 <= 55.0) & (winner <= 70.0) & (scr <= 15.0)
        & (((lights >= 3) & (lights <= 4)) | (rs_prev_di5 & (lights >= 3)))
        & ((C >= ma5) | (C >= ma10)) & (zj_flow > ref(zj_flow, 1))
        & (alpha_id >= 1.0) & (rs_peer > ref(rs_peer, 1)) & (C > O) & vwap_hold
        & rs_qi_pct & (upper_shd < 0.20) & (turn >= 2.0) & (vr5 >= 1.15) & (~rs_tu) & (~rs_gong)
    )
    rs_di_qi = tdx_filter(rs_di_qi_raw, 4)
    di_res_cnt = m_di.astype(int) + zj_di.astype(int) + rs_di.astype(int)
    qi_res_cnt = m_qi.astype(int) + zj_qi.astype(int) + rs_di_qi.astype(int)
    rs_che_raw = (reduce | rs_weak) & (C < O) & (C < vwap) & (pct <= -2.0) & (pos_250 >= 35.0) & (winner >= 40.0)
    r_po = tdx_filter(brk, 2)
    r_zha = tdx_filter((nuke | bad_bomb) & (~r_po), 2)
    r_lei = tdx_filter(mine_all & (~r_po) & (~r_zha), 2)
    r_luo = tdx_filter(rs_luo_raw & (~r_po) & (~r_zha) & (~r_lei), 3)
    r_yin = tdx_filter(bleed & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo), 5)
    r_ya = tdx_filter((touch_sell | good_bomb) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin), 2)
    r_che = tdx_filter(rs_che_raw & (~rs_xi) & (~r_po) & (~r_zha) & (~r_lei) & (~r_luo) & (~r_yin) & (~r_ya), 3)

# ================= V26.2 严格物理隔离独立四图 × 12单字(6正+6负) · 零跨图抄作业 =================
    # 预计算严格因果近60日套牢压顶(ov60_fast)、脚下承接(sup60_fast) 与 10日吸筹量比(udv10_fast)
    _up_d = np.zeros(n, dtype=float)
    _up_d[1:] = (C[1:] >= C[:-1]).astype(float)
    _cs_uv = np.concatenate([[0.0], np.cumsum(V * _up_d)])
    _cs_uc = np.concatenate([[0.0], np.cumsum(_up_d)])
    _cs_dv = np.concatenate([[0.0], np.cumsum(V * (1.0 - _up_d))])
    _cs_dc = np.concatenate([[0.0], np.cumsum(1.0 - _up_d)])
    udv10_fast = np.ones(n, dtype=float)
    for _k in range(11, n):
        _uc = _cs_uc[_k + 1] - _cs_uc[_k - 9]
        _dc = _cs_dc[_k + 1] - _cs_dc[_k - 9]
        _au = (_cs_uv[_k + 1] - _cs_uv[_k - 9]) / _uc if _uc > 0 else 0.0
        _ad = (_cs_dv[_k + 1] - _cs_dv[_k - 9]) / _dc if _dc > 0 else max(_au * 0.5, 1.0)
        udv10_fast[_k] = round(_au / max(_ad, 1.0), 2) if _au > 0 else 0.6

    ov05_fast = np.full(n, 15.0, dtype=float)
    ov60_fast = np.full(n, 15.0, dtype=float)
    sup60_fast = np.full(n, 35.0, dtype=float)
    _ov_st_k = 15 if int(chip_lookback or 300) > 350 else max(15, n - 100)
    if _ov_st_k < n:
        _ks = np.arange(_ov_st_k, n, dtype=int)
        _s0s = np.maximum(0, _ks - 59)
        _spans = np.maximum(_ks - _s0s + 1, 1)
        _offs = np.arange(60, dtype=int)[None, :]
        _j_mat = _s0s[:, None] + _offs
        _valid_j = (_j_mat <= _ks[:, None])
        _j_safe = np.minimum(_j_mat, n - 1)
        _vj_m = np.where(_valid_j & (V[_j_safe] > 0.0), V[_j_safe], 0.0)
        _wv_m = _vj_m * (0.5 + 0.5 * ((_j_mat - _s0s[:, None] + 1) / _spans[:, None]))
        _hj_m, _lj_m = H[_j_safe], L[_j_safe]
        _flat_m = (_hj_m <= _lj_m + 1e-6)
        _rng_m = np.where(_flat_m, 1.0, _hj_m - _lj_m)
        _ck = C[_ks][:, None]

        def _band_vol(lo_b, hi_b):
            flat_hit = (_hj_m >= lo_b) & (_hj_m <= hi_b)
            ov_len = np.maximum(0.0, np.minimum(_hj_m, hi_b) - np.maximum(_lj_m, lo_b)) / _rng_m
            frac = np.where(_flat_m, flat_hit.astype(float), ov_len)
            return (_wv_m * frac).sum(axis=1)

        _tot_vs = _wv_m.sum(axis=1)
        _ok_k = (C[_ks] > 0.0) & (_tot_vs > 0.0)
        if np.any(_ok_k):
            _v05 = _band_vol(_ck * 1.005, _ck * 1.05)
            _vov = _band_vol(_ck * 1.02, _ck * 1.12)
            _vsp = _band_vol(_ck * 0.90, _ck * 1.01)
            _k_ok, _t_ok = _ks[_ok_k], _tot_vs[_ok_k]
            ov05_fast[_k_ok] = np.round(_v05[_ok_k] / _t_ok * 100.0, 1)
            ov60_fast[_k_ok] = np.round(_vov[_ok_k] / _t_ok * 100.0, 1)
            sup60_fast[_k_ok] = np.round(_vsp[_ok_k] / _t_ok * 100.0, 1)

    _ref_o1 = ref(O, 1)
    _ref_l1 = ref(L, 1)
    _ref_bbi1 = ref(bbi, 1)
    _ref_ma5_1 = ref(ma5, 1)
    _ref_ma20_5 = ref(ma20, 5)
    _l60_o = llv(L, 60)
    _pos60_o = np.clip(np.nan_to_num((C - _l60_o) / np.maximum(h60 - _l60_o, 0.001) * 100.0, nan=50.0), 0.0, 100.0)
    _ref_amp10_o = np.nan_to_num(ref(box_amp10, 1), nan=25.0)
    _ref_amp20_o = np.nan_to_num(ref(box_amp20, 1), nan=30.0)
    _ref_l20_o = np.nan_to_num(ref(l20, 1), nan=L * 0.9)
    _ref_hhv_c5_o = np.nan_to_num(ref(hhv(C, 5), 1), nan=C * 1.1)
    _wave_10_20_o = np.nan_to_num(ref_h10 / np.maximum(np.nan_to_num(l20, nan=C), 0.01) - 1.0, nan=0.0) * 100.0
    _pb_h10_o = np.nan_to_num((1.0 - C / np.maximum(np.nan_to_num(ref_h10, nan=C), 0.01)) * 100.0, nan=0.0)
    _hi_drop_o = np.nan_to_num((H - C) / np.maximum(H, 0.01) * 100.0, nan=0.0)
    _base_o = normal_mb & (C >= 2.2) & (H > L)

    # 【图1 · 主图纯价格结构】(严禁碰量/筹/资金/RS/六灯)
    _o1_di = tdx_filter(_base_o & (~zt) & ((_pos60_o <= 32.0) | (L <= dn_rail * 1.02) | (C < ma20 * 0.96)) & (((lower_shd >= 0.42) & (hold_rate >= 0.55) & (pct >= -1.5)) | ((C > O) & (C >= np.nan_to_num(_ref_o1, nan=C)) & (L >= np.nan_to_num(_ref_l1, nan=0.0) * 0.992) & (pct >= 1.5))), 4)
    _o1_qi = tdx_filter(_base_o & (~zt) & (np.nan_to_num(ref_c1, nan=C) <= np.nan_to_num(_ref_bbi1, nan=C) * 1.015) & (C > bbi) & (C >= ma5) & (C >= ma10) & (C > O) & (pct >= 2.5) & (pct <= 7.5) & (upper_shd < 0.28) & (dev5 <= 1.65) & (gain60 < 40.0), 4)
    _o1_xi = tdx_filter(_base_o & (~zt) & (_wave_10_20_o >= 10.0) & (_pb_h10_o >= 3.0) & (_pb_h10_o <= 11.0) & (gain60 <= 42.0) & (C >= bbi * 0.985) & (ma10 >= ma20 * 0.995) & (ma20 >= np.nan_to_num(_ref_ma20_5, nan=ma20) * 0.995) & (L <= np.maximum(ma10, bbi) * 1.018) & (C >= ma20 * 0.985) & (pct >= -2.2) & (pct <= 2.2) & ((lower_shd >= 0.35) | ((C > O) & (hold_rate >= 0.60))), 4)
    _o1_tui = tdx_filter(_base_o & (~zt) & (gain60 <= 32.0) & (C >= ma5) & (ma5 > ma10) & (ma10 >= ma20) & (ma5 > np.nan_to_num(_ref_ma5_1, nan=ma5)) & (C > O) & (pct >= 0.8) & (pct <= 3.5) & (upper_shd < 0.25) & (dev5 >= 0.05) & (dev5 <= 1.15) & (gain3 <= 6.5) & (L >= np.nan_to_num(_ref_l1, nan=0.0) * 0.992), 3)
    _o1_tu = tdx_filter(_base_o & (~zt) & (gain60 <= 32.0) & (_pos60_o <= 78.0) & ((_ref_amp10_o <= 14.0) | (_ref_amp20_o <= 20.0) | vcp_tight) & ((C > ref_h20) | ((C > ref_h10) & (C >= ma60))) & (C > O) & (pct >= 2.5) & (pct <= 6.8) & (upper_shd < 0.25) & (H < up_rail * 1.03), 5)
    _o1_gong = tdx_filter(_base_o & (~zt) & (C > ma5) & (ma5 >= ma10) & (ma10 >= ma20) & (C >= ma60 * 0.99) & (C > O) & (pct >= 4.5) & (pct <= 9.5) & (upper_shd < 0.22) & (hold_rate >= 0.72) & (C > _ref_hhv_c5_o) & (gain60 < 55.0), 3)
    _o1_any_p = _o1_di | _o1_qi | _o1_xi | _o1_tui | _o1_tu | _o1_gong
    _hi_z1 = (gain60 >= 22.0) | (_pos60_o >= 75.0) | (dev5 >= 1.5)
    _o1_ya = tdx_filter(_base_o & (~zt) & (~touch_fail) & _hi_z1 & (H >= today_res * 0.992) & (upper_shd >= 0.48) & (_hi_drop_o >= 3.2) & (C <= O * 1.005) & (~_o1_any_p), 3)
    _o1_che = tdx_filter(_base_o & (~zt) & _hi_z1 & cross(ma5, C) & (C < O) & (pct <= -2.8) & (~_o1_any_p), 3)
    _o1_luo = tdx_filter(_base_o & (~zt) & ((gain60 >= 25.0) | (dev5 >= 1.5)) & (((C < O) & (pct <= -2.5)) | ((upper_shd >= 0.48) & (pct <= 1.0))) & (~_o1_any_p), 3)
    _o1_lei = tdx_filter(_base_o & (~zt) & (~touch_fail) & (((open_pct >= 3.5) & (C < O) & (pct <= 0.5)) | ((H > ref_h20) & (C < ref_h20 * 0.99) & (C < O))) & (~_o1_any_p), 2)
    _o1_zha = tdx_filter(_base_o & ((touch_fail & (_hi_drop_o >= 3.0)) | ((open_pct <= -3.5) & (C < O))), 2)
    _o1_po = tdx_filter(_base_o & (~zt) & (((gain60 >= 18.0) & cross(bbi, C) & (C < O) & (pct <= -3.5)) | ((C < _ref_l20_o * 0.99) & (C < O) & (pct <= -4.0) & (gain60 >= 15.0))), 3)

    # 【图2 · 纯量能+资金流+300日筹码穿透】(严禁碰均线/箱体/RS/六灯)
    _ref_zj1_o = np.nan_to_num(ref(zj_flow, 1), nan=0.0)
    _ref_v1_o = np.nan_to_num(ref(V, 1), nan=1.0)
    _ref_hhv_zj10_o = np.nan_to_num(ref(hhv(zj_flow, 10), 1), nan=999.0)
    _toxic_vr_o = (vr5 >= 2.0) & (vr5 <= 3.2)
    _o2_di = tdx_filter(_base_o & (~zt) & (winner <= 35.0) & (zj_flow < 0.0) & ((zj_flow > _ref_zj1_o) | (net_flow >= 0.05)) & ((vr20 <= 0.90) | (net_flow >= 0.25)), 4)
    _o2_qi = tdx_filter(_base_o & (~zt) & (winner <= 75.0) & (scr <= 20.0) & (ov60_fast <= 20.0) & (zj_flow > _ref_zj1_o) & (cross(zj_flow, zj_ma) | cross(zj_flow, np.zeros(n)) | ((zj_flow >= 0.0) & (net_flow >= 0.20))) & (vr5 >= 1.05) & (vr5 < 2.0) & (est_amt >= 3.5e7), 4)
    _o2_xi = tdx_filter(_base_o & (~zt) & ((est_vol < _ref_v1_o * 0.78) | (vr5 <= 0.85)) & (vr5 <= 1.10) & (turn <= 7.0) & (zj_flow > 0.0) & (net_flow >= -0.10) & (udv10_fast >= 1.20) & (winner >= 25.0) & (winner <= 75.0) & (sup60_fast >= 35.0) & (ov60_fast <= 16.0), 4)
    _o2_tui = tdx_filter(_base_o & (~zt) & (zj_flow > 0.0) & (count_cond(zj_flow >= _ref_zj1_o, 3) >= 2) & (net_flow >= 0.15) & (vr5 >= 0.85) & (vr5 <= 1.85) & (udv10_fast >= 1.18) & (scr <= 18.0) & (winner <= 78.0) & (ov60_fast <= 16.0), 3)
    _o2_tu = tdx_filter(_base_o & (~zt) & (win_chg >= 6.0) & (ov60_fast <= 16.0) & (winner <= 80.0) & (scr <= 18.0) & (zj_flow > 0.0) & (zj_flow >= _ref_hhv_zj10_o * 0.95) & (net_flow >= 0.30) & (vr5 >= 1.20) & (~_toxic_vr_o) & (est_amt >= 4.0e7), 5)
    _o2_gong = tdx_filter(_base_o & (~zt) & (zj_flow >= 5.0) & (zj_flow > zj_ma) & (zj_flow > _ref_zj1_o) & (net_flow >= 0.35) & (vr5 >= 1.40) & (turn < 15.0) & (winner <= 85.0) & (est_amt >= 5.0e7), 3)
    _o2_any_p = _o2_di | _o2_qi | _o2_xi | _o2_tui | _o2_tu | _o2_gong
    _zj_td_o = (hhv(H, 3) >= hhv(H, 20) * 0.99) & (hhv(zj_flow, 20) >= 16.0) & (zj_flow < hhv(zj_flow, 20) * 0.65) & (net_flow < 0.0)
    # 图2【压】已采用 V26.2 实测大胜修复版（winner>=60 & ov>=18 & vr5>=1.6 & net_flow<=-0.35）
    _o2_ya = tdx_filter(_base_o & (~zt) & (winner >= 60.0) & (ov60_fast >= 18.0) & (vr5 >= 1.60) & (net_flow <= -0.35) & (~_o2_any_p), 3)
    _o2_che = tdx_filter(_base_o & (~zt) & (winner >= 72.0) & (_ref_hhv_zj10_o >= 12.0) & cross(zj_ma, zj_flow) & (net_flow <= -0.30) & (vr5 >= 1.25) & (~_o2_any_p), 3)
    _o2_luo = tdx_filter(_base_o & (~zt) & (winner >= 82.0) & (_zj_td_o | ((vr5 >= 1.40) & (net_flow <= -0.20))) & (~_o2_any_p), 3)
    _o2_lei = tdx_filter(_base_o & (~zt) & (stag3 | ((turn >= 16.0) & (net_flow < 0.0))) & (~_o2_any_p), 2)
    _o2_zha = tdx_filter(_base_o & (((vr5 >= 1.80) & (net_flow <= -0.35) & (turn >= 6.0)) | (touch_fail & (net_flow <= -0.20))), 2)
    _o2_po = tdx_filter(_base_o & (~zt) & (winner >= 55.0) & cross(np.zeros(n), zj_flow) & (net_flow <= -0.40) & (vr5 >= 1.45), 3)

    # 【图4 · 纯相对强弱Alpha+抗跌韧性+ER10效率】(严禁碰绝对均线/箱体/筹码/资金/六灯)
    _ref_rs1_o = np.nan_to_num(ref(rs_peer, 1), nan=0.0)
    _rs_hi20_o = np.nan_to_num(ref(hhv(rs_peer, 20), 1), nan=999.0)
    _p4_ok_o = _base_o & peer_valid
    _o4_di = tdx_filter(_p4_ok_o & (~zt) & (rs_peer < 0.0) & (rs_peer > _ref_rs1_o) & ((down_res15 >= 0.25) | ((peer_pct <= -0.30) & (alpha_id >= 0.80))), 4)
    # 完整复原 V26.0/V26.2 大胜(+234.7%)图4【启】口径
    _o4_qi = tdx_filter(_p4_ok_o & (~zt) & (rs_peer > _ref_rs1_o) & (cross(rs_peer, np.zeros(n)) | (_ref_rs1_o <= 1.5)) & (alpha_id >= 1.20) & (er10 >= 0.0), 4)
    _o4_xi = tdx_filter(_p4_ok_o & (~zt) & (rs_peer > 0.0) & (rs_peer <= 8.0) & (rs_peer5 >= 0.5) & (down_res15 >= 0.45) & (down_beta20 <= 0.90) & (alpha_id >= -1.5) & (alpha_id <= 1.5), 4)
    _o4_tui = tdx_filter(_p4_ok_o & (~zt) & (rs_peer > 0.0) & (rs_peer <= 8.0) & (count_cond(rs_peer > _ref_rs1_o, 3) == 3) & (er10 >= 0.35) & (alpha_id >= 0.20) & (alpha_id <= 3.0), 3)
    _o4_tu = tdx_filter(_p4_ok_o & (~zt) & (rs_peer > _rs_hi20_o) & (rs_peer > 0.0) & (rs_peer <= 10.0) & (alpha_id >= 1.20) & (alpha_id <= 4.80) & (er10 >= 0.25), 5)
    _o4_gong = tdx_filter(_p4_ok_o & (~zt) & (rs_peer >= _rs_hi20_o * 0.98) & (rs_peer5 >= 4.0) & (alpha_id >= 2.50) & (er10 >= 0.40), 3)
    _o4_any_p = _o4_di | _o4_qi | _o4_xi | _o4_tui | _o4_tu | _o4_gong
    _rs_td_o = (hhv(H, 3) >= hhv(H, 20) * 0.99) & (hhv(rs_peer, 20) >= 5.0) & (rs_peer < hhv(rs_peer, 20) * 0.65) & (alpha_id <= -1.2)
    _o4_ya = tdx_filter(_p4_ok_o & (~zt) & (rs_peer >= 4.0) & (rs_peer < _ref_rs1_o) & (alpha_id <= -1.8) & (~_o4_any_p), 3)
    _o4_che = tdx_filter(_p4_ok_o & (~zt) & (rs_peer5 >= 3.0) & (rs_peer < _ref_rs1_o) & (alpha_id <= -2.2) & (~_o4_any_p), 3)
    _o4_luo = tdx_filter(_p4_ok_o & (~zt) & _rs_td_o & (~_o4_any_p), 3)
    _o4_lei = tdx_filter(_p4_ok_o & (~zt) & (alpha_id <= -3.5) & (peer_pct >= -0.5) & (~_o4_any_p), 2)
    _o4_zha = tdx_filter(_p4_ok_o & (rs_peer5 >= 3.0) & (alpha_id <= -3.5), 2)
    _o4_po = tdx_filter(_p4_ok_o & (~zt) & (_ref_rs1_o >= 2.0) & (rs_peer < _ref_rs1_o - 2.5) & (alpha_id <= -3.0), 3)

    ortho_qi_mask = _o1_qi.astype(int) + 2 * _o2_qi.astype(int) + 4 * _o4_qi.astype(int)
    ortho_neg_luo = _o1_luo.astype(int) + 2 * _o2_luo.astype(int) + 4 * _o4_luo.astype(int)
    ortho_neg_lei = _o1_lei.astype(int) + 2 * _o2_lei.astype(int) + 4 * _o4_lei.astype(int)
    ortho_neg_zha = _o1_zha.astype(int) + 2 * _o2_zha.astype(int) + 4 * _o4_zha.astype(int)
    ortho_neg_po = _o1_po.astype(int) + 2 * _o2_po.astype(int) + 4 * _o4_po.astype(int)
    ortho_neg_ya = _o1_ya.astype(int) + 2 * _o2_ya.astype(int) + 4 * _o4_ya.astype(int)
    ortho_neg_che = _o1_che.astype(int) + 2 * _o2_che.astype(int) + 4 * _o4_che.astype(int)
    ortho_neg_hard_any = (ortho_neg_luo | ortho_neg_lei | ortho_neg_zha) > 0

    # ================= V34.0 四线全集成·实证冠军引擎 (P1首板低开 / P2跳空圣杯 / P3圣杯钻石 / P4四核起势 + R0综合安全分) =================
    _prev_h_g = np.zeros(n, dtype=float); _prev_h_g[1:] = H[:-1]
    _prev_zt_g = np.zeros(n, dtype=bool); _prev_zt_g[1:] = _zt_like_strict[:-1]
    _prev_pct_g = np.zeros(n, dtype=float); _prev_pct_g[1:] = pct[:-1]
    _not_ow_g = np.abs(H - L) > np.maximum(0.01, C * 0.001)
    _gap_pct_g = np.where(_prev_h_g > 0, (O / np.maximum(_prev_h_g, 0.001) - 1.0) * 100.0, 0.0)
    _dist_res_g = np.where((~np.isnan(tom_res)) & (C > 0), (tom_res - C) / np.maximum(C, 0.001) * 100.0, 10.0)
    _near_soft_res_g = min_above([np.where(ma60 > C * 1.015, ma60, -1.0), np.where(ref_h20 > C * 1.020, ref_h20, -1.0)], C * 1.015)
    _near_soft_rd_g = np.where(_near_soft_res_g < 900000.0, (_near_soft_res_g - C) / np.maximum(C, 0.001) * 100.0, 99.0)
    _eff_rd_g = np.minimum(np.minimum(_dist_res_g, np.nan_to_num(hard_dist_pct, nan=99.0)), _near_soft_rd_g)
    _bad_g = brk | nuke | mine_all | bad_bomb | ho_brk | fake_bo | r_lei | r_zha | r_po
    _avg_a20_g = ma(A, 20)
    _p1_cfg = get_four_line_screener_params("P1_ZT_LOW")
    _p2_cfg = get_four_line_screener_params("P2_GAP_K3")
    _p4_cfg = get_four_line_screener_params("P4_QUAD_K3")

    def _mk_liq_fl(cfg_d):
        _a20_min = float(cfg_d.get("min_avg_amt20_wan", 5000.0)) * 1e4
        _amt_min = float(cfg_d.get("min_amt_wan", 4000.0)) * 1e4
        _px_min = float(cfg_d.get("min_price", 2.5))
        return (np.nan_to_num(_avg_a20_g, nan=0.0) >= _a20_min) & (est_amt >= _amt_min) & (C >= _px_min) & (~_bad_g)

    _ret5d_g = np.zeros(n, dtype=float)
    if n > 5:
        _ret5d_g[5:] = (C[5:] / np.maximum(C[:-5], 0.001) - 1.0) * 100.0
    _abv_short_g = ((~np.isnan(ma5)) & (C >= ma5)) | ((~np.isnan(ma10)) & (C >= ma10))
    _clash_g = (qi_res_cnt > 0) & ((m_tu.astype(int) + zj_tu.astype(int) + rs_tu.astype(int)) > 0)

    # V42.0 6年530万K线实证新因子预计算：近90日涨停活跃基因 + 近5日[底]王炸基因 + 当日[攻]/[突]高位透支 + 60日新高假突破
    _zt_prev90_g = ref(count_cond(zt, 90), 1)
    _new_hi60_g = C > np.nan_to_num(ref(h60, 1), nan=999999.0)
    _main_di_g = _o1_di | (_o2_di & _o4_di) | (di_res_cnt >= 2)
    _di5_gene_g = count_cond(_main_di_g, 6) >= 1
    _has_gong_g = _o1_gong | _o2_gong | _o4_gong
    _has_tu_g = _o1_tu | _o2_tu | _o4_tu
    _light_up_g = lights > np.nan_to_num(ref(lights.astype(float), 1), nan=lights.astype(float))

    # V45.2 全四线统一双硬闸：收盘距压>=4.0% 且 水下买带中枢真实吃肉空间>=6.0%（保底2:1盈亏比，剔除撞线窄通道股）
    _fl_lines_all = ((STRATEGY_RULES.get("four_lines") or {}).get("lines") or {})
    def _mk_line_space_ok(lk_name, cfg_d):
        _lc_d = _fl_lines_all.get(lk_name) or {}
        _b_lo = float(_lc_d.get("buy_lo_pct", -3.0))
        _b_hi = float(_lc_d.get("buy_hi_pct", -1.0))
        _mid_ratio = max(0.85, 1.0 + (_b_lo + _b_hi) / 200.0)
        _min_rd_v = float(cfg_d.get("near_res_min_pct", _lc_d.get("near_res_veto_pct", 4.0)))
        _min_dip_v = float(cfg_d.get("dip_real_space_min_pct", _lc_d.get("dip_real_space_min_pct", 6.0)))
        _dip_sp_arr = np.round((100.0 + _eff_rd_g) / _mid_ratio - 100.0, 1)
        return (np.round(_eff_rd_g, 1) >= _min_rd_v) & (_dip_sp_arr >= _min_dip_v), _dip_sp_arr

    # 🥇 P1 首板低开 (V45.2 水下低吸真实吃肉空间>=6.0% 且 收盘距压>=4.0% 双硬闸 + 单峰蓄势突破首板豁免)
    _p1_min_zt90 = int(_p1_cfg.get("min_zt90", 1))
    _p1_ban_nh60 = bool(_p1_cfg.get("ban_new_high60", True))
    _p1_allow_brk0 = bool(_p1_cfg.get("allow_scr_breakout_zt0", True))
    _p1_brk_scr = float(_p1_cfg.get("breakout_scr_max", 16.0))
    _p1_space_ok, _p1_dip_space_g = _mk_line_space_ok("P1_ZT_LOW", _p1_cfg)
    _p1_gene_ok = (_zt_prev90_g >= _p1_min_zt90) | (
        ((np.nan_to_num(scr, nan=99.0) <= _p1_brk_scr) | (net_flow > 0.0)) if _p1_allow_brk0 else False
    )
    _p1_nh60_ok = ((~_new_hi60_g) | ((pos_250 <= 52.0) & (np.nan_to_num(scr, nan=99.0) <= _p1_brk_scr))) if _p1_ban_nh60 else True
    _p1_ban_prev_pct = float(_p1_cfg.get("ban_prev_pct_ge", 9.5))
    _p1_max_zt3 = int(_p1_cfg.get("max_zt_cnt3", 1))
    line_p1_zt_mask = (
        _mk_liq_fl(_p1_cfg) & zt & _not_ow_g & (~_prev_zt_g)
        & (board_cnt == 1)
        & (np.nan_to_num(_prev_pct_g, nan=0.0) < _p1_ban_prev_pct)
        & (zt_cnt3 <= _p1_max_zt3)
        & (gain60 <= float(_p1_cfg.get("gain60_max", 25.0)))
        & (ov05_fast <= float(_p1_cfg.get("ov05_max", 15.0)))
        & (turn >= float(_p1_cfg.get("turn_min", 3.0)))
        & (turn <= float(_p1_cfg.get("turn_max", 10.0)))
        & _p1_space_ok
        & _p1_gene_ok
        & _p1_nh60_ok
    )
    # 👑 P2 跳空圣杯 (V45.2 水下真实吃肉>=6.0% 且 收盘距压>=4.0% + 剔重度流出 + 剔当日[攻]/[突]透支)
    _p2_ban_gt = bool(_p2_cfg.get("ban_gong_tu_today", True))
    _p2_space_ok, _p2_dip_space_g = _mk_line_space_ok("P2_GAP_K3", _p2_cfg)
    line_p2_gap_mask = (
        _mk_liq_fl(_p2_cfg) & (~zt) & (_prev_h_g > 0)
        & (_gap_pct_g >= float(_p2_cfg.get("gap_min_pct", 1.0)))
        & (L >= _prev_h_g * 0.999) & (C >= O * 0.98)
        & (pos_250 <= float(_p2_cfg.get("pos250_max", 50.0)))
        & (winner <= float(_p2_cfg.get("winner_max", 70.0)))
        & (ov05_fast <= float(_p2_cfg.get("ov05_max", 12.0)))
        & (turn >= float(_p2_cfg.get("turn_min", 2.0)))
        & (turn <= float(_p2_cfg.get("turn_max", 8.0)))
        & _p2_space_ok
        & (net_flow > -0.25)
        & ((~(_has_gong_g | _has_tu_g)) if _p2_ban_gt else True)
        & (hold_rate >= float(_p2_cfg.get("close_pos_min", 0.60)))
    )
    # 🥈 P3起势(原P4) V47.5 方案1+2合一：R09纯血三核入池(涨>=4.2% + 换3~6% + 20日均振幅>=4.0%) × 叠ov05<=10%标💎P3轻套四核
    _p4_ban_g = bool(_p4_cfg.get("ban_gong_today", True))
    _p4_pos_nf = bool(_p4_cfg.get("require_pos_net_flow", True))
    _p4_space_ok, _p4_dip_space_g = _mk_line_space_ok("P4_QUAD_K3", _p4_cfg)
    _prev_c_amp20 = np.empty_like(C, dtype=float)
    _prev_c_amp20[0] = C[0]
    if n > 1:
        _prev_c_amp20[1:] = C[:-1]
    _day_amp_pct_g = np.where(_prev_c_amp20 > 1e-6, (H - L) / np.maximum(_prev_c_amp20, 1e-6) * 100.0, 0.0)
    amp20 = pd.Series(_day_amp_pct_g).rolling(20, min_periods=5).mean().fillna(0.0).to_numpy(dtype=float)
    _p4_amp20_min = float(_p4_cfg.get("amp20_min", 4.0))
    _p4_elite_ov05_max = float(_p4_cfg.get("elite_ov05_max", 10.0))
    line_p4_quad_mask = (
        _mk_liq_fl(_p4_cfg) & (~zt) & (~big_press) & (~_clash_g) & (C > O) & vwap_hold & _abv_short_g
        & (pos_250 <= float(_p4_cfg.get("pos250_max", 60.0)))
        & (gain60 < float(_p4_cfg.get("gain60_max", 38.0)))
        & (pct >= float(_p4_cfg.get("pct_min", 4.2)))
        & (pct <= float(_p4_cfg.get("pct_max", 8.5)))
        & (scr >= float(_p4_cfg.get("scr_min", 14.0)))
        & (lights >= int(_p4_cfg.get("lights_min", 3)))
        & (lights <= int(_p4_cfg.get("lights_max", 4)))
        & (vr5 >= float(_p4_cfg.get("vr5_min", 1.05)))
        & (vr5 <= float(_p4_cfg.get("vr5_max", 2.00)))
        & (turn >= float(_p4_cfg.get("turn_min", 3.0)))
        & (turn <= float(_p4_cfg.get("turn_max", 6.0)))
        & (amp20 >= _p4_amp20_min)
        & _p4_space_ok
        & ((net_flow >= 0.0) if _p4_pos_nf else True)
        & ((~_has_gong_g) if _p4_ban_g else True)
        & (hold_rate >= float(_p4_cfg.get("close_pos_min", 0.60)))
    )
    p4_elite_ov10_mask = line_p4_quad_mask & (ov05_fast <= _p4_elite_ov05_max)
    # V43.0 分排合一严格单调 0~100 战力总分（修正 SCR 单峰密集正向权重：SCR越小越密集分越高 + 融入三剑先验底座与双剑共振）
    _v43_sc_cfg = STRATEGY_RULES.get("unified_scoring_v43") or {}
    _lp_cfg = _v43_sc_cfg.get("line_prior_bonus") or {}
    _p2_b = float(_lp_cfg.get("P2_GAP_K3", 6.0))
    _p4_b = float(_lp_cfg.get("P4_QUAD_K3", 3.5))
    _p1_b = float(_lp_cfg.get("P1_ZT_LOW", 1.5))
    _dual_b = float(_v43_sc_cfg.get("dual_sword_bonus", 2.5))
    _veto_cap_v43 = float(_v43_sc_cfg.get("veto_score_cap", 49.0))

    _scr_bonus_p12 = np.where(
        scr <= 11.5, 5.0,
        np.where(scr <= 15.0, 3.5, np.where(scr <= 19.0, 1.8, 0.0))
    )
    _scr_bonus_p3 = np.where(
        (scr >= 14.0) & (scr <= 22.0), 4.0,
        np.where((scr > 22.0) & (scr <= 28.0), 2.5, 1.0)
    )
    _scr_bonus = np.where(line_p4_quad_mask, _scr_bonus_p3, _scr_bonus_p12)
    _sc_chip = (
        np.clip(18.0 - ov05_fast * 1.10, 0.0, 18.0)
        + np.clip(_eff_rd_g * 1.05, 0.0, 10.0)
        + np.clip((68.0 - pos_250) * 0.12, 0.0, 5.0)
        + _scr_bonus
    )
    _sc_c1 = (
        np.where(_di5_gene_g, 9.0, 2.0)
        + np.where(C >= bbi, 4.5, 0.0)
        + np.where((~np.isnan(ma20)) & (ma20 >= np.nan_to_num(ref(ma20, 5), nan=ma20) * 0.997), 2.5, 0.0)
        - np.where((~zt) & _has_gong_g & ((~line_p4_quad_mask) if (not _p4_ban_g) else True), 15.0, 0.0)
    )
    _sc_c2 = (
        np.where((zj_flow >= 0.0) & (zj_flow >= np.nan_to_num(ref(zj_flow, 1), nan=0.0)), 6.5, np.where(zj_flow >= 0.0, 4.0, 1.0))
        + np.where((vr5 >= 1.0) & (vr5 <= 2.2), 5.5, np.where((~zt) & (vr5 > 2.2) & (vr5 <= 3.2), 0.0, 2.5))
        + np.where(sup60_fast >= 40.0, 3.5, np.where(sup60_fast >= 25.0, 2.0, 0.5))
    )
    _sc_c3 = (
        np.where((lights >= 3) & (lights <= 4), 6.0, np.where(lights == 5, 3.5, np.where(lights >= 6, 0.0, 2.0)))
        + np.where(_light_up_g, 4.5, 1.5)
        + np.where(_zt_prev90_g >= 1, 3.0, np.where(zt & (np.nan_to_num(scr, nan=99.0) <= 22.0), 1.5, 0.5))
    )
    _sc_c4 = (
        np.where(rs_peer >= np.nan_to_num(ref(rs_peer, 1), nan=0.0), 5.0, 1.5)
        + np.where(alpha_id >= 0.5, 3.5, np.where(alpha_id <= -2.0, 0.0, 1.5))
        + np.where(er10 >= 0.15, 3.5, np.where(er10 >= 0.0, 1.5, 0.0))
    )
    # V46.9 解锁 ⚔️P1+P2跳空不补强首板双共振(严锁P1买带-2.5%~-1.0%) 与 🔥P2+P4双共振置顶加分
    _v469_c = STRATEGY_RULES.get("v469_compromise_2slot_engine") or {}
    _p2p4_b = float(_v469_c.get("p2p4_dual_bonus", _v43_sc_cfg.get("p2p4_dual_bonus", _dual_b)))
    _p1p2_b = float(_v469_c.get("p1p2_gap_first_board_bonus", _v43_sc_cfg.get("p1p2_dual_bonus", 2.0)))
    p1p2_dual_mask = (
        line_p1_zt_mask
        & (_prev_h_g > 0)
        & (_gap_pct_g >= float(_p2_cfg.get("gap_min_pct", 1.0)))
        & (L >= _prev_h_g * 0.999)
        & (pos_250 <= float(_p2_cfg.get("pos250_max", 50.0)))
        & (ov05_fast <= float(_p2_cfg.get("ov05_max", 12.0)))
        & (net_flow > -0.25)
    )
    p2p4_dual_mask = (line_p2_gap_mask & line_p4_quad_mask)
    _hit_cnt_3s = line_p2_gap_mask.astype(int) + line_p4_quad_mask.astype(int) + line_p1_zt_mask.astype(int)
    _line_prior_arr = (
        np.where(
            line_p2_gap_mask, _p2_b,
            np.where(line_p4_quad_mask, _p4_b, np.where(line_p1_zt_mask, _p1_b, 0.0))
        )
        + np.where(p2p4_dual_mask, _p2p4_b, np.where(_hit_cnt_3s >= 2, _dual_b, 0.0))
        + np.where(p1p2_dual_mask, _p1p2_b, 0.0)
        + np.where(p4_elite_ov10_mask, float(_v43_sc_cfg.get("p4_elite_ov10_bonus", 2.5)), 0.0)
    )
    _raw_r0_100 = _sc_chip + _sc_c1 + _sc_c2 + _sc_c3 + _sc_c4 + _line_prior_arr
    r0_score_arr = np.round(np.where(_bad_g, np.minimum(_raw_r0_100, min(44.0, _veto_cap_v43)), np.clip(_raw_r0_100, 18.0, 95.0)), 1)
    gap_sanctuary_mask = line_p2_gap_mask
    gap_pct_arr = np.round(_gap_pct_g, 2)
    eff_res_dist_arr = np.round(_eff_rd_g, 2)

    return {
        "n": n, "dates": dates, "peer_name": peer_name,
        "ov60_fast": ov60_fast, "sup60_fast": sup60_fast, "udv10_fast": udv10_fast,
        "o1_di": _o1_di, "o1_qi": _o1_qi, "o1_xi": _o1_xi, "o1_tui": _o1_tui, "o1_tu": _o1_tu, "o1_gong": _o1_gong,
        "o1_ya": _o1_ya, "o1_che": _o1_che, "o1_luo": _o1_luo, "o1_lei": _o1_lei, "o1_zha": _o1_zha, "o1_po": _o1_po,
        "o2_di": _o2_di, "o2_qi": _o2_qi, "o2_xi": _o2_xi, "o2_tui": _o2_tui, "o2_tu": _o2_tu, "o2_gong": _o2_gong,
        "o2_ya": _o2_ya, "o2_che": _o2_che, "o2_luo": _o2_luo, "o2_lei": _o2_lei, "o2_zha": _o2_zha, "o2_po": _o2_po,
        "o4_di": _o4_di, "o4_qi": _o4_qi, "o4_xi": _o4_xi, "o4_tui": _o4_tui, "o4_tu": _o4_tu, "o4_gong": _o4_gong,
        "o4_ya": _o4_ya, "o4_che": _o4_che, "o4_luo": _o4_luo, "o4_lei": _o4_lei, "o4_zha": _o4_zha, "o4_po": _o4_po,
        "ortho_qi_mask": ortho_qi_mask, "ortho_neg_hard_any": ortho_neg_hard_any,
        "ortho_neg_luo": ortho_neg_luo, "ortho_neg_lei": ortho_neg_lei, "ortho_neg_zha": ortho_neg_zha,
        "ortho_neg_po": ortho_neg_po, "ortho_neg_ya": ortho_neg_ya, "ortho_neg_che": ortho_neg_che,
        "is_live_intraday": bool(is_live_intraday), "from_open": int(from_open),
        "O": O, "H": H, "L": L, "C": C, "V": V, "A": A,
        "normal_mb": normal_mb, "zt": zt, "zt_price": zt_price, "zt_cnt5": zt_cnt5, "zt_cnt3": zt_cnt3, "board_cnt": board_cnt, "prev_pct_arr": _prev_pct_g,
        "touch_fail": touch_fail, "pct": pct, "open_pct": open_pct,
        "ratio": ratio, "est_vol": est_vol, "est_amt": est_amt,
        "liq15": liq15, "liq10": liq10, "liq08": liq08,
        "low_price_mine": low_price_mine, "mkt_freeze": mkt_freeze, "mkt_diverge": mkt_diverge,
        "peer_valid": peer_valid, "peer_pct": peer_pct, "alpha_id": alpha_id, "alpha_day": alpha_day,
        "rs_pan": rs_pan, "rs_peer": rs_peer, "rs_peer5": rs_peer5, "down_res15": down_res15,
        "beta20": beta20, "down_beta20": down_beta20,
        "pos_250": pos_250, "ma_glue": ma_glue, "cost_ratio": cost_ratio,
        "box_amp20": box_amp20, "box_pos20": box_pos20,
        "sys_crash": sys_crash, "vwap": vwap, "vwap_hold": vwap_hold, "hold_rate": hold_rate,
        "bbi": bbi, "ma5": ma5, "ma10": ma10, "ma20": ma20, "ma60": ma60, "m120": m120, "m250": m250,
        "cost20": cost20, "cost60": cost60, "h20": h20, "h60": h60, "h120": h120, "l20": l20,
        "ref_h10": ref_h10, "ref_h20": ref_h20, "up_rail": up_rail, "dn_rail": dn_rail,
        "winner": winner, "scr": scr, "chip_up": chip_up, "bot_support": bot_support, "gap_res": gap_res,
        "atr14": atr14, "dev5": dev5, "upper_shd": upper_shd, "weak_bar": weak_bar,
        "gain60": gain60, "vr5": vr5, "real_turn": real_turn, "turn": turn,
        "vcr": vcr, "vcp_tight": vcp_tight, "vcp_dot": vcp_dot, "vcp_coil": vcp_coil,
        "vol_dry": vol_dry, "er10": er10, "box_coil": box_coil,
        "base_def": base_def, "today_def": today_def, "tom_def": tom_def, "today_def_final": today_def_final,
        "big_press": big_press, "today_res": today_res, "tom_res": tom_res, "m_real_res": m_real_res,
        "hard_res": hard_res, "res_is_hard": res_is_hard, "hard_dist_pct": hard_dist_pct,
        "l1": l1, "l2": l2, "l3": l3, "l4": l4, "l5": l5, "l6": l6, "lights": lights,
        "vol_hot": vol_hot, "vol_shrink": vol_shrink,
        "brk": brk, "nuke": nuke, "good_bomb": good_bomb, "bad_bomb": bad_bomb,
        "ho_brk": ho_brk, "fake_bo": fake_bo, "stag3": stag3, "mine_core": mine_core,
        "mine_all": mine_all, "bleed": bleed, "high_win_dump": high_win_dump,
        "touch_sell": touch_sell, "reduce": reduce, "stop_dist": stop_dist, "rr": rr,
        "m_luo": m_luo, "m_po": m_po, "m_tu": m_tu, "m_gong": m_gong, "m_tui": m_tui, "m_xi": m_xi, "m_right": m_right,
        "net_flow": net_flow, "zj_flow": zj_flow, "zj_ma": zj_ma,
        "zj_luo": zj_luo, "zj_po": zj_po, "zj_che": zj_che,
        "zj_tu": zj_tu, "zj_gong": zj_gong, "zj_tui": zj_tui, "zj_xi": zj_xi, "zj_right": zj_right,
        "zj_blue": zj_blue, "zj_good_zt": zj_good_zt,
        "rs_luo_raw": rs_luo_raw, "good_zt": good_zt, "momentum_over": momentum_over, "alert_raw": alert_raw,
        "tu_draft": tu_draft, "gong_draft": gong_draft, "tui_draft": tui_draft, "xi_draft": xi_draft,
        "rs_tu": rs_tu, "rs_gong": rs_gong, "rs_tui": rs_tui, "rs_xi": rs_xi, "rs_right": rs_right,
        "rs_che_raw": rs_che_raw,
        "r_po": r_po, "r_zha": r_zha, "r_lei": r_lei, "r_luo": r_luo, "r_yin": r_yin, "r_ya": r_ya, "r_che": r_che,
        "lower_shd": lower_shd, "atr_pct": atr_pct, "cross_prev_h": cross_prev_h, "vr20": vr20, "box_amp20_q35": box_amp20_q35,
        "m_di": m_di, "m_qi": m_qi, "zj_di": zj_di, "zj_qi": zj_qi, "rs_di": rs_di, "rs_di_qi": rs_di_qi,
        "di_res_cnt": di_res_cnt, "qi_res_cnt": qi_res_cnt,
        "ov05_fast": ov05_fast, "gap_sanctuary_mask": gap_sanctuary_mask, "gap_pct_arr": gap_pct_arr, "eff_res_dist_arr": eff_res_dist_arr,
        "line_p1_zt_mask": line_p1_zt_mask, "line_p2_gap_mask": line_p2_gap_mask, "line_p4_quad_mask": line_p4_quad_mask, "p4_elite_ov10_mask": p4_elite_ov10_mask, "amp20": amp20, "p1p2_dual_mask": p1p2_dual_mask, "p2p4_dual_mask": p2p4_dual_mask, "r0_score_arr": r0_score_arr,
        "di5_gene_arr": _di5_gene_g, "zt_prev90_arr": _zt_prev90_g, "has_gong_arr": _has_gong_g, "has_tu_arr": _has_tu_g, "bad_arr": _bad_g, "new_hi60_arr": _new_hi60_g, "light_up_arr": _light_up_g,
    }


def calc_market_breadth(quotes):
    """零成本计算全主板真实涨跌广度"""
    total = up_cnt = dn_cnt = flat_cnt = zt_cnt = dt_cnt = 0
    for q in (quotes or {}).values():
        nm = str(q.get("name", "")).upper()
        if "ST" in nm or nm.startswith("S") or "退" in nm:
            continue
        pc = float(q.get("prev_close") or 0.0)
        cl = float(q.get("close") or 0.0)
        if pc <= 0 or cl <= 0:
            continue
        total += 1
        pct_v = (cl - pc) / pc * 100.0
        if pct_v > 0.05:
            up_cnt += 1
        elif pct_v < -0.05:
            dn_cnt += 1
        else:
            flat_cnt += 1
        zt_p = float(q.get("zt_price") or 0.0)
        dt_p = float(q.get("dt_price") or 0.0)
        if zt_p > 0 and cl >= zt_p - 1e-4:
            zt_cnt += 1
        elif dt_p > 0 and cl <= dt_p + 1e-4:
            dt_cnt += 1
        elif pct_v >= 9.85:
            zt_cnt += 1
        elif pct_v <= -9.85:
            dt_cnt += 1
    up_ratio = round(up_cnt / total * 100.0, 1) if total > 0 else 50.0
    is_freeze = bool(total >= 300 and (up_ratio < BREADTH_FREEZE_UP_RATIO or (up_ratio < BREADTH_DIVERGE_UP_RATIO and dt_cnt >= BREADTH_FREEZE_DT_CNT)))
    is_diverge = bool((not is_freeze) and total >= 300 and up_ratio < BREADTH_DIVERGE_UP_RATIO)
    label = "冰点" if is_freeze else ("分化" if is_diverge else "暖盘")
    return {
        "total": total, "up_cnt": up_cnt, "down_cnt": dn_cnt, "flat_cnt": flat_cnt,
        "up_ratio": up_ratio, "zt_cnt": zt_cnt, "dt_cnt": dt_cnt,
        "is_freeze": is_freeze, "is_diverge": is_diverge, "label": label,
        "ts": get_bj_now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def calc_safety_grade(s, i, is_loss=False, is_low_val=False):
    pts = 0
    if _sf(s["pos_250"][i], 50.0) <= 38.0:
        pts += 2
    elif _sf(s["pos_250"][i], 50.0) <= 55.0:
        pts += 1
    if _sf(s["down_beta20"][i], 1.0) <= 0.78:
        pts += 2
    elif _sf(s["down_beta20"][i], 1.0) <= 0.95:
        pts += 1
    cr = _sf(s["cost_ratio"][i], 1.05)
    if 0.95 <= cr <= 1.07:
        pts += 2
    elif cr <= 1.13:
        pts += 1
    if _sf(s["bot_support"][i], 30.0) >= 42.0:
        pts += 2
    elif _sf(s["bot_support"][i], 30.0) >= 30.0:
        pts += 1
    if is_low_val:
        pts += 1
    base_g = "厚安全垫" if pts >= 7 else ("中安全垫" if pts >= 4 else "偏薄防回撤")
    return f"{base_g}(财报亏提醒)" if is_loss else base_g


def _has_common_fatal_risk(s, i):
    """V42.0 307万K线去噪硬风控：缩量(<0.95x)良性洗盘绝不误报破/落卖飞牛股，仅锁定炸板/核按钮/图2量资雷/放量真破位"""
    pct_i = _sf(s["pct"][i], 0.0) if "pct" in s else 0.0
    vr5_i = _sf(s["vr5"][i], 1.0) if "vr5" in s else 1.0
    is_shrink_wash = bool(vr5_i < 0.95 and pct_i > -4.5)
    strong_up = bool(pct_i >= 2.5 and float(s["C"][i]) >= float(s["O"][i]) and (not bool(s["touch_fail"][i])))
    hard_nuke_bomb = bool(s["nuke"][i] or s["touch_fail"][i] or s["r_zha"][i])
    vol_true_break = bool((not is_shrink_wash) and (s["brk"][i] or s["m_po"][i] or s["r_po"][i]))
    severe_dump = bool(
        (bool(s.get("o2_lei", [False])[i] if "o2_lei" in s else False) or s["mine_all"][i] or s["r_lei"][i]
         or ((not is_shrink_wash) and (s["m_luo"][i] or s["r_luo"][i])))
        and (not strong_up)
    )
    return bool(hard_nuke_bomb or vol_true_break or severe_dump)


def calc_bad_tags(s, i):
    red_tags = []
    pct_i = _sf(s["pct"][i], 0.0) if "pct" in s else 0.0
    vr5_i = _sf(s["vr5"][i], 1.0) if "vr5" in s else 1.0
    is_shrink_wash = bool(vr5_i < 0.95 and pct_i > -4.5)
    strong_up = bool(pct_i >= 2.5 and float(s["C"][i]) >= float(s["O"][i]) and (not bool(s["touch_fail"][i])))
    def _m2(k):
        return (k in s) and (int(s[k][i]) in (3, 5, 6, 7))
    has_o2_lei = bool(s["o2_lei"][i]) if "o2_lei" in s else False
    if (has_o2_lei or bool(s["r_lei"][i]) or bool(s["mine_all"][i]) or _m2("ortho_neg_lei")) and (not strong_up):
        red_tags.append("雷")
    if bool(s["r_zha"][i]) or bool(s["touch_fail"][i]) or _m2("ortho_neg_zha"):
        red_tags.append("炸")
    if (not is_shrink_wash) and (bool(s["m_luo"][i]) or bool(s["zj_luo"][i]) or bool(s["r_luo"][i]) or _m2("ortho_neg_luo")) and (not strong_up):
        red_tags.append("落")
    if (not is_shrink_wash) and vr5_i >= 1.15 and (bool(s["m_po"][i]) or bool(s["zj_po"][i]) or bool(s["r_po"][i]) or _m2("ortho_neg_po")):
        red_tags.append("破")
    yellow_tags = []
    if (not is_shrink_wash) and _m2("ortho_neg_ya"):
        yellow_tags.append("压")
    if (not is_shrink_wash) and (bool(s["zj_che"][i]) or bool(s["r_che"][i]) or _m2("ortho_neg_che")):
        yellow_tags.append("撤")
    return red_tags, yellow_tags


def calc_bad_reasons(s, i):
    reasons = []
    rt_now, _ = calc_bad_tags(s, i)
    if "雷" in rt_now:
        lei_parts = []
        if bool(s["stag3"][i]):
            lei_parts.append("3日爆量换手滞涨")
        if bool(s["ho_brk"][i]):
            lei_parts.append("高开冲高砸阴破分时均价")
        if bool(s["fake_bo"][i]):
            lei_parts.append("冲高假突破压力后回落破均价")
        if bool(s["mine_core"][i]):
            op_p = _sf(s["open_pct"][i], 0.0)
            ushd = _sf(s["upper_shd"][i], 0.0)
            vr5_v = _sf(s["vr5"][i], 1.0)
            if op_p >= 3.5 and (not bool(s["vwap_hold"][i])):
                lei_parts.append(f"高开+{op_p:.1f}%冲高回落压均价下")
            elif ushd >= 0.42 and (not bool(s["vwap_hold"][i])):
                lei_parts.append(f"放量({vr5_v:.1f}x)长上影回落压均价下")
            else:
                lei_parts.append(f"盘中放巨量({vr5_v:.1f}x)滞涨或跳水派发")
        if not lei_parts:
            lei_parts.append("盘面放量滞涨/高位派发预警")
        reasons.append(f"【雷】{' + '.join(lei_parts)}")
    if "炸" in rt_now:
        reasons.append("【炸】冲高炸板或巨量砸盘大面")
    if "落" in rt_now:
        win_v = _sf(s["winner"][i], 0.0)
        reasons.append(f"【落】高位获利盘({win_v:.0f}%)放量派发/顶背离")
    if "破" in rt_now:
        reasons.append("【破】放量收阴有效跌破生命线/资金破零轴")
    return reasons


def _calc_lmask_at(s, idx: int) -> int:
    if idx < 0 or idx >= int(s["n"]):
        return 0
    m = 0
    for bi, k in enumerate(("l1", "l2", "l3", "l4", "l5", "l6")):
        if k in s and bool(s[k][idx]):
            m |= (1 << bi)
    return m


def _fmt_lmask_cn(m: int) -> str:
    on_s = "".join(LIGHT_SHORT_CN[k] for k in range(6) if (m >> k) & 1)
    return on_s or "全灭"


def build_v23_gene_card(s, i: int, pool: str, hit_cnt: int = 0, is_loss: bool = False):
    """V23.0 详情页首屏极轻「🧮 数理基因牌」结构化数据（精确灯变 / 量比体检 / 专属买卖轨道 / 6年双盲参考 / 排毒状态）"""
    lm = _calc_lmask_at(s, i)
    plm = _calc_lmask_at(s, i - 1) if i >= 1 else lm
    lcnt = bin(lm).count("1")
    plcnt = bin(plm).count("1")
    arrow = "↗升灯" if lcnt > plcnt else ("→稳灯" if lcnt == plcnt else "↘掉灯")
    light_trans_cn = f"昨{plcnt}灯{arrow}今{lcnt}灯 · {_fmt_lmask_cn(lm)}"

    vr5_v = _sf(s["vr5"][i], 1.0)
    win_v = _sf(s["winner"][i], 50.0)
    tn_v = _sf(s["turn"][i], 4.0)
    pct_v = _sf(s["pct"][i], 0.0)
    qm_i = int(bool(s["m_qi"][i])) + int(bool(s["zj_qi"][i])) + int(bool(s["rs_di_qi"][i]))
    tm_i = int(bool(s["m_tu"][i])) + int(bool(s["zj_tu"][i])) + int(bool(s["rs_tu"][i]))
    is_qi_tu_clash = (qm_i > 0 and tm_i > 0)
    is_toxic_vr = (2.0 <= vr5_v <= 3.2)

    if vr5_v < 2.0:
        vr5_tag = f"温和量{vr5_v:.1f}x✅"
        vr5_tone = "good"
    elif vr5_v > 3.2:
        vr5_tag = f"爆量{vr5_v:.1f}x🔥"
        vr5_tone = "warn"
    else:
        vr5_tag = f"⚠️{vr5_v:.1f}x毒药倍量"
        vr5_tone = "bad"

    veto_flags = []
    if is_loss:
        veto_flags.append("财报亏损(仅提醒)")
    if is_qi_tu_clash:
        veto_flags.append("启+突打架(胜率26.7%)")
    if is_toxic_vr and pool != "GONG_6L":
        veto_flags.append("2~3.2x倍量诱多")
    if win_v > 85.0:
        veto_flags.append(f"获利盘{win_v:.0f}%过高")
    if pool in ("TU_DEEP", "TU_6L") and lcnt <= plcnt:
        veto_flags.append("稳灯突(PF0.67)")
    if pool in ("TU_DEEP", "TU_6L") and plcnt == 3 and lcnt == 6:
        veto_flags.append("昨3↗今6突(PF0.49)")

    track_map = {
        "LOW_QI": ("09:25开-3.5~+1%直买 · 4日撑压(-3%损/+3%保)", "胜55.4~60.3% · 6年+104% · PF2.35"),
        "DI_TO_QI": ("09:25开-3.5~+1%直买 · 4日撑压(-3%损/+3%保)", "胜60.0% · 单笔+1.75% · PF2.36"),
        "ORTHO_QI": ("必挂-1.2%低吸(禁开盘直买) · 4日撑压", "6年+111.8% · 4日撑压闭环"),
        "TU_DEEP": ("09:25开-3.5~+1%直买 · 4日撑压(-3%损)", "胜51.4% · PF1.60 · 回撤-4.6%"),
        "TU_6L": ("09:25开-3.5~+1%直买 · 4日撑压(-3%损)", "胜51.4% · PF1.60 · 回撤-4.6%"),
        "PRIME_QI": ("09:25开-3.5~+1%直买 · 4日撑压补位", "胜55.8% · 回撤-6.6% · PF1.90"),
    }
    trade_track_cn, hist_edge_cn = track_map.get(pool, ("非V25.2主战轨道 · 观察为主", "按独立诊股分与老王把关"))

    return {
        "lmask": lm,
        "prev_lmask": plm,
        "lcnt": lcnt,
        "prev_lcnt": plcnt,
        "light_dir": "up" if lcnt > plcnt else ("flat" if lcnt == plcnt else "down"),
        "light_trans_cn": light_trans_cn,
        "vr5": round(vr5_v, 2),
        "vr5_tag": vr5_tag,
        "vr5_tone": vr5_tone,
        "is_qi_tu_clash": is_qi_tu_clash,
        "is_toxic_vr": is_toxic_vr,
        "trade_track_cn": trade_track_cn,
        "hist_edge_cn": hist_edge_cn,
        "veto_flags": veto_flags,
        "summary_line": f"{light_trans_cn} ｜ {vr5_tag} ｜ {trade_track_cn}",
    }


def calc_v156_pick_score(s, i, pool_key, hit_cnt=2, is_loss=False, is_low_val=False):
    """
    V23.0 数理单灯不等权 ＋ 微结构综合排序分（0~100分，100% 源自 6年3041股 V22.7/V23.0 实测）：
    - 👑 PRIME_QI (S+封神纯启): 93.8%胜率 / PF 12.25 绝对居首
    - 🏆 LOW_QI / 🔥 DI_TO_QI (S排毒低灯启/底→启): 76.8%胜率 / PF 4.94 主力
    - ⚡ GONG_6L (A真龙6灯攻): 62.5%胜率 / M3均+3.03% / PF 4.93 强力接力
    - 🎯 TU_DEEP (B强突深水): 70.6%胜率 / PF 6.06 专吃深水回踩
    """
    base_map = {
        "PRIME_QI": 44.0,
        "LOW_QI": 36.0,
        "DI_TO_QI": 35.0,
        "GONG_6L": 33.0,
        "TU_DEEP": 29.0,
        "TU_6L": 29.0,
        "KW_RES": 18.0,
        "BOX_BREAK": 18.0,
        "GAP_BREAK": 16.0,
        "DRAGON": 20.0,
    }
    sc = base_map.get(pool_key, 16.0)
    sc += 12.0 if int(hit_cnt) >= 3 else (7.0 if int(hit_cnt) == 2 else 4.0)

    # 六灯动力学与反向灯不等权赋分
    ln = int(s["lights"][i])
    pln = int(s["lights"][i - 1]) if i >= 1 else ln
    is_up_l = (ln > pln)
    if pool_key in ("PRIME_QI", "LOW_QI", "DI_TO_QI"):
        if (3 <= ln <= 4) and (pln <= 1):
            sc += 14.0  # 昨0~1灯 ↗ 今3~4灯（6年PF 3.62~11.66）
        elif (3 <= ln <= 4) and is_up_l:
            sc += 10.0
        elif ln >= 5:
            sc -= 14.0  # 反向灯过热惩罚
    elif pool_key == "GONG_6L":
        sc += 12.0 if (ln == 6 and is_up_l) else -15.0
    elif pool_key in ("TU_DEEP", "TU_6L"):
        if is_up_l and not (pln == 3 and ln == 6):
            sc += 10.0
        else:
            sc -= 15.0

    # 量比微结构：温和放量<2.0x最优，2.0~3.2x倍量剧毒重罚（攻除外）
    vr5_v = _sf(s["vr5"][i], 1.5)
    r_s1a_sc = get_pool_rule("S1A")
    vr_sw_lo = float(r_s1a_sc.get("vr5_sweet_min", 1.2))
    vr_sw_hi = float(r_s1a_sc.get("vr5_sweet_max", 2.0))
    vwh_sc = bool(s["vwap_hold"][i]) if "vwap_hold" in s else True
    ush_sc = _sf(s["upper_shd"][i], 0.2) if "upper_shd" in s else 0.2
    if vr_sw_lo <= vr5_v < vr_sw_hi:
        sc += 11.0 if (vwh_sc and ush_sc < 0.25) else 8.0
    elif vr5_v < vr_sw_lo:
        sc += 4.0
    elif vr5_v > 3.2:
        sc += 3.0
    elif pool_key != "GONG_6L":
        sc -= 18.0  # 2.0~3.2x 跨牛熊毒药倍量

    # K线饱满度 + 黄金中阳 + 筹码安全垫
    pct_v = _sf(s["pct"][i], 0.0)
    ushd = _sf(s["upper_shd"][i], 0.3)
    if (3.6 <= pct_v <= 5.5) and ushd < 0.25:
        sc += 5.0
    elif pct_v > 5.5 and pool_key in ("PRIME_QI", "LOW_QI", "DI_TO_QI"):
        sc -= 4.0

    scr_v = _sf(s["scr"][i], 20.0)
    sc += 7.0 if scr_v <= 11.5 else (5.0 if scr_v <= 14.5 else 1.5)

    win_v = _sf(s["winner"][i], 50.0)
    if win_v <= 65.0:
        sc += 5.0
    elif win_v > 85.0:
        sc -= 14.0  # 高位获利盘过厚重罚

    # 并发[启+突]打架惩罚
    qm_i = int(bool(s["m_qi"][i])) + int(bool(s["zj_qi"][i])) + int(bool(s["rs_di_qi"][i]))
    tm_i = int(bool(s["m_tu"][i])) + int(bool(s["zj_tu"][i])) + int(bool(s["rs_tu"][i]))
    if qm_i > 0 and tm_i > 0:
        sc -= 22.0

    aid = _sf(s["alpha_id"][i], 0.0)
    sc += 4.0 if (1.5 <= aid <= 3.5) else min(max(aid, 0.0), 6.0) * 0.5
    if is_low_val:
        sc += 2.5
    # V37.3：普通主板财报亏损仅提醒不扣分排除
    return round(min(max(sc, 0.0), 100.0), 1)


def _v156_to_tech65(v156_score):
    """将 0~100 综合技术分无损映射至 0~65 验前数理底座分"""
    s100 = float(v156_score or 0.0)
    return int(min(max(round(36.0 + (s100 - 40.0) * 0.58), 0), 65))


# ==================== 副攻/观察引擎：低位龙头强板 ====================
def eval_engine_dragon(s, i, is_loss=False, is_low_val=False, market_breadth=None, mv=60.0):
    if V17_PURE_SCAN:
        return {"passed": False, "score": 0, "reason": "V19纯四核模式未开启"}
    if _has_common_fatal_risk(s, i) or s["big_press"][i] or s["sys_crash"][i] or s["stag3"][i]:
        return {"passed": False, "score": 0, "reason": "触发排雷或大顶压制"}
    mb = market_breadth or {}
    is_ice = bool(mb.get("is_freeze", False)) or bool(s["mkt_freeze"][i])
    ln = int(s["lights"][i])
    if ln < 5:
        return {"passed": False, "score": 0, "reason": f"龙头必过五灯(当前{ln}灯)"}
    g60 = _sf(s["gain60"][i], 99.0)
    zt_c5 = int(s["zt_cnt5"][i])
    b_cnt = int(s["board_cnt"][i]) if "board_cnt" in s else zt_c5
    r_turn = _sf(s["real_turn"][i], 0.0)
    turn_v = _sf(s["turn"][i], 0.0)
    pct_v = _sf(s["pct"][i], 0.0)
    aid = _sf(s["alpha_id"][i], 0.0)
    turn_cap = calc_dynamic_turn_cap(mv)
    is_live_bar = bool(s.get("is_live_intraday", False)) and (i == s["n"] - 1)
    from_open = int(s.get("from_open", 240)) if is_live_bar else 240
    is_one_word = abs(_sf(s["H"][i]) - _sf(s["L"][i])) <= max(0.01, _sf(s["C"][i]) * 0.001)
    if is_one_word:
        return {"passed": False, "score": 0, "reason": "一字板无换手放弃"}

    m_bo_ok = bool(
        s["m_tu"][i] or s["m_gong"][i] or s["m_qi"][i]
        or (s["box_coil"][i] and (not np.isnan(s["ref_h10"][i])) and (s["C"][i] > s["ref_h10"][i]) and s["l1"][i])
        or (s["l1"][i] and s["l2"][i] and (not np.isnan(s["ref_h20"][i])) and (s["C"][i] > s["ref_h20"][i])
            and (_sf(s["vr5"][i]) >= 1.20) and (s["H"][i] < s["up_rail"][i] * 1.02))
        or (g60 < 28.0 and zt_c5 <= 2 and s["l2"][i] and (not np.isnan(s["ref_h10"][i])) and (s["C"][i] > s["ref_h10"][i])
            and (_sf(s["vr5"][i]) >= 1.20))
    )
    is_sealed = bool(s["zt"][i] and g60 < 35.0 and b_cnt <= 2 and zt_c5 <= 2 and (2.0 <= r_turn <= turn_cap))
    is_quasi = bool(
        (not s["zt"][i]) and is_live_bar and (30 <= from_open < 240)
        and (7.5 <= pct_v <= 9.6) and g60 < 35.0 and zt_c5 <= 1
        and s["vwap_hold"][i] and (_sf(s["upper_shd"][i], 1.0) < 0.15) and (_sf(s["hold_rate"][i], 0.0) >= 0.80)
        and (_sf(s["vr5"][i], 0.0) >= 1.25) and s["liq10"][i]
        and (r_turn < 18.0) and (turn_v < 21.0)
        and (_sf(s["zj_flow"][i], 0.0) > 0.0) and (_sf(s["net_flow"][i], 0.0) >= 0.30) and (aid >= 2.5)
    )
    if not (is_sealed or is_quasi):
        return {"passed": False, "score": 0, "reason": "非低位强板或冲板形态"}
    cs = []
    if m_bo_ok:
        cs.append("主图共振")
    if s["zj_good_zt"][i] or s["zj_tu"][i] or s["zj_gong"][i] or s["zj_qi"][i] or (is_quasi and _sf(s["zj_flow"][i]) >= 5.0 and s["zj_flow"][i] > s["zj_ma"][i]):
        cs.append("资金强板")
    if s["good_zt"][i] or s["rs_tu"][i] or s["rs_gong"][i] or s["rs_di_qi"][i] or (is_quasi and _sf(s["rs_peer"][i]) > 0.0 and aid >= 3.0):
        cs.append("雷达领涨")
    if len(cs) < 2:
        return {"passed": False, "score": 0, "reason": "龙头共振不足2图"}
    if is_ice and not (len(cs) >= 3 or (ln == 6 and g60 < 32.0 and aid >= 4.5)):
        return {"passed": False, "score": 0, "reason": "冰点仅放行3图满血或6灯低位逆势真龙"}
    if (not is_ice) and not (len(cs) >= 3 or (b_cnt == 2 and g60 <= 35.0) or (zt_c5 <= 1 and g60 < 28.0 and aid >= 4.5)):
        return {"passed": False, "score": 0, "reason": "非低位二连板或3图强首板"}
    sc = 0.0
    sc += (11.0 if len(cs) >= 3 else 7.0) + (6.0 if ln == 6 else 4.0)
    sc += 9.0 if b_cnt == 2 else (6.0 if g60 < 25.0 else 3.5)
    scr_v = _sf(s["scr"][i], 30.0)
    bs_v = _sf(s["bot_support"][i], 30.0)
    sc += 6.0 if is_sealed else max(0.0, (1.0 - _sf(s["upper_shd"][i], 0.5)) * 4.5)
    sc += 6.0 if scr_v <= 15.0 else (4.0 if scr_v <= 21.0 else 1.5)
    sc += 3.5 if bs_v >= 45.0 else (2.0 if bs_v >= 32.0 else 1.0)
    sc += min(max(aid, 0.0), 8.0) * 1.4
    sc += min(max(_sf(s["down_res15"][i], 0.0), 0.0), 1.5) * 2.0
    if is_low_val:
        sc += 2.5
    score = int(min(max(round(sc), 0), 65))
    min_req = POOL_MIN_TECH_SCORE["DRAGON"]
    if score < min_req:
        return {"passed": False, "score": score, "reason": f"龙头技术分{score}低于门槛({min_req}分)"}
    hw = "二板副攻" if b_cnt == 2 else ("准龙" if is_quasi else ("逆势龙" if is_ice else "低位首板"))
    return {
        "passed": True, "pool": "DRAGON", "score": score, "hit_cnt": len(cs),
        "hit_word": hw, "hit_charts": cs, "is_quasi_dragon": is_quasi, "lamp_exempt": False, "reason": "",
    }


# ==================== V23.0 四大精锐主战引擎（6年3041只主板股万级穷举定型） ====================
def eval_engine_keyword(
    s,
    i,
    pick_flags=(True, True, False, False),
    is_loss=False,
    is_low_val=False,
    market_breadth=None,
    mv=50.0,
):
    """
    V23.0 四大精锐主战引擎（彻底砍掉旧水滴吸 XI_4L，并硬拦截 2.0~3.2x 毒药倍量 / 启+突打架 / 稳灯突 / 昨3↗今6突 / 获利>85%）：
    1) 👑 S+级 PRIME_QI : 纯启(无近底) + 3图满血 + 3~4灯升灯 + 温和量<2.0x + 换手<=5% + 光头阳 + 获利<=65% (胜率93.8%/PF 12.25)
    2) 🏆 S级  LOW_QI   : 排毒低灯启（3~4灯 + 2~3图[启] + 量比1.1~2.0x + 无近底，剔打架/高获利，胜率76.8%/PF 4.94）
    3) 🔥 S级  DI_TO_QI : 排毒底→启（3~4灯 + 近5日底接力[启] + 量比1.1~2.0x，剔打架/高获利）
    4) ⚡ A级  GONG_6L  : 强势真龙攻（1~3图[攻] + 6灯全亮升灯 + 获利<=85%，配M3阶梯均+3.03%/PF 4.93）
    5) 🎯 B级  TU_DEEP  : 强突深水狙击（2~3图[突] + 升灯 + 避2.0~3.2x倍量 + 剔昨3↗今6，仅做次日深水低吸，胜率70.6%/PF 6.06）
    """
    pick_3_active = bool(pick_flags[0]) if len(pick_flags) > 0 else True
    pick_2_active = bool(pick_flags[1]) if len(pick_flags) > 1 else True
    if not (pick_3_active or pick_2_active):
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "未开启V25.2四核引擎"}
    # V25.2 基本面科学分层：ST/退市/排雷红牌仍一票否决；普通主板财报亏损不再一刀切毙掉，改为扣分+警示控仓快打
    if _has_common_fatal_risk(s, i) or bool(s["zt"][i]) or _sf(s["C"][i]) < 2.2:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "触发排雷或涨停不可低吸"}
    if bool(s["big_press"][i]):
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V25.2硬闸：上方半年/年线向下压制拦截"}
    dyn_liq_floor = calc_dynamic_liq_floor(mv)
    if _sf(s["est_amt"][i], 0.0) < dyn_liq_floor:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "流动性低于动态市值门槛"}

    ln = int(s["lights"][i])
    pln = int(s["lights"][i - 1]) if i >= 1 else ln
    is_up_l = (ln > pln)
    vr5_v = _sf(s["vr5"][i], 1.5)
    win_v = _sf(s["winner"][i], 50.0)
    tn_v = _sf(s["turn"][i], 4.0)
    ci, oi, hi_i = _sf(s["C"][i]), _sf(s["O"][i]), _sf(s["H"][i])
    body_i = max(ci - oi, 0.0)
    up_shd_i = max(hi_i - max(oi, ci), 0.0)
    clean_k = (ci > oi and up_shd_i <= body_i * 0.45)

    vr_11_20 = (1.1 <= vr5_v < 2.0)
    is_toxic_vr = (2.0 <= vr5_v <= 3.2)

    qi_charts = [nm for flag, nm in ((s["m_qi"][i], "主图"), (s["zj_qi"][i], "资金"), (s["rs_di_qi"][i], "雷达")) if bool(flag)]
    tu_charts = [nm for flag, nm in ((s["m_tu"][i], "主图"), (s["zj_tu"][i], "资金"), (s["rs_tu"][i], "雷达")) if bool(flag)]
    gong_charts = [nm for flag, nm in ((s["m_gong"][i], "主图"), (s["zj_gong"][i], "资金"), (s["rs_gong"][i], "雷达")) if bool(flag)]
    qi_cnt, tu_cnt, gong_cnt = len(qi_charts), len(tu_charts), len(gong_charts)
    prev_di2 = (i >= 1) and (int(np.max(s["di_res_cnt"][max(0, i - 5):i])) >= 2)
    is_qi_tu_clash = (qi_cnt > 0 and tu_cnt > 0)

    # 排毒硬拦截：获利盘>85% 高位兑现雷 + 并发[启+突]互相打架(胜率26.7%)
    if win_v > 85.0:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V25.2排毒拦截：获利盘{win_v:.0f}%超85%红线防兑现"}
    if is_qi_tu_clash:
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V25.2排毒拦截：并发[启+突]打架(6年胜率仅26.7%)"}

    def _hcnt_ok(cnt):
        return (cnt >= 3 and pick_3_active) or (cnt == 2 and pick_2_active)

    cands = []
    ov60_v = _sf(s["ov60_fast"][i], 15.0) if "ov60_fast" in s else 15.0
    sup60_v = _sf(s["sup60_fast"][i], 35.0) if "sup60_fast" in s else 35.0
    rr_v_now = _sf(s["rr"][i], 1.5)

    # 1) 🥇 四核1级·最强 · 低灯启（胜率62.5% · 回撤-5.8% · PF 2.27，低换<3%达66.7%）
    if qi_cnt >= 2 and (not prev_di2) and (3 <= ln <= 4) and vr_11_20 and _hcnt_ok(qi_cnt):
        sc100 = calc_v156_pick_score(s, i, "LOW_QI", qi_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "LOW_QI", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": qi_cnt, "hit_word": "四核1级·低灯启", "hit_charts": qi_charts,
            "lamp_exempt": True, "v17_tier": "P1", "reason": "",
        })

    # 2) 🥇 四核1级·最强 · 底转启（胜率62.5% · 回撤-5.8%）
    if qi_cnt >= 2 and prev_di2 and (3 <= ln <= 4) and vr_11_20 and _hcnt_ok(qi_cnt):
        sc100 = calc_v156_pick_score(s, i, "DI_TO_QI", qi_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "DI_TO_QI", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": qi_cnt, "hit_word": "四核1级·底转启", "hit_charts": qi_charts,
            "lamp_exempt": True, "v17_tier": "P1", "reason": "",
        })

    # 3) 🥈 四核2级·次强 · 正交高频【启】（V26.2 6年实测 +208%~+234.7% · 6/6年正 · 胜率54.8% · 回撤-8.8%）
    o_qi_m = int(s["ortho_qi_mask"][i]) if "ortho_qi_mask" in s else 0
    o_neg_hard = bool(s["ortho_neg_hard_any"][i]) if "ortho_neg_hard_any" in s else False
    # 剔除拖后腿的资+雷(6)，保留主+资(3)/主+雷(5)/三图满血(7)，且要求1~4灯低中位或三图满血 + 轻压ov<=16%
    min_tn_s1b = float(get_pool_rule("S1B").get("min_turn_pct", 2.0))
    if bool(get_pool_rule("S1B").get("enabled", False)) and (o_qi_m in (3, 5, 7)) and (not o_neg_hard) and (min_tn_s1b <= tn_v < 20.0) and ((1 <= ln <= 4) or o_qi_m == 7) and (ov60_v <= 16.0 or o_qi_m in (3, 7)):
        o_charts = [nm for bit, nm in ((1, "主图"), (2, "量资筹"), (4, "强弱雷达")) if (o_qi_m & bit)]
        sc_o = 46.0 + (6.0 if o_qi_m == 7 else (3.0 if o_qi_m == 3 else 0.0))
        sc_o += (6.0 if ov60_v <= 10.0 else (2.0 if ov60_v <= 16.0 else -2.0))
        sc_o += (4.0 if rr_v_now >= 1.8 else (1.0 if rr_v_now >= 1.2 else -2.0))
        sc_o += (3.0 if sup60_v >= 45.0 else (0.0 if sup60_v >= 25.0 else -2.0))
        sc_o += (3.0 if (1 <= ln <= 4 and is_up_l) else 0.0)
        if is_low_val:
            sc_o += 2.0
        # V37.3：普通主板财报亏损仅提醒不扣分排除
        sc_o_65 = int(min(max(round(sc_o), 0), 65))
        cands.append({
            "passed": True, "pool": "ORTHO_QI", "score": sc_o_65, "v156_score": round(min(100.0, sc_o * 1.45), 1),
            "hit_cnt": len(o_charts), "hit_word": "四核2级·正交启", "hit_charts": o_charts,
            "lamp_exempt": True, "v17_tier": "P2", "reason": "",
        })

    # 4) 🥉 四核3级·次次强 · 强突深水（胜率45.9% · 赔率2.17 · 大赚率29.7%）
    if tu_cnt >= 2 and is_up_l and not (pln == 3 and ln == 6) and (not is_toxic_vr) and _hcnt_ok(tu_cnt):
        sc100 = calc_v156_pick_score(s, i, "TU_DEEP", tu_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "TU_DEEP", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": tu_cnt, "hit_word": "四核3级·强突深水", "hit_charts": tu_charts,
            "lamp_exempt": False, "v17_tier": "P3", "reason": "",
        })

    # 5) 🏅 四核4级·补位 · 封神纯启（胜率52.9% · 前3级买完补位）
    if (
        qi_cnt == 3 and (not prev_di2) and (3 <= ln <= 4) and is_up_l
        and (vr5_v < 2.0) and (tn_v <= 5.0) and clean_k and (win_v <= 65.0) and pick_3_active
    ):
        sc100 = calc_v156_pick_score(s, i, "PRIME_QI", qi_cnt, is_loss=is_loss, is_low_val=is_low_val)
        cands.append({
            "passed": True, "pool": "PRIME_QI", "score": _v156_to_tech65(sc100), "v156_score": sc100,
            "hit_cnt": qi_cnt, "hit_word": "四核4级·封神纯启", "hit_charts": qi_charts,
            "lamp_exempt": True, "v17_tier": "P4", "reason": "",
        })

    if not cands:
        if qi_cnt >= 2:
            if ln <= 2 or ln >= 5:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V26.2排毒拦截：{ln}灯启(仅准3~4灯低位起势)"}
            if is_toxic_vr:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V26.2排毒拦截：量比{vr5_v:.2f}x落入2.0~3.2x毒药倍量带"}
        if tu_cnt >= 2:
            if not is_up_l:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V26.2排毒拦截：稳灯突(6年胜率36.2%/PF0.67)"}
            if pln == 3 and ln == 6:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "V26.2排毒拦截：昨3灯↗今6灯突(6年PF仅0.49)"}
            if is_toxic_vr:
                return {"passed": False, "score": 0, "v156_score": 0.0, "reason": f"V26.2排毒拦截：突字量比{vr5_v:.2f}x落入2.0~3.2x毒药倍量带"}
        return {"passed": False, "score": 0, "v156_score": 0.0, "reason": "未命中V26.2四核1~4级战线(低灯/底转启 · 正交高频启 · 强突深水 · 封神纯启)"}

    tier_prio = {"P1": 5, "P2": 4, "P3": 3, "P4": 2, "WEAK": 1}
    cands.sort(key=lambda x: (tier_prio.get(x.get("v17_tier", "WEAK"), 0), x["v156_score"]), reverse=True)
    best = cands[0]
    min_req = POOL_MIN_TECH_SCORE.get(best["pool"], 30)
    if best["score"] < min_req:
        return {
            "passed": False, "score": best["score"], "v156_score": best["v156_score"],
            "reason": f"{best['hit_word']}裸分{best['score']}低于V26.2合格线({min_req}分)",
        }
    best["all_hits"] = cands
    return best


def classify_bar_signal(
    s,
    i,
    pick_flags=(True, True, False, False),
    engine_flags=(True, True, False, False),
    is_loss=False,
    is_low_val=False,
    pe_ttm=0.0,
    pb=0.0,
    market_breadth=None,
    mv=50.0,
):
    use_kw = bool(engine_flags[0]) if len(engine_flags) > 0 else True
    use_dragon = bool(engine_flags[1]) if len(engine_flags) > 1 else False
    has_fatal_risk = _has_common_fatal_risk(s, i)
    r_kw = eval_engine_keyword(s, i, pick_flags, is_loss, is_low_val, market_breadth, mv=mv) if use_kw else {"passed": False, "score": 0, "v156_score": 0.0, "reason": ""}
    r_dragon = eval_engine_dragon(s, i, is_loss, is_low_val, market_breadth, mv=mv) if use_dragon else {"passed": False, "score": 0, "reason": ""}
    if r_dragon.get("passed"):
        r_dragon["v156_score"] = calc_v156_pick_score(s, i, "DRAGON", r_dragon.get("hit_cnt", 2), is_loss=is_loss, is_low_val=is_low_val)
    passed_list = []
    engine_scores = {}
    if r_kw.get("passed"):
        for h in (r_kw.get("all_hits") or [r_kw]):
            if h["pool"] not in engine_scores or h["score"] > engine_scores[h["pool"]]:
                engine_scores[h["pool"]] = h["score"]
        passed_list.append(r_kw)
    if r_dragon.get("passed"):
        engine_scores["DRAGON"] = r_dragon["score"]
        passed_list.append(r_dragon)
    matched_engines = list(engine_scores.keys())
    safety_grade = calc_safety_grade(s, i, is_loss=is_loss, is_low_val=is_low_val)
    if passed_list:
        passed_list.sort(
            key=lambda x: (
                2 if x["pool"] in V23_CORE_POOLS else (1 if x["pool"] == "KW_RES" else 0),
                x.get("v156_score", 0.0),
                x["score"],
            ),
            reverse=True,
        )
        best = passed_list[0]
        pool = best["pool"]
        return {
            "pool": pool, "matched_engines": matched_engines, "engine_scores": engine_scores,
            "hit_cnt": best["hit_cnt"], "hit_word": best["hit_word"], "hit_charts": best["hit_charts"],
            "lamp_exempt": bool(best.get("lamp_exempt", False)),
            "is_quasi_dragon": bool(best.get("is_quasi_dragon", False)),
            "has_fatal_risk": has_fatal_risk, "blocked_reason": "",
            "focus_score": best["score"], "v156_score": float(best.get("v156_score", 0.0)),
            "safety_grade": safety_grade, "min_tech_score": POOL_MIN_TECH_SCORE.get(pool, 48),
            "min_total_score": POOL_MIN_TOTAL_SCORE.get(pool, 56),
            "v17_tier": best.get("v17_tier", POOL_TO_TIER.get(pool, "WEAK")),
        }
    reasons = [r["reason"] for r in (r_kw, r_dragon) if r.get("reason")]
    return {
        "pool": None, "matched_engines": [], "engine_scores": {}, "hit_cnt": 0, "hit_word": "",
        "hit_charts": [], "lamp_exempt": False, "is_quasi_dragon": False, "has_fatal_risk": has_fatal_risk,
        "blocked_reason": reasons[0] if reasons else "未通过V23.0四大精锐门槛",
        "focus_score": max(r_dragon["score"], r_kw["score"]),
        "v156_score": float(r_kw.get("v156_score", 0.0)),
        "safety_grade": safety_grade, "min_tech_score": 0, "min_total_score": 0,
        "v17_tier": "NONE",
    }


def calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=False, hit_word=""):
    """V23.0 一词一策四色买卖区间（启/攻走 -1.0%~+1.0% 动态买带；强突走 -3.5%~-1.0% 深水带）"""
    c_v = _sf(s["C"][i], 1.0)
    bbi_v = _sf(s["bbi"][i], c_v)
    t_def = _sf(s["today_def_final"][i] if is_live_intraday else s["tom_def"][i], bbi_v)
    is_tu_deep = pool in ("TU_DEEP", "TU_6L")

    # V27.5 485万根6年满血实测终审参数：
    # S1A 四核精锐(LOW_QI/DI_TO_QI/TU_DEEP/PRIME_QI)：09:25 开 -3.5%~+1.0% 直接开盘买(6年+104.4%/卡玛1.36)，+1.0~+1.5%挂-1.2%，>+1.5%弃；
    # S1B 正交启(ORTHO_QI)：严禁开盘直买(直买亏-52%)！开-3.5~-0.8%直买，否则必挂-1.2%低吸，>+1.5%弃；
    # 卖法统一升级：4日撑压闭环(-3.0%硬损 / +3.0%抬保本 / 触压或+6.0%高抛；S1A保守派可选隔夜落袋回撤仅-6.6%)！
    r_s1a = get_pool_rule("S1A")
    r_s1b = get_pool_rule("S1B")
    is_s1a_elite = pool in tuple(r_s1a.get("pool_types") or ("LOW_QI", "DI_TO_QI", "TU_DEEP", "TU_6L", "PRIME_QI"))
    rcfg = r_s1a if is_s1a_elite else r_s1b
    buy_lo = round(c_v * _pct_to_ratio(rcfg["buy_floor_pct"]), 2)
    dip_px = round(c_v * _pct_to_ratio(rcfg["limit_buy_pct"]), 2)
    dip_deep_px = round(c_v * _pct_to_ratio(rcfg["direct_buy_hi_pct"]), 2)
    buy_hi = dip_deep_px
    stop_line = round(max(dip_px * _pct_to_ratio(rcfg["stop_pct"]), 0.01), 2)
    split_px = round(dip_px * _pct_to_ratio(rcfg["be_arm_pct"]), 2)
    tp_px = round(dip_px * _pct_to_ratio(rcfg["tp_cap_pct"]), 2)
    if is_s1a_elite:
        buy_timing = (
            f"V28.3精锐直买：严禁T0追尾盘！次日09:25开在{buy_lo:.2f}~{buy_hi:.2f}({rcfg['buy_floor_pct']:+.1f}%~{rcfg['direct_buy_hi_pct']:+.1f}%)直接买进不踏空"
            f"；超{rcfg['chase_ban_pct']:+.1f}%或破{buy_lo:.2f}直接弃"
        )
        sell_timing = (
            f"V29.0精锐卖法：默认{rcfg['max_hold_days']}日快刀+4.5%(硬损{rcfg['stop_pct']:.1f}%={stop_line:.2f} / 冲+{rcfg.get('quick_tp_pct', 4.5):.1f}%快刀落袋 / 涨停或大阳>=5%切顺5日线骑龙)"
        )
    else:
        buy_timing = (
            f"V28.3正交低吸：严禁开盘直买！次日09:25开{buy_lo:.2f}~{dip_deep_px:.2f}({rcfg['buy_floor_pct']:+.1f}%~{rcfg['direct_buy_hi_pct']:+.1f}%)直买，"
            f"平/高开必挂{dip_px:.2f}({rcfg['limit_buy_pct']:.1f}%)等吸；相对上证<{rcfg.get('rel_sh_min_pct', -2.0):.1f}%孤狼独跌或高开>{rcfg['chase_ban_pct']:+.1f}%直接弃"
        )
        sell_timing = (
            f"V29.0正交卖法：{rcfg['max_hold_days']}日+4.5%快刀或卖半回撤3%(硬损{rcfg['stop_pct']:.1f}%={stop_line:.2f} / 满{rcfg['max_hold_days']}日清)"
        )

    be_px = round(dip_px * 1.002, 2)
    lock5_px = round(dip_px * 1.045, 2)
    raw_hard_res = s["hard_res"][i] if "hard_res" in s else np.nan
    hard_res_val = clean_num(raw_hard_res, 2) if (not np.isnan(raw_hard_res)) else None
    res_is_hard = bool(s["res_is_hard"][i]) if "res_is_hard" in s else False
    hard_dist_pct = clean_num(s["hard_dist_pct"][i], 2) if "hard_dist_pct" in s else 99.0

    return {
        "dip_px": dip_px, "dip20_px": dip_deep_px, "dip_deep_px": dip_deep_px, "stop_line": stop_line,
        "buy_lo": buy_lo, "buy_hi": buy_hi,
        "split30_px": split_px, "split25_px": split_px, "tp70_px": tp_px,
        "be_px": be_px, "lock5_px": lock5_px,
        "sell_lo": split_px, "sell_hi": tp_px, "bo_lo": None, "bo_hi": None,
        "hard_res": hard_res_val, "res_is_hard": res_is_hard, "hard_dist_pct": hard_dist_pct,
        "zone_squeezed": bool(res_is_hard and hard_dist_pct is not None and hard_dist_pct < HARD_RES_WARN_PCT),
        "buy_timing": buy_timing,
        "sell_timing": sell_timing,
    }


def _build_why_and_risk(s, i, pool, zones, is_loss, is_quasi_dragon, tom_res_name, hit_word=""):
    bs = _sf(s["bot_support"][i], 0.0)
    scr_v = _sf(s["scr"][i], 0.0)
    p250 = _sf(s["pos_250"][i], 50.0)
    db = _sf(s["down_beta20"][i], 1.0)
    vr5_v = _sf(s["vr5"][i], 1.5)
    ln = int(s["lights"][i])
    b_lo, b_hi, stop_v = zones["buy_lo"], zones["buy_hi"], zones["stop_line"]
    if pool == "PRIME_QI":
        why = f"[V25.2 S+封神纯启·头号重仓标] 3图满血纯启 + {ln}灯升灯 + 温和量{vr5_v:.1f}x + 低换锁筹光头阳，6年全主板胜率93.8%/PF 12.25(q=0.000)"
        risk = f"须G3暖盘+买日≠周五+老王验资过关！次日动态买带{b_lo:.2f}~{b_hi:.2f}优先重仓，破{stop_v:.2f}一秒不留"
    elif pool == "LOW_QI":
        why = f"[V25.2 S级·排毒低灯启] {ln}灯低位拐点+温和量{vr5_v:.1f}x+筹峰{scr_v:.1f}(已剔倍量/打架/高获利)，6年胜率76.8%/PF 4.94"
        risk = f"次日落入动态买带{b_lo:.2f}~{b_hi:.2f}介入，超+1%绝不追；冲+3.5%卖半余半顺5日线，破{stop_v:.2f}秒走"
    elif pool == "DI_TO_QI":
        why = f"[V25.2 S级·排毒底→启] 近5日多图[底]接力[启]({ln}灯/量比{vr5_v:.1f}x/筹峰{scr_v:.1f})，须老王验资通过"
        risk = f"次日动态买带{b_lo:.2f}~{b_hi:.2f}低吸；走坏破{stop_v:.2f}/破5日线一秒不留，走好+3.5%卖半顺5日线一直拿"
    elif pool == "GONG_6L":
        why = f"[V25.2 A级·真龙6灯攻] 6灯全亮升灯强势主升(量比{vr5_v:.1f}x/筹峰{scr_v:.1f})，6年配M3阶梯均+3.03%/PF 4.93"
        risk = f"次日动态买带{b_lo:.2f}~{b_hi:.2f}回踩均价吸；走M3全仓阶梯(+3.5%保本/+7%锁+4.5%/+12%回撤5%)，破{stop_v:.2f}秒砍"
    elif pool in ("TU_DEEP", "TU_6L"):
        why = f"[V25.2 B级·强突深水狙击] 2~3图升灯真突破(已避2~3.2x倍量坑)，6年次日深水低吸胜率70.6%/PF 6.06"
        risk = f"红盘/平盘绝对禁追！只接次日深水回踩{b_lo:.2f}~{b_hi:.2f}，走M2(+5.0%卖半顺5日线)，破{stop_v:.2f}秒走"
    else:
        why = f"手动自选/持仓体检：250日分位{p250:.0f}%、下行Beta={db:.2f}、底峰{bs:.0f}%"
        risk = f"当前未触发V23.0四大精锐开仓信号，空仓管住手；持仓死守硬止损({stop_v:.2f})与破5日线/红牌死命令"
    return why, risk


def calc_sys1_chip_score_adj(ov_2_12_pct=None, rr_space=None, sup_0_10_pct=None, is_zt=False):
    """
    V25.5 四核波段「筹码三因子阶梯加减分」（与前端 calcSys1ChipAdjJs 1:1 同源）：
    1) 上方+2%~+12%套牢压顶(ov_2_12_pct)：<=10% 加+4分；16~24.9% 扣-6分；>=25% 扣-18分并硬封顶<=74(降绿档)
    2) 真实盈亏空间比(rr_space)：>=1.8 加+2分；非涨停且 <0.9 扣-6分
    3) 脚下-10%~0%筹码承接(sup_0_10_pct)：>=50% 加+2分；<25% 扣-4分
    """
    delta = 0
    cap_override = None
    # V27.5 485万根实证修复：总顶压>=25%在四核属误杀(S1A均盈+1.13%/S1B+0.28%)，已解除-18扣分与74硬封顶，仅保留轻压温和加分
    if ov_2_12_pct is not None:
        ov = float(ov_2_12_pct)
        if ov <= 10.0:
            delta += 4
        elif ov <= 16.0:
            delta += 2
    if rr_space is not None:
        rr = float(rr_space)
        if rr >= 1.8:
            delta += 2
        elif (not is_zt) and rr < 0.9:
            delta -= 6
    if sup_0_10_pct is not None:
        sup = float(sup_0_10_pct)
        if sup >= 50.0:
            delta += 2
        elif sup < 25.0:
            delta -= 4
    if cap_override is None:
        delta = max(-14, min(6, delta))
    return int(delta), cap_override


def apply_sys1_chip_adjustment(score_val, pool_type="KW_RES", deep_audit=None, is_zt=False, has_lw=True):
    """将 V25.5 筹码三因子阶梯修正应用到四核波段得分（安全遵守验前<=65 / 验后<=100 / 重压<=74 封顶）"""
    pt = str(pool_type or "DIAG")
    is_core = pt in V23_CORE_POOLS or pt == "TU_6L"
    if (not is_core) or (not isinstance(deep_audit, dict)):
        return int(score_val)
    delta, cap_ov = calc_sys1_chip_score_adj(
        ov_2_12_pct=deep_audit.get("ov_2_12_pct"),
        rr_space=deep_audit.get("rr_space"),
        sup_0_10_pct=deep_audit.get("sup_0_10_pct"),
        is_zt=bool(is_zt),
    )
    cap_max = 100 if has_lw else 65
    if cap_ov is not None:
        cap_max = min(cap_max, cap_ov if has_lw else min(cap_ov, 52))
    return int(min(max(round(float(score_val) + delta), 0), cap_max))


def calc_final_rank_score(focus_score, lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type="KW_RES", ov_2_12_pct=None, rr_space=None, sup_0_10_pct=None, is_zt=False):
    """
    V23.0 四核波段「三档硬隔离」100分制计分（未验老王仅返验前底分 0~65，验完解锁 100 分）：
    - 第1档(V23四核主战 PRIME_QI/LOW_QI/DI_TO_QI/GONG_6L/TU_DEEP)：技术底座36~65 + 老王-25~+35 = 最高100分
    - 第2档(观察/蓄势池 KW_RES/BOX_BREAK/DRAGON/COIL_PREP)：硬封顶 <= 65分
    - 第3档(无四核信号的自选体检 DIAG)：技术体检底座 <= 45 + 老王最多+14，总分硬封顶 <= 59分
    """
    pt = str(pool_type or "DIAG")
    is_core = pt in V23_CORE_POOLS or pt == "TU_6L"
    is_obs = pt in ("KW_RES", "BOX_BREAK", "GAP_BREAK", "DRAGON", "COIL_PREP")
    raw_base = float(focus_score or 0.0)
    if is_core:
        base = min(max(raw_base, 0.0), 65.0)
        cap_max = 100
    elif is_obs:
        base = min(max(raw_base, 0.0), 54.0)
        cap_max = 65
    else:
        base = min(max(raw_base, 0.0), 45.0)
        cap_max = 59

    if lw_mp_wan is None and lw_ap_wan is None:
        pre_sc = int(min(max(round(base), 0), cap_max))
        if is_core and any(x is not None for x in (ov_2_12_pct, rr_space, sup_0_10_pct)):
            dlt, cov = calc_sys1_chip_score_adj(ov_2_12_pct, rr_space, sup_0_10_pct, is_zt=is_zt)
            pre_cap = min(65, 52 if cov is not None else 65)
            pre_sc = int(min(max(pre_sc + dlt, 0), pre_cap))
        return pre_sc

    mp = float(lw_mp_wan or 0.0)
    ap = float(lw_ap_wan or 0.0)
    tot = mp + ap
    has_amt = (raw_amt_wan is not None and float(raw_amt_wan) > 0)
    amt = max(float(raw_amt_wan or 0.0), 1.0)
    ap_pct = (ap / amt * 100.0) if has_amt else 0.0
    tot_pct = (tot / amt * 100.0) if has_amt else 0.0
    lw_score = 0.0

    mp_pct = (mp / amt * 100.0) if has_amt else 0.0
    div_pct = (ap_pct - mp_pct) if has_amt else 0.0
    is_trap_sci = bool(has_amt and mp_pct >= 3.5 and ap_pct <= -3.0 and div_pct <= -6.5)

    if is_core or pt in ("BOX_BREAK", "GAP_BREAK"):
        # V25.2 老王占成交额百分比定量标准：告别绝对金额一刀切，正常洗盘轻扣分不误杀！
        if is_trap_sci:
            lw_score = -25.0
        elif (has_amt and (tot_pct <= -3.0 or ap_pct <= -3.5)) or ((not has_amt) and tot <= -1200.0):
            lw_score = -22.0
        elif (has_amt and (ap_pct >= 2.0 or tot_pct >= 2.0)) or ((not has_amt) and ap >= 300.0):
            lw_score = 22.0 + (min(max(tot_pct, ap_pct) * 2.6, 13.0) if has_amt else min(max(tot, ap) / 200.0, 13.0))
        elif (has_amt and (ap_pct >= 0.3 or tot_pct >= 0.0)) or ((not has_amt) and (ap > 0 or tot >= 0)):
            lw_score = 14.0 + (min(max(ap_pct, tot_pct, 0.0) * 2.4, 12.0) if has_amt else min(max(ap, tot, 0.0) / 220.0, 12.0))
        else:
            # 正常洗盘分歧带（未破 -3.0% 异常红线）：给 +6 分保底（对应超短/诊股黄灯+8），不把过关好形态误打入备选！
            lw_score = 6.0
    elif pt == "COIL_PREP":
        if mp > 0 and ap > 0:
            lw_score = 11.0
        elif ap > 0 and mp <= 0:
            lw_score = 8.0 if tot >= 0 else 2.0
        elif (mp > 0 and ap < 0) or (mp < 0 and ap < 0):
            lw_score = -18.0
        else:
            lw_score = -8.0 if tot < 0 else 0.0
    elif pt == "DRAGON":
        if mp > 0 and ap < 0:
            lw_score = -25.0
        elif mp > 0 and ap > 0:
            lw_score = (12.0 + (min(tot_pct * 2.0, 8.0) if has_amt else min(tot / 250.0, 8.0))) if (not has_amt or tot_pct >= 1.2) else 4.0
        elif ap > 0 and mp <= 0:
            lw_score = (10.0 + (min(ap_pct * 1.8, 7.0) if has_amt else min(ap / 250.0, 7.0))) if ((tot >= 0 or ap >= abs(mp) * 0.70) and (not has_amt or ap_pct >= 1.2)) else -12.0
        else:
            lw_score = -20.0
    else:
        if mp > 0 and ap < 0:
            lw_score = -18.0
        elif mp > 0 and ap > 0:
            lw_score = min(tot_pct * 3.0, 5.0) if (has_amt and tot_pct < 1.2) else (8.0 + (min(tot_pct * 1.5, 6.0) if has_amt else min(tot / 300.0, 6.0)))
        elif ap > 0 and mp <= 0:
            if has_amt and ap_pct < 1.2:
                lw_score = min(ap_pct * 2.5, 4.0)
            elif tot >= 0:
                lw_score = 7.0 + (min(ap_pct * 1.5, 5.0) if has_amt else min(ap / 300.0, 5.0))
            elif ap >= abs(mp) * 0.65:
                lw_score = min(3.0 + (ap_pct * 0.8 if has_amt else ap / 500.0), 6.0)
            else:
                lw_score = -10.0
        else:
            lw_score = -18.0

    final_sc = int(min(max(round(base + lw_score), 0), cap_max))
    # V25.5 四核波段筹码三因子阶梯加减分（低压顶+4 / 宽盈亏+2 / 厚底撑+2 / 中压-6 / 窄盈亏-6 / 薄底撑-4 / 重压>=25%扣18封顶<=74）
    if is_core and any(x is not None for x in (ov_2_12_pct, rr_space, sup_0_10_pct)):
        dlt, cov = calc_sys1_chip_score_adj(ov_2_12_pct, rr_space, sup_0_10_pct, is_zt=is_zt)
        eff_cap = min(cap_max, cov) if cov is not None else cap_max
        final_sc = int(min(max(final_sc + dlt, 0), eff_cap))
    return final_sc


def analyze_stock_v98(
    q,
    idx_map,
    stock_to_hy,
    is_live_intraday,
    from_open,
    force_detail=False,
    pick_flags=None,
    market_breadth=None,
    engine_flags=None,
    return_series=False,
    df_override=None,
    has_real_amount_override=None,
    series_override=None,
    chip_state_override=None,
):
    """V23.0 单股全量分析入口（支持共享K线零重复拉取，同步输出 V23.0 数理基因牌 gene_card）"""
    if pick_flags is None:
        pick_flags = (env_flag("PICK_3_ACTIVE", True), env_flag("PICK_2_ACTIVE", True), False, False)
    if engine_flags is None:
        engine_flags = (env_flag("USE_KEYWORD", True), env_flag("USE_DRAGON", False), False, False)

    if df_override is not None:
        df = df_override.copy()
        data_src = "共享K线(双系统零重复拉取)"
        has_real_amount = bool(has_real_amount_override)
    else:
        df, data_src, has_real_amount = fetch_daily_kline(q["symbol"], days=280, qfq=True)
        if df.empty:
            return (None, None) if return_series else None
        qd = q.get("date")
        if qd:
            live_row = {
                "date": qd, "open": q["open"], "high": q["high"], "low": q["low"],
                "close": q["close"], "vol": q["vol"], "amount": q["amount"],
                "turn_hist": q["turnover"] if q.get("turnover", 0) > 0 else np.nan,
            }
            if df["date"].iloc[-1] == qd:
                for k, v in live_row.items():
                    df.iloc[-1, df.columns.get_loc(k)] = v
            elif qd > df["date"].iloc[-1]:
                df = pd.concat([df, pd.DataFrame([live_row])], ignore_index=True)

    if len(df) < 60:
        return (None, None) if return_series else None

    nm = str(q.get("name", "")).upper()
    code_s = str(q.get("code", "")).strip()
    is_valid_mb = (
        (code_s.startswith("60") or code_s.startswith("00"))
        and ("ST" not in nm) and (not nm.startswith("S")) and ("退" not in nm)
    )
    if chip_state_override is not None:
        _TLS.last_chip_state = chip_state_override
    if isinstance(series_override, dict) and series_override.get("n") == len(df) and is_valid_mb:
        s = series_override
    else:
        peer_name, peer_close_map = get_peer_benchmark(q.get("float_mv", 50.0))
        s = compute_v10_series(
            df=df, idx_map=idx_map, peer_close_map=peer_close_map, peer_name=peer_name,
            capital=q.get("capital", 1.0), is_valid_mb=is_valid_mb, is_live_intraday=is_live_intraday,
            from_open=from_open, has_real_amount=has_real_amount, chip_lookback=300,
        )
    n = s["n"]
    i = n - 1
    is_loss = bool(q.get("is_loss", False))
    is_low_val = bool(q.get("is_low_val", False))
    cls = classify_bar_signal(
        s, i, pick_flags=pick_flags, engine_flags=engine_flags,
        is_loss=is_loss, is_low_val=is_low_val, market_breadth=market_breadth,
        mv=float(q.get("float_mv") or 50.0),
    )
    pool = cls["pool"]
    if (pool is None) and (not force_detail):
        return (None, s) if return_series else None
    if pool is None:
        pool = "DIAG"

    time_phase = get_time_phase(is_live_intraday, from_open)
    ln = int(s["lights"][i])
    mr_val = _sf(s["tom_res"][i])
    cu_val = _sf(s["chip_up"][i], -1.0)
    gp_val = _sf(s["gap_res"][i], -1.0)
    if s["m_real_res"][i] >= 900000.0:
        tom_res_name = "短压"
    elif gp_val > 0 and abs(mr_val - gp_val) < 0.003:
        tom_res_name = "跳空缺口"
    elif cu_val > 0 and abs(mr_val - cu_val) < 0.003:
        tom_res_name = "筹码主峰"
    elif abs(mr_val - _sf(s["m120"][i], -1.0)) < 0.003 or abs(mr_val - _sf(s["m250"][i], -1.0)) < 0.003:
        tom_res_name = "半年年线"
    elif abs(mr_val - _sf(s["h60"][i], -1.0)) < 0.003 or abs(mr_val - _sf(s["h120"][i], -1.0)) < 0.003:
        tom_res_name = "阶段前高"
    elif abs(mr_val - _sf(s["ma60"][i], -1.0)) < 0.003:
        tom_res_name = "六十日线"
    elif abs(mr_val - _sf(s["cost60"][i], -1.0)) < 0.003:
        tom_res_name = "六十日成本"
    else:
        tom_res_name = "二十日前高" if abs(mr_val - _sf(s["h20"][i], -1.0)) < 0.003 else "短压"

    gene_card = build_v23_gene_card(s, i, pool, hit_cnt=cls["hit_cnt"], is_loss=is_loss)
    zones = calc_four_color_zones(s, i, pool, tom_res_name, is_live_intraday, is_quasi_dragon=cls["is_quasi_dragon"], hit_word=cls.get("hit_word", ""))
    why_pick, core_risk = _build_why_and_risk(s, i, pool, zones, is_loss, cls["is_quasi_dragon"], tom_res_name, hit_word=cls.get("hit_word", ""))
    bad_red_tags, bad_yellow_tags = calc_bad_tags(s, i)
    bad_red_reasons = calc_bad_reasons(s, i)
    def_code = (
        1 if s["brk"][i] else 2 if s["nuke"][i] else 3 if s["bad_bomb"][i] else 4 if s["ho_brk"][i] else
        5 if s["fake_bo"][i] else 6 if s["mine_core"][i] else 7 if s["stag3"][i] else 8 if s["bleed"][i] else
        9 if s["good_bomb"][i] else 38 if pool == "DRAGON" else 10 if s["zt"][i] else 11 if s["touch_sell"][i] else
        13 if (s["rs_che_raw"][i] and not s["rs_xi"][i]) else 14 if (s["alert_raw"][i] and not s["rs_tu"][i]) else 0
    )
    status_code = 0 if not s["normal_mb"][i] else (def_code if def_code > 0 else (33 if s["rs_tu"][i] else (22 if s["rs_gong"][i] else (23 if s["rs_tui"][i] else (25 if s["rs_xi"][i] else (30 if s["vcp_dot"][i] else 31))))))
    C_i, vwap_i = _sf(s["C"][i]), _sf(s["vwap"][i])
    bs_i = _sf(s["bot_support"][i], 30.0)
    c1_risk = bool(cls["has_fatal_risk"] and (not s["zt"][i]) and (pool == "DIAG"))

    if pool == "PRIME_QI":
        c1_cmd = "指令：特级封神纯启（三图满血低灯升灯）"
    elif pool == "LOW_QI":
        c1_cmd = "指令：优级排毒低灯启（低位拐点启动）"
    elif pool == "DI_TO_QI":
        c1_cmd = "指令：优级排毒底转启（底部接力启动）"
    elif pool == "GONG_6L":
        c1_cmd = "指令：强攻六灯升灯（强势主升接力）"
    elif pool in ("TU_DEEP", "TU_6L"):
        c1_cmd = "指令：强突深水狙击（忌追高只接深回踩）"
    elif s["zt"][i]:
        c1_cmd = "指令：涨停（持仓格局守均价，空仓绝不追高）"
    elif c1_risk:
        c1_cmd = "指令：避险排雷（触发风控红线）"
    elif C_i >= s["bbi"][i]:
        c1_cmd = "指令：生命线上（按专属买卖轨道执行）"
    else:
        c1_cmd = "指令：弱势观望（生命线下方管住手）"

    z_state = (
        "红柱加速流入｜" if (s["zj_flow"][i] >= 0 and s["zj_flow"][i] >= s["zj_flow"][i - 1]) else (
            "黄柱流入减速｜" if s["zj_flow"][i] >= 0 else (
                "青柱水下回升｜" if s["zj_flow"][i] > s["zj_flow"][i - 1] else "蓝柱持续流出｜"
            )
        )
    )
    s_state = "底峰厚锁仓" if (s["scr"][i] <= 18 and bs_i >= 45) else ("筹码高度锁仓" if s["scr"][i] <= 15 else ("筹码较集中" if s["scr"][i] <= 24 else "筹码较分散"))
    c2_top = f"{z_state}{s_state}｜成本比{s['cost_ratio'][i]:.2f}"
    if s["zj_po"][i]:
        c2_bot = "日线估算资金：破（有效放量破零轴转空，终审以老王为准）"
    elif s["zj_luo"][i]:
        c2_bot = "日线估算资金：落（高位放量派发背离，终审以老王为准）"
    elif s["zj_che"][i]:
        c2_bot = "日线估算资金：撤（资金断流撤退，终审以老王为准）"
    elif pool in V23_CORE_POOLS:
        c2_bot = "日线估算资金：多头共振，须老王明暗盘终审确认"
    else:
        c2_bot = "日线估算资金：平稳或弱势区，一切资金终审以老王为准"

    l3_txt = "三量能亮" if s["l3"][i] else ("三量能缩" if s["vol_shrink"][i] else ("三量能热" if s["vol_hot"][i] else "三量能冷"))
    c3_top = (
        f"{'一大势亮' if s['l1'][i] else '一大势灭'} {'二多空亮' if s['l2'][i] else '二多空灭'} {l3_txt} "
        f"{'四承接亮' if s['l4'][i] else '四承接灭'} {'五动能亮' if s['l5'][i] else '五动能灭'} {'六拐点亮' if s['l6'][i] else '六拐点灭'}"
    )
    c3_bot = f"{gene_card['light_trans_cn']}｜{'低位起势黄金区' if 3 <= ln <= 4 else ('六灯升灯攻突区' if ln == 6 else '防高位或弱势区')}"
    c4_top_txt = f"专属买区 {zones['buy_lo']:.2f}~{zones['buy_hi']:.2f}｜硬损 {zones['stop_line']:.2f}｜目标 {zones['sell_lo']:.2f}/{zones['sell_hi']:.2f}({tom_res_name})"
    c4_bot_txt = f"买：{zones['buy_timing']} ｜ 卖：{zones['sell_timing']}"

    w = min(75, n)
    st = n - w
    c1_marks, c2_marks, c4_pos_bars, c4_neg_bars, c2_bars = [], [], [], [], []
    l_rows = [[] for _ in range(6)]
    O, H, L, C = s["O"], s["H"], s["L"], s["C"]
    _red_col_map = {"炸": "#ef4444", "雷": "#f97316", "落": "#ff4dff", "破": "#00d966", "压": "#60a5fa", "撤": "#22c55e"}
    for k in range(st, n):
        idx_k = k - st
        # V28.1 表图 100% 同步 + 同柱同侧多字合并防叠死（四核选股器触发的 qi_res_cnt>=2 / ortho_qi_mask / tu_cnt>=2 全部实时回显到对应K线！）
        low_lbls, low_col = [], "#facc15"
        _qi_hit_k = bool(
            s["o1_qi"][k]
            or int(s["ortho_qi_mask"][k]) in (3, 5, 6, 7)
            or int(s["qi_res_cnt"][k]) >= 2
            or (k == n - 1 and pool in ("LOW_QI", "DI_TO_QI", "ORTHO_QI", "PRIME_QI"))
        )
        _tu_cnt_k = int(bool(s["m_tu"][k])) + int(bool(s["zj_tu"][k])) + int(bool(s["rs_tu"][k]))
        _tu_hit_k = bool(
            s["o1_tu"][k]
            or _tu_cnt_k >= 2
            or (k == n - 1 and pool in ("TU_DEEP", "TU_6L"))
        )
        _di_hit_k = bool(s["o1_di"][k] or (bool(s["o2_di"][k]) and bool(s["o4_di"][k])) or int(s["di_res_cnt"][k]) >= 2)
        for flag, lbl, col in [
            (_qi_hit_k, "启", "#facc15"),
            (_tu_hit_k, "突", "#38bdf8"),
            (s["o1_gong"][k], "攻", "#ff3b30"),
            (s["o1_tui"][k], "推", "#00e5ff"),
            (s["o1_xi"][k], "吸", "#4ade80"),
            (_di_hit_k, "底", "#94a3b8"),
        ]:
            if flag and lbl not in low_lbls:
                if not low_lbls:
                    low_col = col
                low_lbls.append(lbl)
        if low_lbls:
            c1_marks.append([idx_k, clean_num(L[k] * 0.988), "·".join(low_lbls[:2]), low_col, "low"])

        high_lbls, high_col = [], "#ef4444"
        rt_k, _ = calc_bad_tags(s, k)
        for lbl in rt_k:
            if lbl not in high_lbls:
                if not high_lbls:
                    high_col = _red_col_map.get(lbl, "#ef4444")
                high_lbls.append(lbl)
        _shk_k = bool(_sf(s["vr5"][k], 1.0) < 0.95 and _sf(s["pct"][k], 0.0) > -4.5)
        for flag, lbl, col in [
            (s["o1_zha"][k], "炸", "#ef4444"),
            (s["o1_lei"][k], "雷", "#f97316"),
            (s["o1_luo"][k] and (not _shk_k), "落", "#ff4dff"),
            (s["o1_po"][k] and (not _shk_k) and _sf(s["vr5"][k], 1.0) >= 1.15, "破", "#00d966"),
            (s["o1_ya"][k] and (not _shk_k), "压", "#60a5fa"),
            (s["o1_che"][k] and (not _shk_k), "撤", "#22c55e"),
        ]:
            if flag and lbl not in high_lbls:
                if not high_lbls:
                    high_col = col
                high_lbls.append(lbl)
        if high_lbls:
            c1_marks.append([idx_k, clean_num(H[k] * 1.012), "·".join(high_lbls[:3]), high_col, "high"])

        zf = _sf(s["zj_flow"][k])
        zf_p = _sf(s["zj_flow"][k - 1]) if k > 0 else zf
        zcol = "#ff3b30" if (zf >= 0 and zf >= zf_p) else ("#ffd60a" if zf >= 0 else ("#00e5ff" if zf > zf_p else "#2f7cff"))
        c2_bars.append({"value": clean_num(zf, 1), "itemStyle": {"color": zcol}})
        c2_up, c2_up_col, c2_dn, c2_dn_col = [], "#facc15", [], "#ef4444"
        for flag, lbl, col, side in [
            (s["o2_qi"][k], "启", "#facc15", 1),
            (s["o2_tu"][k], "突", "#38bdf8", 1),
            (s["o2_gong"][k], "攻", "#ff3b30", 1),
            (s["o2_tui"][k], "推", "#00e5ff", 1),
            (s["o2_xi"][k], "吸", "#4ade80", 1),
            (s["o2_di"][k], "底", "#94a3b8", -1),
            (s["o2_zha"][k], "炸", "#ef4444", -1),
            (s["o2_lei"][k], "雷", "#f97316", -1),
            (s["o2_luo"][k], "落", "#ff4dff", 1),
            (s["o2_po"][k], "破", "#00d966", -1),
            (s["o2_ya"][k], "压", "#60a5fa", 1),
            (s["o2_che"][k], "撤", "#22c55e", -1),
        ]:
            if flag:
                if side > 0 and lbl not in c2_up:
                    if not c2_up:
                        c2_up_col = col
                    c2_up.append(lbl)
                elif side < 0 and lbl not in c2_dn:
                    if not c2_dn:
                        c2_dn_col = col
                    c2_dn.append(lbl)
        if c2_up:
            c2_marks.append([idx_k, clean_num(max(zf, 0) + 6, 1), "·".join(c2_up[:2]), c2_up_col])
        if c2_dn:
            c2_marks.append([idx_k, clean_num(min(zf, 0) - 6, 1), "·".join(c2_dn[:2]), c2_dn_col])
        l3c = "#ff3b30" if s["l3"][k] else ("#00e5ff" if s["vol_shrink"][k] else ("#ffd60a" if s["vol_hot"][k] else "#555555"))
        row_cols = [
            "#ff3b30" if s["l1"][k] else "#00a844",
            "#ff3b30" if s["l2"][k] else "#00a844",
            l3c,
            "#ff3b30" if s["l4"][k] else "#00a844",
            "#ff3b30" if s["l5"][k] else "#00a844",
            "#ff3b30" if s["l6"][k] else "#00a844",
        ]
        for r_i in range(6):
            l_rows[r_i].append(row_cols[r_i])
        p_val, p_lbl, p_col = 0, "", "#444"
        if s["o4_qi"][k]:
            p_val, p_lbl, p_col = 5.0, "启", "#facc15"
        elif s["o4_tu"][k]:
            p_val, p_lbl, p_col = 4.6, "突", "#38bdf8"
        elif s["o4_gong"][k]:
            p_val, p_lbl, p_col = 5.2, "攻", "#ff453a"
        elif s["o4_tui"][k]:
            p_val, p_lbl, p_col = 4.0, "推", "#00e5ff"
        elif s["o4_xi"][k]:
            p_val, p_lbl, p_col = 3.5, "吸", "#4ade80"
        elif s["o4_di"][k]:
            p_val, p_lbl, p_col = 2.6, "底", "#94a3b8"
        c4_pos_bars.append({"value": p_val, "lbl": p_lbl, "itemStyle": {"color": p_col}})
        n_val, n_lbl, n_col = 0, "", "#444"
        if s["o4_zha"][k]:
            n_val, n_lbl, n_col = -5.2, "炸", "#ef4444"
        elif s["o4_lei"][k]:
            n_val, n_lbl, n_col = -4.6, "雷", "#f97316"
        elif s["o4_po"][k]:
            n_val, n_lbl, n_col = -4.2, "破", "#00d966"
        elif s["o4_luo"][k]:
            n_val, n_lbl, n_col = -3.6, "落", "#ff4dff"
        elif s["o4_ya"][k]:
            n_val, n_lbl, n_col = -3.0, "压", "#60a5fa"
        elif s["o4_che"][k]:
            n_val, n_lbl, n_col = -2.4, "撤", "#22c55e"
        c4_neg_bars.append({"value": n_val, "lbl": n_lbl, "itemStyle": {"color": n_col}})

    chart_data = {
        "dates": [d[5:] for d in s["dates"][st:]],
        "ohlc": [[clean_num(O[k]), clean_num(C[k]), clean_num(L[k]), clean_num(H[k])] for k in range(st, n)],
        "ma5": [clean_num(x) for x in s["ma5"][st:]],
        "bbi": [clean_num(x) for x in s["bbi"][st:]],
        "life": [clean_num(s["base_def"][k]) if C[k] >= s["bbi"][k] else None for k in range(st, n)],
        "brk_line": [clean_num(s["bbi"][k]) if C[k] < s["bbi"][k] else None for k in range(st, n)],
        "ma60": [clean_num(x) for x in s["ma60"][st:]],
        "up_rail": [clean_num(x) for x in s["up_rail"][st:]],
        "dn_rail": [clean_num(x) for x in s["dn_rail"][st:]],
        "c1_marks": c1_marks,
        "c2_bars": c2_bars,
        "c2_ma": [clean_num(x, 1) for x in s["zj_ma"][st:]],
        "c2_marks": c2_marks,
        "l_rows": l_rows,
        "c4_pos": c4_pos_bars,
        "c4_neg": c4_neg_bars,
        "squeeze": [1 if s["vcp_dot"][k] else 0 for k in range(st, n)],
        "c4_er": [clean_num(s["er10"][k] * 4.0, 2) for k in range(st, n)],
    }

    if time_phase == "CALL_AUCTION":
        v98_tag = f"集合竞价｜{ln}灯"
    elif pool in ("LOW_QI", "DI_TO_QI"):
        v98_tag = f"🥇四核1级·最强｜胜62.5%·回撤-5.8%"
    elif pool == "ORTHO_QI":
        v98_tag = f"🥈四核2级·次强｜胜54.8%·回撤-8.8%"
    elif pool in ("TU_DEEP", "TU_6L"):
        v98_tag = f"🥉四核3级·次次强｜胜45.9%·赔率2.17"
    elif pool == "PRIME_QI":
        v98_tag = f"🏅四核4级·补位｜胜52.9%·回撤-5.8%"
    else:
        v98_tag = f"自选体检｜{ln}灯·{cls['safety_grade']}"

    pos_cons = get_v19_position_pct(pool, mode="conservative", hit_word=cls.get("hit_word", ""))
    pos_aggr = get_v19_position_pct(pool, mode="aggressive", hit_word=cls.get("hit_word", ""))
    pos_pct_out = get_v19_position_pct(pool, mode=V19_RISK_MODE, hit_word=cls.get("hit_word", ""))
    now_ts_str = get_bj_now().strftime("%Y-%m-%d %H:%M:%S")

    _pmeta = S1_PRIORITY_META.get(pool) or {"rank": 9, "badge": "", "short": "", "win": "", "dd": "", "pf": "", "note": ""}
    res_obj = {
        "sys_id": "SYS1_V262",
        "version": SYSTEM_VERSION,
        "priority_rank": _pmeta["rank"],
        "priority_badge": _pmeta["badge"],
        "priority_short": _pmeta["short"],
        "hist_win_str": _pmeta["win"],
        "hist_dd_str": _pmeta["dd"],
        "hist_pf_str": _pmeta["pf"],
        "ortho_qi_mask": int(s["ortho_qi_mask"][i]) if "ortho_qi_mask" in s else 0,
        "pool": pool, "pool_type": pool, "v17_tier": cls.get("v17_tier", "NONE"),
        "is_prime5": bool(pool == "PRIME_QI"),
        "gene_card": gene_card,
        "matched_engines": cls["matched_engines"], "engine_scores": cls["engine_scores"],
        "tech_date": s["dates"][i], "tech_ts": now_ts_str, "tech_close": clean_num(C_i, 2),
        "v98_tag": v98_tag, "gap_sanctuary_hit": bool(s["line_p2_gap_mask"][i]),
        "ov05_pct": float(s["ov05_fast"][i]),
        "gap_pct": float(s["gap_pct_arr"][i]),
        "eff_res_dist": float(s["eff_res_dist_arr"][i]),
        "r0_score": float(s["r0_score_arr"][i]),
        "di5_gene": bool(s["di5_gene_arr"][i]),
        "zt_prev90": int(s["zt_prev90_arr"][i]),
        "has_gong_today": bool(s["has_gong_arr"][i]),
        "is_new_hi60": bool(s["new_hi60_arr"][i]),
        "light_up_today": bool(s["light_up_arr"][i]),
        "chart_verdicts": {
            "chip": "🟢上方轻压易拉" if float(s["ov05_fast"][i]) <= 10.0 and float(s["eff_res_dist_arr"][i]) > 3.5 else ("🔴头顶套牢压顶" if float(s["ov05_fast"][i]) >= 18.0 or float(s["eff_res_dist_arr"][i]) < 4.0 else "🟡中压看承接力"),
            "c1": "🔴高位透支勿追" if (bool(s["has_gong_arr"][i]) and not bool(s["zt"][i])) else ("🟢近底低位拐点" if bool(s["di5_gene_arr"][i]) and C_i >= float(s["bbi"][i]) else ("🟢生命线上多头" if C_i >= float(s["bbi"][i]) else "🟡生命线下观望")),
            "c2": "🔴放量派发有雷" if ("雷" in bad_red_tags or (float(s["zj_flow"][i]) < 0 and float(s["vr5"][i]) >= 1.3)) else ("🟢温和放量吸筹" if float(s["zj_flow"][i]) >= 0 and 1.0 <= float(s["vr5"][i]) <= 2.4 else "🟡缩量洗盘锁筹"),
            "c3": f"🟢昨{int(s['lights'][i-1]) if i>=1 else ln}↗今{ln}升灯" if bool(s["light_up_arr"][i]) and 3 <= ln <= 5 else (f"🟡{ln}灯平稳运行" if ln >= 3 else f"🔴{ln}灯动能偏弱"),
            "c4": "🟢领涨跑赢宽基" if float(s["alpha_id"][i]) >= 0.8 and float(s["rs_peer"][i]) >= float(s["rs_peer"][i-1] if i>=1 else 0.0) else ("🔴跑输大盘掉队" if float(s["alpha_id"][i]) <= -1.8 else "🟡随盘同步震荡"),
        },
        "net_flow_t0": round(float(s["net_flow"][i]), 3),
        "is_p1p2_dual": bool(s["p1p2_dual_mask"][i]) if "p1p2_dual_mask" in s else False,
        "is_p2p4_dual": bool(s["p2p4_dual_mask"][i]) if "p2p4_dual_mask" in s else False,
        "amp20": clean_num(s["amp20"][i], 1) if "amp20" in s else None,
        "is_p4_elite_ov10": bool(s["p4_elite_ov10_mask"][i]) if "p4_elite_ov10_mask" in s else False,
        "p4_tier_badge": ("💎P3轻套四核" if (bool(s["line_p4_quad_mask"][i]) and bool(s.get("p4_elite_ov10_mask", [False]*s["n"])[i])) else ("⚡P3三核起势" if bool(s["line_p4_quad_mask"][i]) else "")),
        "ma5_px": clean_num(s["ma5"][i], 2) if "ma5" in s else None,
        "four_lines_hits": [
            k for k, f in (
                ("P2_GAP_K3", bool(s["line_p2_gap_mask"][i])),
                ("P4_QUAD_K3", bool(s["line_p4_quad_mask"][i])),
                ("P1_ZT_LOW", bool(s["line_p1_zt_mask"][i])),
            ) if f
        ],
        "data_src": data_src,
        "hy_name": s["peer_name"], "peer_name": s["peer_name"], "hy_ok": bool(s["peer_valid"][i]), "hy_is_proxy": False,
        "is_zt": bool(s["zt"][i]), "board_cnt": int(s["board_cnt"][i]), "zt_cnt3": int(s["zt_cnt3"][i]) if "zt_cnt3" in s else int(s["board_cnt"][i]), "prev_day_pct": round(float(s["prev_pct_arr"][i]), 2) if "prev_pct_arr" in s else 0.0, "is_quasi_dragon": cls["is_quasi_dragon"],
        "is_loss": is_loss, "is_low_val": is_low_val, "pe_ttm": q.get("pe_ttm"), "pb": q.get("pb"),
        "safety_grade": cls["safety_grade"], "time_phase": time_phase,
        "vol_ratio": round(float(s["ratio"]), 4),
        "vol_ratio5": clean_num(s["vr5"][i], 2),
        "vwap": clean_num(vwap_i, 2), "vwap_hold": bool(s["vwap_hold"][i]),
        "hit_cnt": cls["hit_cnt"], "hit_word": cls["hit_word"],
        "hit_charts": "+".join(cls["hit_charts"]) if cls["hit_charts"] else "未达门槛",
        "lamp_exempt": False, "has_fatal_risk": cls["has_fatal_risk"],
        "bad_red_tags": bad_red_tags, "bad_yellow_tags": bad_yellow_tags, "bad_red_reasons": bad_red_reasons,
        "blocked_reason": cls["blocked_reason"],
        "focus_score": cls["focus_score"], "v156_score": clean_num(cls.get("v156_score", 0.0), 1),
        "min_tech_score": cls["min_tech_score"], "min_total_score": cls["min_total_score"],
        "featured_min_score": FEATURED_MIN_SCORE,
        "lights": ln, "scr": clean_num(s["scr"][i], 1), "bot_support": clean_num(bs_i, 1),
        "rr": clean_num(s["rr"][i], 2), "hard_res": zones.get("hard_res"),
        "res_is_hard": bool(zones.get("res_is_hard", False)), "hard_dist_pct": zones.get("hard_dist_pct"),
        "alpha_id": clean_num(s["alpha_id"][i], 2), "down_res": clean_num(s["down_res15"][i], 2),
        "beta20": clean_num(s["beta20"][i], 2), "down_beta20": clean_num(s["down_beta20"][i], 2),
        "pos_250": clean_num(s["pos_250"][i], 1), "ma_glue": clean_num(s["ma_glue"][i], 1),
        "cost_ratio": clean_num(s["cost_ratio"][i], 2),
        "box_amp20": clean_num(s["box_amp20"][i], 1), "box_pos20": clean_num(s["box_pos20"][i], 0),
        "vcr": clean_num(s["vcr"][i], 2), "er10": clean_num(s["er10"][i], 2),
        "vcp_coil": bool(s["vcp_coil"][i]), "vcp_tight": bool(s["vcp_tight"][i]), "vol_dry": bool(s["vol_dry"][i]),
        "alpha": clean_num(s["alpha_day"][i], 2), "alpha_hy": clean_num(s["alpha_id"][i], 2),
        "rs_pan": clean_num(s["rs_pan"][i], 2), "rs_hy": clean_num(s["rs_peer"][i], 2),
        "code": code_s, "name": q.get("name", code_s), "mv": clean_num(q.get("float_mv", 0), 0),
        "close": clean_num(C_i, 2), "pct": clean_num(s["pct"][i], 2),
        "turn": clean_num(s["real_turn"][i] if s["zt"][i] else s["turn"][i], 1),
        "amt_yi": clean_num(s["est_amt"][i] / 1e8, 2),
        "raw_amt_wan": clean_num(s["A"][i] / 10000.0, 1), "amt_wan": clean_num(s["A"][i] / 10000.0, 1),
        "winner": clean_num(s["winner"][i], 1), "gain60": clean_num(s["gain60"][i], 1),
        "vwap_tag": "均线上" if s["vwap_hold"][i] else "均线下",
        "status_code": status_code,
        "pos_pct": pos_pct_out,
        "pos_pct_conservative": pos_cons,
        "pos_pct_aggressive": pos_aggr,
        "rec_sell_mode_pair": get_recommended_sell_mode(pool, mode="balanced_pair"),
        "zones": zones, "why_pick": why_pick, "core_risk": core_risk,
        "price_xi": zones["dip_px"], "price_xi_deep": zones["dip_deep_px"],
        "price_bo": zones["sell_lo"], "price_sell": zones["sell_hi"], "price_stop": zones["stop_line"],
        "today_res": clean_num(s["today_res"][i], 2), "tom_def": zones["stop_line"], "def_label": f"V28.3撑压硬损({get_pool_rule('S1A' if pool in tuple(get_pool_rule('S1A').get('pool_types') or ()) else 'S1B')['stop_pct']:.1f}%)",
        "tom_res": clean_num(s["tom_res"][i], 2), "tom_res_name": tom_res_name,
        "c1_cmd": c1_cmd, "c2_top": c2_top, "c2_bot": c2_bot, "c3_top": c3_top, "c3_bot": c3_bot,
        "c4_top": c4_top_txt, "c4_bot": c4_bot_txt, "chart": chart_data,
    }
    return (res_obj, s) if return_series else res_obj


# ==============================================================================
# V23.0 插件式自描述内核层（四核波段系统 · 25人委员会 6年万级穷举封板）
# ==============================================================================

SYS1_PLUGIN_CONFIG = {
    "strategy_id": "sys1_quad",
    "room_name": "🏆 四核波段",
    "room_short": "四核波段",
    "room_desc": "V25.2 四核波段精锐(封神纯启/低灯启·底→启/真龙6灯攻/强突深水) · 老王占比定量把关 · 一词一策",
    "quick_guide": [
        "【V28.2 四核1~4级】🥇1级精锐(低灯启/底转启 · 6年+104% · PF2.35) ＞ 🥈2级正交启(6年+111.8%) ＞ 🥉3级强突深水(胜51.4%) ＞ 🏅4级封神纯启补位(已永久淘汰0期望真龙6灯攻)。",
        "【485万根实证排毒】严禁T0尾盘追买；拦截获利>78%(四核双段皆亏)、距第一压力≤3%、高开>+1.5%、低开<-3.5%核按钮与正交启孤狼独跌(相对沪<-2%)。",
        "【09:25分治怎么买】🥇四核精锐(1/3/4级)开-3.5%~+1.0%直接买进不踏空；🥈正交高频启(2级)严禁开盘直买，开-3.5%~-0.8%直买，否则必挂-1.2%低吸(未触即弃)。",
        "【V27.8持仓守护2.0】统一4日撑压闭环(-3.0%硬损 / +3%抬保本 / 触压或+6%高抛 / 满4日换仓)；四核精锐T+1享防假摔缓冲(盘中守-5%核线 · 14:55收-3.5%且破BBI清)。",
    ],
    "tier_meta": {
        "LOW_QI": {"priority": 1, "tier": "SS", "icon": "🥇", "cn_name": "四核1级·最强(低灯启)", "hist_win": 62.5, "hist_dd": "-5.8%", "short_why": "6年胜率62.5%(低换<3%达66.7%)·回撤仅-5.8%·新卖法PF2.27"},
        "DI_TO_QI": {"priority": 1, "tier": "SS", "icon": "🥇", "cn_name": "四核1级·最强(底转启)", "hist_win": 62.5, "hist_dd": "-5.8%", "short_why": "6年胜率62.5%·回撤仅-5.8%·前5日探底后接力启动"},
        "ORTHO_QI": {"priority": 2, "tier": "S", "icon": "🥈", "cn_name": "四核2级·次强(正交高频启)", "hist_win": 54.8, "hist_dd": "-8.8%", "short_why": "独立四图>=2图共振【启】·6年+208%~+234.7%·6/6年正·卡玛2.33"},
        "TU_DEEP": {"priority": 3, "tier": "A", "icon": "🥉", "cn_name": "四核3级·次次强(强突深水)", "hist_win": 45.9, "hist_dd": "-6.0%", "short_why": "6年赔率2.17:1·大赚率29.7%·高赔率进攻补位"},
        "TU_6L": {"priority": 3, "tier": "A", "icon": "🥉", "cn_name": "四核3级·次次强(强突深水)", "hist_win": 45.9, "hist_dd": "-6.0%", "short_why": "6年赔率2.17:1·大赚率29.7%·高赔率进攻补位"},
        "PRIME_QI": {"priority": 4, "tier": "B", "icon": "🏅", "cn_name": "四核4级·补位(封神纯启)", "hist_win": 52.9, "hist_dd": "-5.8%", "short_why": "6年胜率52.9%·低换光头纯启·前3级买完补位"},
        "GONG_6L": {"priority": 8, "tier": "WEAK", "icon": "⛔", "cn_name": "已淘汰·真龙6灯攻", "hist_win": 0.0, "hist_dd": "-", "short_why": "6年实测0期望，已永久淘汰"},
        "XI_4L": {"priority": 8, "tier": "WEAK", "icon": "💧", "cn_name": "旧水滴吸(已下线)", "hist_win": 0.0, "short_why": "V23.0已下线，仅保留历史前向结算兼容"},
        "KW_RES": {"priority": 5, "tier": "WEAK", "icon": "⚡", "cn_name": "普通共振(观察)", "hist_win": 55.0, "short_why": "非V23主战形态，仅作观察对照"},
        "BOX_BREAK": {"priority": 5, "tier": "WEAK", "icon": "📦", "cn_name": "箱体倍阳(观察)", "hist_win": 54.0, "short_why": "普通箱体突破观察池"},
        "DRAGON": {"priority": 5, "tier": "SUB_ZT2", "icon": "🐉", "cn_name": "低位强板(观察)", "hist_win": 53.2, "short_why": "涨停观察池，严禁追高"},
        "COIL_PREP": {"priority": 6, "tier": "PREP", "icon": "🔭", "cn_name": "蓄势预备", "hist_win": 0.0, "short_why": "箱体压紧蓄势中，未点火前暂不买"},
        "DIAG": {"priority": 9, "tier": "NONE", "icon": "🩺", "cn_name": "自选体检", "hist_win": 0.0, "short_why": "当前未触发V23四核主战信号，仅作自选体检"},
    },
    "entry": {
        "dip_ratio": 0.988,          # -1.2% V26.2实测最优挂单低吸
        "dip_deep_ratio": 0.965,     # -3.5% 低开弃买下沿
        "band_hi_ratio": 1.015,      # +1.5% 高开弃买上沿
        "tu_deep_lo_ratio": 0.965,   # -3.5% 强突深水下沿
        "tu_deep_hi_ratio": 0.990,   # -1.0% 强突深水上沿
        "open_min_pct": -1.0,
        "open_max_pct": 1.0,
        "buy_start_hm": "09:30",
    },
    "exit": {
        "stop_ratio": 0.970,         # -3.0% V27.5 4日撑压硬止损(深亏压至1.9%)
        "stop_pct": -3.0,
        "t1_early_cut_pct": -2.0,    # 次日跌超-2%压均价14:50速砍
        "t1_cut_hm": "14:50",
        "split_half_pct": 3.5,       # E1: +3.5% 卖半落袋
        "split_half_m2_pct": 5.0,    # M2: +5.0% 卖半落袋（强突专用）
        "be_pct": 0.2,
        "tp_full_pct": 7.0,
        "m3_arm_be_pct": 3.5,        # M3: +3.5% 抬保本
        "m3_arm_lock_pct": 7.0,      # M3: +7.0% 锁+4.5%
        "m3_lock_pct": 4.5,
        "m3_arm_trail_pct": 12.0,    # M3: +12% 回撤5%止盈
        # 向下兼容 forward_tracker.py 前向分账结算字段（直接映射到 V23.0 M3 最优阈值）
        "sell10_arm_be_pct": 3.5,
        "sell10_arm_lock_pct": 7.0,
        "sell10_lock_pct": 4.5,
        "max_hold_days": 35,
    },
    "laowang": {
        "t0_outflow_veto_pct": -1.8,
        "t1_yellow_pct": -1.5,
        "t1_red_veto_pct": -3.0,
        "raw_outflow_veto_wan": -500.0,
        "min_rank_score": 48,
    },
    "risk_modes": {
        "conservative": {
            "key": "conservative",
            "cn_name": "🛡️ 稳健3仓·一词一策",
            "max_pos": 3,
            "weights": {"SS": 50, "S": 35, "A": 30, "B": 25},
            "sell_mode": "V25_SMART_TRACK",
            "desc": "最多3仓(S+50%/S35%/A30%/B25%) · 6年双系统合体+150.2% · 最大回撤仅-3.7% · 卡玛4.48",
        },
        "balanced_pair": {
            "key": "balanced_pair",
            "cn_name": "🎯 稳健3仓·分引擎配卖",
            "max_pos": 3,
            "weights": {"SS": 50, "S": 35, "A": 30, "B": 25},
            "sell_mode": "V25_SMART_TRACK",
            "desc": "启走+3.5%卖半顺5日线 · 攻走全仓阶梯锁利 · 强突走深水+5%卖半",
        },
        "aggressive": {
            "key": "aggressive",
            "cn_name": "🚀 激进2仓·集中火力",
            "max_pos": 2,
            "weights": {"SS": 60, "S": 45, "A": 40, "B": 30},
            "sell_mode": "V25_SMART_TRACK",
            "desc": "最多2仓集中高分票(S+60%/S45%/A40%/B30%) · 6年双系统合体+229.7% · 最大回撤-5.6% · 卡玛4.00",
        },
    },
}


def get_sys1_plugin_manifest():
    return {
        "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
        "room_name": SYS1_PLUGIN_CONFIG["room_name"],
        "room_short": SYS1_PLUGIN_CONFIG["room_short"],
        "room_desc": SYS1_PLUGIN_CONFIG["room_desc"],
        "quick_guide": list(SYS1_PLUGIN_CONFIG["quick_guide"]),
        "risk_modes": SYS1_PLUGIN_CONFIG["risk_modes"],
        "chart_kind": "quad_5charts",
    }


def build_sys1_exit_profile(pool, risk_mode="conservative"):
    """V28.3 SSOT 一词一策专属退出档案（全参数实时跟随 strategy_rules.json）"""
    ex = SYS1_PLUGIN_CONFIG["exit"]
    pt = str(pool or "")
    r_s1a = get_pool_rule("S1A")
    r_s1b = get_pool_rule("S1B")
    is_s1a = pt in tuple(r_s1a.get("pool_types") or ("LOW_QI", "DI_TO_QI", "TU_DEEP", "TU_6L", "PRIME_QI"))
    rcfg = r_s1a if is_s1a else r_s1b
    stp = float(rcfg["stop_pct"])
    be_arm = float(rcfg["be_arm_pct"])
    be_px = float(rcfg.get("be_px_pct", ex["be_pct"]))
    tp_cap = float(rcfg["tp_cap_pct"])
    mhd = int(rcfg.get("max_hold_days", ex["max_hold_days"]))
    rule_core = f"{mhd}日撑压闭环({stp:.1f}%硬损 / +{be_arm:.0f}%抬保本 / 触压或+{tp_cap:.0f}%高抛)"
    if pt == "GONG_6L":
        return {
            "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
            "rule_id": "sys1_v23_gong_m3",
            "rule_cn": f"V28.3 {rule_core}",
            "stop_pct": stp,
            "t1_early_cut_pct": ex["t1_early_cut_pct"],
            "t1_cut_hm": ex["t1_cut_hm"],
            "split_half_pct": 0.0,
            "be_pct": be_px,
            "tp_full_pct": tp_cap,
            "sell10_arm_be_pct": be_arm,
            "sell10_arm_lock_pct": ex["m3_arm_lock_pct"],
            "sell10_lock_pct": ex["m3_lock_pct"],
            "max_hold_days": mhd,
        }
    if pt in ("TU_DEEP", "TU_6L"):
        return {
            "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
            "rule_id": "sys1_v23_tu_m2",
            "rule_cn": f"V28.3 强突精锐·{rule_core}",
            "stop_pct": stp,
            "t1_early_cut_pct": ex["t1_early_cut_pct"],
            "t1_cut_hm": ex["t1_cut_hm"],
            "split_half_pct": ex["split_half_m2_pct"],
            "be_pct": be_px,
            "tp_full_pct": tp_cap,
            "sell10_arm_be_pct": be_arm,
            "sell10_arm_lock_pct": ex["sell10_arm_lock_pct"],
            "sell10_lock_pct": ex["sell10_lock_pct"],
            "max_hold_days": mhd,
        }
    return {
        "strategy_id": SYS1_PLUGIN_CONFIG["strategy_id"],
        "rule_id": "sys1_v23_qi_e1",
        "rule_cn": f"V28.3 {rule_core}" + (" · 精锐可选隔夜" if is_s1a else ""),
        "stop_pct": stp,
        "t1_early_cut_pct": ex["t1_early_cut_pct"],
        "t1_cut_hm": ex["t1_cut_hm"],
        "split_half_pct": ex["split_half_pct"],
        "be_pct": be_px,
        "tp_full_pct": tp_cap,
        "sell10_arm_be_pct": be_arm,
        "sell10_arm_lock_pct": ex["sell10_arm_lock_pct"],
        "sell10_lock_pct": ex["sell10_lock_pct"],
        "max_hold_days": mhd,
    }


def _fmt_wan_cn(v):
    if v is None:
        return "未查"
    f = float(v)
    sign = "+" if f > 0 else ("-" if f < 0 else "")
    af = abs(f)
    return f"{sign}{af / 10000.0:.2f}亿" if af >= 10000.0 else f"{sign}{af:.0f}万"


def build_sys1_price_ruler(cur_px, ref_close, is_holding=False, hold_cost=0.0, half_sold=False, hold_half_px=0.0, is_t1_watch=False, is_prep=False, trig_px=0.0, box_floor=0.0, pool_type="LOW_QI"):
    """V23.0 一词一策横向价格标尺（自动切换 启[-1%~+1%+3.5%卖半] / 攻[-1%~+1%+阶梯] / 强突深水[-3.5%~-1%+5%卖半]）"""
    en = SYS1_PLUGIN_CONFIG["entry"]
    ex = SYS1_PLUGIN_CONFIG["exit"]
    px = round(float(cur_px or 0.0), 2)
    rc = round(float(ref_close or px or 0.0), 2)
    pt = str(pool_type or "LOW_QI")
    is_tu_deep = pt in ("TU_DEEP", "TU_6L")
    is_gong = (pt == "GONG_6L")

    if is_holding and hold_cost > 0:
        hc = round(float(hold_cost), 3)
        r_s1a_h = get_pool_rule("S1A")
        r_s1b_h = get_pool_rule("S1B")
        is_s1a_h = pt in tuple(r_s1a_h.get("pool_types") or ("LOW_QI", "DI_TO_QI", "TU_DEEP", "TU_6L", "PRIME_QI"))
        rcfg_h = r_s1a_h if is_s1a_h else r_s1b_h
        stp_pct_h = float(rcfg_h["stop_pct"])
        be_arm_h = float(rcfg_h["be_arm_pct"])
        be_px_pct_h = float(rcfg_h.get("be_px_pct", ex["be_pct"]))
        tp_cap_h = float(rcfg_h["tp_cap_pct"])
        stop_px = round(hc * _pct_to_ratio(stp_pct_h), 2)
        t1_cut_px = round(hc * _pct_to_ratio(rcfg_h.get("t1_close_stop_pct", stp_pct_h)), 2)
        be_px = round(max(0.01, 2.0 * hc - hold_half_px * 0.998 + hc * 0.002), 2) if (half_sold and hold_half_px > 0) else round(hc * _pct_to_ratio(be_px_pct_h), 2)
        split_px = round(hc * _pct_to_ratio(be_arm_h), 2)
        tp_px = round(hc * _pct_to_ratio(tp_cap_h), 2)
        sp_lbl = f"🛡️ 抬保本(+{be_arm_h:.0f}%)"
        tp_lbl = f"🎯 触压/高抛(+{tp_cap_h:.0f}%)"
        t1_lbl = f"⚡ T+1收盘线({float(rcfg_h.get('t1_close_stop_pct', stp_pct_h)):.1f}%)"
        stage = "🚨 已破硬止损" if (px > 0 and px < stop_px) else ("🔥 进入高抛锁利区" if px >= tp_px else ("🛡️ 触发抬保本线" if px >= split_px else ("🛡️ 保本线之上" if px >= be_px else "🔵 成本防守区")))
        return {
            "mode": "holding",
            "title": f"💼 持仓防守价格尺（成本 {hc:.2f} · 现价 {px:.2f}）",
            "stage": stage,
            "cur_px": px,
            "stop_line": stop_px,
            "buy_lo": t1_cut_px,
            "buy_hi": be_px,
            "sell_lo": split_px,
            "sell_hi": tp_px,
            "items": [
                {"key": "stop", "label": f"🔴 撑压硬损({stp_pct_h:.1f}%)", "price": stop_px, "copy": f"{stop_px:.2f}", "tone": "bad"},
                {"key": "t1cut", "label": t1_lbl, "price": t1_cut_px, "copy": f"{t1_cut_px:.2f}", "tone": "warn"},
                {"key": "split", "label": sp_lbl, "price": split_px, "copy": f"{split_px:.2f}", "tone": "good"},
                {"key": "tp", "label": tp_lbl, "price": tp_px, "copy": f"{tp_px:.2f}", "tone": "hi"},
            ],
        }

    if is_prep and trig_px > 0:
        tp_v = round(float(trig_px), 2)
        fl_v = round(float(box_floor or tp_v * 0.94), 2)
        return {
            "mode": "prep",
            "title": f"🔭 箱体蓄势价格尺（现价 {px:.2f} · 未点火前暂不买）",
            "stage": "⚡ 触箱顶点火价" if px >= tp_v else ("🚨 破箱底淘汰" if (px > 0 and px < fl_v) else "🔭 箱内蓄势观望"),
            "cur_px": px,
            "stop_line": fl_v,
            "buy_lo": round(tp_v * 0.996, 2),
            "buy_hi": tp_v,
            "sell_lo": round(tp_v * 1.035, 2),
            "sell_hi": round(tp_v * 1.070, 2),
            "items": [
                {"key": "floor", "label": "🔴 箱底淘汰线", "price": fl_v, "copy": f"{fl_v:.2f}", "tone": "bad"},
                {"key": "trig", "label": "⚡ 箱顶点火价", "price": tp_v, "copy": f"{tp_v:.2f}", "tone": "good"},
                {"key": "t1", "label": "🎯 初目标", "price": round(tp_v * 1.035, 2), "copy": f"{round(tp_v * 1.035, 2):.2f}", "tone": "hi"},
                {"key": "t2", "label": "🔥 高目标", "price": round(tp_v * 1.070, 2), "copy": f"{round(tp_v * 1.070, 2):.2f}", "tone": "warn"},
            ],
        }

    r_s1a = get_pool_rule("S1A")
    r_s1b = get_pool_rule("S1B")
    is_s1a = pt in tuple(r_s1a.get("pool_types") or ("LOW_QI", "DI_TO_QI", "TU_DEEP", "TU_6L", "PRIME_QI"))
    rcfg = r_s1a if is_s1a else r_s1b
    buy_lo = round(rc * _pct_to_ratio(rcfg["buy_floor_pct"]), 2) if rc > 0 else 0.0
    lim_px = round(rc * _pct_to_ratio(rcfg["limit_buy_pct"]), 2) if rc > 0 else 0.0
    buy_hi = round(rc * _pct_to_ratio(rcfg["direct_buy_hi_pct"]), 2) if rc > 0 else 0.0
    stop_px = round(lim_px * _pct_to_ratio(rcfg["stop_pct"]), 2) if lim_px > 0 else 0.0
    split_px = round(lim_px * _pct_to_ratio(rcfg["be_arm_pct"]), 2) if lim_px > 0 else 0.0
    tp_px = round(lim_px * _pct_to_ratio(rcfg["tp_cap_pct"]), 2) if lim_px > 0 else 0.0
    in_band = (px > 0 and buy_lo <= px <= buy_hi * 1.002)
    if is_s1a:
        stage = (
            "📅 今日新选·禁追尾盘·明09:25直买" if (not is_t1_watch)
            else (f"🚨 砸穿{rcfg['buy_floor_pct']:.1f}%核线弃买" if (px > 0 and px < buy_lo)
                  else (f"🟢 已入精锐直买带({rcfg['buy_floor_pct']:.1f}%~{rcfg['direct_buy_hi_pct']:+.1f}%)" if in_band
                        else f"🟠 高于{rcfg['direct_buy_hi_pct']:+.1f}%勿追·等回踩"))
        )
        items = [
            {"key": "stop", "label": f"🔴 撑压损({rcfg['stop_pct']:.1f}%)", "price": stop_px, "copy": f"{stop_px:.2f}", "tone": "bad"},
            {"key": "dip_lo", "label": f"🟢 直买下沿({rcfg['buy_floor_pct']:.1f}%)", "price": buy_lo, "copy": f"{buy_lo:.2f}", "tone": "good"},
            {"key": "dip_hi", "label": f"🔥 直买上沿({rcfg['direct_buy_hi_pct']:+.1f}%)", "price": buy_hi, "copy": f"{buy_hi:.2f}", "tone": "good"},
            {"key": "split", "label": f"🎯 保本/高抛(+{rcfg['be_arm_pct']:.0f}~{rcfg['tp_cap_pct']:.0f}%)", "price": split_px, "copy": f"{split_px:.2f}", "tone": "hi"},
        ]
    else:
        stage = (
            f"📅 今日新选·明09:25必挂{rcfg['limit_buy_pct']:.1f}%低吸" if (not is_t1_watch)
            else (f"🚨 砸穿{rcfg['buy_floor_pct']:.1f}%核线弃买" if (px > 0 and px < buy_lo)
                  else (f"🟢 已入正交低吸带({rcfg['buy_floor_pct']:.1f}%~{rcfg['direct_buy_hi_pct']:.1f}%)" if in_band
                        else f"🟠 偏高勿直买·挂{lim_px:.2f}({rcfg['limit_buy_pct']:.1f}%)等吸"))
        )
        items = [
            {"key": "stop", "label": f"🔴 撑压损({rcfg['stop_pct']:.1f}%)", "price": stop_px, "copy": f"{stop_px:.2f}", "tone": "bad"},
            {"key": "dip_lo", "label": f"🟢 必挂低吸({rcfg['limit_buy_pct']:.1f}%)", "price": lim_px, "copy": f"{lim_px:.2f}", "tone": "good"},
            {"key": "dip_hi", "label": f"🟢 直买上限({rcfg['direct_buy_hi_pct']:.1f}%)", "price": buy_hi, "copy": f"{buy_hi:.2f}", "tone": "good"},
            {"key": "split", "label": f"🎯 保本/高抛(+{rcfg['be_arm_pct']:.0f}~{rcfg['tp_cap_pct']:.0f}%)", "price": split_px, "copy": f"{split_px:.2f}", "tone": "hi"},
        ]

    return {
        "mode": "t1_buy" if is_t1_watch else "t0_plan",
        "title": f"{'🎯 今日专属买带执行尺' if is_t1_watch else '📋 明日专属买带预案尺'}（基准收 {rc:.2f} · 现价 {px:.2f}）",
        "stage": stage,
        "cur_px": px,
        "stop_line": stop_px,
        "buy_lo": buy_lo,
        "buy_hi": buy_hi,
        "sell_lo": split_px,
        "sell_hi": tp_px,
        "items": items,
    }


def evaluate_sys1_plugin_card(
    res,
    g3_gate=None,
    lw_eval=None,
    lw_mp_wan=None,
    lw_ap_wan=None,
    is_t1_watch=False,
    sig_close=0.0,
    sector_info=None,
    risk_mode="conservative",
    is_holding=False,
    hold_info=None,
):
    """
    V23.0 四核波段「一票否决漏斗」＋「未验老王绝不定好坏」硬锁 ＋「一词一策」大白话决策卡
    """
    cfg = SYS1_PLUGIN_CONFIG
    ex = cfg["exit"]
    lw_cfg = cfg["laowang"]

    pt = str((res or {}).get("pool_type") or (res or {}).get("pool") or "DIAG")
    tmeta = cfg["tier_meta"].get(pt, cfg["tier_meta"]["DIAG"])
    pmeta_card = S1_PRIORITY_META.get(pt) or {"rank": 9, "badge": "", "short": "", "win": "", "dd": "", "pf": ""}
    is_core = pt in V23_CORE_POOLS or pt == "TU_6L"
    is_tu_deep = pt in ("TU_DEEP", "TU_6L")
    is_gong = (pt == "GONG_6L")
    cur_px = float((res or {}).get("close") or (res or {}).get("price") or 0.0)
    ref_c = float(sig_close) if (is_t1_watch and float(sig_close or 0.0) > 0) else cur_px
    lights = int((res or {}).get("lights") or 0)
    raw_amt_wan = float((res or {}).get("raw_amt_wan") or (res or {}).get("amt_wan") or 0.0)
    _da_in = (res or {}).get("deep_audit") if isinstance((res or {}).get("deep_audit"), dict) else {}
    rank_score = calc_final_rank_score(
        (res or {}).get("focus_score") or 0,
        lw_mp_wan, lw_ap_wan, raw_amt_wan, pool_type=pt,
        ov_2_12_pct=_da_in.get("ov_2_12_pct"),
        rr_space=_da_in.get("rr_space"),
        sup_0_10_pct=_da_in.get("sup_0_10_pct"),
        is_zt=bool((res or {}).get("is_zt")),
    )

    sec = sector_info or {}
    is_lone_wolf = bool(sec.get("is_lone_wolf", False))
    peer_res_cnt = int(sec.get("peer_sig_cnt") or 0)
    sec_badge = f"🤝 同业共振({peer_res_cnt}只)" if peer_res_cnt >= 2 else ("⚠️ 弱势孤狼板块" if is_lone_wolf else "")

    has_lw = (lw_mp_wan is not None) or (lw_ap_wan is not None)
    mp = float(lw_mp_wan or 0.0) if has_lw else 0.0
    ap = float(lw_ap_wan or 0.0) if has_lw else 0.0
    tot = mp + ap
    tot_pct = (tot / raw_amt_wan * 100.0) if (has_lw and raw_amt_wan > 0) else None

    lw_red = False
    lw_yellow = False
    lw_red_reason = ""
    lw_summary_cn = "尚未验证老王明暗盘（未验老王，绝不定好坏，请先点⚡验老王）"

    mp_pct = (mp / raw_amt_wan * 100.0) if (has_lw and raw_amt_wan > 0) else None
    ap_pct = (ap / raw_amt_wan * 100.0) if (has_lw and raw_amt_wan > 0) else None
    div_pct = (ap_pct - mp_pct) if (mp_pct is not None and ap_pct is not None) else None

    lw_nf = get_lw_noise_filter()
    req_lw_buy = bool(lw_nf.get("require_lw_before_buy", False))
    ext_out = float(lw_nf.get("extreme_outflow_pct", -6.0))
    ext_ap = float(lw_nf.get("extreme_ap_outflow_pct", -5.5))
    ext_tmp = float(lw_nf.get("extreme_trap_mp_pct", 5.0))
    ext_tap = float(lw_nf.get("extreme_trap_ap_pct", -4.5))
    ext_tdiv = float(lw_nf.get("extreme_trap_div_pct", -9.0))
    soft_no_pen = bool(lw_nf.get("soft_wash_no_penalty", True))
    if (not has_lw) and req_lw_buy:
        lw_summary_cn = "⚪ 未刷暗盘（V31.0狙击模式形态独立生效，可按需刷暗盘辅助排极端雷）"
    if has_lw:
        # V31.0 去噪降噪：明暗盘只拦极端出逃与极端诱多，正常洗盘分歧不降仓、不草木皆兵！
        is_trap_ev = bool(mp_pct is not None and ap_pct is not None and mp_pct >= ext_tmp and ap_pct <= ext_tap and div_pct <= ext_tdiv)
        is_heavy_out = bool((tot_pct is not None and tot_pct <= ext_out) or (ap_pct is not None and ap_pct <= ext_ap) or (tot_pct is None and tot <= -2500.0))
        if is_trap_ev:
            lw_red = True
            lw_red_reason = f"极端明拉暗砸（明盘{mp_pct:+.1f}% / 暗盘{ap_pct:+.1f}%）"
        elif is_heavy_out:
            lw_red = True
            lw_red_reason = f"极端重度出逃（暗盘{ap_pct:+.1f}% / 净合计{tot_pct:+.1f}%）" if tot_pct is not None else f"主力极端净流出{_fmt_wan_cn(tot)}"
        elif (not soft_no_pen) and ((tot_pct is not None and tot_pct < 0.0) or ap < 0):
            lw_yellow = True
        pct_cn = f"（明{mp_pct:+.1f}% / 暗{ap_pct:+.1f}% / 净{tot_pct:+.1f}%）" if tot_pct is not None else ""
        if lw_red:
            lw_summary_cn = f"🔴 {lw_red_reason}"
        else:
            lw_summary_cn = f"🟢 资金无极端出逃：明盘{_fmt_wan_cn(mp)} / 暗盘{_fmt_wan_cn(ap)}{pct_cn}"
    elif isinstance(lw_eval, dict) and lw_eval.get("tier"):
        lw_red = (lw_eval["tier"] == "red")
        lw_yellow = (lw_eval["tier"] == "yellow")
        lw_red_reason = str(lw_eval.get("veto_reason") or lw_eval.get("summary") or "")
        lw_summary_cn = str(lw_eval.get("summary") or lw_summary_cn)

    hinfo = hold_info or {}
    ruler = build_sys1_price_ruler(
        cur_px=cur_px,
        ref_close=ref_c,
        is_holding=is_holding,
        hold_cost=float(hinfo.get("hold_cost") or 0.0),
        half_sold=float(hinfo.get("hold_half_sell_px") or 0.0) > 0,
        hold_half_px=float(hinfo.get("hold_half_sell_px") or 0.0),
        is_t1_watch=is_t1_watch,
        is_prep=(pt == "COIL_PREP"),
        trig_px=float((res or {}).get("trigger_price") or 0.0),
        box_floor=float((res or {}).get("box_floor") or 0.0),
        pool_type=pt,
    )

    exit_profile = build_sys1_exit_profile(pt, risk_mode=risk_mode)
    base_pos_cons = get_v19_position_pct(pt, mode="conservative")
    base_pos_aggr = get_v19_position_pct(pt, mode="aggressive")
    base_pos_cur = base_pos_aggr if risk_mode == "aggressive" else base_pos_cons
    eff_pos_cur = int(round(base_pos_cur * 0.5)) if (lw_yellow or is_lone_wolf) else base_pos_cur

    scr_v = (res or {}).get("scr")
    win_v = (res or {}).get("winner")
    gene_card = (res or {}).get("gene_card") or {}
    status_line = (
        f"现价 {cur_px:.2f}（{float((res or {}).get('pct') or 0.0):+.2f}%），"
        f"{gene_card.get('light_trans_cn') or f'亮{lights}灯'}，归属「{tmeta['icon']} {tmeta['cn_name']}」——{tmeta['short_why']}。"
    )
    if scr_v is not None and win_v is not None:
        status_line += f"筹码集中度 {scr_v:.1f}、获利盘 {win_v:.0f}%。"
    if sec_badge:
        status_line += f" {sec_badge}。"

    # 持仓分支（走好一直拿，走坏一秒不留）
    if is_holding and float(hinfo.get("hold_cost") or 0.0) > 0:
        hc = float(hinfo["hold_cost"])
        pnl = (cur_px - hc) / hc * 100.0 if (hc > 0 and cur_px > 0) else 0.0
        hd = int(hinfo.get("hold_trade_days") or 0)
        stop_px = ruler["stop_line"]
        split_px = ruler["sell_lo"]
        t1_cut_px = ruler["buy_lo"]
        sp_pct = ex["split_half_m2_pct"] if is_tu_deep else ex["split_half_pct"]
        red_tags = list((res or {}).get("bad_red_tags") or [])
        if pnl <= ex["stop_pct"]:
            st_code, tone, headline = "HOLD_STOP", "stop", f"🔴 触硬止损({pnl:+.1f}%) · 一秒不留立刻砍"
            action_line = f"现价 {cur_px:.2f} 已破硬止损 {stop_px:.2f}，无条件立刻清仓保本金！"
        elif red_tags and not bool((res or {}).get("is_zt")):
            st_code, tone, headline = "HOLD_RED_KILL", "stop", f"🔴 亮红牌[{'/'.join(red_tags)}]走坏 · 立刻清仓"
            action_line = f"盘面触发必跑红牌[{'/'.join(red_tags)}]，按V25.2死命令走坏一秒不留立刻离场！"
        elif hd == 1 and pnl <= ex["t1_early_cut_pct"] and (not bool((res or {}).get("vwap_hold", True))):
            st_code, tone, headline = "HOLD_T1_CUT", "stop", f"⚡ 次日跌超-2%压均价({pnl:+.1f}%) · 14:50速砍"
            action_line = f"买入次日跌破 {t1_cut_px:.2f} 且压在分时均价线下，14:50 果断速砍换现金！"
        elif (not is_gong) and pnl >= sp_pct and not (float(hinfo.get("hold_half_sell_px") or 0.0) > 0):
            st_code, tone, headline = "HOLD_SPLIT", "warn", f"🎯 达+{sp_pct:.1f}%卖半线({pnl:+.1f}%) · 先卖一半落袋"
            action_line = f"现价已冲上 {split_px:.2f}，先卖一半落袋；余半抬到保本线顺 5 日线一直拿到走坏为止。"
        else:
            st_code, tone, headline = "HOLD_SAFE", "hold", f"💼 持仓走好守护中（第{hd}天 · {pnl:+.1f}%）"
            action_line = (
                f"下守硬止损 {stop_px:.2f} 与破5日线/红牌一秒清；上走 M3 阶梯(+3.5%保本/+7%锁4.5%/+12%回撤5%)防卖飞。"
                if is_gong
                else f"下守硬止损 {stop_px:.2f} 与破5日线/红牌一秒清；走好冲 {split_px:.2f}(+{sp_pct:.1f}%) 先卖半，余半保本顺5日线一直拿。"
            )
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": st_code, "tone": tone,
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons, "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score, "headline": headline, "sec_badge": sec_badge,
            "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {"status_line": status_line, "money_line": lw_summary_cn, "action_line": action_line},
        }

    # ========== 最高铁律：未验老王绝不定好坏（放在所有好坏裁决之前！） ==========
    if not has_lw:
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": "WAIT_LW", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons, "pos_aggr_pct": base_pos_aggr,
            "rank_score": rank_score,
            "headline": f"⏳ 尚未验老王 · 暂不定好坏（{tmeta['icon']}{tmeta['cn_name']} · 先点⚡验资）",
            "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {
                "status_line": status_line,
                "money_line": lw_summary_cn,
                "action_line": "未验老王明暗盘之前绝不下好坏结论！请先点上方「⚡ 一键更新老王」，验完 0.05 秒自动解锁最终结论与专属买带。",
            },
        }

    # 已验老王 -> 第 1 关：区分「不可逆静态硬伤(REJECT)」与「形态过关仅老王暂弱(LW_STANDBY备选保活)」
    red_tags = list((res or {}).get("bad_red_tags") or [])
    static_reasons = []
    if not is_core:
        static_reasons.append(f"当前形态为「{tmeta['cn_name']}」，未命中V25.2四核主战战线")
    if bool((res or {}).get("has_fatal_risk")) or red_tags:
        static_reasons.append(f"盘面触发排雷红牌【{'/'.join(red_tags) if red_tags else '风险'}】")

    if static_reasons:
        if bool((res or {}).get("has_fatal_risk")) or red_tags:
            rank_score = min(rank_score, 35)
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": "REJECT", "tone": "stop",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "pos_cons_pct": 0, "pos_aggr_pct": 0, "rank_score": rank_score,
            "headline": f"❌ 硬伤否决·建议清理（{'排雷红牌' if red_tags or (res or {}).get('has_fatal_risk') else '未达四核主战标准'}）",
            "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {
                "status_line": status_line, "money_line": lw_summary_cn,
                "action_line": f"直接放弃，绝不买进！原因：{'；'.join(static_reasons)}。",
            },
        }

    # 形态过关但此刻老王触红线或分数暂低 -> 收入「🧊 策略备选池(LW_STANDBY)」永不误杀，后续老王翻红自动复活！
    if lw_red or (has_lw and rank_score < lw_cfg["min_rank_score"]):
        sb_reason = lw_red_reason if lw_red else f"验资后综合得分暂为 {rank_score} 分（低于 {lw_cfg['min_rank_score']} 分主战线）"
        rank_score = min(rank_score, 52) if lw_red else rank_score
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": "LW_STANDBY", "tone": "warn",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "pos_cons_pct": 0, "pos_aggr_pct": 0, "rank_score": rank_score,
            "headline": "🧊 入策略备选池（形态好·老王暂弱·永不删·翻红自动复活）",
            "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {
                "status_line": status_line, "money_line": lw_summary_cn,
                "action_line": f"形态达标仅此刻老王偏弱（{sb_reason}）；已暂存「🧊 策略备选池」防误杀，盘中复验老王翻红即自动复活！",
            },
        }

    # 第 2 关：V26.4 两档大盘与时间总闸（🔴红锁停手 / 🟡黄灯减半仓可做 / 🟢绿灯满仓）
    gate = g3_gate or {}
    gate_lvl = str(gate.get("s1_gate_level") or gate.get("gate_level") or ("GREEN" if gate.get("allow_open", True) else "RED")).upper()
    if gate_lvl == "RED":
        hard_cn = " ＋ ".join(list(gate.get("hard_reasons") or gate.get("lock_reasons") or ["大盘跌破20日线或市场冰点"]))
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": "MACRO_LOCK", "tone": "stop", "macro_level": "RED",
            "allow_buy": False, "show_position": False, "suggested_pos_pct": 0,
            "pos_cons_pct": base_pos_cons, "pos_aggr_pct": base_pos_aggr, "rank_score": rank_score,
            "headline": f"🔴 大盘红锁停手（{hard_cn}）",
            "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {
                "status_line": status_line, "money_line": lw_summary_cn,
                "action_line": f"个股与明暗盘双过关，但触发硬红锁（{hard_cn}），大盘弱势极易闷杀，严格停手不开新仓。",
            },
        }

    # 第 3 关：绿灯全仓 / 黄灯减半仓可做
    is_macro_yellow = (gate_lvl == "YELLOW")
    macro_warn_cn = " ＋ ".join(list(gate.get("warn_reasons") or [])) if is_macro_yellow else ""
    if is_macro_yellow:
        eff_pos_cur = max(5, int(round(eff_pos_cur * 0.5)))

    b_lo, b_hi, stop_px, split_px = ruler["buy_lo"], ruler["buy_hi"], ruler["stop_line"], ruler["sell_lo"]
    _caut_parts = []
    if is_macro_yellow:
        _caut_parts.append(f"🟡大盘黄灯({macro_warn_cn})已自动减半仓")
    if lw_yellow or is_lone_wolf:
        _caut_parts.append("黄灯洗盘/孤狼板块已减半仓")
    if bool((res or {}).get("is_loss")):
        _caut_parts.append("⚠️财报亏损提醒(不排除·控仓快打)")
    caution_note = ("（" + " · ".join(_caut_parts) + "）") if _caut_parts else ""
    r_s1a_c = get_pool_rule("S1A")
    r_s1b_c = get_pool_rule("S1B")
    is_s1a_card = pt in tuple(r_s1a_c.get("pool_types") or ("LOW_QI", "DI_TO_QI", "TU_DEEP", "TU_6L", "PRIME_QI"))
    rcfg_c = r_s1a_c if is_s1a_card else r_s1b_c
    band_name = (
        f"精锐直买带({rcfg_c['buy_floor_pct']:.1f}%~{rcfg_c['direct_buy_hi_pct']:+.1f}%)"
        if is_s1a_card
        else f"正交低吸带({rcfg_c['buy_floor_pct']:.1f}%~{rcfg_c['direct_buy_hi_pct']:.1f}%/挂{rcfg_c['limit_buy_pct']:.1f}%)"
    )
    yl_prefix = "🟡黄灯半仓 · " if is_macro_yellow else ""

    if not is_t1_watch:
        return {
            "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
            "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
            "hist_win": tmeta["hist_win"], "status": "T0_READY", "tone": "warn" if is_macro_yellow else "wait",
            "macro_level": gate_lvl, "macro_warn_cn": macro_warn_cn,
            "allow_buy": False, "show_position": True, "suggested_pos_pct": eff_pos_cur,
            "pos_cons_pct": base_pos_cons, "pos_aggr_pct": base_pos_aggr, "rank_score": rank_score,
            "headline": f"{yl_prefix}📋 今日新选过关 · 明日盯{band_name} {b_lo:.2f}~{b_hi:.2f}({eff_pos_cur}%仓)",
            "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile, "gene_card": gene_card,
            "plain_diag": {
                "status_line": status_line, "money_line": lw_summary_cn,
                "action_line": f"今日绝不追尾盘，明早09:25按{band_name}({b_lo:.2f}~{b_hi:.2f})介入 {eff_pos_cur}% 仓位{caution_note}；买后守 {stop_px:.2f} ({rcfg_c['stop_pct']:.1f}%) 撑压硬损。",
            },
        }

    hit_band = (cur_px > 0 and b_lo <= cur_px <= b_hi * 1.001)
    st_code = "BUY_TRIGGER" if hit_band else "T1_WAIT_DIP"
    tone = ("warn" if is_macro_yellow else "buy") if hit_band else "wait"
    headline = (
        f"{yl_prefix}🟢 已入{band_name}({b_lo:.2f}~{b_hi:.2f}) · 建议 {eff_pos_cur}% 仓" if hit_band
        else f"{yl_prefix}🎯 今日可买 · 等回踩{band_name} {b_lo:.2f}~{b_hi:.2f}({eff_pos_cur}%仓)"
    )
    action_line = (
        f"现价 {cur_px:.2f} 已精准落入{band_name}（{b_lo:.2f}~{b_hi:.2f}）！复验明暗盘确认主力未偷跑即可介入 {eff_pos_cur}% 仓位{caution_note}；买后死守 {stop_px:.2f} ({rcfg_c['stop_pct']:.1f}%) 硬损，走好按 {exit_profile['rule_cn']} 执行。"
        if hit_band
        else f"现价 {cur_px:.2f} 不在{band_name}({b_lo:.2f}~{b_hi:.2f})内，超{rcfg_c['chase_ban_pct']:+.1f}%绝不追高！耐心等回踩再动手。"
    )
    return {
        "strategy_id": cfg["strategy_id"], "room_name": cfg["room_name"],
        "tier_icon": tmeta["icon"], "tier_cn": tmeta["cn_name"], "priority": tmeta["priority"], "priority_rank": pmeta_card["rank"], "priority_badge": pmeta_card["badge"], "hist_win_str": pmeta_card["win"], "hist_dd_str": pmeta_card["dd"],
        "hist_win": tmeta["hist_win"], "status": st_code, "tone": tone,
        "macro_level": gate_lvl, "macro_warn_cn": macro_warn_cn,
        "allow_buy": True, "show_position": True, "suggested_pos_pct": eff_pos_cur,
        "pos_cons_pct": base_pos_cons, "pos_aggr_pct": base_pos_aggr, "rank_score": rank_score,
        "headline": headline, "sec_badge": sec_badge, "ruler": ruler, "exit_profile": exit_profile,
        "gene_card": gene_card,
        "plain_diag": {"status_line": status_line, "money_line": lw_summary_cn, "action_line": action_line},
    }


# ==================== V19.4 全维度筹码与盘口深度体检引擎（两套策略 + 自选通用） ====================
def build_chip_deep_audit(
    df_ohlcv,
    res,
    lw_eval=None,
    sector_info=None,
    ruler=None,
    is_holding=False,
):
    """
    基于免费 300 日 K 线 160 档严格因果三角衰减筹码分布 + 量价结构 + 老王明暗盘 + 板块共振，
    输出有凭有据的大白话实战解剖单与 24 档横向筹码峰图数据（零未来函数、零编造）。
    """
    res = res or {}
    cur_px = float(res.get("close") or res.get("price") or 0.0)
    pct_v = float(res.get("pct") or 0.0)
    turn_v = float(res.get("turn") or 0.0)
    mv_yi = float(res.get("mv") or 0.0)
    amt_wan = float(res.get("raw_amt_wan") or res.get("amt_wan") or 0.0)
    lw = lw_eval if isinstance(lw_eval, dict) else {}
    sec = sector_info if isinstance(sector_info, dict) else {}
    ru = ruler if isinstance(ruler, dict) else {}

    if df_ohlcv is None or df_ohlcv.empty or len(df_ohlcv) < 25 or cur_px <= 0:
        return None

    O = df_ohlcv["open"].to_numpy(dtype=float)
    H = df_ohlcv["high"].to_numpy(dtype=float)
    L = df_ohlcv["low"].to_numpy(dtype=float)
    C = df_ohlcv["close"].to_numpy(dtype=float)
    V = df_ohlcv["vol"].to_numpy(dtype=float)
    n = len(C)
    cur_px = cur_px if cur_px > 0 else float(C[-1])

    # 1) 严格因果 300 日 160 档三角衰减筹码分布（优先零拷贝复用 calc_chip_metrics 刚算好的状态！）
    bins = 160
    start = max(0, n - 300)
    lo = float(np.min(L[start:])) - 0.01
    hi = float(np.max(H[start:])) + 0.01
    if hi <= lo + 1e-6:
        return None

    _cached_cs = getattr(_TLS, "last_chip_state", None)
    if (
        isinstance(_cached_cs, tuple) and len(_cached_cs) == 5
        and _cached_cs[0] == n
        and _cached_cs[1] == round(float(C[-1]), 4)
        and _cached_cs[2] == round(float(V[-1]), 2)
    ):
        grid = _cached_cs[3]
        chips = _cached_cs[4].copy()
    else:
        grid = np.linspace(lo, hi, bins)
        chips = np.zeros(bins, dtype=float)
        turn_hist = df_ohlcv["turn_hist"].to_numpy(dtype=float) if "turn_hist" in df_ohlcv.columns else np.full(n, np.nan)
        cap_est = (mv_yi * 1e8 / max(cur_px, 0.01) / 100.0) if mv_yi > 0 else max(float(np.mean(V[-20:])) * 35.0, 1.0)
        fallback_t = V / max(cap_est, 1.0)
        raw_t = np.where((~np.isnan(turn_hist)) & (turn_hist > 0), turn_hist / 100.0, fallback_t)
        t_arr = np.clip(raw_t, 0.001, 0.95)

        for i in range(start, n):
            t = float(t_arr[i])
            chips *= (1.0 - t)
            li, hi_i, ci = float(L[i]), float(H[i]), float(C[i])
            if hi_i <= li + 1e-6:
                idx = int(np.clip(np.searchsorted(grid, ci), 0, bins - 1))
                chips[idx] += t
            else:
                mid = (float(O[i]) + hi_i + li + ci) / 4.0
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

    tot = float(np.sum(chips))
    if tot <= 0:
        return None
    probs = chips / tot
    cdf = np.cumsum(probs)

    win_pct = round(float(np.sum(probs[grid <= cur_px])) * 100.0, 1)
    c15 = round(float(grid[int(np.clip(np.searchsorted(cdf, 0.15), 0, bins - 1))]), 2)
    c85 = round(float(grid[int(np.clip(np.searchsorted(cdf, 0.85), 0, bins - 1))]), 2)
    scr_val = round((c85 - c15) / max(c85 + c15, 0.01) * 100.0, 1)

    # 平滑寻峰：精准找到主力主峰成本价，以及是否存在“双峰对峙”
    kernel = np.array([0.15, 0.2, 0.3, 0.2, 0.15])
    smooth = np.convolve(probs, kernel, mode="same")
    peak_idx = int(np.argmax(smooth))
    main_peak_px = round(float(grid[peak_idx]), 2)
    dev_peak_pct = round((cur_px - main_peak_px) / max(main_peak_px, 0.01) * 100.0, 1)

    # V27.2 超短线套牢近/远段精准拆解（0~5%吃肉必经路 vs 5~12%格局天花板，同时保留原+2%~+12%兼容）
    m_ov05 = (grid > cur_px * 1.005) & (grid <= cur_px * 1.05)
    m_ov25 = (grid > cur_px * 1.02) & (grid <= cur_px * 1.05)
    m_ov512 = (grid > cur_px * 1.05) & (grid <= cur_px * 1.12)
    m_ov212 = (grid > cur_px * 1.02) & (grid <= cur_px * 1.12)
    ov_0_5_pct = round(float(np.sum(probs[m_ov05])) * 100.0, 1)
    ov_2_5_pct = round(float(np.sum(probs[m_ov25])) * 100.0, 1)
    ov_5_12_pct = round(float(np.sum(probs[m_ov512])) * 100.0, 1)
    ov_2_12_pct = round(float(np.sum(probs[m_ov212])) * 100.0, 1)
    ov_all_pct = round(float(np.sum(probs[grid > cur_px * 1.015])) * 100.0, 1)
    m_sup010 = (grid >= cur_px * 0.90) & (grid <= cur_px * 1.01)
    sup_0_10_pct = round(float(np.sum(probs[m_sup010])) * 100.0, 1)

    # 识别上方套牢主峰（若上方套牢占比 >= 8%）
    up_mask = grid > cur_px * 1.02
    up_peak_px = 0.0
    if np.any(up_mask) and float(np.sum(probs[up_mask])) >= 0.08:
        up_idxs = np.where(up_mask)[0]
        up_best = up_idxs[int(np.argmax(smooth[up_idxs]))]
        up_peak_px = round(float(grid[up_best]), 2)

    # 识别脚下底峰
    dn_mask = (grid >= cur_px * 0.85) & (grid <= cur_px * 1.01)
    dn_peak_px = main_peak_px
    if np.any(dn_mask) and float(np.sum(probs[dn_mask])) >= 0.10:
        dn_idxs = np.where(dn_mask)[0]
        dn_best = dn_idxs[int(np.argmax(smooth[dn_idxs]))]
        dn_peak_px = round(float(grid[dn_best]), 2)

    # 2) 精准计算第一强压位与第一硬支撑位（综合筹码峰 + 60日前高 + 60日均线 + 生命线/10日线）
    ma10_v = float(np.mean(C[-10:])) if n >= 10 else cur_px
    ma20_v = float(np.mean(C[-20:])) if n >= 20 else cur_px
    ma60_v = float(np.mean(C[-60:])) if n >= 60 else cur_px
    high60_v = round(float(np.max(H[max(0, n - 60):n - 1])), 2) if n >= 5 else round(cur_px * 1.08, 2)
    high20_v = round(float(np.max(H[max(0, n - 20):n - 1])), 2) if n >= 5 else round(cur_px * 1.05, 2)

    # 找近40日内爆量长阴高点作为套牢反压参考
    v20_avg = float(np.mean(V[max(0, n - 25):n])) if n >= 5 else 1.0
    bear_hi_px = 0.0
    for k in range(max(0, n - 40), n - 1):
        if C[k] < O[k] * 0.97 and V[k] >= v20_avg * 1.6 and H[k] > cur_px * 1.02:
            if bear_hi_px == 0.0 or H[k] < bear_hi_px:
                bear_hi_px = round(float(H[k]), 2)

    res_cands = []
    if up_peak_px > cur_px * 1.038 and ov_2_12_pct >= 12.0:
        res_cands.append((up_peak_px, "头顶套牢重峰"))
    if bear_hi_px > cur_px * 1.038:
        res_cands.append((bear_hi_px, "前期放量阴线高点"))
    if ma60_v > cur_px * 1.038:
        res_cands.append((round(ma60_v, 2), "60日季线压制"))
    if high20_v > cur_px * 1.038:
        res_cands.append((high20_v, "近20日箱体前高"))
    if high60_v > cur_px * 1.025:
        res_cands.append((high60_v, "近60日波段前高"))

    if res_cands:
        res_cands.sort(key=lambda x: x[0])
        first_res_px, first_res_src = res_cands[0]
    else:
        first_res_px, first_res_src = round(cur_px * 1.12, 2), "创近期新高(头顶无历史套牢)"

    up_space_pct = round((first_res_px - cur_px) / cur_px * 100.0, 1)

    # 第一硬支撑位
    stop_line_v = float(ru.get("stop_line") or round(cur_px * 0.965, 2))
    sup_cands = []
    if dn_peak_px <= cur_px * 1.005 and dn_peak_px >= cur_px * 0.88:
        sup_cands.append((dn_peak_px, "筹码底峰成本"))
    if ma10_v <= cur_px * 1.005 and ma10_v >= cur_px * 0.90:
        sup_cands.append((round(ma10_v, 2), "10日均线"))
    if ma20_v <= cur_px * 1.005 and ma20_v >= cur_px * 0.88:
        sup_cands.append((round(ma20_v, 2), "20日生命线"))
    if sup_cands:
        sup_cands.sort(key=lambda x: x[0], reverse=True)
        first_sup_px, first_sup_src = sup_cands[0]
    else:
        first_sup_px, first_sup_src = round(stop_line_v, 2), "风控硬止损线"

    dn_risk_pct = round(max((cur_px - stop_line_v) / cur_px * 100.0, 2.5), 1)
    rr_space = round(up_space_pct / max(dn_risk_pct, 1.0), 2)

    # 3) 近 10 日涨跌吸筹量比（UDV10）
    udv10 = 1.0
    if n >= 12:
        up_vs, dn_vs = [], []
        for k in range(n - 10, n):
            if C[k] >= C[k - 1]:
                up_vs.append(float(V[k]))
            else:
                dn_vs.append(float(V[k]))
        avg_u = float(np.mean(up_vs)) if up_vs else 0.0
        avg_d = float(np.mean(dn_vs)) if dn_vs else max(avg_u * 0.5, 1.0)
        udv10 = round(avg_u / max(avg_d, 1.0), 2) if avg_u > 0 else 0.6

    # 4) 筹码形态判定
    has_dual_peak = bool(up_peak_px > cur_px * 1.04 and ov_2_12_pct >= 18.0 and sup_0_10_pct >= 25.0)
    if scr_val <= 11.5 and ov_2_12_pct <= 12.0 and dev_peak_pct <= 12.0:
        chip_shape = "低位单峰高度密集"
    elif scr_val <= 16.0 and ov_2_12_pct <= 16.0 and dev_peak_pct <= 15.0:
        chip_shape = "主力筹码较集中"
    elif has_dual_peak:
        chip_shape = "上下双峰夹击(上方压顶)"
    elif dev_peak_pct >= 16.0:
        chip_shape = "偏离主峰高位获利发散"
    elif ov_2_12_pct >= 22.0:
        chip_shape = "上方套牢筹码压顶"
    else:
        chip_shape = "筹码中等分散"

    # 5) 拉升轻重度综合评分（0~100，4维真实数据证据链）
    ease_sc = 50
    ev_good, ev_bad = [], []

    # 维度①：头顶套牢盘（V27.2 近0~5%超短吃肉路 + 远5~12%格局天花板双段拆解）
    _ov_split_cn = f"近0~5%套{ov_0_5_pct}% / 远5~12%套{ov_5_12_pct}%"
    if ov_2_12_pct <= 8.0:
        ease_sc += 20
        ev_good.append(f"头顶套牢极轻（{_ov_split_cn}，合计{ov_2_12_pct}%真空无抛压）")
    elif ov_2_12_pct <= 15.0:
        ease_sc += 10
        ev_good.append(f"头顶套牢较轻（{_ov_split_cn}，合计{ov_2_12_pct}%抛压可控）")
    elif ov_2_12_pct >= 25.0:
        ease_sc -= 22
        if ov_0_5_pct >= 15.0:
            ev_bad.append(f"近区吃肉路堵车（{_ov_split_cn}，合计{ov_2_12_pct}%一拉就遇解套砸盘）")
        else:
            ev_bad.append(f"近0~5%较轻({ov_0_5_pct}%)但远5~12%重压({ov_5_12_pct}%)，防提前抢跑回落")
    else:
        ease_sc -= 8
        ev_bad.append(f"头顶存在中等套牢阻力（{_ov_split_cn}，合计{ov_2_12_pct}%）")

    # 维度②：脚下锁仓 + 10日吸筹量比
    if sup_0_10_pct >= 55.0 and scr_val <= 14.0:
        ease_sc += 12
        ev_good.append(f"脚下-10%~0%堆了{sup_0_10_pct}%锁仓筹码(集中度{scr_val})")
    elif sup_0_10_pct < 25.0:
        ease_sc -= 10
        ev_bad.append(f"脚下筹码支撑偏薄(仅{sup_0_10_pct}%)，跌下来承接弱")

    if udv10 >= 1.25:
        ease_sc += 10
        ev_good.append(f"近10日阳线吸筹量比{udv10}倍（涨放量跌缩量）")
    elif udv10 < 0.85:
        ease_sc -= 10
        ev_bad.append(f"近10日吸筹量比仅{udv10}倍（下跌放量反弹无量）")

    # 维度③：盈亏空间比与主峰偏离度
    if rr_space >= 1.8:
        ease_sc += 8
        ev_good.append(f"距第一压力位({first_res_px:.2f})还有+{up_space_pct}%空间(盈亏比{rr_space}:1)")
    elif rr_space < 1.0:
        ease_sc -= 14
        ev_bad.append(f"距第一压力位({first_res_px:.2f})仅+{up_space_pct}%，盈亏比仅{rr_space}:1（空间太窄）")

    if dev_peak_pct >= 15.0:
        ease_sc -= 12
        ev_bad.append(f"现价已高于主峰成本+{dev_peak_pct}%，获利盘厚易随时兑现")

    # 维度④：老王明暗盘交叉虚实印证 + 板块活跃度
    lw_tier = str(lw.get("tier") or "none")
    has_lw = bool(lw.get("has_lw"))
    if has_lw:
        mp_w = float(lw.get("mp_wan") or 0.0)
        ap_w = float(lw.get("ap_wan") or 0.0)
        tp_v = lw.get("tot_pct")
        tp_s = f"(占成交{tp_v:+.1f}%)" if tp_v is not None else ""
        if lw_tier == "red":
            ease_sc -= 25
            ev_bad.append(f"老王明盘{_fmt_wan_cn(mp_w)}/暗盘{_fmt_wan_cn(ap_w)}{tp_s}主力撤退或明拉暗砸，严防诱多")
        elif lw_tier == "green":
            ease_sc += 14
            ev_good.append(f"老王明盘{_fmt_wan_cn(mp_w)}/暗盘{_fmt_wan_cn(ap_w)}{tp_s}真金进场锁筹")
        elif lw_tier == "yellow":
            ease_sc -= 4
            ev_bad.append(f"老王资金轻度分歧{tp_s}，需防盘中洗盘")
    else:
        ev_bad.append("尚未查老王明暗盘，主力临盘真假待确认")

    if sec.get("is_lone_wolf"):
        ease_sc -= 8
        ev_bad.append("所属行业今日偏弱孤狼，缺板块资金助攻易冲高回落")
    elif int(sec.get("peer_sig_cnt") or 0) >= 2:
        ease_sc += 6
        ev_good.append(f"同行业有{int(sec['peer_sig_cnt'])}只共振走强，有板块效应助攻")
    if 0 < amt_wan < 5000.0:
        ease_sc -= 6
        ev_bad.append(f"当日成交额仅{amt_wan/10000:.2f}亿偏冷清，谨防横盘磨人")

    ease_sc = int(min(max(ease_sc, 5), 98))
    if lw_tier == "red":
        pull_grade, pull_tone = "⛔ 主力出逃·拉升受阻", "bad"
    elif ov_2_12_pct >= 25.0:
        pull_grade, pull_tone = "🧱 上方重压·需消化套牢", "bad"
    elif ease_sc >= 72:
        pull_grade, pull_tone = "🧱 轻压易拉·阻力小", "good"
    elif ease_sc >= 48:
        pull_grade, pull_tone = "🧱 中压看承接·阻力适中", "warn"
    else:
        pull_grade, pull_tone = "🧱 压顶偏重·防冲高回落", "bad"

    # 6) 拼接 4 段有凭有据的大白话体检正文
    dev_desc = (
        f"仅高于主峰+{dev_peak_pct}%（紧贴主力成本安全垫）" if 0 <= dev_peak_pct <= 8.0
        else (f"低于主峰{dev_peak_pct}%（处于成本下方，上攻需先过主峰）" if dev_peak_pct < 0
              else (f"已高于主峰+{dev_peak_pct}%（获利盘偏厚，追高性价比下降）" if dev_peak_pct >= 14.0
                    else f"高于主峰+{dev_peak_pct}%（处于温和脱离成本区）"))
    )
    chip_text = (
        f"【{chip_shape}】集中度 {scr_val}，获利盘 {win_pct:.0f}%。70% 核心筹码集中在 "
        f"{c15:.2f}~{c85:.2f}，主力主峰成本 {main_peak_px:.2f}；现价 {cur_px:.2f} {dev_desc}。"
    )
    pressure_text = (
        f"近0~5%吃肉路套牢 {ov_0_5_pct}% ｜ 远5~12%天花板套牢 {ov_5_12_pct}%（+2%~+12%合 {ov_2_12_pct}%，全上方 {ov_all_pct}%），"
        f"第一强压在 {first_res_px:.2f}（{first_res_src}，距现价 +{up_space_pct}%）；"
        f"脚下-10%~0%筹码厚度 {sup_0_10_pct}%，第一硬支撑 {first_sup_px:.2f}（{first_sup_src}），"
        f"实测盈亏空间比 {rr_space}:1。"
    )
    reasons_join = []
    if ev_good:
        reasons_join.append("有利依据：" + "；".join(ev_good[:3]))
    if ev_bad:
        reasons_join.append("阻力/风险：" + "；".join(ev_bad[:3]))
    ease_text = f"【{pull_grade} · 轻重度{ease_sc}分】" + " ｜ ".join(reasons_join) + "。"

    # 价位红绿禁区（明确告诉哪里适合买、哪里绝不适合追、破哪必走）
    b_lo = float(ru.get("buy_lo") or round(max(first_sup_px, cur_px * 0.985), 2))
    b_hi = float(ru.get("buy_hi") or round(cur_px * 0.995, 2))
    chase_ban_px = round(min(first_res_px * 0.985, main_peak_px * 1.12), 2)
    if chase_ban_px <= cur_px * 1.01:
        chase_ban_px = round(cur_px * 1.03, 2)
    if lw_tier == "red" or rr_space < 0.9:
        zone_text = (
            f"当前不适合买！{'明暗盘资金亮红灯出逃' if lw_tier == 'red' else '距第一压力位空间过窄且盈亏比不足'}，"
            f"强买性价比偏低；只有等消化 {first_res_px:.2f} 压力且明暗盘健康后再看，破 {stop_line_v:.2f} 严禁抄底。"
        )
    else:
        zone_text = (
            f"🟢 适合低吸区：{b_lo:.2f}~{b_hi:.2f}（贴近支撑垫且盈亏比最优）；"
            f"🔴 不适合追高：{chase_ban_px:.2f} 以上（逼近 {first_res_px:.2f} 压力带，追进上涨空间变窄易回落）；"
            f"破 {stop_line_v:.2f} 说明筹码底峰失守必须离场。"
        )

    # 7) 压缩为 24 档横向筹码峰图数据（专供前端「📊 筹码峰分布图」直出）
    n_bars = 24
    # 聚焦现价上下合理视窗（包含 95% 筹码区间，避免远古极值把柱子压扁）
    c03 = float(grid[int(np.clip(np.searchsorted(cdf, 0.03), 0, bins - 1))])
    c97 = float(grid[int(np.clip(np.searchsorted(cdf, 0.97), 0, bins - 1))])
    v_lo = min(c03, cur_px * 0.92, stop_line_v * 0.98)
    v_hi = max(c97, cur_px * 1.10, first_res_px * 1.02)
    edges = np.linspace(v_lo, v_hi, n_bars + 1)
    chip_bars = []
    for bi in range(n_bars):
        e0, e1 = float(edges[bi]), float(edges[bi + 1])
        bm = (grid >= e0) & (grid < e1 if bi < n_bars - 1 else grid <= e1)
        w_pct = round(float(np.sum(probs[bm])) * 100.0, 2)
        mid_p = round((e0 + e1) / 2.0, 2)
        chip_bars.append({
            "px": mid_p,
            "pct": w_pct,
            "kind": "win" if mid_p <= cur_px else "trap",
        })

    return {
        "chip_shape": chip_shape,
        "scr": scr_val,
        "winner": win_pct,
        "main_peak_px": main_peak_px,
        "chip70_lo": c15,
        "chip70_hi": c85,
        "dev_peak_pct": dev_peak_pct,
        "ov_0_5_pct": ov_0_5_pct,
        "ov_2_5_pct": ov_2_5_pct,
        "ov_5_12_pct": ov_5_12_pct,
        "ov_2_12_pct": ov_2_12_pct,
        "ov_all_pct": ov_all_pct,
        "sup_0_10_pct": sup_0_10_pct,
        "first_res_px": first_res_px,
        "first_res_src": first_res_src,
        "up_space_pct": up_space_pct,
        "first_sup_px": first_sup_px,
        "first_sup_src": first_sup_src,
        "dn_risk_pct": dn_risk_pct,
        "rr_space": rr_space,
        "udv10": udv10,
        "ease_score": ease_sc,
        "pull_grade": pull_grade,
        "pull_tone": pull_tone,
        "chase_ban_px": chase_ban_px,
        "chip_text": chip_text,
        "pressure_text": pressure_text,
        "ease_text": ease_text,
        "zone_text": zone_text,
        "chip_profile": {
            "cur_px": round(cur_px, 2),
            "main_peak_px": main_peak_px,
            "first_res_px": first_res_px,
            "first_sup_px": first_sup_px,
            "chip70_lo": c15,
            "chip70_hi": c85,
            "ov_0_5_pct": ov_0_5_pct,
            "ov_2_5_pct": ov_2_5_pct,
            "ov_5_12_pct": ov_5_12_pct,
            "ov_2_12_pct": ov_2_12_pct,
            "sup_0_10_pct": sup_0_10_pct,
            "bars": chip_bars,
        },
    }

def _sync_runtime_configs_from_rules():
    """将 STRATEGY_RULES 唯一真源同步到 V25_MODE_PROFILES 与 SYS1_PLUGIN_CONFIG（含热重载支持）"""
    r_s1a = get_pool_rule("S1A")
    r_s1b = get_pool_rule("S1B")
    rm_cfg = STRATEGY_RULES.get("risk_modes") or {}
    for mk, prof in V25_MODE_PROFILES.items():
        if mk in rm_cfg:
            prof["max_pos"] = int(rm_cfg[mk].get("max_pos", prof["max_pos"]))
            if isinstance(rm_cfg[mk].get("weights"), dict):
                prof["weights"] = dict(rm_cfg[mk]["weights"])
        prof["dip_ratio"] = round(_pct_to_ratio(r_s1b["limit_buy_pct"]), 4)
        prof["dip_deep_ratio"] = round(_pct_to_ratio(r_s1b["buy_floor_pct"]), 4)
        prof["stop_ratio"] = round(_pct_to_ratio(r_s1a["stop_pct"]), 4)
    SYS1_PLUGIN_CONFIG["entry"]["dip_ratio"] = round(_pct_to_ratio(r_s1b["limit_buy_pct"]), 4)
    SYS1_PLUGIN_CONFIG["entry"]["dip_deep_ratio"] = round(_pct_to_ratio(r_s1b["buy_floor_pct"]), 4)
    SYS1_PLUGIN_CONFIG["entry"]["band_hi_ratio"] = round(_pct_to_ratio(r_s1a["chase_ban_pct"]), 4)
    SYS1_PLUGIN_CONFIG["exit"]["stop_ratio"] = round(_pct_to_ratio(r_s1a["stop_pct"]), 4)
    SYS1_PLUGIN_CONFIG["exit"]["stop_pct"] = float(r_s1a["stop_pct"])
    for mk, rmc in SYS1_PLUGIN_CONFIG["risk_modes"].items():
        if mk in rm_cfg:
            rmc["max_pos"] = int(rm_cfg[mk].get("max_pos", rmc["max_pos"]))
            if isinstance(rm_cfg[mk].get("weights"), dict):
                rmc["weights"] = dict(rm_cfg[mk]["weights"])


_sync_runtime_configs_from_rules()


# ==============================================================================
# V47.2 GitHub 发布栏 (Releases) 自动 TXT 升级/门禁排查报告引擎（零外部依赖 · 兼容 .git/config 令牌提取）
# ==============================================================================
DIAG_REPORT_REL_PATH = "docs/upgrade_diag_report.txt"
AUDIT_GATE_LAST_PATH = "docs/audit_gate_last.txt"


def extract_github_token_and_repo_py(base_dir: str = "."):
    """自动从环境变量或 GitHub Actions checkout 写入的 .git/config 提取 token 与 owner/repo"""
    import base64 as _b64
    token = (
        os.environ.get("GITHUB_TOKEN", "").strip()
        or os.environ.get("GH_TOKEN", "").strip()
        or os.environ.get("DWL_GH_TOKEN", "").strip()
    )
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    git_cfg_candidates = [
        os.path.join(base_dir, ".git", "config"),
        os.path.join(os.getcwd(), ".git", "config"),
    ]
    for cfg_p in git_cfg_candidates:
        if not os.path.isfile(cfg_p):
            continue
        try:
            raw_cfg = open(cfg_p, "r", encoding="utf-8", errors="ignore").read()
            if not repo:
                m_r = re.search(r"github\.com[:/]([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:\.git)?\s*$", raw_cfg, re.M)
                if m_r:
                    repo = m_r.group(1).strip()
            if not token:
                m_eh = re.search(r"extraheader\s*=\s*AUTHORIZATION:\s*basic\s+([A-Za-z0-9+/=]+)", raw_cfg, re.I)
                if m_eh:
                    dec = _b64.b64decode(m_eh.group(1)).decode("utf-8", errors="ignore")
                    if ":" in dec:
                        token = dec.split(":", 1)[1].strip()
            if not token:
                m_u = re.search(r"https://[^:@/]+:([^@/]+)@github\.com/", raw_cfg)
                if m_u:
                    token = m_u.group(1).strip()
        except Exception:
            pass
    return token, repo


def publish_github_diag_release_py(
    report_text: str,
    ver_short: str = "",
    status: str = "OK",
    base_dir: str = ".",
    only_if_missing: bool = False,
):
    """写盘 docs/upgrade_diag_report.txt 并向 GitHub Releases (发布栏) 发布/更新可直接点击下载的 .txt 附件"""
    import urllib.request as _ureq
    import urllib.parse as _uparse
    import urllib.error as _uerr

    v_short = (ver_short or SYSTEM_VERSION or "V47.6").strip()
    m_vs = re.search(r"V\d+\.\d+", v_short, re.I)
    if m_vs:
        v_short = m_vs.group(0).upper()
    out_file = os.path.join(base_dir, DIAG_REPORT_REL_PATH)
    try:
        os.makedirs(os.path.dirname(out_file), exist_ok=True)
        tmp_f = out_file + ".tmp"
        with open(tmp_f, "w", encoding="utf-8") as wf:
            wf.write(report_text)
        os.replace(tmp_f, out_file)
    except Exception as _we:
        print(f"ℹ️ 本地写盘排查报告跳过: {_we}", flush=True)

    token, repo = extract_github_token_and_repo_py(base_dir=base_dir)
    if not token or not repo or "/" not in repo:
        return False

    is_fail = str(status or "").upper() not in ("OK", "PASS", "SUCCESS")
    tag_name = f"upgrade-diag-{v_short}"
    asset_name = f"DWL_Upgrade_Diag_{v_short}{'_FAIL' if is_fail else ''}.txt"
    bj_now = datetime.datetime.utcnow() + datetime.timedelta(hours=8)
    bj_str = bj_now.strftime("%Y-%m-%d %H:%M:%S")
    rel_title = (
        f"🚨 {v_short} 升级/门禁异常排查报告 ({bj_str} · 点下方 Assets 下载 TXT)"
        if is_fail else
        f"🩺 {v_short} 升级与十关排查报告 ({bj_str} · 点下方 Assets 下载 TXT)"
    )
    raw_dl_url = f"https://raw.githubusercontent.com/{repo}/main/{DIAG_REPORT_REL_PATH}"
    preview_txt = report_text if len(report_text) <= 60000 else (report_text[:60000] + "\n...(完整内容请下载下方 TXT 附件)")
    rel_body = (
        f"📥 **手机一键下载排查 TXT**：直接滑到本条发布底部的 **Assets（资源）** 栏，点击 **`{asset_name}`** 即可下载发给助手排查。\n"
        f"🔗 备用直链（仓库同步版）：[{asset_name}]({raw_dl_url})\n\n"
        f"---\n```text\n{preview_txt}\n```"
    )

    headers_json = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": "DWL-Diag-Publisher-V472",
    }

    def _api_call(url, method="GET", data_bytes=None, extra_headers=None):
        hdrs = dict(headers_json)
        if extra_headers:
            hdrs.update(extra_headers)
        req = _ureq.Request(url, data=data_bytes, headers=hdrs, method=method)
        with _ureq.urlopen(req, timeout=14) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return json.loads(raw) if raw.strip() else {}

    try:
        rel_obj = None
        try:
            rel_obj = _api_call(f"https://api.github.com/repos/{repo}/releases/tags/{_uparse.quote(tag_name)}")
        except _uerr.HTTPError as he:
            if he.code != 404:
                raise
        if rel_obj and rel_obj.get("id"):
            if only_if_missing and not is_fail:
                existing_assets = rel_obj.get("assets") or []
                if any(str(a.get("name") or "") == asset_name for a in existing_assets):
                    return True
            rel_id = rel_obj["id"]
            rel_obj = _api_call(
                f"https://api.github.com/repos/{repo}/releases/{rel_id}",
                method="PATCH",
                data_bytes=json.dumps({
                    "name": rel_title,
                    "body": rel_body,
                    "draft": False,
                    "prerelease": False,
                }, ensure_ascii=False).encode("utf-8"),
            )
        else:
            rel_obj = _api_call(
                f"https://api.github.com/repos/{repo}/releases",
                method="POST",
                data_bytes=json.dumps({
                    "tag_name": tag_name,
                    "target_commitish": "main",
                    "name": rel_title,
                    "body": rel_body,
                    "draft": False,
                    "prerelease": False,
                }, ensure_ascii=False).encode("utf-8"),
            )
        rel_id = rel_obj.get("id")
        if not rel_id:
            return False
        for old_a in (rel_obj.get("assets") or []):
            old_nm = str(old_a.get("name") or "")
            if old_a.get("id") and (old_nm == asset_name or old_nm.startswith(f"DWL_Upgrade_Diag_{v_short}")):
                try:
                    _api_call(f"https://api.github.com/repos/{repo}/releases/assets/{old_a['id']}", method="DELETE")
                except Exception:
                    pass
        up_url = f"https://uploads.github.com/repos/{repo}/releases/{rel_id}/assets?name={_uparse.quote(asset_name)}"
        _api_call(
            up_url,
            method="POST",
            data_bytes=report_text.encode("utf-8"),
            extra_headers={"Content-Type": "text/plain; charset=utf-8"},
        )
        print(f"✅ 已发布 GitHub Releases 排查报告附件: {asset_name} (tag={tag_name})", flush=True)
        return True
    except Exception as _pe:
        print(f"ℹ️ GitHub Releases 排查报告上传提示（不影响主流程）: {_pe}", flush=True)
        return False
