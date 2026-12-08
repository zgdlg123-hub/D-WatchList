#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
朋友模型《龙头量化选股平台 V1》穿越 6 年牛熊（2020–2025）全主板独立实测引擎
================================================================================
审计原则（29人投研、组合数学与终端工程委员会铁律）：
  1) 纯沪深主板（60xxxx / 00xxxx），严排双创/北交所/ST/退市/上市<60日次新
  2) 100% 严格因果（零未来函数）：信号日 T 收盘计算特征，T+1 执行买入，T+2 起才可卖出
  3) 严格剔除 T+1 一字涨停（买不到）与 T+k 一字跌停（顺延卖），每笔硬扣双边 0.20% 费用
  4) 一键输出四维实测战报（A原版还原 / B嫁接我方纪律 / C精华因子增益 / D逐年牛熊+3仓资金曲线+按日IC）

用法示例：
  python backtest_friend_dragon_6y.py                       # 完整 6 年全主板 3199 只
  python backtest_friend_dragon_6y.py --max-stocks 300      # 快速 300 只冒烟测试
  python backtest_friend_dragon_6y.py --synthetic-test      # 本地离线合成数据自检
================================================================================
"""

import argparse
import base64
import datetime
import json
import math
import os
import sys
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

# ==============================================================================
# 1. 从朋友《龙头量化选股平台 V1》源码 1:1 提取的通达信行业/细分映射表（5231 只）
# ==============================================================================
HYN = ["化工", "电气设备", "工业机械", "元器件", "医药", "汽车类", "软件服务", "半导体", "医疗保健", "建筑", "通用机械", "有色", "通信设备", "环境保护", "食品饮料", "纺织服饰", "商业连锁", "房地产", "电器仪表", "农林牧渔", "电力", "家用电器", "互联网", "IT设备", "建材", "家居用品", "传媒娱乐", "钢铁", "文教休闲", "航空", "广告包装", "证券", "运输设备", "仓储物流", "供气供热", "银行", "交通设施", "石油", "运输服务", "酿酒", "工程机械", "造纸", "矿物制品", "化纤", "煤炭", "旅游", "多元金融", "综合类", "日用化工", "商贸代理", "水务", "船舶", "酒店餐饮", "公共交通", "电信运营", "保险"]
RSN = ["—", "汽车零部件", "通用设备", "软件服务", "专用设备", "半导体", "化学制品", "电网设备", "化学制药", "光学光电", "电力", "生物制品", "医疗器械", "环境治理", "消费电子", "电池", "通信设备", "塑料", "房地产开发", "化学原料", "家居用品", "自动化设备", "光伏设备", "中药", "IT设备", "元器件", "工业金属", "农用化工", "军工电子", "服装家纺", "医疗服务", "证券", "物流", "包装印刷", "其他电子", "基础建设", "一般零售", "航空装备", "装饰建材", "工程咨询服务", "医药商业", "专业工程", "云服务", "电子化学品", "酿酒", "纺织制造", "航运港口", "食品加工", "公路铁路", "专业服务", "轨交设备", "广告营销", "风电设备", "化纤", "稀有金属", "燃气", "出版业", "饮料乳品", "造纸", "金属新材料", "地方性银行", "旅游", "工程机械", "多元金融", "环保设备", "煤炭开采", "电机制造", "游戏", "普钢", "小家电", "其他发电设备", "家电零部件", "装修装饰", "水泥", "养殖业", "贸易", "电子商务", "影视院线", "休闲食品", "饲料", "文娱用品", "玻璃玻纤", "农产品加工", "综合类", "石油化工", "种植业", "橡胶", "日用化工", "商业物业经营", "教育培训", "能源金属", "摩托车及其他", "调味品", "全国性银行", "饰品", "水务", "地面兵装", "电信服务", "通信工程", "航空机场", "商用车", "油服工程", "广播电视", "贵金属", "特钢", "航海装备", "白色家电", "航天装备", "数字媒体", "非金属材料", "动物保健", "房产服务", "酒店餐饮", "乘用车", "冶钢原料", "黑色家电", "厨卫电器", "房屋建设", "汽车服务", "焦炭加工", "渔业", "专业连锁", "油气开采", "产业互联网", "环境监测", "保险", "林业", "医疗美容", "体育"]
HYMAP_Z = (
    "eNpFfQnW3jau7JZEQpyWEzuOE7eddKaXdlb/WFUo3DjnPzjSJ4oEMbNIPc/9rz3/9q8gnv78/PxCaha1ns/9M6n9/NM+kTr3mZ/0"
    "6KX/JdWenyNI9ee3fki9bqWt56f+jdR5vvQf9LInHv6ut0ux5T7ah/6B1PQTfT3/efTEfj7fNkEdt3xfOdCNS7W61p/TBqn3mW2S"
    "Gs+P9x+oGltUy3Gef9Ch53mLB+9w/959+6y7NfJRvR/j+a3x7pjm1dhFndb6R7H0+fD8Tqrd9nh39tvKd1LxfHx0bbj3cz6/Pr+R"
    "2u79rJGvx0+s4sve7Wkc0T7t6X9osjxHZ7ov57TOu+3xONpo7ccepOJ572yDGsmhdsf2e/+b1Gpv+53UvoPSEx5lu33+f/cfWm1t"
    "tZ9BXbn42r+T2jlbL9+9SLUrL7pm3r8PevCB1Pt8bf+SWs/39oUU+vYHqZM9eG8DP3AG3yuJ4sZ7h/RD4++u/H2mkLxX/pLqT/bv"
    "vW/PljnLfKKjB7+SGjne98qkZvDtu30OvqNfPjeM/L0DPu2/FJd93/yN4rKT9xi13gupUp8HR/I3qfF8olaMe+9D/3+kLJ1XHnKO"
    "Blv4QspzNErLxpX0bO+O19d2cnLckfcOaRp35J1SMu7INTPjjvdT4+/6m+MYfSQ3xh35n/1nUju5Ma4O5hNh3o+rg9nn6Mn7cWdf"
    "Mz3idV9iekSlgyN2cnxcbcxrd1q/6neXvb72pi6Md5gb76xr62rFn6R2zswV4ttbXrsM7E1Ub7v9RSo8yvs6SfEYw3N0pb1nK9t8"
    "GSel+CpFWr1xdfpj50zP8Mjn6zmfQwbgUtPzNlf9brdovLZgFsnJ1dy/1S9HBqnwrK55p5BzeQeZfdk9dX/smZZh7OrpeczdU3N0"
    "+vMl2N6J1IBxRt2d7tVZ7vPZ7VNXK24Zo9ITt09FRUrxvHKnJ+aVgb/bT6R2jmM+tmaXfcndeW2ptGxeK7jjCynzal4plrW9ptPP"
    "lq7OK7Hi1ewzrdm8XuPEIXWeD+0XGVu/I1p6nHkl9oOeuDP6obG9sIRNSiz7FyulZN5WpbWY3uzBsEbNq2af1d6Vpj9ikrLvmXeq"
    "sy93av5+/kdz31I/5u2gZmbepmV35yyuXR+g2ZrrSf8xV08rOq9sfBOf10oLN5ft7ly2f7e51OQrfs+30LWeujp3eOS7ZnDbts+9"
    "zb9Ts3+an7hy9T2vgX/sy5Whvxp7cGVI/FuPffd67HvWlf4vfZGK7P26v5JFX3zmC6n9/NH/IXWePxqp9qT9uzOU9uBqb/Z5XYv5"
    "pevaSB6sazFlwy6nqhXzeV1Z+739B1S3t1q9peVf11do5KtfPQm20h0zLMQvTdSqa9t9uV5DurWipfVZV+qClmtdqVO8sSpWWddO"
    "iuPr2klxcl35k16uy+Zs+cpf/u5auHzHNcuS8QUDSGu2xqxnL3+D4xi7nrWUrCuTyZercB86+1I2bE1b7zWrV8tSstZKv7Cu/GUr"
    "V/7u2Bm0dM/vlbV8Yo+Mm9aVNen52ttvu9ZMMr7Kmq2yZuvYd69rzXLezvWJTb+baV/WsW9c1zt/CXLjeD5o5egrrno8X2OR6lcH"
    "B6lIudqP5wMe/soEqNu1fKK19nLk+45B2r3LY9/o4PnIqHTfvz1/t1Oy4WWkH1BGzRtN+/ONVPfveqRF2rdv0oXd7Qd3t/fb1+p9"
    "Dl4LRw/7Sp2szw7Lxg7P1g5rwI5z7/IdNwb+1JAl3ClKyd4DfX9JzaLsyzZczoP5vVPpa9M6s6d92b6SkxyfNQvLXmhfaZI92Fea"
    "NPt7WU6vaJh/275oX7ZJdvd2zLC3o/+9rVF7r7Q+e9uz7ythHztbvp3PJ07N/nGksK9dk93YJU37WMb3cfxyYDY4C8gb9LbzWE4R"
    "1fnaSN+NePZ/zz+kLPenvCRM7H+f/5Bq2YPTqr0rYaN/ITX8bLPXPc3WgorCmTkV/50rV639TSrSW507amV8p5tr585F9g9+lXnK"
    "KWsGBim7O9H8tpuNiS8HfpXzdq6F01yemGkFzvWrinjOlT/lPed1hnHe49/dV8obXOVOyTmj+22Vu5zrdSWnBxYuf7c9M8Ne4yAv"
    "oy4cWLikqpXrf3Pk1+rls9fq/cgo8lzX2YIcmidjhisQaXPOdRuKD84Kc/xKtiKjc+U5R7ksf1eELBEV152rrMkXqJ5a2Y6HzoZ1"
    "+krqpE08x3p+jjXgXGblHJ16L+wfPeI5+WyD/6fvadArznRDjkqJuNRQ5nCpqRznUghaP5Ha8pKXOtfr/wXqDoGxwKWaZPdSXba9"
    "wUMxur5/U6MuNet36e0vtaXdl0LMReo2kP3r1fK9+OeVS1Ahi3SpUdRUxHOp9fzbfiO1q5UjvjQEItT9S6V3vlSXtb1Uau2lXo8y"
    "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"
    "tX+Ssl99r4aJ9y/qKlhVuNROy1XYCjghX+vV526NenuukF/q9dv6yFgKKAv5srfn+uWlPL/v1VrleW88KWtvOEN7w/P7hi3w65Xb"
    "Sy33IOzp3rBFf1/L/fu21IUXA6HkvPd1skjv+ypdv9TIePx9p3lV+erLfJXzMaq90YsKv21UT4fj7HcUD8bKfOYdiUK6lO0unLgi"
    "gHe2tNnv7CmT7wyP/Gpo9m/OemJlBP/OrIFeyjnTWzHwu6r3q7un6zXXljPrd9navsvW+12uC1y2qJbWActgVfxSmU5eyvbqLW18"
    "98ic873aKP1498rI8t3F56uNymbfUxJx7J3fY5v4nrA0HecfL9Zxup6dHu9Z5lD5UMwLVyg73in7Mh5XEhCXq5VxpUv1EiB11L9x"
    "A0vFdaM5FwJ65z96tjlPGa6Ad+B4/OxKrQCOR9YWOJ6PjIeuMPnZXu9gRP4zKfN0dNdaBirgeW2pXnwpR1BA9OQTkSWpDkSPOD6i"
    "e+RG9HQgehTrjRhuOar3sYpy/DeIxCD1OpMDykeZ63gTudeB90lOXn3jmlwX3kfP2ksC75PvIEpP107GiYO4DPJ0NPNgZCW/A/mT"
    "zxL58xcp26ExLBFjLK05XGrX3WPeT3tiYIBk/wYjWj4xHbkBDZTcnSMjrVEZ6ZjLvTca6FKOaGEEFKtch53SDlyQqfB4r14qjhhX"
    "L//sHDkiWsbywytOl9rm/XImhxBduQEwRcm13T3y8pdjv8RzgrIvA+JIFniUvxy75nyftEijMlKgkLiG1oFC8rWwHFwNJY6nD9eG"
    "LzUzUgUe6ZO4e2zHgUdSpDCJPfxEKhEpHVGJ5m0+iRViHcbXLE2oQaimBYySLNc0xvDqjiuzqI9pZmaLuvamJwZuSTMDn/qjWmnL"
    "7+i5Ansp1xSAYPqN9mB21xSAZVKUMdEbWoZ5PaLqIEQ1keOzn5TdyfT/OylLyQzbA6CaxKvpdasOfFPyqrwk8E2q5s2rf6o7Aukk"
    "e3CFOOP2+bb0TPN1dDjhlCkb87Vnn+/QWselElF2qVy/vJSjkfkWn+/Ey56ikJ88GI6qpld4L+XYdlZ9FwirHNtVGre3nx/jM6nj"
    "+aXW8olpfzSnJRH4q+TufOua/duc9hDAZHHVo8/pPAWYLPmKuRLZ2oHOkobOFXXX8dpcjp+B3VLcNK+uyv4Bu6XoH9gtosI6EFs5"
    "3m3/JsQWe3D1Mmd6T8/bdowJ7NaX0LWTMfoszwkUlynHKvMkGvdSr+ecnpNvO7ni1IHxkv2bxxkzwghl6pB/aSgyJnm6ZQREX7UC"
    "s0ob12NpB9rLvztClHUguxQXA9kljVrN1RRgvPKJlohaRJM5C8B4SZqA8ZJlxZKSbCeQXYrrVnd0vRhpH1LVcndGD4yXLBwwXpL7"
    "1V1nXRWpAu2V74ju90auql7K9YjFlUK+NxJN1Vc4OwYCTPIHBJhyyUVtJNdex9nrtT1dxrJfappDzC/ZgzfX/S5l77xG92wxGPhE"
    "ynIK9Fj2YDj/XcS8B6njEU1HKMCREYXZgSOTJK7yjWtW/6ajB2DLfslnq39XUCXtazmvWKvnOtNatgzr6pYkeyFvpCYDjeYntuVg"
    "OeLB0mf2ZffUrVUaBVxaysue9YRXBoBQy9m/GpWSeBKp04FQy2fvLfnQVZnhOtbVVfkgEGo552dXK/Zv+/HqA6JTefb92MojR5V9"
    "lsb8RMo8BWpN1f392F7t9hTlVaPN1RE+26yhQK3JQwi1xnc0Z1TAr6mWsa9Gad4uI9NGbK7fsKfdMT/waz+o990rMLs7ogCSLVvu"
    "zlyBaZOnA6btL6CtUXJze2H7ssMStsPeeYcz1301yr9bddcStq+MJodeV4V2VVf36wr9hm5plKVb+62WX0eMwM0pX91v8WU40trI"
    "DOmxgaWTF9oj8QeXslcDvi5HOVauOO2rb3+GfucYDmUL+Y89q88zMTF9V+1mT3vnPUdmMZu7TfRE7tbpwObJV2zWbtjT5RhuXx2U"
    "7O7lnHMvx1fA8OUsLK/TbSNCOzB8st57uVqGgFF+Zpd/28YadKD5iBy9lHMm4PpkY/eensFtK7/3rlZsN3Z5OmyQkd8Cwi/1CDh4"
    "xmv7ONcAwiDfduCvKOPnJE+P96Nw5U61B9gUaTLmRc+iZi9LfUobT61aYhVCtumUXqKgJA8BrJ986KkMEpzQnAuDpydmXVt1zZ4O"
    "+D9Flqd7Bk9vRZnPp9s2nW75A/5PFun0Vb/b2kN0qURNokydfAb+L0ceRjEA/6doDvi/v1iPOFcbpW8nvD5zaq0SHiPf+xafX1d7"
    "zusK83mLz1cb/cQ0/95q+Wpjvu1NHDLK6J63YQtyhteAgCfM8Y6R+nGG/f6h9+M7RrVsdBbK8ilr2HilePfMarnWKo/ROx0Yw2wF"
    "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"
    "5acrk5Rsr+ECM5ZcE26TlFegT+W6wIwpOgRmTBn4qQoVMWN69uQxSDi63L063b87Xos+d/r/5CrZOV53OVWrAnosNeB4lRHoMa4n"
    "5+ncPIIM1h7+vOmoJ8JDnlwBJMKBb2uqVumJrBi2xxEyT6NlxbpR99o3HW6mOBFlNsXZTafu8R0tPVh7eEatqLQC7WmrrqX/bUIm"
    "sVe9et+z3tl0FgefwI9hQRr3/TYq2NVaRjcNi4Zc22ncYZF36x39uBWcjIcYCfA09zmwZszfOddtXG5BrNKeSFvcHme4DYsT+Q6c"
    "ZdHZ3psesT06i4ZUVpTaY61teSo/qZSc9ry5PtNQLE1evWlpkKgBa0oqJQfHRnrkozg+hmf1au0/eS2jzYaCTvaZ55p+CQJhlDfi"
    "IAs/O7uqnI1D1Yhm5lENqTB1piFhzb7M7Z7Oatl15YZEagZndXXP701PPgf7t6rlVXxexWd8FyDYMs5zA4aAxyMlr3bzXO6Sv13c"
    "2GnR2+PMtcHd5/xeDaXVa88+7sF5LImnmVd0ILpWsnGGIrf2nGn+nWr5JN6sPTxj5jtRlm65PdYZSDhj4NaeRNGwdqTe58lQpDJm"
    "bRgwLTB2OSTHm7CcpBIjAkCHW2lpVbCD945ITyQqp+FkKFqV1nR2L6m0tq31rEe0xpOt+N6eFr21nlFka324f32mdre+3D9jIRpw"
    "S7IvLRJhhQ3f5ktk7Nias9TWYph/kdF1a1HciGo5jup/gJkoVm7N3q+1N5FdYIHHMZpbGdgTrGthbuAUS8o9znT6ks8uxYkNOKN8"
    "ryu9YKnbm4l1aW32uhta12jN9d0GdFHyatpe6SSnb6SOIl9MkbmxEk/YgC7Kllfxag2P16syDZgixgetuRbUGuu7nFXCdDmDrgW1"
    "tntdC8ufEX6Xmh45zkpEBtSALuIaaQO66Fc9ex5z/DSP91j32ymZPNXyqZZPySSdMt9xcpWnda+v0t8w36esi/ddZ1uTMp/7Y2nv"
    "j21sdwWXp7yqp71ZNrpRfzzl1XchG3+GTnllxsdTXiW7Opfp99Apr9lyO6rgNn12ha3wJIkWOuU139YjrW3v9sTd1Vqe8ipeAVPE"
    "OJGnvObvqEf8XbT0BsAUyQv10iNgiqS1wBTtfGK6p7E8jsj1BZzy6t+909x4a2zD/g3In+T9GEXNtCVA+WQrXh3hya85R7Pm0ti8"
    "hq3FrLA0BHLSD6B8/MRM/QDKJ1ueu549aZURtmdPV669N5RO83eODhuwPfIBwPZk/5Z1ENvepMm9NKXvko1te4VtWx81v3vU7+zL"
    "gPKRvQfKR94KKJ+cy/N4Zo6jEW5u0Swc+wVge3x3Wl7O8njP9kwDiQA0GgHXmoUwEoGRmaQ4jMPj3jhxFxL+VxOVawSsqugd4UoM"
    "TbbeBpQPUQI8wVYaCkcvy6UTbL+Tsp7zpKSkVrWX60I8y5ZVZ4JYZTGjZ32X59sSPcbzbVml46m2kqHo9vHREzuI823dg35815hZ"
    "nnQrfxmRCDCedCuOA++jecNJt9JBIH+y9+V78qRbUO9w/97i2pu1w6bzjDjeqymaQZxilC2PXGltOsVITzh6iNIUnGckOQhiysmX"
    "6bgkZq4H8AxdSWfMVXetKVGaAtWXluGTIIotwthVnrCbMrSqp6vmrXxKrOM5Aman873b+QcwO/JbsR0zAJ+T43Cl0qfuhk/d5bXz"
    "ZISM04mSz8aPN2F22D9nSjx/N3t1nMVE6QeQOuo9LKJGDsSMdOFtO6UOSBhpwFvyBwwL6wcNGBZlQG8kOr8BN6L49H3NZ6BFpOdA"
    "fCiiAM5DM/MO23HgMjSidzrLeounb0WvQkD8RMojAgJCOvOSQ/wdUQy65neAP5rVwUDoP6R6+hnYLXEXPkgyNB7bRPgMjWM8WWVH"
    "ACX0Dj66lRI7ygqMygJHy/XaBpyCIqhBf/knqawsNn7bidZxdHs1oBNYNWjAJCgPxXecFG8Ak6B5G+URRzj+G1E9iFF3cyWuFdag"
    "jahna974tSVdI8aVffGKYhvDslY4gDYYHX4mlciLNohCZ3uz2puJWGj6nhJbKV0dlVGNkgis9OcsrOZnl/M8rOD72tZKJsJTc3w3"
    "j9c7NxpW6yX3OvuEvN+56tawWp9zubffsW3hxnk8g8dxO1br5VMGi0vs/Zl+26lxVAwHzyjdmk/iUIgCVZ+n8TTyFOTGrHrENNYU"
    "p9um5s3mUc7miAdr6tlKcy45S9YmztSklMzyGrNbL2e3ddQOKr4jnHdPrqb9SCo8onBcgpVvScQcljqsMZtybIH15HzHtDXTivEf"
    "pBLD0rBinM9OW8c5s7bZZtlirPVme17hbZMRyp+kwiM3LqNNo6na3MWX7QwN67BMHhvWYZMHZTsXV1jxttWsUautonKOeNrvX8+f"
    "PI3vwRcap75f9/Q/8oS+0XWXXyCZ2hP3qf9K6vh3Ovt4ak/cf54fSCEl/Ti1/y1bvn0xhQO/9Ltd1HEr/fGzvdrrve5GXRtFTZzb"
    "OOtLjlMnDLSuVvglQh3ag71fpJgFTu2JyycQcOi9MYqqPgd21v1Nit8hmtoTd55/p/awJYfu5P7S/ztr59rUzrXvesfguXRTH547"
    "Tb+jBZ75dcfGY1MHv4Ey9fm1H3Vi4uA3UPKImK+hckzziHTCqcLaO9dfSL3u1ay5nMulHNorLhxqjXRql9rNxmZ+8EmtLEa0UzvS"
    "7lxP7UjLt7Ha86s+NYTBT+1Iy/fu130mYlC/I1Zt6hM42ZdTPT3DI9Ka5tT+si9BDp3t2YLn7F+m9pddbZzaX6a7KB5ePz11Jv8I"
    "naDFnJPUzPmFZboZBil+qWRqp5l60JRzTu00+9B+mdpf9nNnKzpXjdRICWvag0pqYU1pavfZX/3fqd1nmlWkx5IDpLO7sQc9isI3"
    "UNi/27zkHknTl86WuyUC6Yl4ql0An6Z2mn2k/UJoLt4jXLixhT7tAKsytb/s52ArUTyInTLZiAFi/7QrZWpnmOYXocwHjXJw1Xdq"
    "Z9h4yHGeQEiujfB4h2cVzvYnlBO4Myx5pXMmpnaGSQ70SVWOQ9+sm9oZ5ru2Ann29tR+MMk4Kjbf867t1TWP2DEytR/sBHsgHA8p"
    "VAt6Au/yHYuRzNTer+TQKh7c7FM2B24rR6nvmEzt/breamrv180cpvZ+JXdxTm/nePdy//b27G+eFzS59yu1semkpKl9Xl947CyY"
    "KB1sZ3mmhcUhZWvB7+2EsvmuTzkQXSd56UTOjek9Xd+mjvkXD1B1ke6r6vJhak+X+tIZoX7VwefZl64TkKZ2cg29rfHEVB2qnZrS"
    "udfyV1KBzEbHNOe88YDlR79jvDa1V+v39p/pvVpzaq+W9KPrayhTe7U0H6irMPx58uRrHTmbktN5GsR/p45vTV6F5a9zdwh7dTXg"
    "H7Wss+mndl5JhnAQZPb+Tr30EvUX6arOsf5VB/shVtaBfemZUH+RXcOBeJ/j1YFzaWlQdflKI9hnjW1i9nW3+qIdVTqWyzMzT1q4"
    "3Ec1tY9K3qUrb5zaPZXPLlsVHidEyUZd5XPzET7Zq21PjLqKZJf7qOgHe1l5HN2S7elU26ndU9mXY6+LVEFahhrKH8FZPTv1gydL"
    "c6bRY2kF6iXqSzzmC6RZuh/8zu1/pnZAqafx7Jx9fSWR7ek8aVKWZ+2F+pHUyFlFRUTeHtZZNlsnRoN/0R/3oNs2ofohDUD1w9d4"
    "suDUbqf9/D2128mt2I5rpyT7ErbAOidad/kN1andTiPY+8vOr/371L6nmxFM7XuSvgUxJ7AqgKtkX7TSNbXHSdYiXstkvLZDPA6A"
    "MoRwKHswuvk3ImcV+5mSa2Oaz9pvP7WLKe8qpibV3L/Zi6r25kiNv8KAPIDUMq/mdq+m/TQLpPRR2NmUb7vSnvO2Iu0GdzZJSpa1"
    "JwAVU3uMbji25bgkGN3sqT1Om7YY9RLJKeol2cr9Sc6HqohTu5hyBo+9Paok2avTLcVnmOPHtim0o35qF5N8D2ojiihenk/3FynH"
    "DMRqtu9T+5TU+xcoqvhAisjMqd1Jk/EBdh19ZiTzMvP/e2qvkTj0Nnuht5sHb9nst9uCYF+RJPvluZi6ttM3vr1aCUdk2C8kj6j9"
    "QmyPu4R092BNZGr3j3iA2o3sBmo3ih5Qu8n3DtsS7OD5s3OUYyZ3Xx46ylGWZX1LEiH2smHv9FxiP46s8lv29BXGYWo/jmYV+2ya"
    "3ruqfws2hy2zTv3T1D6bHKVyv6l9Njne3TOCerdjmnc78kVFSRr66hulU3tqPnTIPYqX0h7UluSPXn1zgxS/rTi1kyZ7JdTu1E6a"
    "bFk7aaZ20kgDhjL/qZ00su2oQYlDyJzVU6zgym6gGiXpHI8tCKpR+btm6zP07fSp/TPZsr5bSmpkVglM3aSWDX2ZefpL47+ScnQz"
    "uudy8AQ4Xes5tsHvC7SpXTOaS1SopKFDp39P7Z8Rr3L/zNT+GWk89s+IayOKB2FPN8KzP8IRFOpXOco4ac2wV0a2abzh3mtfDKlp"
    "rr0r5ze/Lz61L0ayO3Qq/9S+GNk1nTd8pna+fKPdHdxRyv5dDfiD9n5UBql86CuphvP5p3a+fGQ1QFWw/05/S5yt6DtTU7tc5MFQ"
    "+5KHHVrRmdrlYsrWYqwa7yrJWTOj4bGckaJG5rslk/tJ24RqWb5t97ob6d9QN0s52LZIqJspthjCFUztcpH9Q90sKe5y4ciF9yEV"
    "7h93cHMc+h7G9N4WPbvSwo3jDFJp2J7a0SJOTn7ma07taFF8Ct5KmlCBUlYJWfI12xztXvlCyrPF84FpJye159epPSvqH/xm9qCt"
    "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"
    "0q2+Vt3dda16mnvSQTXzb9vqYWVU9hnrodKevosHu2RS30UGVX6rn5L2Y13tx762H618g6o5OjWrZ1d79rX6IHwjZR7Qo/B38Vgm"
    "EW9rZuKZKffxrGpl112tDuNLH45poqLDaLaJ0Wyzo/xWNM8gT0yltEdpVDTLfbTj/nXb3ej25/pCMnvVbQWwRiruRtZGQNkKRPmt"
    "IEKN7eVqCyjraoRlDflHjjewuvkjqeGRlwdDTvJL/s68D2IDIE04MyR78FrCouLEeLd5//K7h6DGk7Ib5cGidItLRGpl1GwN+xms"
    "lj6a6bHr2ZNaEcztyYPSrSjd4mmr8YXU8MxM2w2sm0qKY+56wrYJJWRZdJwjIv8b5cFC32okNSwlQKiJk2t5ZlbN0XJsG9v6G7v6"
    "vEt2tyMjrKX67rREbGcJOoGVXNuOLfiFZPH+VMsVJ0b5LZS8ZMNQyvLvtjXqWH/zC8lTe7b0u/eJojzTb3mht7TnTSQ+qFl3d/Ye"
    "J4rktV7v6MqdQVkScY6rqeO3lTy/YV69Yd/zsn6JWcC3g/PZ17PwlpXHN4El429JHU8KYeSbX/gl5bzxnfbxb+UV76z2lrMxnAXy"
    "K+39u6qVZblCATJb2fZqb9nTt+ypzvjgO3SmJyh9K55UtcwTO8BnKNk3vgNaKZ0ej63KKJs49J09UrMoW5VRGfOoWB6lLNniUTZx"
    "VMbsEztAjbo2M44d+k4mKccWQ9+KB9UdzeHEjny22+PgxA5FBaMsIU7sUBaTZ8qSOjm/oyKKEa2uRdrOUdF6ni5Lit8VJHXcHvaC"
    "MkPDmRzSfZw4+yR1fG08voaYoX0nVb0fxZdR3Bi2DCiJSOp09iz5Mq2/+Q1aUr2o8CzolHVSNYNzpb5hvVu2DmdySK5GxeM4k0O2"
    "eBBDxScq1x3L1nEsxzSjIoVRUpzn1pJqRXXPakUKo2Rc6+c/k5oeR+W6qAXl787j3pcNGxUzjBN1reaSyBBRi3gBUEhuyMljuzEf"
    "a/wsazafntwQ2H2RGnV3Jl/m47hpln5gnR27iDeWlNxyayntU1/EIuWIbDZbqdlm9nS2arms4+SuHsjfrNgbZ3IoysCZHPm2Hjmr"
    "s5u7sypK+HqsZG2WpuTXY0GF7e6sitIse4pzOrIvXFnREzvlZYazsflO94AnMvPZqgXN8vGzstQ5RkrJHMXdseqJnfKMtXzZMH3P"
    "lX2ZLSNprOWrMjH16RlSrh/kSbykiqfT+QyCa8kzTt34MXh3OWOZFSFrVZ9vW64ecWlH0rRrppmjsaeIPCVDe6SMY1Vfsd7czmtn"
    "Sfs8joxmSfs81vhZ0j6rsoOV/pS6Yw2dR7VrUG55le9eVdlZT6+7thYYLXcRohLuu/zm1N+kWl1zLpnfUCW1UrdW23XtcI/TxrZy"
    "P1u2ffWekT7W92UTsSvKd3dR1RdiENnT8Kz6zIuNzelZ7VnDeS1W9X9hbKsvjn4hVU/MUZR9wJqO1rG+Lxnit0L13vLna1kX1nJV"
    "ba1dvzumqjKxtmdwVTQHHMAHVheAA9CsAgcgr2EcwOYicj5x5UB1lVVWbx1XJdcp/lVUsI5rGZtHHX8n5VnYJQf7cQVyP465dtX1"
    "EOWIG7tkY/P0219J2VrsZiuw83zbrSIKubFLDnZ58d0dySCdlRTvslI7PJf6iiZbrqracdTMvZSjf/n/HpDyYA=="
)

# 朋友源码 PROB6 逻辑回归参数（6日再板概率）
PROB6_MU = np.array([0.0553, 1.2738, 0.6464, 0.1391, 0.6494], dtype=float)
PROB6_SD = np.array([0.3375, 0.8706, 0.2257, 0.1629, 0.4772], dtype=float)
PROB6_W1 = np.array([0.2468, 0.1828, 0.0249, 0.3338, 0.6638], dtype=float)
PROB6_B1 = -2.6752

# 朋友源码抗跌度分位数边界（百分数口径）
KD_RET20 = (-4.4, 43.4)
KD_POS60 = (0.165, 0.988)
KD_RNG60 = (9.3, 51.1)

ROUND_TRIP_FEE = 0.002  # 双边费用+滑点 0.20%


def decode_hymap(mainboard_only=True):
    """解码朋友内嵌 HYMAP：返回 {code6: (hy_idx, rs_idx)}"""
    raw = zlib.decompress(base64.b64decode(HYMAP_Z)).decode("ascii")
    out = {}
    n = len(raw)
    for i in range(0, n - 9, 10):
        code = raw[i : i + 6]
        if mainboard_only and not (code.startswith("60") or code.startswith("00")):
            continue
        hy_i = int(raw[i + 6 : i + 8], 36)
        rs_i = int(raw[i + 8 : i + 10], 36)
        out[code] = (hy_i, rs_i)
    return out


def code_to_symbol(code6):
    return ("sh" if code6.startswith(("6", "9")) else "sz") + code6


# ==============================================================================
# 2. 高可用并发数据源（腾讯分窗 6 年日线 + 本地 .npz 缓存 + 流通股本）
# ==============================================================================
_LOCAL_SESS = None


def get_session():
    global _LOCAL_SESS
    if _LOCAL_SESS is None:
        s = requests.Session()
        adapter = HTTPAdapter(pool_connections=64, pool_maxsize=64, max_retries=2)
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        s.headers.update(
            {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Referer": "https://gu.qq.com/",
            }
        )
        _LOCAL_SESS = s
    return _LOCAL_SESS


def fetch_qt_meta(codes):
    """批量拉取现存个股名称与流通市值（亿），用于剔除 ST/退市 与估算历史换手率"""
    meta = {}
    sess = get_session()
    syms = [code_to_symbol(c) for c in codes]
    chunks = [syms[i : i + 60] for i in range(0, len(syms), 60)]

    def _one(ch):
        out = {}
        url = "https://qt.gtimg.cn/q=" + ",".join(ch)
        try:
            r = sess.get(url, timeout=10)
            txt = r.content.decode("gbk", errors="ignore")
        except Exception:
            return out
        for line in txt.splitlines():
            if '="' not in line:
                continue
            body = line.split('="', 1)[1].rstrip('";')
            p = body.split("~")
            if len(p) < 46:
                continue
            code = p[2].strip()
            name = p[1].strip()
            try:
                px = float(p[3]) if p[3] else 0.0
                mv_yi = float(p[44]) if p[44] else 0.0
            except Exception:
                px, mv_yi = 0.0, 0.0
            if len(code) == 6:
                cap_shares = (mv_yi * 1e8 / px) if (mv_yi > 0 and px > 0) else 0.0
                out[code] = {"name": name, "mv_yi": mv_yi, "cap_shares": cap_shares}
        return out

    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(_one, chunks):
            meta.update(res)
    return meta


def fetch_qq_kline_6y(symbol, start_date="2019-06-01", end_date="2026-12-31", qfq=True):
    """分段拉取腾讯日线（每段<=640根，确保完整覆盖 6 年+ 不断档）"""
    fq = "qfq" if qfq else ""
    y0 = int(start_date[:4])
    y1 = int(end_date[:4])
    windows = []
    cur = y0
    while cur <= y1:
        w_end = min(cur + 1, y1)
        s_str = start_date if cur == y0 else f"{cur}-01-01"
        e_str = end_date if w_end == y1 else f"{w_end}-12-31"
        windows.append((s_str, e_str))
        cur = w_end + 1

    sess = get_session()
    rows_by_date = {}
    for s_str, e_str in windows:
        urls = [
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{s_str},{e_str},640,{fq}",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{s_str},{e_str},640,{fq}",
        ]
        got = None
        for url in urls:
            try:
                j = sess.get(url, timeout=9).json()
                node = (j.get("data") or {}).get(symbol) or {}
                arr = node.get("qfqday") or node.get("day") or []
                if arr:
                    got = arr
                    break
            except Exception:
                continue
        if not got:
            continue
        for row in got:
            if len(row) < 6:
                continue
            d = str(row[0])[:10]
            try:
                o = float(row[1])
                c = float(row[2])
                h = float(row[3])
                l = float(row[4])
                v = float(row[5])  # 手
            except Exception:
                continue
            if c <= 0 or o <= 0 or h <= 0 or l <= 0:
                continue
            rows_by_date[d] = (o, h, l, c, v)

    if not rows_by_date:
        return None
    dates = sorted(rows_by_date.keys())
    mat = np.array([rows_by_date[d] for d in dates], dtype=np.float64)
    return {
        "dates": np.array(dates),
        "open": mat[:, 0],
        "high": mat[:, 1],
        "low": mat[:, 2],
        "close": mat[:, 3],
        "vol": mat[:, 4],  # 单位：手
    }


def resolve_end_date(end_arg):
    """支持 today / 空串 自动解析为当前北京时间今日日期 (YYYY-MM-DD)"""
    s = str(end_arg or "").strip().lower()
    if s in ("", "today", "now", "auto", "今天"):
        tz_bj = datetime.timezone(datetime.timedelta(hours=8))
        return datetime.datetime.now(tz_bj).strftime("%Y-%m-%d")
    return str(end_arg).strip()[:10]


def _is_cache_fresh(dates_arr, end_date, max_lag_days=6):
    if dates_arr is None or len(dates_arr) == 0:
        return False
    try:
        last_d = datetime.date.fromisoformat(str(dates_arr[-1])[:10])
        tgt_d = datetime.date.fromisoformat(str(end_date)[:10])
        return (tgt_d - last_d).days <= max_lag_days
    except Exception:
        return False


def _merge_kline_dicts(old_d, new_d):
    if old_d is None:
        return new_d
    if new_d is None:
        return old_d
    merged = {}
    for d in (old_d, new_d):
        ds = d["dates"]
        for i in range(len(ds)):
            merged[str(ds[i])[:10]] = (
                float(d["open"][i]),
                float(d["high"][i]),
                float(d["low"][i]),
                float(d["close"][i]),
                float(d["vol"][i]),
            )
    dates = sorted(merged.keys())
    mat = np.array([merged[k] for k in dates], dtype=np.float64)
    return {
        "dates": np.array(dates),
        "open": mat[:, 0],
        "high": mat[:, 1],
        "low": mat[:, 2],
        "close": mat[:, 3],
        "vol": mat[:, 4],
    }


def load_or_fetch_stock(code6, cache_dir, start_date, end_date):
    path = os.path.join(cache_dir, f"{code6}.npz")
    cached = None
    if os.path.exists(path):
        try:
            z = np.load(path, allow_pickle=False)
            if len(z["dates"]) >= 80:
                cached = {k: z[k] for k in z.files}
                if _is_cache_fresh(cached["dates"], end_date):
                    return cached
        except Exception:
            cached = None
    sym = code_to_symbol(code6)
    # 若已有老缓存但日期未到今天，只需增量补拉尾部缺失区间（前复权全量拉取以防除权错位）
    data = fetch_qq_kline_6y(sym, start_date=start_date, end_date=end_date, qfq=True)
    if data is not None and len(data["dates"]) >= 80:
        try:
            np.savez_compressed(path, **data)
        except Exception:
            pass
        return data
    return cached


def load_or_fetch_index(symbol, tag, cache_dir, start_date, end_date):
    path = os.path.join(cache_dir, f"IDX_{tag}.npz")
    cached = None
    if os.path.exists(path):
        try:
            z = np.load(path, allow_pickle=False)
            if len(z["dates"]) >= 100:
                cached = {k: z[k] for k in z.files}
                if _is_cache_fresh(cached["dates"], end_date):
                    return cached
        except Exception:
            cached = None
    if cached is not None:
        tail_start = str(cached["dates"][-1])[:10]
        tail = fetch_qq_kline_6y(symbol, start_date=tail_start, end_date=end_date, qfq=False)
        data = _merge_kline_dicts(cached, tail)
    else:
        data = fetch_qq_kline_6y(symbol, start_date=start_date, end_date=end_date, qfq=False)
    if data is not None and len(data["dates"]) >= 100:
        try:
            np.savez_compressed(path, **data)
        except Exception:
            pass
        return data
    return cached


# ==============================================================================
# 3. 合成数据自检生成器（仅用于 --synthetic-test 离线验证逻辑无 Bug）
# ==============================================================================
def build_synthetic_dataset(n_stocks=160, n_days=380, seed=42):
    rng = np.random.default_rng(seed)
    hymap_full = decode_hymap(mainboard_only=True)
    codes = list(hymap_full.keys())[:n_stocks]
    bdates = pd.bdate_range("2023-01-03", periods=n_days).strftime("%Y-%m-%d").to_numpy()

    sh_ret = rng.normal(0.0002, 0.011, n_days)
    sh_c = 3000.0 * np.cumprod(1.0 + sh_ret)
    z1_c = 6000.0 * np.cumprod(1.0 + sh_ret + rng.normal(0.0, 0.006, n_days))
    idx_sh = {"dates": bdates, "close": sh_c}
    idx_z1 = {"dates": bdates, "close": z1_c}

    stock_data = {}
    meta = {}
    for code in codes:
        idio = rng.normal(0.0001, 0.024, n_days)
        bursts = rng.random(n_days) < 0.025
        idio[bursts] = 0.099
        r = np.clip(0.5 * sh_ret + idio, -0.099, 0.10)
        c = 10.0 * np.cumprod(1.0 + r)
        prev_c = np.concatenate(([10.0], c[:-1]))
        gap = np.clip(rng.normal(0.001, 0.012, n_days), -0.08, 0.095)
        o = prev_c * (1.0 + gap)
        h = np.maximum(o, c) * (1.0 + np.abs(rng.normal(0.008, 0.01, n_days)))
        l = np.minimum(o, c) * (1.0 - np.abs(rng.normal(0.008, 0.01, n_days)))
        zt = np.round(prev_c * 1.10, 2)
        dt = np.round(prev_c * 0.90, 2)
        o = np.clip(np.round(o, 2), dt, zt)
        c = np.clip(np.round(c, 2), dt, zt)
        h = np.clip(np.round(np.maximum(h, np.maximum(o, c)), 2), dt, zt)
        l = np.clip(np.round(np.minimum(l, np.minimum(o, c)), 2), dt, zt)
        v = np.round(rng.lognormal(11.0, 0.65, n_days), 0)
        stock_data[code] = {"dates": bdates, "open": o, "high": h, "low": l, "close": c, "vol": v}
        meta[code] = {
            "name": f"测试{code[-3:]}",
            "mv_yi": float(rng.uniform(25, 220)),
            "cap_shares": float(rng.uniform(1.5e8, 1.2e9)),
        }
    return codes, stock_data, meta, hymap_full, idx_sh, idx_z1


# ==============================================================================
# 4. 严格因果单股日线特征矩阵（精确还原朋友公式 + 我方基线）
# ==============================================================================
def rolling_mean(arr, win):
    return pd.Series(arr, dtype=float).rolling(win, min_periods=win).mean().to_numpy()


def rolling_max(arr, win):
    return pd.Series(arr, dtype=float).rolling(win, min_periods=win).max().to_numpy()


def rolling_min(arr, win):
    return pd.Series(arr, dtype=float).rolling(win, min_periods=win).min().to_numpy()


def rolling_sum(arr, win):
    return pd.Series(arr, dtype=float).rolling(win, min_periods=win).sum().to_numpy()


def compute_stock_features(code, d, cap_shares, date_to_idx):
    """
    将单股前复权 OHLCV 对齐到全局交易日轴，并严格因果计算：
      - 朋友指标：pct, amt_yi, hs(换手%), vr5(量比), vr20, pos60, ret20, ret60,
                 range60, flat60, nh60, board_cnt(连板), stage_code, kangdie, prob6_h1, gs, ts
      - 我方基线：ma5, ma10, ma20, ma60, bbi, lights_proxy, our_qi(严格因果四核启基线)
    """
    dates = d["dates"]
    O = d["open"]
    H = d["high"]
    L = d["low"]
    C = d["close"]
    V = d["vol"]  # 手
    n = len(C)
    if n < 65:
        return None

    prev_c = np.empty(n, dtype=float)
    prev_c[0] = np.nan
    prev_c[1:] = C[:-1]

    pct = (C / prev_c - 1.0) * 100.0
    tol = np.maximum(0.015, np.nan_to_num(prev_c, nan=0.0) * 0.002)
    is_zt = (prev_c > 0) & (C >= prev_c * (1.0 + 0.10 * 0.995)) & (np.abs(C - H) <= tol)
    is_dt = (prev_c > 0) & (C <= prev_c * (1.0 - 0.10 * 0.995))
    is_oneword_zt = is_zt & (np.abs(O - H) <= tol) & (np.abs(L - H) <= tol)
    is_oneword_dt = is_dt & (np.abs(H - L) <= tol)

    board_cnt = np.zeros(n, dtype=np.int16)
    for i in range(n):
        if is_zt[i]:
            board_cnt[i] = (board_cnt[i - 1] + 1) if i > 0 else 1

    avg_px = (O + H + L + C) * 0.25
    amt_yuan = avg_px * V * 100.0
    amt_yi = amt_yuan / 1e8
    avg_amt20_wan = rolling_mean(amt_yuan / 1e4, 20)

    if cap_shares > 0:
        hs = (V * 100.0 / cap_shares) * 100.0
    else:
        hs = np.full(n, 2.5, dtype=float)
    hs = np.clip(hs, 0.0, 60.0)

    v_ma5_prev = np.full(n, np.nan, dtype=float)
    vm5 = rolling_mean(V, 5)
    v_ma5_prev[1:] = vm5[:-1]
    vr5 = np.where((v_ma5_prev > 0) & np.isfinite(v_ma5_prev), V / v_ma5_prev, np.nan)

    vm20 = rolling_mean(V, 20)
    vr20 = np.where((vm20 > 0) & np.isfinite(vm20), V / vm20, np.nan)

    h60 = rolling_max(H, 60)
    l60 = rolling_min(L, 60)
    pos60 = np.where(h60 > l60, (C - l60) / (h60 - l60), 0.5)
    range60 = np.where(l60 > 0, (h60 - l60) / l60 * 100.0, np.nan)
    nh60 = C >= (h60 - 1e-6)

    c_shift20 = np.full(n, np.nan)
    c_shift20[20:] = C[:-20]
    ret20 = (C / c_shift20 - 1.0) * 100.0

    c_shift60 = np.full(n, np.nan)
    c_shift60[60:] = C[:-60]
    ret60 = (C / c_shift60 - 1.0) * 100.0

    is_flat = (np.abs(np.nan_to_num(pct, nan=0.0)) < 2.0).astype(float)
    flat60 = rolling_sum(is_flat, 60) / 60.0

    # 朋友 stageOf（严格按源码优先级：突破日 > 高位钝化 > 拉升途中 > 试盘放量 > 建仓期 > 常规）
    # 0=dull高位钝化, 1=brk突破日(非涨停), 2=base建仓期, 3=norm常规, 4=test试盘放量, 5=up拉升途中
    stage = np.full(n, 3, dtype=np.int8)
    cond_base = (flat60 >= 0.5) & (range60 < 25.0) & (ret60 < 10.0)
    stage[cond_base] = 2
    cond_test = (vr20 >= 2.0) & (pos60 < 0.95)
    stage[cond_test] = 4
    cond_up = (ret20 >= 50.0) & (pos60 < 0.95)
    stage[cond_up] = 5
    cond_dull = (pos60 >= 0.90) & (ret20 < 10.0)
    stage[cond_dull] = 0
    cond_brk = nh60 & (~is_zt)
    stage[cond_brk] = 1

    # 朋友抗跌度：norm(ret20) + norm(pos60) - norm(range60)
    kd_a = np.clip((ret20 - KD_RET20[0]) / (KD_RET20[1] - KD_RET20[0]), 0.0, 1.0)
    kd_b = np.clip((pos60 - KD_POS60[0]) / (KD_POS60[1] - KD_POS60[0]), 0.0, 1.0)
    kd_c = np.clip((range60 - KD_RNG60[0]) / (KD_RNG60[1] - KD_RNG60[0]), 0.0, 1.0)
    kangdie = kd_a + kd_b - kd_c

    # 朋友 prob6（6日首板概率 logistic）
    vr_fill = np.where(np.isfinite(vr20), vr20, 1.27)
    r20_dec = ret20 / 100.0
    z1 = (
        PROB6_B1
        + ((board_cnt - PROB6_MU[0]) / PROB6_SD[0]) * PROB6_W1[0]
        + ((vr_fill - PROB6_MU[1]) / PROB6_SD[1]) * PROB6_W1[1]
        + ((pos60 - PROB6_MU[2]) / PROB6_SD[2]) * PROB6_W1[2]
        + ((r20_dec - PROB6_MU[3]) / PROB6_SD[3]) * PROB6_W1[3]
        + ((1.0 - PROB6_MU[4]) / PROB6_SD[4]) * PROB6_W1[4]
    )
    prob6_h1 = 1.0 / (1.0 + np.exp(-np.clip(z1, -20.0, 20.0)))

    # 均线与我方正交【启】严格因果基线（供 C 组因子增益对照）
    ma3 = rolling_mean(C, 3)
    ma5 = rolling_mean(C, 5)
    ma6 = rolling_mean(C, 6)
    ma12 = rolling_mean(C, 12)
    ma20 = rolling_mean(C, 20)
    ma24 = rolling_mean(C, 24)
    ma60 = rolling_mean(C, 60)
    bbi = (ma3 + ma6 + ma12 + ma24) / 4.0

    ema12 = pd.Series(C).ewm(span=12, adjust=False).mean().to_numpy()
    ema26 = pd.Series(C).ewm(span=26, adjust=False).mean().to_numpy()
    dif = ema12 - ema26
    dea = pd.Series(dif).ewm(span=9, adjust=False).mean().to_numpy()
    l9 = rolling_min(L, 9)
    h9 = rolling_max(H, 9)
    rsv = np.where(h9 > l9, (C - l9) / (h9 - l9) * 100.0, 50.0)
    k_v = pd.Series(rsv).ewm(com=2, adjust=False).mean().to_numpy()
    d_v = pd.Series(k_v).ewm(com=2, adjust=False).mean().to_numpy()

    l1 = C >= ma60
    l2 = C >= bbi
    l3 = (avg_amt20_wan >= 3000.0) & (vr5 >= 0.8) & (vr5 <= 2.2)
    upper_sh = np.where(C > 0, (H - np.maximum(O, C)) / C, 0.0)
    l4 = (C >= O) & (upper_sh <= 0.025)
    l5 = dif >= dea
    l6 = k_v >= d_v
    lights = (
        l1.astype(np.int8)
        + l2.astype(np.int8)
        + l3.astype(np.int8)
        + l4.astype(np.int8)
        + l5.astype(np.int8)
        + l6.astype(np.int8)
    )
    prev_lights = np.concatenate(([lights[0]], lights[:-1]))

    prev_c_below_bbi = np.concatenate(([False], C[:-1] < bbi[:-1]))
    prev_c_below_ma20 = np.concatenate(([False], C[:-1] < ma20[:-1]))
    up_cross = (C >= bbi) & (prev_c_below_bbi | prev_c_below_ma20 | (lights > prev_lights))
    our_qi = (
        (np.arange(n) >= 65)
        & (~is_zt)
        & (C >= 2.2)
        & (avg_amt20_wan >= 3000.0)
        & up_cross
        & (lights >= 3)
        & (lights <= 4)
        & (lights > prev_lights)
        & (vr5 >= 1.1)
        & (vr5 < 2.0)
        & (pct >= 1.5)
        & (pct <= 7.5)
        & (pos60 <= 0.65)
        & (hs <= 8.0)
    )

    g_idx = np.array([date_to_idx.get(str(dt)[:10], -1) for dt in dates], dtype=np.int32)
    valid_mask = g_idx >= 0
    if int(valid_mask.sum()) < 65:
        return None

    return {
        "code": code,
        "g_idx": g_idx[valid_mask],
        "open": O[valid_mask],
        "high": H[valid_mask],
        "low": L[valid_mask],
        "close": C[valid_mask],
        "vol": V[valid_mask],
        "pct": pct[valid_mask],
        "amt_yi": amt_yi[valid_mask],
        "avg_amt20_wan": avg_amt20_wan[valid_mask],
        "hs": hs[valid_mask],
        "vr5": vr5[valid_mask],
        "vr20": vr20[valid_mask],
        "pos60": pos60[valid_mask],
        "ret20": ret20[valid_mask],
        "board_cnt": board_cnt[valid_mask],
        "is_zt": is_zt[valid_mask],
        "is_oneword_zt": is_oneword_zt[valid_mask],
        "is_oneword_dt": is_oneword_dt[valid_mask],
        "stage": stage[valid_mask],
        "kangdie": kangdie[valid_mask],
        "prob6_h1": prob6_h1[valid_mask],
        "ma5": ma5[valid_mask],
        "lights": lights[valid_mask],
        "our_qi": our_qi[valid_mask],
    }


# ==============================================================================
# 5. 交易仿真执行器（严格 T+1 买入、T+2 起卖出、含一字板顺延与 0.2% 费用）
# ==============================================================================
def simulate_trade(feat, loc_t, buy_mode, sell_mode):
    n = len(feat["close"])
    loc_b = loc_t + 1
    if loc_b >= n - 1:
        return False, 0.0, 0, -1
    if feat["g_idx"][loc_b] - feat["g_idx"][loc_t] > 10:
        return False, 0.0, 0, -1

    c_t = feat["close"][loc_t]
    o_b = feat["open"][loc_b]
    h_b = feat["high"][loc_b]
    l_b = feat["low"][loc_b]
    v_b = feat["vol"][loc_b]
    if not (c_t > 0 and o_b > 0 and v_b > 0):
        return False, 0.0, 0, -1
    if feat["is_oneword_zt"][loc_b]:
        return False, 0.0, 0, -1

    gap = o_b / c_t - 1.0

    if buy_mode == "open_raw":
        entry_px = o_b
    elif buy_mode == "open_hump_0_2":
        if not (0.0 <= gap <= 0.02):
            return False, 0.0, 0, -1
        entry_px = o_b
    elif buy_mode == "open_hump_le4":
        if not (-0.02 <= gap <= 0.04):
            return False, 0.0, 0, -1
        entry_px = o_b
    elif buy_mode == "our_dip_12":
        if gap > 0.015 or gap < -0.035:
            return False, 0.0, 0, -1
        if gap <= -0.008:
            entry_px = o_b
        else:
            target = c_t * (1.0 - 0.012)
            if l_b <= target:
                entry_px = target
            else:
                return False, 0.0, 0, -1
    elif buy_mode == "our_dip_15":
        if gap > 0.005 or gap < -0.035:
            return False, 0.0, 0, -1
        if gap <= -0.005:
            entry_px = o_b
        else:
            target = c_t * (1.0 - 0.015)
            if l_b <= target:
                entry_px = target
            else:
                return False, 0.0, 0, -1
    else:
        entry_px = o_b

    def _exit_if_not_dt(idx, px_candidate):
        k = idx
        while k < n - 1 and feat["is_oneword_dt"][k]:
            k += 1
        if k != idx:
            return feat["open"][k], k
        return px_candidate, idx

    if sell_mode == "t2_close":
        loc_s = loc_b + 1
        if loc_s >= n:
            return False, 0.0, 0, -1
        ex_px, ex_loc = _exit_if_not_dt(loc_s, feat["close"][loc_s])
        return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])

    if sell_mode == "friend_ride_10":
        max_loc = min(n - 1, loc_b + 10)
        stop_px = entry_px * 0.95
        for k in range(loc_b + 1, max_loc + 1):
            if feat["low"][k] <= stop_px:
                cand = min(feat["open"][k], stop_px)
                ex_px, ex_loc = _exit_if_not_dt(k, cand)
                return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])
            m5 = feat["ma5"][k]
            if np.isfinite(m5) and feat["close"][k] < m5:
                ex_px, ex_loc = _exit_if_not_dt(k, feat["close"][k])
                return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])
        ex_px, ex_loc = _exit_if_not_dt(max_loc, feat["close"][max_loc])
        return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])

    if sell_mode == "our_4d_loop":
        max_loc = min(n - 1, loc_b + 4)
        cur_stop = entry_px * 0.965
        tp_px = entry_px * 1.050
        max_high_seen = h_b
        for k in range(loc_b + 1, max_loc + 1):
            if max_high_seen >= entry_px * 1.030:
                cur_stop = max(cur_stop, entry_px * 1.002)
            if feat["low"][k] <= cur_stop:
                cand = min(feat["open"][k], cur_stop)
                ex_px, ex_loc = _exit_if_not_dt(k, cand)
                return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])
            if feat["high"][k] >= tp_px:
                cand = max(feat["open"][k], tp_px)
                ex_px, ex_loc = _exit_if_not_dt(k, cand)
                return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])
            if feat["high"][k] > max_high_seen:
                max_high_seen = feat["high"][k]
        ex_px, ex_loc = _exit_if_not_dt(max_loc, feat["close"][max_loc])
        return True, ex_px / entry_px - 1.0 - ROUND_TRIP_FEE, ex_loc - loc_b, int(feat["g_idx"][ex_loc])

    return False, 0.0, 0, -1


# ==============================================================================
# 6. 统计汇总 + 固定 3 仓真实账户复利资金曲线仿真
# ==============================================================================
def simulate_3slot_portfolio(trades, all_dates, start_bt, end_bt):
    if not trades:
        return {
            "comp_pct": 0.0,
            "cagr_pct": 0.0,
            "max_dd_pct": 0.0,
            "calmar": 0.0,
            "pos_years": 0,
            "tot_years": 0,
            "year_rets": {},
            "used_trades": 0,
        }
    by_entry = {}
    for tr in trades:
        by_entry.setdefault(tr["entry_g"], []).append(tr)
    for g in by_entry:
        by_entry[g].sort(key=lambda x: x["score"], reverse=True)

    equity = 1.0
    peak = 1.0
    max_dd = 0.0
    active = []
    year_start_eq = {}
    year_end_eq = {}
    used = 0

    for g, d_str in enumerate(all_dates):
        ds = str(d_str)
        if ds < start_bt or ds > end_bt:
            continue
        yr = ds[:4]
        if yr not in year_start_eq:
            year_start_eq[yr] = equity

        still = []
        for ex_g, cap, ret in active:
            if ex_g <= g:
                equity += cap * ret
            else:
                still.append((ex_g, cap, ret))
        active = still

        if equity > peak:
            peak = equity
        dd = (equity / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd

        cands = by_entry.get(g)
        if cands and len(active) < 3:
            free_slots = 3 - len(active)
            slot_cap = equity / 3.0
            for tr in cands[:free_slots]:
                active.append((tr["exit_g"], slot_cap, tr["ret"]))
                used += 1

        year_end_eq[yr] = equity

    for ex_g, cap, ret in active:
        equity += cap * ret
    if equity > peak:
        peak = equity
    dd = (equity / peak - 1.0) * 100.0
    if dd < max_dd:
        max_dd = dd

    year_rets = {}
    pos_y = 0
    for yr in sorted(year_start_eq.keys()):
        st = year_start_eq[yr]
        en = year_end_eq.get(yr, st)
        yr_r = (en / st - 1.0) * 100.0 if st > 0 else 0.0
        year_rets[yr] = yr_r
        if yr_r > 0:
            pos_y += 1

    tot_y = max(1, len(year_rets))
    comp_pct = (equity - 1.0) * 100.0
    cagr_pct = ((equity ** (1.0 / tot_y)) - 1.0) * 100.0 if equity > 0 else -100.0
    calmar = (cagr_pct / abs(max_dd)) if max_dd < -0.01 else 0.0
    return {
        "comp_pct": comp_pct,
        "cagr_pct": cagr_pct,
        "max_dd_pct": max_dd,
        "calmar": calmar,
        "pos_years": pos_y,
        "tot_years": tot_y,
        "year_rets": year_rets,
        "used_trades": used,
    }


def summarize_strategy(name, group, trades, all_dates, start_bt, end_bt):
    n = len(trades)
    if n == 0:
        return {
            "group": group,
            "name": name,
            "n": 0,
            "win_pct": 0.0,
            "mean_pct": 0.0,
            "pf": 0.0,
            "deep_loss_pct": 0.0,
            "big_win_pct": 0.0,
            "comp_pct": 0.0,
            "max_dd_pct": 0.0,
            "calmar": 0.0,
            "pos_years": "0/0",
            "year_rets": {},
            "used_trades": 0,
        }
    rets = np.array([t["ret"] for t in trades], dtype=float)
    wins = rets > 0
    win_pct = float(wins.mean() * 100.0)
    mean_pct = float(rets.mean() * 100.0)
    gross_win = float(rets[wins].sum())
    gross_loss = float(abs(rets[~wins].sum()))
    pf = (gross_win / gross_loss) if gross_loss > 1e-9 else (9.99 if gross_win > 0 else 0.0)
    deep_loss_pct = float((rets < -0.04).mean() * 100.0)
    big_win_pct = float((rets >= 0.05).mean() * 100.0)

    port = simulate_3slot_portfolio(trades, all_dates, start_bt, end_bt)
    return {
        "group": group,
        "name": name,
        "n": n,
        "win_pct": win_pct,
        "mean_pct": mean_pct,
        "pf": pf,
        "deep_loss_pct": deep_loss_pct,
        "big_win_pct": big_win_pct,
        "comp_pct": port["comp_pct"],
        "max_dd_pct": port["max_dd_pct"],
        "calmar": port["calmar"],
        "pos_years": f"{port['pos_years']}/{port['tot_years']}",
        "year_rets": port["year_rets"],
        "used_trades": port["used_trades"],
    }


def spearman_corr(x, y):
    if len(x) < 5:
        return np.nan
    rx = pd.Series(x).rank().to_numpy()
    ry = pd.Series(y).rank().to_numpy()
    sx = rx.std()
    sy = ry.std()
    if sx <= 1e-12 or sy <= 1e-12:
        return np.nan
    return float(np.corrcoef(rx, ry)[0, 1])


# ==============================================================================
# 7. 主回测主循环（横截面 6 年全主板扫描）
# ==============================================================================
def run_backtest(args):
    t0 = time.time()
    os.makedirs(args.cache_dir, exist_ok=True)
    hymap = decode_hymap(mainboard_only=True)

    if args.synthetic_test:
        print("[模式] 离线合成数据自检模式...", flush=True)
        codes, raw_data, meta, hymap, idx_sh, idx_z1 = build_synthetic_dataset(n_stocks=160, n_days=380)
        start_bt = "2023-05-01"
        end_bt = "2024-12-31"
    else:
        start_bt = str(args.start_date or "2020-01-01").strip()[:10]
        end_bt = resolve_end_date(args.end_date)
        fetch_start = f"{int(start_bt[:4]) - 1}-06-01"
        codes_all = sorted(hymap.keys())
        if args.max_stocks > 0:
            codes_all = codes_all[: args.max_stocks]
        print(f"[1/4] 校验全主板 {len(codes_all)} 只标的元数据（剔除 ST/退市）...", flush=True)
        meta = fetch_qt_meta(codes_all)
        codes = []
        for c in codes_all:
            m = meta.get(c)
            if m:
                nm = m["name"].upper()
                if "ST" in nm or "退" in nm:
                    continue
            codes.append(c)
        print(f"      有效沪深主板标的：{len(codes)} 只（耗时 {time.time() - t0:.1f}s）", flush=True)

        print(f"[2/4] 加载/抓取指数与 {len(codes)} 只主板 6 年日线（缓存目录：{args.cache_dir}）...", flush=True)
        idx_sh = load_or_fetch_index("sh000001", "SH000001", args.cache_dir, fetch_start, end_bt)
        idx_z1 = load_or_fetch_index("sz399852", "Z1000", args.cache_dir, fetch_start, end_bt)
        if idx_z1 is None:
            idx_z1 = load_or_fetch_index("sh000852", "Z1000B", args.cache_dir, fetch_start, end_bt)

        raw_data = {}
        done_cnt = 0
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(load_or_fetch_stock, c, args.cache_dir, fetch_start, end_bt): c for c in codes}
            for fut in as_completed(futs):
                c = futs[fut]
                done_cnt += 1
                try:
                    res = fut.result()
                    if res is not None:
                        raw_data[c] = res
                except Exception:
                    pass
                if done_cnt % 400 == 0 or done_cnt == len(codes):
                    print(f"      进度 {done_cnt}/{len(codes)} | 成功 {len(raw_data)} 只 | {time.time() - t0:.1f}s", flush=True)

    if idx_sh is not None and len(idx_sh["dates"]) > 100:
        all_dates = np.array(sorted(set(str(d)[:10] for d in idx_sh["dates"])))
    else:
        ds = set()
        for d in raw_data.values():
            ds.update(str(x)[:10] for x in d["dates"])
        all_dates = np.array(sorted(ds))
    date_to_idx = {str(d): i for i, d in enumerate(all_dates)}
    n_dates = len(all_dates)

    sh_above20 = np.ones(n_dates, dtype=bool)
    z1_above20 = np.ones(n_dates, dtype=bool)
    if idx_sh is not None:
        sh_c_map = {str(dt)[:10]: float(c) for dt, c in zip(idx_sh["dates"], idx_sh["close"])}
        sh_arr = np.array([sh_c_map.get(str(d), np.nan) for d in all_dates], dtype=float)
        sh_ma20 = rolling_mean(sh_arr, 20)
        sh_above20 = np.where(np.isfinite(sh_ma20), sh_arr >= sh_ma20, True)
    if idx_z1 is not None:
        z1_c_map = {str(dt)[:10]: float(c) for dt, c in zip(idx_z1["dates"], idx_z1["close"])}
        z1_arr = np.array([z1_c_map.get(str(d), np.nan) for d in all_dates], dtype=float)
        z1_ma20 = rolling_mean(z1_arr, 20)
        z1_above20 = np.where(np.isfinite(z1_ma20), z1_arr >= z1_ma20, True)

    print(f"[3/4] 严格因果计算单股特征矩阵（{len(raw_data)} 只 × {n_dates} 交易日）...", flush=True)
    feats = {}
    day_records = [[] for _ in range(n_dates)]
    for c, d in raw_data.items():
        cap = meta.get(c, {}).get("cap_shares", 0.0)
        ft = compute_stock_features(c, d, cap, date_to_idx)
        if ft is None:
            continue
        feats[c] = ft
        g_arr = ft["g_idx"]
        for loc, g in enumerate(g_arr):
            if loc >= 65:
                day_records[int(g)].append((c, loc))

    STRAT_DEFS = [
        ("A1_飞龙潜渊_全量(次日开买·隔日卖)", "A_朋友原版"),
        ("A2_盘前寻龙_前20%(次日开买·隔日卖)", "A_朋友原版"),
        ("A3a_盘前寻龙_妖者恒妖档(pLb>=2.6)", "A_朋友原版"),
        ("A3b_盘前寻龙_强者恒强档(1.75~2.6)", "A_朋友原版"),
        ("A3c_盘前寻龙_龙头启动档(<1.75)", "A_朋友原版"),
        ("A4_盘前寻龙+竞价驼峰0~2%(隔日卖)", "A_朋友原版"),
        ("A5_盘前寻龙+朋友骑乘轨(破-5%或MA5)", "A_朋友原版"),
        ("A6_飞龙在天严门槛+骑乘轨(连板+安全垫)", "A_朋友原版"),
        ("B1_盘前寻龙+我方低吸(-1.2%)+4日闭环", "B_嫁接我方纪律"),
        ("B2_盘前寻龙+低吸+4日闭环+双指数MA20闸", "B_嫁接我方纪律"),
        ("B3_盘前寻龙+排毒(避倍量/钝化/低位)+低吸+MA20", "B_嫁接我方纪律"),
        ("B4_朋友试盘放量(vr20>=2)+低吸+4日闭环+MA20", "B_嫁接我方纪律"),
        ("B5_朋友拉升途中(ret20>=50%)+低吸+4日闭环+MA20", "B_嫁接我方纪律"),
        ("B6_朋友抗跌度>=0.6+低吸+4日闭环+MA20", "B_嫁接我方纪律"),
        ("C0_我方四核【启】基线(低吸+4日闭环+MA20)", "C_因子增益对照"),
        ("C1_四核启 + 朋友龙头身份(行业或细分前3)", "C_因子增益对照"),
        ("C2_四核启 + 剔除朋友高位钝化/非涨停突破", "C_因子增益对照"),
        ("C3_四核启 + 朋友抗跌度>=0.4", "C_因子增益对照"),
        ("C4_四核启 + 朋友试盘放量(vr20>=1.8)", "C_因子增益对照"),
    ]
    strat_trades = {nm: [] for nm, _ in STRAT_DEFS}

    IC_FACTORS = ["board_cnt", "pos60", "gene", "vr20", "kangdie", "prob6_h1", "ret20", "open_gap"]
    daily_ics = {k: [] for k in IC_FACTORS}
    pooled_x = {k: [] for k in IC_FACTORS}
    pooled_y = {k: [] for k in IC_FACTORS}

    print(f"[4/4] 开始逐日横截面穿越牛熊回测（{start_bt} ~ {end_bt}）...", flush=True)
    bt_days = 0
    for g in range(n_dates - 2):
        dt_str = str(all_dates[g])
        if dt_str < start_bt or dt_str > end_bt:
            continue
        recs = day_records[g]
        if len(recs) < 50:
            continue
        bt_days += 1
        yr = dt_str[:4]

        up_cnt = 0
        tot_cnt = 0
        gH = {}
        gR = {}
        for c, loc in recs:
            ft = feats[c]
            p = ft["pct"][loc]
            v = ft["vol"][loc]
            if not (np.isfinite(p) and v > 0):
                continue
            tot_cnt += 1
            if p > 0:
                up_cnt += 1
            hy_i, rs_i = hymap.get(c, (-1, 0))
            if hy_i >= 0:
                gH.setdefault(hy_i, []).append((p, c, loc))
            if rs_i > 0:
                gR.setdefault(rs_i, []).append((p, c, loc))

        breadth_pct = (up_cnt / tot_cnt * 100.0) if tot_cnt > 0 else 50.0
        macro_ok = bool(sh_above20[g] and z1_above20[g] and breadth_pct >= 45.0)

        sig = {}
        for hy_i, arr in gH.items():
            arr.sort(key=lambda x: x[0], reverse=True)
            for rk, (p, c, loc) in enumerate(arr[:3], start=1):
                item = sig.get(c)
                if item is None:
                    sig[c] = {"code": c, "loc": loc, "rankH": rk, "rankR": 0}
                else:
                    item["rankH"] = rk
        for rs_i, arr in gR.items():
            arr.sort(key=lambda x: x[0], reverse=True)
            for rk, (p, c, loc) in enumerate(arr[:3], start=1):
                item = sig.get(c)
                if item is None:
                    sig[c] = {"code": c, "loc": loc, "rankH": 0, "rankR": rk}
                else:
                    item["rankR"] = rk

        fly_list = []
        for c, item in sig.items():
            ft = feats[c]
            loc = item["loc"]
            rkH = item["rankH"]
            rkR = item["rankR"]
            a = 1.0 if rkH == 1 else (0.75 if rkH == 2 else (0.5 if rkH == 3 else 0.0))
            b = 1.0 if rkR == 1 else (0.75 if rkR == 2 else (0.5 if rkR == 3 else 0.0))
            S = min(1.0, max(a, b) + (0.15 if (a > 0 and b > 0) else 0.0))
            hs = ft["hs"][loc] if np.isfinite(ft["hs"][loc]) else 0.0
            vr = ft["vr5"][loc] if np.isfinite(ft["vr5"][loc]) else 0.0
            amt = ft["amt_yi"][loc] if np.isfinite(ft["amt_yi"][loc]) else 0.0
            T_sc = 0.4 * min(1.0, hs / 8.0) + 0.3 * min(1.0, vr / 2.5) + 0.3 * min(1.0, amt / 20.0)
            gene = round(50.0 * S + 50.0 * T_sc)
            base_lb = (
                2.65
                if (rkH == 1 and rkR == 1)
                else (2.05 if rkH == 1 else (1.85 if rkR == 1 else (1.50 if rkH == 2 else 1.25)))
            )
            pLb = max(1.0, min(4.0, base_lb + 0.25 * T_sc))
            item["gene"] = float(gene)
            item["pLb"] = float(pLb)
            fly_list.append(item)

        if not fly_list:
            continue

        genes_sorted = sorted(x["gene"] for x in fly_list)
        q_idx = max(0, min(len(genes_sorted) - 1, math.ceil(len(genes_sorted) * 0.80) - 1))
        gate_val = max(45.0, genes_sorted[q_idx])
        pool2_codes = set()
        fly_map = {}
        for item in fly_list:
            fly_map[item["code"]] = item
            if item["gene"] >= gate_val:
                pool2_codes.add(item["code"])

        def _rec_trade(sname, c, loc, buy_m, sell_m, score_val):
            ok, ret, hd, ex_g = simulate_trade(feats[c], loc, buy_m, sell_m)
            if ok:
                strat_trades[sname].append(
                    {"entry_g": g + 1, "exit_g": ex_g, "ret": ret, "score": score_val, "year": yr}
                )

        day_ic_buf = {k: [] for k in IC_FACTORS}
        day_ic_y = []

        for item in fly_list:
            c = item["code"]
            loc = item["loc"]
            ft = feats[c]
            gene = item["gene"]
            pLb = item["pLb"]

            if not (np.isfinite(ft["avg_amt20_wan"][loc]) and ft["avg_amt20_wan"][loc] >= 3000.0):
                continue

            _rec_trade("A1_飞龙潜渊_全量(次日开买·隔日卖)", c, loc, "open_raw", "t2_close", gene)

            ok_ic, ret_ic, _, _ = simulate_trade(ft, loc, "open_raw", "t2_close")
            if ok_ic and loc + 1 < len(ft["open"]):
                gap_next = (ft["open"][loc + 1] / ft["close"][loc] - 1.0) * 100.0
                vals = {
                    "board_cnt": float(ft["board_cnt"][loc]),
                    "pos60": float(ft["pos60"][loc]),
                    "gene": float(gene),
                    "vr20": float(ft["vr20"][loc]),
                    "kangdie": float(ft["kangdie"][loc]),
                    "prob6_h1": float(ft["prob6_h1"][loc]),
                    "ret20": float(ft["ret20"][loc]),
                    "open_gap": float(gap_next),
                }
                if all(np.isfinite(v) for v in vals.values()):
                    day_ic_y.append(ret_ic * 100.0)
                    for k in IC_FACTORS:
                        day_ic_buf[k].append(vals[k])

            if c not in pool2_codes:
                continue

            _rec_trade("A2_盘前寻龙_前20%(次日开买·隔日卖)", c, loc, "open_raw", "t2_close", gene)
            if pLb >= 2.6:
                _rec_trade("A3a_盘前寻龙_妖者恒妖档(pLb>=2.6)", c, loc, "open_raw", "t2_close", gene)
            elif pLb >= 1.75:
                _rec_trade("A3b_盘前寻龙_强者恒强档(1.75~2.6)", c, loc, "open_raw", "t2_close", gene)
            else:
                _rec_trade("A3c_盘前寻龙_龙头启动档(<1.75)", c, loc, "open_raw", "t2_close", gene)

            _rec_trade("A4_盘前寻龙+竞价驼峰0~2%(隔日卖)", c, loc, "open_hump_0_2", "t2_close", gene)
            _rec_trade("A5_盘前寻龙+朋友骑乘轨(破-5%或MA5)", c, loc, "open_raw", "friend_ride_10", gene)

            stg = int(ft["stage"][loc])
            pos60 = ft["pos60"][loc]
            vr20 = ft["vr20"][loc]
            if (
                ft["board_cnt"][loc] >= 1
                and stg in (1, 4, 5)
                and np.isfinite(pos60)
                and pos60 < 0.85
                and np.isfinite(vr20)
                and vr20 >= 1.8
            ):
                _rec_trade("A6_飞龙在天严门槛+骑乘轨(连板+安全垫)", c, loc, "open_hump_le4", "friend_ride_10", gene)

            _rec_trade("B1_盘前寻龙+我方低吸(-1.2%)+4日闭环", c, loc, "our_dip_12", "our_4d_loop", gene)
            if macro_ok:
                _rec_trade("B2_盘前寻龙+低吸+4日闭环+双指数MA20闸", c, loc, "our_dip_12", "our_4d_loop", gene)

                vr5 = ft["vr5"][loc]
                hs = ft["hs"][loc]
                is_poison_vol = np.isfinite(vr5) and (2.0 <= vr5 <= 3.2)
                if (
                    (not ft["is_zt"][loc])
                    and (not is_poison_vol)
                    and (stg != 0)
                    and np.isfinite(pos60)
                    and pos60 < 0.75
                    and hs <= 8.0
                ):
                    _rec_trade("B3_盘前寻龙+排毒(避倍量/钝化/低位)+低吸+MA20", c, loc, "our_dip_12", "our_4d_loop", gene)

                if stg == 4:
                    _rec_trade("B4_朋友试盘放量(vr20>=2)+低吸+4日闭环+MA20", c, loc, "our_dip_12", "our_4d_loop", gene)
                if stg == 5:
                    _rec_trade("B5_朋友拉升途中(ret20>=50%)+低吸+4日闭环+MA20", c, loc, "our_dip_12", "our_4d_loop", gene)
                kd = ft["kangdie"][loc]
                if np.isfinite(kd) and kd >= 0.6:
                    _rec_trade("B6_朋友抗跌度>=0.6+低吸+4日闭环+MA20", c, loc, "our_dip_12", "our_4d_loop", kd * 100.0)

        if len(day_ic_y) >= 15:
            y_arr = np.array(day_ic_y, dtype=float)
            for k in IC_FACTORS:
                x_arr = np.array(day_ic_buf[k], dtype=float)
                ic_val = spearman_corr(x_arr, y_arr)
                if np.isfinite(ic_val):
                    daily_ics[k].append(ic_val)
                pooled_x[k].extend(day_ic_buf[k])
                pooled_y[k].extend(day_ic_y)

        if macro_ok:
            for c, loc in recs:
                ft = feats[c]
                if not ft["our_qi"][loc]:
                    continue
                base_sc = 60.0 + (1.0 - ft["pos60"][loc]) * 20.0
                _rec_trade("C0_我方四核【启】基线(低吸+4日闭环+MA20)", c, loc, "our_dip_12", "our_4d_loop", base_sc)

                if c in fly_map:
                    _rec_trade("C1_四核启 + 朋友龙头身份(行业或细分前3)", c, loc, "our_dip_12", "our_4d_loop", base_sc + 10.0)
                stg = int(ft["stage"][loc])
                if stg not in (0, 1):
                    _rec_trade("C2_四核启 + 剔除朋友高位钝化/非涨停突破", c, loc, "our_dip_12", "our_4d_loop", base_sc)
                kd = ft["kangdie"][loc]
                if np.isfinite(kd) and kd >= 0.4:
                    _rec_trade("C3_四核启 + 朋友抗跌度>=0.4", c, loc, "our_dip_12", "our_4d_loop", base_sc + kd * 10.0)
                vr20 = ft["vr20"][loc]
                if np.isfinite(vr20) and vr20 >= 1.8:
                    _rec_trade("C4_四核启 + 朋友试盘放量(vr20>=1.8)", c, loc, "our_dip_12", "our_4d_loop", base_sc)

    summaries = [summarize_strategy(nm, grp, strat_trades[nm], all_dates, start_bt, end_bt) for nm, grp in STRAT_DEFS]

    csv_rows = []
    years_all = sorted({yr for s in summaries for yr in s["year_rets"].keys()})
    for s in summaries:
        row = {
            "分组": s["group"],
            "策略名称": s["name"],
            "信号成交笔数": s["n"],
            "胜率%": round(s["win_pct"], 2),
            "单笔期望%": round(s["mean_pct"], 3),
            "PF盈亏比": round(s["pf"], 2),
            "深亏(<-4%)%": round(s["deep_loss_pct"], 2),
            "大赚(>=5%)%": round(s["big_win_pct"], 2),
            "固定3仓复利%": round(s["comp_pct"], 2),
            "最大回撤%": round(s["max_dd_pct"], 2),
            "卡玛比": round(s["calmar"], 2),
            "正收益年数": s["pos_years"],
        }
        for yr in years_all:
            row[f"{yr}年%"] = round(s["year_rets"].get(yr, 0.0), 2)
        csv_rows.append(row)
    pd.DataFrame(csv_rows).to_csv(args.out_csv, index=False, encoding="utf-8-sig")

    md = []
    bt_actual_dates = [str(d) for d in all_dates if start_bt <= str(d) <= end_bt]
    actual_start = bt_actual_dates[0] if bt_actual_dates else start_bt
    actual_end = bt_actual_dates[-1] if bt_actual_dates else end_bt
    md.append("# 🐉 朋友《龙头量化选股平台 V1》2020 至今全主板穿越牛熊实测报告")
    md.append("")
    md.append(f"- **测试区间**：`{actual_start}` ~ `{actual_end}`（目标截止 `{end_bt}`，共 **{bt_days}** 个有效交易日）")
    md.append(f"- **标的池**：纯沪深主板 `60xxxx / 00xxxx`（实测加载 **{len(feats)}** 只，严排双创/北交所/ST/退市/僵尸股<3000万）")
    md.append("- **硬核风控口径**：严格因果零未来函数 ｜ 剔除 T+1 一字涨停 ｜ 跌停顺延卖出 ｜ 每笔硬扣双边 **0.20%** 费用")
    md.append("")

    md.append("## 一、A / B / C 三组全维度对比（含固定 3 仓真实账户复利）")
    md.append("")
    md.append("| 分组 | 策略名称 | 笔数 | 胜率 | 单笔期望 | PF | 深亏<-4% | 3仓复利 | 最大回撤 | 卡玛比 | 正年数 |")
    md.append("| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: |")
    for s in summaries:
        tag = "✅" if (s["mean_pct"] > 0.35 and s["pf"] >= 1.35) else ("⚠️" if s["mean_pct"] > 0 else "❌")
        md.append(
            f"| {s['group']} | {tag} {s['name']} | {s['n']} | {s['win_pct']:.1f}% | "
            f"{s['mean_pct']:+.3f}% | {s['pf']:.2f} | {s['deep_loss_pct']:.1f}% | "
            f"{s['comp_pct']:+.1f}% | {s['max_dd_pct']:.1f}% | {s['calmar']:.2f} | {s['pos_years']} |"
        )
    md.append("")

    if years_all:
        md.append("## 二、固定 3 仓逐年牛熊拆解（%）")
        md.append("")
        md.append("| 策略名称 | " + " | ".join(f"{y}年" for y in years_all) + " | 累计复利 |")
        md.append("| :--- | " + " | ".join("---:" for _ in years_all) + " | ---: |")
        for s in summaries:
            vals = " | ".join(f"{s['year_rets'].get(y, 0.0):+.1f}%" for y in years_all)
            md.append(f"| {s['name']} | {vals} | **{s['comp_pct']:+.1f}%** |")
        md.append("")

    md.append("## 三、纯主板按日截面 Spearman IC 实测（飞龙潜渊 · T+1开买→T+2收卖）")
    md.append("")
    md.append("| 因子 | 有效天数 | 按日均值 IC | 按日 t 值 | 全样本 IC | Q1(最低)→Q5(最高) 均值% | 方向判定 |")
    md.append("| :--- | ---: | ---: | ---: | ---: | :--- | :--- |")
    ic_cn = {
        "board_cnt": "板高(连板数)",
        "pos60": "60日位置(pos60)",
        "gene": "朋友基因分(geneScore)",
        "vr20": "20日量比(vr20)",
        "kangdie": "抗跌度(kangdie)",
        "prob6_h1": "6日首板概率(prob6)",
        "ret20": "20日涨幅(ret20)",
        "open_gap": "T+1高开幅度(open_gap)",
    }
    for k in IC_FACTORS:
        arr = np.array(daily_ics[k], dtype=float)
        d_cnt = len(arr)
        m_ic = float(arr.mean()) if d_cnt > 0 else 0.0
        sd_ic = float(arr.std(ddof=1)) if d_cnt > 1 else 0.0
        t_val = (m_ic / sd_ic * math.sqrt(d_cnt)) if (sd_ic > 1e-12 and d_cnt > 1) else 0.0
        px = np.array(pooled_x[k], dtype=float)
        py = np.array(pooled_y[k], dtype=float)
        p_ic = spearman_corr(px, py) if len(px) >= 20 else 0.0
        if len(px) >= 50:
            try:
                qs = pd.qcut(pd.Series(px).rank(method="first"), 5, labels=False)
                q_str = " · ".join(f"{py[qs == qi].mean():+.2f}" for qi in range(5))
            except Exception:
                q_str = "-"
        else:
            q_str = "-"
        verdict = (
            "🟢 显著正向"
            if (m_ic > 0 and t_val >= 2.0)
            else ("🔴 显著反向(越高越亏)" if (m_ic < 0 and t_val <= -2.0) else "⚪ 弱/无显著排序力")
        )
        md.append(f"| {ic_cn[k]} | {d_cnt} | {m_ic:+.4f} | {t_val:+.2f} | {p_ic:+.4f} | {q_str} | {verdict} |")
    md.append("")

    md.append("## 四、29 人委员会自动裁决（留 / 改 / 砍）")
    md.append("")
    best_a = max([s for s in summaries if s["group"] == "A_朋友原版"], key=lambda x: x["mean_pct"])
    best_b = max([s for s in summaries if s["group"] == "B_嫁接我方纪律"], key=lambda x: x["mean_pct"])
    c0 = [s for s in summaries if s["name"].startswith("C0_")][0]
    best_c = max(
        [s for s in summaries if s["group"] == "C_因子增益对照" and not s["name"].startswith("C0_")],
        key=lambda x: x["mean_pct"],
    )

    md.append(
        f"- **A 组（朋友原版）最优**：`{best_a['name']}`（胜率 **{best_a['win_pct']:.1f}%** · "
        f"单笔 **{best_a['mean_pct']:+.3f}%** · PF **{best_a['pf']:.2f}** · 3仓复利 **{best_a['comp_pct']:+.1f}%** · 回撤 **{best_a['max_dd_pct']:.1f}%**）"
    )
    md.append(
        f"- **B 组（嫁接我方纪律）最优**：`{best_b['name']}`（胜率 **{best_b['win_pct']:.1f}%** · "
        f"单笔 **{best_b['mean_pct']:+.3f}%** · PF **{best_b['pf']:.2f}** · 3仓复利 **{best_b['comp_pct']:+.1f}%** · 回撤 **{best_b['max_dd_pct']:.1f}%**）"
    )
    md.append(
        f"- **C 组（对我方四核启增益）**：基线 `C0` 单笔 **{c0['mean_pct']:+.3f}%**（胜率 {c0['win_pct']:.1f}%、PF {c0['pf']:.2f}） "
        f"vs 最优叠加 `{best_c['name']}` 单笔 **{best_c['mean_pct']:+.3f}%**（胜率 {best_c['win_pct']:.1f}%、PF {best_c['pf']:.2f}），"
        f"边际变化 **{best_c['mean_pct'] - c0['mean_pct']:+.3f}%**"
    )
    if best_a["mean_pct"] <= 0:
        md.append("- **裁决**：朋友原版在纯沪深主板 6 年口径下为**负期望**，不可直接照搬进实盘选股器；若 B 组或 C 组某单因子验证出显著正期望与低回撤增益，则只吸收该单因子，其余直接砍掉。")
    else:
        md.append("- **裁决**：朋友原版存在正期望窗口，请核对逐年牛熊分布与最大回撤，确认非单一年份行情透支后再决定是否立项集成。")

    report_text = "\n".join(md) + "\n"
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(report_text)

    summary_env = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_env:
        try:
            with open(summary_env, "a", encoding="utf-8") as f:
                f.write(report_text)
        except Exception:
            pass

    print("\n" + report_text)
    print(f"[完成] 耗时 {time.time() - t0:.1f}s ｜ 报告已写入 {args.out_md} 与 {args.out_csv}", flush=True)


def main():
    ap = argparse.ArgumentParser(description="朋友《龙头量化选股平台 V1》6年全主板回测验证引擎")
    ap.add_argument("--start-date", default="2020-01-01", help="回测起始日 (默认 2020-01-01)")
    ap.add_argument("--end-date", default="today", help="回测结束日 (默认 today=自动截止到北京时间今天)")
    ap.add_argument("--max-stocks", type=int, default=0, help="限制最大拉取股数（0=全主板3199只，300=快速冒烟）")
    ap.add_argument("--workers", type=int, default=20, help="并发拉取线程数")
    ap.add_argument("--cache-dir", default="bt_cache_dragon6y", help="6年日线本地缓存目录")
    ap.add_argument("--out-md", default="dragon6y_report.md", help="Markdown 战报输出路径")
    ap.add_argument("--out-csv", default="dragon6y_summary.csv", help="CSV 汇总表输出路径")
    ap.add_argument("--synthetic-test", action="store_true", help="离线合成数据自检")
    args = ap.parse_args()
    run_backtest(args)


if __name__ == "__main__":
    main()