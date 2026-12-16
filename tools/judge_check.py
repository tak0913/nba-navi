#!/usr/bin/env python3
"""Claudeの判定(scripts/claude_judge.json)が決まりを守っているか確かめる。OKなら「OK」とだけ出す。
  python3 tools/judge_check.py
"""
import datetime as dt
import json, os, re, sys

HERE = os.path.dirname(os.path.abspath(__file__))
S = os.path.join(HERE, "..", "scripts")
RK = {"-": 0, "C": 1, "B": 2, "A": 3, "S": 4, "SS": 5}
cfg = json.load(open(os.path.join(S, "config.json")))
steps = cfg["judge"]["claude_max_steps"]
cj = json.load(open(os.path.join(S, "claude_judge.json")))
owner = json.load(open(os.path.join(S, "judgments.json"))).get("owner", [])
case_ids = {o["id"] for o in owner}
reviews = cj.get("reviews") or {}
# 判例として使えるのは、検討が済んだもの(採用・一部採用)か、持ち主が押し直したものだけ
ok_cases = {o["id"] for o in owner if o.get("again") or (reviews.get(o["id"]) or {}).get("verdict") in ("adopt", "partial")}
by_case = {o["id"]: o for o in owner}
try:
    arch = {r["id"]: r for r in json.load(open(os.path.join(S, "archive.json")))}
except Exception:
    arch = {}
TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date().isoformat()   # 日本時間
bad = []
SCORE = re.compile(r"\d{2,3}\s*[-–対]\s*\d{2,3}")
RESULT = re.compile(r"勝った|負けた|勝利|敗れ|敗戦|勝ち越し|白星|黒星")
for gid, c in (cj.get("claude") or {}).items():
    if not str(gid).isdigit():
        bad.append(f"{gid}: 試合idが数字でない")
        continue
    if not isinstance(c, dict) or not c.get("at"):
        bad.append(f"{gid}: at(日付)がない")
        continue
    to = c.get("to")
    if to is None:
        continue   # 上げないと決めた記録
    if to not in RK:
        bad.append(f"{gid}: ランク {to!r} がおかしい")
        continue
    like = c.get("like") or []
    if not like:
        bad.append(f"{gid}: 上げるなら似ている判例(like)が要る")
    for x in like:
        if x not in case_ids:
            bad.append(f"{gid}: 判例 {x} がない")
        elif x not in ok_cases:
            bad.append(f"{gid}: 判例 {x} はまだ検討が済んでいない(か見送った)ので使えない")
    why = str(c.get("why") or "")
    if not why or len(why) > 150:
        bad.append(f"{gid}: 理由は1〜150字({len(why)}字)")
    if SCORE.search(why) or RESULT.search(why):
        bad.append(f"{gid}: 理由に最終スコアか勝ち負けが入っている")
    r = arch.get(str(gid))
    if r:
        calc = r.get("j_from") or r.get("tier")
        # ランクはほかの試合とくらべて決まるので、書いたあとに計算が上がることも下がることもある。
        # 前の日の分は書き換えない決まりなので、計算とくらべるのは今日書いた分だけ
        if c["at"] >= TODAY and calc in RK:
            if RK[to] <= RK[calc]:
                bad.append(f"{gid}: 今の計算({calc})より上げていない(上げないなら to は null)")
            if RK[to] - RK[calc] > steps:
                bad.append(f"{gid}: {steps}段より多く上げている({calc}→{to})")
# 申し立ての検討
for cid, rv in reviews.items():
    o = by_case.get(cid)
    if not o:
        bad.append(f"reviews {cid}: その申し立てがない")
        continue
    if not isinstance(rv, dict) or rv.get("verdict") not in ("adopt", "partial", "reject") or not rv.get("at"):
        bad.append(f"reviews {cid}: verdict(adopt/partial/reject)と at が要る")
        continue
    for k in ("for", "against", "why"):
        t = str(rv.get(k) or "")
        if not t or len(t) > 200:
            bad.append(f"reviews {cid}: {k} は1〜200字({len(t)}字)。賛成・反対・結論は全部書く")
        if SCORE.search(t) or RESULT.search(t):
            bad.append(f"reviews {cid}: {k} に最終スコアか勝ち負けが入っている")
    if not rv.get("looked"):
        bad.append(f"reviews {cid}: looked(調べたもの)が要る。材料の数字だけで決めない")
    r = arch.get(str(o["gid"]))
    calc = (o.get("snap") or {}).get("calc") or (r and (r.get("j_from") or r.get("tier")))
    ask, to, v = o["to"], rv.get("to"), rv["verdict"]
    if v == "adopt" and to != ask:
        bad.append(f"reviews {cid}: 採用なら to は申し立てと同じ({ask})")
    if v == "reject" and to is not None:
        bad.append(f"reviews {cid}: 見送りなら to は null")
    if v == "partial":
        if to not in RK or calc not in RK:
            bad.append(f"reviews {cid}: 一部採用の to がおかしい")
        else:
            lo, hi = sorted((RK[calc], RK[ask]))
            if not lo < RK[to] < hi:
                bad.append(f"reviews {cid}: 一部採用は今の計算({calc})と申し立て({ask})のあいだのランク")
for i, r in enumerate(cj.get("rules") or []):
    if not r.get("tags") or not r.get("text") or r.get("status") not in ("proposed", "adopted", "rejected"):
        bad.append(f"rules[{i}]: tags・text・status(proposed/adopted/rejected)が要る")
if bad:
    print("\n".join(bad))
    sys.exit(1)
print("OK")
