#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
颗粒度对齐 · 及时起爆三档牛买 & 波段高点吃肉实测引擎（2020至今全主板）
================================================================================
核心回答用户两个问题：
  1) 颗粒度对齐后（剔除 DRAWLINE 2~3天未来滞后），信号能否更及时买入、抓住起爆点？
  2) 从及时买入点到波段最高点（30日/60日）理论能吃多少肉？按「一直涨一直拿、差不多卖掉」
     的实战波段卖法（骑红线EMA5 / 骑EMA10+RSI逃顶 / 动态回撤锁利），实盘到底能把几成肉装进口袋？
================================================================================
"""

import argparse
import base64
import datetime
import os
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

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
    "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"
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
ROUND_TRIP_FEE = 0.002


def get_mainboard_codes():
    raw = zlib.decompress(base64.b64decode(HYMAP_Z)).decode("ascii")
    codes = []
    for i in range(0, len(raw) - 9, 10):
        c = raw[i : i + 6]
        if c.startswith("60") or c.startswith("00"):
            codes.append(c)
    return sorted(set(codes))


def code_to_symbol(code6):
    return ("sh" if code6.startswith(("6", "9")) else "sz") + code6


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


def resolve_end_date(end_arg):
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


def fetch_qt_meta(codes):
    meta = {}
    sess = get_session()
    syms = [code_to_symbol(c) for c in codes]
    chunks = [syms[i : i + 60] for i in range(0, len(syms), 60)]

    def _one(ch):
        out = {}
        try:
            r = sess.get("https://qt.gtimg.cn/q=" + ",".join(ch), timeout=10)
            txt = r.content.decode("gbk", errors="ignore")
        except Exception:
            return out
        for line in txt.splitlines():
            if '="' not in line:
                continue
            p = line.split('="', 1)[1].rstrip('";').split("~")
            if len(p) < 46:
                continue
            c = p[2].strip()
            nm = p[1].strip()
            if len(c) == 6:
                out[c] = {"name": nm}
        return out

    with ThreadPoolExecutor(max_workers=12) as ex:
        for res in ex.map(_one, chunks):
            meta.update(res)
    return meta


def fetch_qq_kline_6y(symbol, start_date="2019-06-01", end_date="2026-12-31", qfq=True):
    fq = "qfq" if qfq else ""
    y0, y1 = int(start_date[:4]), int(end_date[:4])
    windows = []
    cur = y0
    while cur <= y1:
        w_end = min(cur + 1, y1)
        windows.append((start_date if cur == y0 else f"{cur}-01-01", end_date if w_end == y1 else f"{w_end}-12-31"))
        cur = w_end + 1
    sess = get_session()
    rows = {}
    for s_str, e_str in windows:
        for url in (
            f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={symbol},day,{s_str},{e_str},640,{fq}",
            f"https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param={symbol},day,{s_str},{e_str},640,{fq}",
        ):
            try:
                j = sess.get(url, timeout=9).json()
                node = (j.get("data") or {}).get(symbol) or {}
                arr = node.get("qfqday") or node.get("day") or []
                if arr:
                    for row in arr:
                        if len(row) < 6:
                            continue
                        d = str(row[0])[:10]
                        o, c, h, l, v = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
                        if o > 0 and c > 0 and h > 0 and l > 0:
                            rows[d] = (o, h, l, c, v)
                    break
            except Exception:
                continue
    if not rows:
        return None
    dates = sorted(rows.keys())
    mat = np.array([rows[d] for d in dates], dtype=np.float64)
    return {"dates": np.array(dates), "open": mat[:, 0], "high": mat[:, 1], "low": mat[:, 2], "close": mat[:, 3], "vol": mat[:, 4]}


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
    data = fetch_qq_kline_6y(code_to_symbol(code6), start_date=start_date, end_date=end_date, qfq=True)
    if data is not None and len(data["dates"]) >= 80:
        try:
            np.savez_compressed(path, **data)
        except Exception:
            pass
        return data
    return cached


# ==============================================================================
# 通达信精准算子（100% 因果无未来）
# ==============================================================================
def tdx_ma(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).mean().to_numpy()


def tdx_ema(arr, n):
    return pd.Series(arr, dtype=float).ewm(span=n, adjust=False).mean().to_numpy()


def tdx_sma(arr, n, m=1):
    return pd.Series(arr, dtype=float).ewm(alpha=float(m) / float(n), adjust=False).mean().to_numpy()


def tdx_hhv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).max().to_numpy()


def tdx_llv(arr, n):
    return pd.Series(arr, dtype=float).rolling(n, min_periods=n).min().to_numpy()


def tdx_ref(arr, n=1):
    if arr.dtype == bool:
        out = np.zeros(len(arr), dtype=bool)
    else:
        out = np.full(len(arr), np.nan, dtype=float)
    if n < len(arr):
        out[n:] = arr[:-n]
    return out


def tdx_cross(a, b):
    n = len(b) if np.isscalar(a) else len(a)
    a_arr = np.full(n, float(a), dtype=float) if np.isscalar(a) else np.asarray(a, dtype=float)
    b_arr = np.full(n, float(b), dtype=float) if np.isscalar(b) else np.asarray(b, dtype=float)
    return (a_arr > b_arr) & (tdx_ref(a_arr, 1) <= tdx_ref(b_arr, 1))


def tdx_count(cond, n):
    return pd.Series(cond.astype(float)).rolling(n, min_periods=1).sum().to_numpy()


def tdx_filter(cond, n):
    out = np.zeros(len(cond), dtype=bool)
    cool = 0
    for i in range(len(cond)):
        if cool > 0:
            cool -= 1
            continue
        if cond[i]:
            out[i] = True
            cool = n
    return out


def compute_timely_features(code, d, date_to_idx):
    dates = d["dates"]
    O, H, L, C, V = d["open"], d["high"], d["low"], d["close"], d["vol"]
    n = len(C)
    if n < 80:
        return None

    prev_c = tdx_ref(C, 1)
    tol = np.maximum(0.015, np.nan_to_num(prev_c, nan=0.0) * 0.002)
    is_zt = (prev_c > 0) & (C >= prev_c * 1.0995) & (np.abs(C - H) <= tol)
    is_dt = (prev_c > 0) & (C <= prev_c * 0.9005)
    is_oneword_zt = is_zt & (np.abs(O - H) <= tol) & (np.abs(L - H) <= tol)
    is_oneword_dt = is_dt & (np.abs(H - L) <= tol)

    valid = np.arange(n) >= 65

    # --- 基础均线与原公式低位标尺 ---
    ema3 = tdx_ema(C, 3)
    ema5 = tdx_ema(C, 5)
    ema10 = tdx_ema(C, 10)
    ema13 = tdx_ema(C, 13)
    ema20 = tdx_ema(C, 20)

    avg_px = (O + H + L + C) * 0.25
    ma_avg13 = tdx_ma(avg_px, 13)
    cys13 = np.where(ma_avg13 > 0, 100.0 * (C - ma_avg13) / ma_avg13, 0.0)
    hh21 = tdx_hhv(H, 21)
    hr55, hry55 = tdx_hhv(H, 55), tdx_llv(L, 55)
    hry33 = np.sqrt(np.maximum(hr55 * hry55, 0.0))

    # --- 指标1底部铺垫与逃顶信号 ---
    ll18, hh18 = tdx_llv(L, 18), tdx_hhv(H, 18)
    rsv18 = np.where(hh18 > ll18, (C - ll18) / (hh18 - ll18) * 100.0, 50.0)
    k18 = tdx_ema(rsv18, 3)
    d18 = tdx_ema(k18, 3)
    j18 = 3.0 * k18 - 2.0 * d18
    kdj_rev = tdx_filter((tdx_ref(tdx_count(j18 < tdx_ref(j18, 1), 5) >= 3, 1)) & (tdx_ref(j18, 1) < 20.0) & (j18 > tdx_ref(j18, 1)), 3) & (k18 >= d18)

    rsi3 = tdx_sma(np.maximum(C - prev_c, 0.0), 3, 1) / np.maximum(tdx_sma(np.abs(C - prev_c), 3, 1), 1e-4) * 100.0
    rsi_bot = tdx_cross(rsi3, 15.0)
    oversold = (cys13 < -8.0) & (cys13 > -16.0)
    ar22 = tdx_ref(L, 1)
    ar33 = tdx_sma(np.abs(L - ar22), 3, 1) / np.maximum(tdx_sma(np.maximum(L - ar22, 0.0), 3, 1), 1e-4) * 100.0
    ar44 = tdx_ema(ar33 * 10.0, 3)
    ar888 = tdx_ema(np.where(L <= tdx_llv(L, 13), (ar44 + tdx_hhv(ar44, 13) * 2.0) / 2.0, 0.0), 3) / 618.0
    xichou = np.minimum(ar888, 100.0)

    diff = tdx_ema(C, 12) - tdx_ema(C, 26)
    dea = tdx_ema(diff, 9)
    m_buy = (diff < 0) & tdx_cross(diff, dea)

    base_pad10 = tdx_count(oversold | (xichou >= 3.0) | rsi_bot | kdj_rev, 10) >= 1
    oversold10 = tdx_count(oversold, 10) >= 1

    # 原指标自带高位逃顶 RSI
    var58 = tdx_sma(np.maximum(C - prev_c, 0.0), 7, 1) / np.maximum(tdx_sma(np.abs(C - prev_c), 7, 1), 1e-4) * 100.0
    zx = tdx_sma(np.maximum(C - prev_c, 0.0), 6, 1) / np.maximum(tdx_sma(np.abs(C - prev_c), 6, 1), 1e-4) * 100.0
    rsi_top_sell = tdx_filter(tdx_cross(79.0, var58), 4) | tdx_cross(84.0, zx) | tdx_cross(90.0, rsi3)

    # --- 颗粒度对齐三档及时起爆（100% 零未来函数，与 tdx_timely_bull_v1.txt 完全一致） ---
    bear_pullback = (tdx_ref(tdx_count(ema5 < ema13, 5) >= 3, 1)) & (tdx_llv(L, 5) <= tdx_llv(L, 13) * 1.02)

    # 档A：极速拐点（最早，提前1~3天）
    fast_turn = (
        bear_pullback
        & (L >= tdx_ref(L, 1) * 0.995)
        & (C > O)
        & ((C > tdx_ref(np.maximum(O, C), 1)) | (C > ema3))
        & (j18 > tdx_ref(j18, 1))
    )

    # 档B：颗粒对齐·主升起爆（阳线站上EMA5 + EMA5上拐或突破 + 放量）
    aligned_launch = (
        (bear_pullback | tdx_ref(bear_pullback, 1))
        & (C > ema5)
        & (C > O)
        & ((ema5 >= tdx_ref(ema5, 1)) | tdx_cross(C, ema5))
        & (V > tdx_ref(V, 1))
    )

    # 档C：双线金叉确认（EMA5 上穿 EMA13）
    gold_cross = tdx_cross(ema5, ema13) & (C > ema5)

    # 三档牛买定义（对应原公式低位标尺）
    cys_ma2 = tdx_ma(cys13, 2)
    short_cond = (tdx_llv(cys13, 2) <= tdx_llv(cys13, 7) + 1e-6) & (tdx_count(cys13 < 0, 2) >= 1) & tdx_cross(cys13, cys_ma2)
    mid_cond = C < (hh21 * 0.82)
    big_cond = C < hry33

    signals = {
        "L1a_极速拐点·大牛买(最早提前1~3天)": valid & fast_turn & big_cond,
        "L1b_极速拐点·中牛买(21日超跌18%)": valid & fast_turn & mid_cond,
        "L1c_极速拐点·共振强牛(叠10日超跌/吸筹)": valid & fast_turn & (big_cond | mid_cond) & oversold10,

        "L2a_颗粒起爆·短牛买(修CYS13·及时站EMA5)": valid & aligned_launch & short_cond,
        "L2b_颗粒起爆·中牛买(及时站EMA5+放量)": valid & aligned_launch & mid_cond,
        "L2c_颗粒起爆·大牛买(及时站EMA5+放量)": valid & aligned_launch & big_cond,
        "L2d_颗粒起爆·大牛+指标1底部铺垫(双图共振)": valid & aligned_launch & big_cond & base_pad10,
        "L2e_颗粒起爆·超跌共振强牛(10日超跌+起爆)": valid & aligned_launch & (big_cond | mid_cond) & oversold10,

        "L3a_双线金叉(EMA5穿13)·大牛低位": valid & gold_cross & big_cond,
        "L3b_双线金叉(EMA5穿13)·中牛超跌": valid & gold_cross & mid_cond,
        "L3c_双线金叉+10日超跌(主升确认共振)": valid & gold_cross & oversold10,
        "L3d_超跌临界+5日内颗粒起爆(最纯波段节点)": valid & oversold10 & aligned_launch & (C > ema5) & (k18 >= d18),
    }

    # 排序分（优先高弹性低位且有放量承接的标的）
    vr5 = V / np.maximum(tdx_ref(tdx_ma(V, 5), 1), 1.0)
    score = np.clip(50.0 + np.minimum(vr5, 3.0) * 10.0 + (hry33 - C) / np.maximum(hry33, 0.01) * 100.0, 1.0, 100.0)

    g_idx = np.array([date_to_idx.get(str(dt)[:10], -1) for dt in dates], dtype=np.int32)
    vm = g_idx >= 0
    if int(vm.sum()) < 80:
        return None

    return {
        "code": code,
        "dates": dates[vm],
        "g_idx": g_idx[vm],
        "open": O[vm],
        "high": H[vm],
        "low": L[vm],
        "close": C[vm],
        "vol": V[vm],
        "ema5": ema5[vm],
        "ema10": ema10[vm],
        "ema13": ema13[vm],
        "rsi_top": rsi_top_sell[vm],
        "ow_zt": is_oneword_zt[vm],
        "ow_dt": is_oneword_dt[vm],
        "score": score[vm],
        "signals": {k: v[vm] for k, v in signals.items()},
    }


def eval_wave_trades(ft, mask, start_bt, end_bt):
    """
    从信号日 t -> T+1 开盘买入（也可兼容当日尾盘模拟，主口径严格 T+1 开盘买防未来）：
      - 理论吃到最高点：30日/60日最高点 MFE30 / MFE60、到达最高点天数、大涨>=15%/30%/50%概率、最大浮亏 MAE30
      - 实战「一直涨一直拿 · 差不多卖掉」三种波段卖法：
          W1_骑红线EMA5 : 跌破-7%止损；否则收盘跌破 EMA5 离场（贴着红线吃波段）
          W2_宽骑EMA10+RSI顶 : 跌破-8%止损；否则收盘跌破 EMA10 或 浮盈>=8%后出RSI高抛 离场
          W3_动态回撤锁肉 : 跌破-7%止损；浮盈曾>=10%后从最高点回撤6%锁利，曾>=25%后回撤8%锁利（最长60日）
    """
    O, H, L, C, V = ft["open"], ft["high"], ft["low"], ft["close"], ft["vol"]
    ema5, ema10, rsi_top = ft["ema5"], ft["ema10"], ft["rsi_top"]
    ow_zt, ow_dt = ft["ow_zt"], ft["ow_dt"]
    dates, g_idx, sc = ft["dates"], ft["g_idx"], ft["score"]
    n = len(C)

    idxs = np.flatnonzero(mask)
    records = []
    last_t = -999

    def _safe_exit(idx, px_cand):
        k = idx
        while k < n - 1 and ow_dt[k]:
            k += 1
        return (O[k], k) if k != idx else (px_cand, idx)

    for t in idxs:
        if t - last_t < 5:
            continue
        ds = str(dates[t])[:10]
        if ds < start_bt or ds > end_bt:
            continue
        b = t + 1
        if b >= n - 5:
            continue
        if not (O[b] > 0 and V[b] > 0) or ow_zt[b]:
            continue
        last_t = t
        entry = O[b]

        # 理论到最高点的肉（30日 & 60日）
        e30 = min(n, b + 31)
        e60 = min(n, b + 61)
        h_slice30 = H[b + 1 : e30]
        l_slice30 = L[b + 1 : e30]
        h_slice60 = H[b + 1 : e60]
        if len(h_slice30) == 0:
            continue
        mfe30 = float(np.max(h_slice30) / entry - 1.0 - ROUND_TRIP_FEE)
        mae30 = float(np.min(l_slice30) / entry - 1.0)
        peak_day30 = int(np.argmax(h_slice30)) + 1
        mfe60 = float(np.max(h_slice60) / entry - 1.0 - ROUND_TRIP_FEE)
        peak_day60 = int(np.argmax(h_slice60)) + 1

        max_k = min(n - 1, b + 60)

        # --- W1: 骑红线 EMA5（破-7%硬止损，否则收盘跌破EMA5卖） ---
        w1_ex = max_k
        w1_px = C[max_k]
        for k in range(b + 1, max_k + 1):
            if L[k] <= entry * 0.93:
                w1_px, w1_ex = _safe_exit(k, min(O[k], entry * 0.93))
                break
            if np.isfinite(ema5[k]) and C[k] < ema5[k]:
                w1_px, w1_ex = _safe_exit(k, C[k])
                break
        w1_ret = w1_px / entry - 1.0 - ROUND_TRIP_FEE
        w1_hd = w1_ex - b

        # --- W2: 宽骑 EMA10 + RSI高位逃顶（破-8%止损；或收盘破EMA10；或浮盈>=8%遇RSI顶） ---
        w2_ex = max_k
        w2_px = C[max_k]
        for k in range(b + 1, max_k + 1):
            if L[k] <= entry * 0.92:
                w2_px, w2_ex = _safe_exit(k, min(O[k], entry * 0.92))
                break
            if rsi_top[k] and C[k] >= entry * 1.08:
                w2_px, w2_ex = _safe_exit(k, C[k])
                break
            if np.isfinite(ema10[k]) and C[k] < ema10[k] and k >= b + 2:
                w2_px, w2_ex = _safe_exit(k, C[k])
                break
        w2_ret = w2_px / entry - 1.0 - ROUND_TRIP_FEE
        w2_hd = w2_ex - b

        # --- W3: 动态回撤移动止盈（破-7%止损；最高浮盈>=10%后从峰值回撤6%锁利，>=25%后回撤8%锁利） ---
        w3_ex = max_k
        w3_px = C[max_k]
        peak_px = H[b]
        for k in range(b + 1, max_k + 1):
            # 先按前序峰值确定今日动态止损/锁利线（严格无日内未来）
            peak_gain = peak_px / entry - 1.0
            if peak_gain >= 0.25:
                stop_line = max(entry * 1.08, peak_px * 0.92)
            elif peak_gain >= 0.10:
                stop_line = max(entry * 1.02, peak_px * 0.94)
            else:
                stop_line = entry * 0.93
            if L[k] <= stop_line:
                w3_px, w3_ex = _safe_exit(k, min(O[k], stop_line))
                break
            if H[k] > peak_px:
                peak_px = H[k]
        w3_ret = w3_px / entry - 1.0 - ROUND_TRIP_FEE
        w3_hd = w3_ex - b

        records.append({
            "entry_g": int(g_idx[b]),
            "score": float(sc[t]),
            "mfe30": mfe30,
            "mae30": mae30,
            "peak_day30": peak_day30,
            "mfe60": mfe60,
            "peak_day60": peak_day60,
            "w1_ret": w1_ret, "w1_hd": w1_hd, "w1_ex_g": int(g_idx[w1_ex]),
            "w2_ret": w2_ret, "w2_hd": w2_hd, "w2_ex_g": int(g_idx[w2_ex]),
            "w3_ret": w3_ret, "w3_hd": w3_hd, "w3_ex_g": int(g_idx[w3_ex]),
        })
    return records


def sim_3slot(records, ret_key, ex_key, all_dates, start_bt, end_bt):
    if not records:
        return 0.0, 0.0, 0.0, "0/0", {}
    by_e = {}
    for r in records:
        by_e.setdefault(r["entry_g"], []).append(r)
    for g in by_e:
        by_e[g].sort(key=lambda x: x["score"], reverse=True)

    eq, peak, max_dd = 1.0, 1.0, 0.0
    active = []
    y_st, y_en = {}, {}
    for g, d_str in enumerate(all_dates):
        ds = str(d_str)
        if ds < start_bt or ds > end_bt:
            continue
        yr = ds[:4]
        if yr not in y_st:
            y_st[yr] = eq
        still = []
        for ex_g, cap, ret in active:
            if ex_g <= g:
                eq += cap * ret
            else:
                still.append((ex_g, cap, ret))
        active = still
        if eq > peak:
            peak = eq
        dd = (eq / peak - 1.0) * 100.0
        if dd < max_dd:
            max_dd = dd
        cands = by_e.get(g)
        if cands and len(active) < 3:
            free = 3 - len(active)
            cap = eq / 3.0
            for tr in cands[:free]:
                active.append((tr[ex_key], cap, tr[ret_key]))
        y_en[yr] = eq

    for ex_g, cap, ret in active:
        eq += cap * ret
    y_rets = {}
    pos_y = 0
    for yr in sorted(y_st.keys()):
        r = (y_en.get(yr, y_st[yr]) / y_st[yr] - 1.0) * 100.0 if y_st[yr] > 0 else 0.0
        y_rets[yr] = r
        if r > 0:
            pos_y += 1
    tot_y = max(1, len(y_rets))
    comp = (eq - 1.0) * 100.0
    cagr = ((eq ** (1.0 / tot_y)) - 1.0) * 100.0 if eq > 0 else -100.0
    calmar = (cagr / abs(max_dd)) if max_dd < -0.01 else 0.0
    return comp, max_dd, calmar, f"{pos_y}/{tot_y}", y_rets


def stat_ret(arr):
    if len(arr) == 0:
        return 0.0, 0.0, 0.0
    a = np.asarray(arr, dtype=float)
    w = a > 0
    gw = float(a[w].sum())
    gl = float(abs(a[~w].sum()))
    pf = (gw / gl) if gl > 1e-9 else (9.99 if gw > 0 else 0.0)
    return float(a.mean() * 100.0), float(w.mean() * 100.0), pf


def build_synthetic(n_stocks=100, n_days=420):
    rng = np.random.default_rng(19)
    codes = get_mainboard_codes()[:n_stocks]
    bdates = pd.bdate_range("2023-01-03", periods=n_days).strftime("%Y-%m-%d").to_numpy()
    raw = {}
    for c in codes:
        r = np.clip(rng.normal(0.0004, 0.029, n_days), -0.098, 0.098)
        cl = 12.0 * np.cumprod(1.0 + r)
        pc = np.concatenate(([12.0], cl[:-1]))
        op = np.clip(pc * (1.0 + rng.normal(0.0, 0.012, n_days)), pc * 0.9, pc * 1.1)
        hi = np.minimum(pc * 1.1, np.maximum(op, cl) * (1.0 + np.abs(rng.normal(0.012, 0.01, n_days))))
        lo = np.maximum(pc * 0.9, np.minimum(op, cl) * (1.0 - np.abs(rng.normal(0.012, 0.01, n_days))))
        vl = np.round(rng.lognormal(11.0, 0.65, n_days), 0)
        raw[c] = {"dates": bdates, "open": op, "high": hi, "low": lo, "close": cl, "vol": vl}
    return raw


def run(args):
    t0 = time.time()
    os.makedirs(args.cache_dir, exist_ok=True)
    if args.synthetic_test:
        raw_data = build_synthetic()
        start_bt, end_bt = "2023-06-01", "2024-12-31"
    else:
        start_bt = str(args.start_date or "2020-01-01").strip()[:10]
        end_bt = resolve_end_date(args.end_date)
        fetch_start = f"{int(start_bt[:4]) - 1}-06-01"
        codes_all = get_mainboard_codes()
        if args.max_stocks > 0:
            codes_all = codes_all[: args.max_stocks]
        meta = fetch_qt_meta(codes_all)
        codes = [c for c in codes_all if not (c in meta and ("ST" in meta[c]["name"].upper() or "退" in meta[c]["name"]))]
        print(f"[1/2] 加载 {len(codes)} 只沪深主板日线（复用缓存 {args.cache_dir}）...", flush=True)
        raw_data = {}
        with ThreadPoolExecutor(max_workers=args.workers) as ex:
            futs = {ex.submit(load_or_fetch_stock, c, args.cache_dir, fetch_start, end_bt): c for c in codes}
            done = 0
            for fut in as_completed(futs):
                c = futs[fut]
                done += 1
                try:
                    res = fut.result()
                    if res is not None:
                        raw_data[c] = res
                except Exception:
                    pass
                if done % 600 == 0 or done == len(codes):
                    print(f"      进度 {done}/{len(codes)} | 加载 {len(raw_data)} 只 | {time.time()-t0:.1f}s", flush=True)

    all_dates = np.array(sorted({str(x)[:10] for d in raw_data.values() for x in d["dates"]}))
    date_to_idx = {str(d): i for i, d in enumerate(all_dates)}

    print(f"[2/2] 测算颗粒度对齐及时起爆 & 波段最高点吃肉闭环（{len(raw_data)} 只）...", flush=True)
    sig_recs = {}
    for c, d in raw_data.items():
        ft = compute_timely_features(c, d, date_to_idx)
        if ft is None:
            continue
        for sn, mask in ft["signals"].items():
            recs = eval_wave_trades(ft, mask, start_bt, end_bt)
            if recs:
                sig_recs.setdefault(sn, []).extend(recs)
            else:
                sig_recs.setdefault(sn, [])

    actual_ds = [str(d) for d in all_dates if start_bt <= str(d) <= end_bt]
    a_st = actual_ds[0] if actual_ds else start_bt
    a_en = actual_ds[-1] if actual_ds else end_bt

    md = []
    md.append("# 🎯 颗粒度对齐 · 零未来及时起爆三档牛买 & 波段高点吃肉实测报告")
    md.append("")
    md.append(f"- **测试区间**：`{a_st}` ~ `{a_en}`（共 **{len(actual_ds)}** 个交易日） ｜ **纯沪深主板**：**{len(raw_data)}** 只（排ST/退市）")
    md.append("- **颗粒度对齐说明**：彻底替换原 `DRAWLINE` 2~3天未来滞后，改为**当日收盘即可定型、T+1开盘直买**（剔一字涨停、扣双边 `0.20%` 费用），零大盘闸、零低吸门槛")
    md.append("- **实测核心**：表一看「从买点到波段最高点理论能吃多少肉」；表二/三看「一直涨一直拿、差不多卖掉」三种波段卖法实盘真正落袋的肉、PF、3仓复利与回撤")
    md.append("")

    # 表一：理论波段最高点吃肉空间
    md.append("## 一、及时起爆买点 → 波段最高点理论肉空间（30日 & 60日）")
    md.append("")
    md.append("| 及时起爆信号（100%零未来） | 笔数 | 30日最高均值 | 60日最高均值 | 均达峰日(60日) | 大涨≥15% | 大涨≥30% | 大涨≥50% | 30日最大浮亏 |")
    md.append("| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")

    summary_rows = []
    for sn in sorted(sig_recs.keys()):
        recs = sig_recs[sn]
        n = len(recs)
        if n == 0:
            continue
        m30 = np.array([r["mfe30"] for r in recs])
        m60 = np.array([r["mfe60"] for r in recs])
        mae30 = np.array([r["mae30"] for r in recs])
        pk60 = np.array([r["peak_day60"] for r in recs])

        w1_m, w1_w, w1_pf = stat_ret([r["w1_ret"] for r in recs])
        w1_hd = float(np.mean([r["w1_hd"] for r in recs]))
        w1_comp, w1_dd, w1_cal, w1_py, w1_yrs = sim_3slot(recs, "w1_ret", "w1_ex_g", all_dates, start_bt, end_bt)

        w2_m, w2_w, w2_pf = stat_ret([r["w2_ret"] for r in recs])
        w2_hd = float(np.mean([r["w2_hd"] for r in recs]))
        w2_comp, w2_dd, w2_cal, w2_py, w2_yrs = sim_3slot(recs, "w2_ret", "w2_ex_g", all_dates, start_bt, end_bt)

        w3_m, w3_w, w3_pf = stat_ret([r["w3_ret"] for r in recs])
        w3_hd = float(np.mean([r["w3_hd"] for r in recs]))
        w3_comp, w3_dd, w3_cal, w3_py, w3_yrs = sim_3slot(recs, "w3_ret", "w3_ex_g", all_dates, start_bt, end_bt)

        # 大行情(60日内曾涨>=20%)样本里，W3动态回撤能吃回最高点多少比例的肉
        big_recs = [r for r in recs if r["mfe60"] >= 0.20]
        if big_recs:
            cap_w2 = float(np.mean([r["w2_ret"] / max(r["mfe60"], 0.01) for r in big_recs]) * 100.0)
            cap_w3 = float(np.mean([r["w3_ret"] / max(r["mfe60"], 0.01) for r in big_recs]) * 100.0)
        else:
            cap_w2, cap_w3 = 0.0, 0.0

        md.append(
            f"| {sn} | {n} | **{m30.mean()*100:+.1f}%** | **{m60.mean()*100:+.1f}%** | 第{pk60.mean():.0f}天 | "
            f"{(m60>=0.15).mean()*100:.1f}% | {(m60>=0.30).mean()*100:.1f}% | {(m60>=0.50).mean()*100:.1f}% | {mae30.mean()*100:.1f}% |"
        )
        summary_rows.append({
            "信号名称": sn, "笔数": n,
            "30日最高均值%": round(float(m30.mean()*100), 2),
            "60日最高均值%": round(float(m60.mean()*100), 2),
            "大涨>=30%率%": round(float((m60>=0.30).mean()*100), 1),
            "大涨>=50%率%": round(float((m60>=0.50).mean()*100), 1),
            "30日最大浮亏%": round(float(mae30.mean()*100), 2),
            "W1骑EMA5均益%": round(w1_m, 2), "W1胜率%": round(w1_w, 1), "W1_PF": round(w1_pf, 2), "W1均持天": round(w1_hd, 1),
            "W1_3仓复利%": round(w1_comp, 1), "W1回撤%": round(w1_dd, 1), "W1正年": w1_py,
            "W2骑EMA10+RSI均益%": round(w2_m, 2), "W2胜率%": round(w2_w, 1), "W2_PF": round(w2_pf, 2), "W2均持天": round(w2_hd, 1),
            "W2_3仓复利%": round(w2_comp, 1), "W2回撤%": round(w2_dd, 1), "W2卡玛": round(w2_cal, 2), "W2正年": w2_py, "W2大肉捕获%": round(cap_w2, 1),
            "W3动态回撤锁利均益%": round(w3_m, 2), "W3胜率%": round(w3_w, 1), "W3_PF": round(w3_pf, 2), "W3均持天": round(w3_hd, 1),
            "W3_3仓复利%": round(w3_comp, 1), "W3回撤%": round(w3_dd, 1), "W3卡玛": round(w3_cal, 2), "W3正年": w3_py, "W3大肉捕获%": round(cap_w3, 1),
            "_w3_yrs": w3_yrs,
        })
    md.append("")

    # 表二：三种波段卖法对比
    md.append("## 二、实战「一直涨一直拿 · 差不多卖掉」三种波段卖法闭环对比")
    md.append("")
    md.append("| 及时起爆信号 | W1骑红线EMA5均益(PF·天数) | W2骑EMA10+RSI顶均益(PF·天数) | **W3动态回撤锁利均益(胜率·PF·天数)** | 大行情吃肉率(W3占最高点) |")
    md.append("| :--- | :---: | :---: | :---: | ---: |")
    for r in sorted(summary_rows, key=lambda x: x["W3_PF"], reverse=True):
        md.append(
            f"| {r['信号名称']} | {r['W1骑EMA5均益%']:+.2f}% (PF {r['W1_PF']:.2f} · {r['W1均持天']:.0f}天) | "
            f"{r['W2骑EMA10+RSI均益%']:+.2f}% (PF {r['W2_PF']:.2f} · {r['W2均持天']:.0f}天) | "
            f"**{r['W3动态回撤锁利均益%']:+.2f}%** ({r['W3胜率%']:.0f}% · PF **{r['W3_PF']:.2f}** · {r['W3均持天']:.0f}天) | "
            f"**{r['W3大肉捕获%']:.1f}%** |"
        )
    md.append("")

    # 表三：W3动态回撤锁利 · 固定3仓真实账户逐年复利
    years_all = sorted({yr for r in summary_rows for yr in r["_w3_yrs"].keys()})
    md.append("## 三、W3 动态回撤锁利 · 固定 3 仓真实账户 2020至今复利与回撤")
    md.append("")
    md.append("| 信号名称 | 3仓累计复利 | 最大回撤 | 卡玛比 | 正年数 | " + " | ".join(f"{y}年" for y in years_all) + " |")
    md.append("| :--- | ---: | ---: | ---: | :---: | " + " | ".join("---:" for _ in years_all) + " |")
    for r in sorted(summary_rows, key=lambda x: x["W3_3仓复利%"], reverse=True):
        y_str = " | ".join(f"{r['_w3_yrs'].get(y, 0.0):+.1f}%" for y in years_all)
        md.append(f"| {r['信号名称']} | **{r['W3_3仓复利%']:+.1f}%** | {r['W3回撤%']:.1f}% | {r['W3卡玛']:.2f} | {r['W3正年']} | {y_str} |")
    md.append("")

    csv_clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in summary_rows]
    pd.DataFrame(csv_clean).to_csv(args.out_csv, index=False, encoding="utf-8-sig")

    report = "\n".join(md) + "\n"
    with open(args.out_md, "w", encoding="utf-8") as f:
        f.write(report)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        try:
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write(report)
        except Exception:
            pass
    print("\n" + report)
    print(f"[完成] 耗时 {time.time()-t0:.1f}s", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--start-date", default="2020-01-01")
    ap.add_argument("--end-date", default="today")
    ap.add_argument("--max-stocks", type=int, default=0)
    ap.add_argument("--workers", type=int, default=20)
    ap.add_argument("--cache-dir", default="bt_cache_dragon6y")
    ap.add_argument("--out-md", default="timely_wave_report.md")
    ap.add_argument("--out-csv", default="timely_wave_summary.csv")
    ap.add_argument("--synthetic-test", action="store_true")
    run(ap.parse_args())


if __name__ == "__main__":
    main()