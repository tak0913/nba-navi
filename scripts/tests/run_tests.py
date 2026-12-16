#!/usr/bin/env python3
"""採点のテスト。採点をいじったときに、別のところが知らないうちに壊れていないかを確かめる。

- 本物の3試合(fixtures/)を採点して、前回確かめた点数(expected.json)と同じになるか
- ランク付け(docs/tiers.js)・大爆発/覚醒・スタメン欠場・一言の理由・見方の目安を、作った例で確かめる

ルールや重みをわざと変えたときは、点数が変わるのが正しいので、確かめたうえで
    python3 tests/run_tests.py --update
で expected.json を作り直す。失敗したら自動更新はそこで止まり、アプリは前の状態のまま残る。
"""
import gzip, json, os, sys, copy, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import collect as C  # noqa: E402

EXPECTED = os.path.join(HERE, "expected.json")
FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: 期待 {want!r} / 実際 {got!r}")


def snapshot():
    """本物の試合の採点結果(チームの今季成績など、日によって変わるものは使わない)"""
    out = {}
    for fn in sorted(os.listdir(os.path.join(HERE, "fixtures"))):
        with gzip.open(os.path.join(HERE, "fixtures", fn), "rt") as f:
            d = json.load(f)
        e = d["event"]
        rec = C.score_record(e, C.jst(e["date"]), d["summary"], {}, {})
        bd = rec["bd"]
        out[fn.split(".")[0]] = {
            "content": rec["content"], "flow": rec["flow"],
            "flow_items": sorted(x["txt"] for x in bd["flow"]["items"]),
            "stars": bd["stars"]["pts"], "card": bd["card"]["pts"], "record": bd["record"]["pts"],
            "star_players": sorted(x["who"] for x in bd["stars"]["items"] if x.get("k") == "star"),
        }
    return out


def test_snapshot(update):
    got = snapshot()
    if update or not os.path.exists(EXPECTED):
        json.dump(got, open(EXPECTED, "w"), ensure_ascii=False, indent=1)
        print("expected.json を作り直した")
        return
    want = json.load(open(EXPECTED))
    for k in want:
        for f in want[k]:
            check(f"{k}.{f}", got.get(k, {}).get(f), want[k][f])


def rec(i, date, score, season=2027, typ="regular", **kw):
    r = {"id": str(1000 + i), "date": date, "season": season, "type": typ, "content": score, "legend": False,
         "buzz": {"d1": None, "d7": None, "d30": None}, "home": "AAA", "away": "BBB"}
    r.update(kw)
    return r


def test_tiers():
    # 同じ週の40試合。点数の高い試合ほど上のランクになるか、C未満はランク外か
    # (週や月で比べる範囲が変わるので、ランクの順番が点数どおりになるのは同じ週の中だけ)
    today = dt.date(2027, 2, 28)
    rs = [rec(i, f"2027-02-{1 + i % 7:02d}", 10 + i * 2.5) for i in range(40)]
    C.assign_tiers(rs, {}, today)
    by = {r["content"]: r["tier"] for r in rs}
    check("tiers.top", by[107.5], "SS")
    check("tiers.low", by[20], "-")
    check("tiers.c", by[30], "C")
    order = {"-": 0, "C": 1, "B": 2, "A": 3, "S": 4, "SS": 5}
    srt = sorted(rs, key=lambda r: r["content"])
    check("tiers.monotonic", all(order[a["tier"]] <= order[b["tier"]] for a, b in zip(srt, srt[1:])), True)
    # 歴史的記録は点数に関係なくSS候補
    rs2 = [rec(i, "2027-02-10", 20) for i in range(5)]
    rs2[0]["legend"] = True
    C.assign_tiers(rs2, {}, today)
    check("tiers.legend", rs2[0]["tier"], "SS")


def star_item(pid, raw, mult=0.2, base=25):
    return {"k": "star", "id": pid, "who": "Test Player", "team": "AAA", "why": ["30点・高効率"], "base": base,
            "mult": mult, "pts": round(base * mult, 1), "raw": raw}


def game(i, date, pid, pts, item=None):
    r = rec(i, date, 30)
    r["content_raw"] = 30
    r["lineup"] = {"AAA": {"st": {}, "pl": [pid], "out": [], "pts": {pid: ["Test Player", pts]}}}
    r["bd"] = {"stars": {"pts": item["pts"] if item else 0, "cap": 50, "items": [item] if item else []},
               "flow": {"pts": 0, "items": []}}
    return r


def test_surprise():
    # 平均10点の選手(格=その他×0.2)が30点 → 1回目はエース級(×0.4)、2試合連続でAS級(×0.7)
    rs = [game(i, f"2027-01-0{i + 1}", "p1", 10) for i in range(4)]
    rs.append(game(4, "2027-01-05", "p1", 30, star_item("p1", 30)))
    rs.append(game(5, "2027-01-06", "p1", 31, star_item("p1", 31)))
    rs.append(game(6, "2027-01-07", "p1", 12))
    rs.append(game(7, "2027-01-08", "p1", 40, star_item("p1", 40)))   # 連続が切れたあと、また大爆発 → 1回目扱い
    C.apply_surprise(rs)
    m = [r["bd"]["stars"]["items"][0]["mult"] if r["bd"]["stars"]["items"] else None for r in rs]
    check("surprise.first", m[4], C.CFG["tier_mult"]["surprise1"])
    check("surprise.streak", m[5], C.CFG["tier_mult"]["surprise"])
    check("surprise.after_break", m[7], C.CFG["tier_mult"]["surprise1"])
    check("surprise.content", rs[4]["content"], round(30 + 25 * (C.CFG["tier_mult"]["surprise1"] - 0.2), 1))
    # 2回計算しても同じ(キャッシュした記録から作り直しても点数が増えない)
    before = [r["content"] for r in rs]
    C.apply_surprise(rs)
    check("surprise.idempotent", [r["content"] for r in rs], before)


def test_absence():
    # いつもスタメンの2人が欠けた試合は −6(展開30以上なら半分)
    def g(i, starters, flow=0):
        r = rec(i, f"2027-01-{10 + i:02d}", 40, flow=flow)
        r["content_base"] = 40
        r["home"], r["away"] = "AAA", "BBB"
        r["lineup"] = {"AAA": {"st": {p: p for p in starters}, "pl": list(starters), "out": []},
                       "BBB": {"st": {}, "pl": [], "out": []}}
        return r
    rs = [g(i, ["x1", "x2", "x3", "x4", "x5"]) for i in range(4)]
    rs.append(g(4, ["x3", "x4", "x5", "y1", "y2"]))
    rs.append(g(5, ["x3", "x4", "x5", "y1", "y2"], flow=35))
    C.apply_absence(rs)
    check("absence.two_out", rs[4]["absence"], 2 * C.P["starter_out"])
    check("absence.soften", rs[5]["absence"] <= 0 and rs[5]["absence"] > 2 * C.P["starter_out"] - 1, True)


def test_text():
    out = {"flow": {"items": [{"txt": "クラッチ(終盤の接戦)", "pts": 20}, {"txt": "最後の攻撃までもつれた", "pts": 15}]},
           "stars": {"pts": 35, "items": [dict(star_item("p", 41, 1.0, 35), who="Luka Doncic", why=["40点以上"])]},
           "card": {"pts": 10, "items": []}, "record": {"pts": 0}, "absence": {"pts": 0}, "buzz": {"pts": 0},
           "moment": {"pts": 0}}
    check("why.close+star", C.why_line(out), "最後までもつれた接戦+Luka Doncicの40点超え")
    check("guide.top_late", C.watch_guide(out, "A").startswith("本編を最初から"), True)
    low = copy.deepcopy(out)
    low["flow"]["items"] = []
    low["stars"] = {"pts": 0, "items": []}
    check("why.none", C.why_line(low), "見せ場が少なかった")


def test_news():
    """移籍ニュース:英語の原文を日本語に直すところと、見出しのネタバレよけ"""
    import news as N
    tinfo = {"CHA": {"nick": "Hornets", "city": "Charlotte"}, "BKN": {"nick": "Nets", "city": "Brooklyn"},
             "MIA": {"nick": "Heat", "city": "Miami"}, "MIL": {"nick": "Bucks", "city": "Milwaukee"},
             "LAC": {"nick": "Clippers", "city": "LA"}, "IND": {"nick": "Pacers", "city": "Indiana"}}
    ja = {"CHA": "ホーネッツ", "BKN": "ネッツ", "MIA": "ヒート", "MIL": "バックス", "LAC": "クリッパーズ", "IND": "ペイサーズ"}
    check("news.hornets_not_nets", N.find_team("Charlotte Hornets", tinfo), "CHA")
    j = N.trade_ja("MIA", "Re-signed F Andrew Wiggins. Acquired Fs Giannis Antetokounmpo and Bobby Portis from the Milwaukee Bucks "
                   "in exchange for Gs Tyler Herro, Jaime Jaquez Jr. and Kasparas Jakucionis and draft considerations.", tinfo, ja)
    check("news.jr_not_cut", j and j[0], "ヒートが Giannis Antetokounmpo・Bobby Portis を獲得(バックスから。"
          "見返り:Tyler Herro・Jaime Jaquez Jr・Kasparas Jakucionis・ドラフト指名権など)")
    j = N.trade_ja("IND", "Acquired C Ivica Zubac from the L.A. Clippers for a 2026 first-round pick and three second round picks.", tinfo, ja)
    check("news.picks", j and j[0], "ペイサーズが Ivica Zubac を獲得(クリッパーズから。見返り:2026年の1巡目指名権・2巡目指名権×3)")
    check("news.three_team", N.trade_ja("CHA", "Acquired G X from Brooklyn and G Y from Miami in a three-team trade.", tinfo, ja), None)
    # 出した側の行しか出ないトレード(11/8 Nique Clifford:「Traded …」を拾えず、移籍タブに出なかった)
    tinfo3 = {**tinfo, "OKC": {"nick": "Thunder", "city": "Oklahoma City"}, "SAC": {"nick": "Kings", "city": "Sacramento"}}
    ja3 = {**ja, "OKC": "サンダー", "SAC": "キングス"}
    en3 = "Traded G Nique Clifford to the Oklahoma City Thunder."
    check("news.traded_found", bool(N.IS_TRADE.search(en3)), True)
    check("news.traded_not_waived", bool(N.IS_TRADE.search("Waived F Dalen Terry.")), False)
    check("news.traded_ja", N.trade_ja("SAC", en3, tinfo3, ja3), ("サンダーが Nique Clifford を獲得(キングスから)", ["OKC"]))
    check("news.traded_sides", N.trade_sides("SAC", en3, tinfo3), {"OKC": ["Nique Clifford"], "SAC": []})
    check("news.traded_for", N.trade_ja("SAC", "Traded G X Y to Miami for a 2028 second-round pick.", tinfo3, ja3),
          ("ヒートが X Y を獲得(キングスから。見返り:2028年の2巡目指名権)", ["MIA"]))
    d3 = N.merge([{"id": "t:9", "kind": "trade", "date": "2026-11-08", "time": "2026-11-08T00:00:00Z", "teams": ["SAC", "OKC"], "en": en3},
                  {"id": "t:8", "kind": "trade", "date": "2026-11-08", "time": "2026-11-08T00:00:00Z", "teams": ["OKC", "SAC"],
                   "en": "Acquired G Nique Clifford from Sacramento for two second-round picks."}], tinfo3, ja3)
    check("news.traded_merge", [(len(d3), d3[0]["sides"])], [(1, {"OKC": ["Nique Clifford"], "SAC": ["2巡目指名権×2"]})])
    check("news.traded_star", [(n, o, t) for _, n, o, t in N.star_moves([{"kind": "trade", "teams": ["SAC", "OKC"], "en": en3, "date": "2026-11-08"}],
                                                                       {"SAC": [{"name": "Nique Clifford"}]})], [("Nique Clifford", "SAC", "OKC")])
    ok = lambda h: bool(N.TRADE_WORDS.search(h)) and not N.SPOILER.search(h)
    check("news.report_ok", ok("Sources: Rockets trade Jalen Green to Suns"), True)
    check("news.report_score", ok("Heat beat Clippers 117-116 amid trade talk"), False)
    check("news.report_result", ok("Lakers win again as trade deadline nears"), False)
    # 同じトレードはチームごとの2行を1枚に。先に出ていた報道はその下に付く
    tinfo2 = {**tinfo, "CHI": {"nick": "Bulls", "city": "Chicago"}, "ATL": {"nick": "Hawks", "city": "Atlanta"}}
    items = [
        {"id": "t:1", "kind": "trade", "date": "2026-09-27", "time": "2026-09-27T00:00:00Z", "teams": ["CHI", "CHA"],
         "en": "Acquired G Buddy Hield from Charlotte in exchange for G Rob Dillingham."},
        {"id": "t:2", "kind": "trade", "date": "2026-09-27", "time": "2026-09-27T00:00:00Z", "teams": ["CHA", "CHI"],
         "en": "Acquired G Rob Dillingham from Chicago Bulls for G Buddy Hield."},
        {"id": "t:3", "kind": "trade", "date": "2026-09-22", "time": "2026-09-22T00:00:00Z", "teams": ["CHA", "ATL"],
         "en": "Acquired G Buddy Hield from Atlanta in exchange for F Dorian Finney-Smith."},
        {"id": "r:1", "kind": "report", "date": "2026-09-26", "time": "2026-09-26T20:00:00Z", "teams": ["CHI", "CHA"],
         "en": "Sources: Bulls trading Dillingham to Hornets", "url": None},
    ]
    ds = N.merge(items, tinfo2, ja)
    check("news.merge_count", len(ds), 2)
    check("news.merge_sides", ds[0].get("sides"), {"CHI": ["Buddy Hield"], "CHA": ["Rob Dillingham"]})
    check("news.merge_report", [r["en"] for r in ds[0].get("reports", [])], ["Sources: Bulls trading Dillingham to Hornets"])


def test_quarters():
    """クォーターごとのスタッツ:数え方が公式と合うか/ほかのクォーターの数字が混ざらないか"""
    PTS = C.QKEYS.index("PTS")
    for fn in sorted(os.listdir(os.path.join(HERE, "fixtures"))):
        with gzip.open(os.path.join(HERE, "fixtures", fn), "rt") as f:
            d = json.load(f)
        k, sm = fn.split(".")[0], d["summary"]
        st = C.period_stats(sm["plays"])
        box = C.box_players(sm)
        # 試合全体で数えた得点は、全員が公式のボックススコアと同じ
        bad = [r["name"] for rows in box.values() for r in rows if not r["dnp"]
               and int(C.num(r["stats"].get("PTS", 0))) != sum(v.get("PTS", 0) for v in st.get(r["id"], {}).values())]
        check(f"quarters.{k}.pts", bad, [])
        qs = C.quarter_stats(sm)
        comp = d["event"]["competitions"][0]
        side = {c["team"]["abbreviation"]: c["homeAway"] for c in comp["competitors"]}
        prev = {"home": 0, "away": 0}
        for q in sorted(qs):
            last = [pl for pl in sm["plays"] if (pl.get("period") or {}).get("number") == q][-1]
            check(f"quarters.{k}.{q}.keys", sorted(qs[q]), ["p", "teams"])   # スコアなどは入れない
            for ab, rows in qs[q]["teams"].items():
                sd = side[ab]
                # そのクォーターの選手の得点の合計 = そのクォーターだけのチームの得点(ほかのクォーターが混ざっていない)
                check(f"quarters.{k}.{q}.{ab}.pts", sum(r["s"][PTS] for r in rows), last[sd + "Score"] - prev[sd])
                # そのクォーターの記録に出ていない選手は載せない(第1Qの先発だけ別)。「出場なし」の印も付けない
                ok = {r["name"] for r in box[ab] if q in st.get(r["id"], {}) or (q == 1 and r["starter"])}
                check(f"quarters.{k}.{q}.{ab}.who", {r["name"] for r in rows} - ok, set())
                check(f"quarters.{k}.{q}.{ab}.nodnp", any("dnp" in r for r in rows), False)
            prev = {"home": last["homeScore"], "away": last["awayScore"]}


def test_arena_return():
    """初凱旋:今のチームに来てから古巣の本拠地で出たか(ESPNの試合記録の atVs で見る)"""
    import tempfile
    def ev(team, opp, at):
        return {"team": {"abbreviation": team}, "opponent": {"abbreviation": opp}, "atVs": at}
    logs = {
        # 去年の途中で ATL→WSH。WSH では ATL とホームで当たっただけ(アトランタの試合は出ていない)
        "trae": {2026: [ev("ATL", "NY", "vs"), ev("WSH", "ATL", "vs"), ev("WSH", "BOS", "@")]},
        # 去年の途中で MIA→GS。マイアミで出ている
        "jimmy": {2026: [ev("MIA", "NY", "vs"), ev("GS", "MIA", "@")]},
    }
    old_get, old_dir = C.get, C.CACHE_DIR
    try:
        C.CACHE_DIR = tempfile.mkdtemp()
        def fake(url):
            pid = url.split("/athletes/")[1].split("/")[0]
            y = int(url.split("season=")[1])
            return {"events": {str(i): e for i, e in enumerate(logs[pid].get(y, []))}}
        C.get = fake
        check("arena.trae", C.played_at_since_join("trae", "WSH", "ATL", 2027), False)
        check("arena.jimmy", C.played_at_since_join("jimmy", "GS", "MIA", 2027), True)
        C.get = lambda url: (_ for _ in ()).throw(RuntimeError("x"))
        check("arena.fail_safe", C.played_at_since_join("x", "WSH", "ATL", 2027), True)
    finally:
        C.get, C.CACHE_DIR = old_get, old_dir


def test_bsky():
    """Blueskyの余韻:ログインなしでは2ページ目に行かない/2ページ目で断られても1ページ目の数は残す/
    1ページ目が取れなければ「測れなかった」/ログインできれば次のページも数える(2026-11-18)"""
    import buzz as B, urllib.error
    old = (B._get, B._bsky_login, B.urllib.request.urlopen, dict(B._BSKY), dict(B.BSKY_ERRORS))
    A, H = {"nick": "Lakers"}, {"nick": "Celtics"}
    d0 = dt.date(2026, 11, 1)
    page = lambda i, cur: json.dumps({"posts": [{"uri": f"u{i}", "likeCount": 1}], **({"cursor": cur} if cur else {})})
    try:
        # ログインなし:1ページ目だけ(次のページを聞きにいかない)
        B._bsky_login = lambda force=False: None
        calls = []
        B._get = lambda url: (calls.append(url), page(len(calls), "c1"))[1]
        check("bsky.public_one_page", B.bluesky_engagement(A, H, d0, d0, 3), 2)
        check("bsky.public_no_cursor", any("cursor" in u for u in calls), False)
        # 1ページ目で断られたら測れなかった扱い(例外)
        def deny(url):
            raise urllib.error.HTTPError(url, 403, "x", {}, None)
        B._get = deny
        try:
            B.bluesky_engagement(A, H, d0, d0, 3)
            check("bsky.first_fail_raises", False, True)
        except urllib.error.HTTPError:
            pass
        check("bsky.err_kind", B.err_kind(urllib.error.HTTPError("u", 429, "x", {}, None)), "429")
        # ログインあり:次のページも読む。3ページ目で断られても2ページ分は残る
        B._bsky_login = lambda force=False: "tok"
        B._BSKY["token"] = "tok"
        n = {"i": 0}

        class R:
            def __init__(self, b): self.b = b
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return self.b.encode()

        def fake_open(req, timeout=0):
            n["i"] += 1
            if n["i"] == 3:
                raise urllib.error.HTTPError(req.full_url, 403, "x", {}, None)
            return R(page(n["i"], "c"))
        B.urllib.request.urlopen = fake_open
        check("bsky.login_pages", B.bluesky_engagement(A, H, d0, d0, 3), 4)
    finally:
        B._get, B._bsky_login, B.urllib.request.urlopen = old[0], old[1], old[2]
        B._BSKY.clear(); B._BSKY.update(old[3]); B.BSKY_ERRORS.clear(); B.BSKY_ERRORS.update(old[4])


def test_judge():
    # 持ち主の判定はまず申し立て(ランクは動かない)。Claudeの検討で採用・一部採用ならそのランク。押し直し(owner)はそのまま決める。
    # Claudeの判定は上げるだけ・1段まで
    today = dt.date(2027, 2, 28)
    rs = [rec(i, f"2027-02-{1 + i % 7:02d}", 10 + i * 2.5) for i in range(40)]
    C.assign_tiers(rs, {}, today)
    base = {r["id"]: r["tier"] for r in rs}
    low = next(r["id"] for r in rs if base[r["id"]] == "C")
    hi = next(r["id"] for r in rs if base[r["id"]] == "A")
    mid = next(r["id"] for r in rs if base[r["id"]] == "B")
    saved = dict(C.JUDGED)
    try:
        C.JUDGED.clear()
        C.JUDGED.update({low: {"by": "claude", "to": "S", "why": ""}, hi: {"by": "owner", "to": "C", "why": ""},
                         mid: {"by": "review", "to": "A", "why": ""}})
        C.assign_tiers(rs, {}, today)
        by = {r["id"]: r for r in rs}
        check("judge.claude_one_step", by[low]["tier"], "B")
        check("judge.claude_story", by[low]["story"], "Claudeの判定")
        check("judge.owner_down", by[hi]["tier"], "C")
        check("judge.review_up", by[mid]["tier"], "A")
        check("judge.review_story", by[mid]["story"], "申し立てを検討")
        check("judge.from", by[mid]["j_from"], "B")
        # 申し立て(検討待ち・見送り)はランクを動かさず、印だけ
        C.JUDGED.clear(); C.JUDGED.update({mid: {"by": "ask", "to": None, "st": "wait"}, hi: {"by": "ask", "to": None, "st": "reject"}})
        C.assign_tiers(rs, {}, today)
        by = {r["id"]: r for r in rs}
        check("judge.ask_keep", by[mid]["tier"], "B")
        check("judge.ask_note", by[mid].get("j_note"), "持ち主の申し立て:検討中")
        check("judge.reject_keep", by[hi]["tier"], "A")
        check("judge.reject_note", by[hi].get("j_note"), "持ち主の申し立て:見送り")
        # Claudeは下げない
        C.JUDGED.clear(); C.JUDGED.update({hi: {"by": "claude", "to": "C", "why": ""}})
        C.assign_tiers(rs, {}, today)
        check("judge.claude_no_down", next(r for r in rs if r["id"] == hi)["tier"], "A")
    finally:
        C.JUDGED.clear(); C.JUDGED.update(saved)
    # 申し立ての状態の決まり方
    o = {"id": "o-1", "gid": "1", "to": "S"}
    check("judge.state_wait", C.owner_state(o, {})["by"], "ask")
    rv = {"verdict": "partial", "to": "A", "for": "x", "against": "y", "why": "z", "looked": ["a"], "at": "d"}
    check("judge.state_partial", (C.owner_state(o, {"o-1": rv})["by"], C.owner_state(o, {"o-1": rv})["to"]), ("review", "A"))
    check("judge.state_reject", C.owner_state(o, {"o-1": dict(rv, verdict="reject", to=None)}).get("st"), "reject")
    o2 = {"id": "o-2", "gid": "1", "to": "S", "again": True, "re": "o-1"}
    check("judge.state_again", (C.owner_state(o2, {"o-1": rv})["by"], C.owner_state(o2, {"o-1": rv})["to"]), ("owner", "S"))


def test_spot():
    # 話題の選手:その選手にしては何倍か。少ない再生数・ほかの選手の動画にたまたま名前が出ただけ・前の試合が足りない選手は数えない
    hist = {}
    for k in range(4):
        hist[f"9{k}"] = {"d": f"2027-01-0{k + 1}", "h": "AAA", "a": "BBB", "t": 300000,
                         "p": {"Star A": ["AAA", 150000], "Role B": ["BBB", 20000]}}
    hist["99"] = {"d": "2027-01-09", "h": "AAA", "a": "BBB", "t": 3000000,
                  "p": {"Star A": ["AAA", 1300000], "Role B": ["BBB", 500000], "New C": ["AAA", 2000000]}}
    rs = [rec(0, "2027-01-09", 40, id="99")]
    C.spot_scores(rs, hist)
    sp = rs[0].get("spot") or {}
    check("spot.who", [w["who"] for w in sp.get("who", [])], ["Star A"])   # Role Bは80万未満、New Cは前の試合なし
    check("spot.pts", sp.get("pts"), C.CFG["spot"]["bonus_big"])   # 130万÷15万=8.7倍
    rs[0]["moment"] = [10, 3.0, C.MOMENT_VER]
    check("spot.cap", C.spot_bonus(rs[0]), C.CFG["spot"]["cap_with_moment"] - 10)


def test_judge_check():
    # 判定の確認ツール:計算とくらべるのは今日書いた分だけ。あとからランクが動いても、前の日の分では止まらない
    import shutil, subprocess, tempfile
    tool = os.path.join(HERE, "..", "..", "tools", "judge_check.py")
    today = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()

    def run(calc, days_ago):
        with tempfile.TemporaryDirectory() as tmp:
            os.mkdir(os.path.join(tmp, "tools")); os.mkdir(os.path.join(tmp, "scripts"))
            shutil.copy(tool, os.path.join(tmp, "tools"))
            at = (today - dt.timedelta(days=days_ago)).isoformat()
            files = {"config.json": {"judge": {"claude_max_steps": 1}},
                     "judgments.json": {"owner": [{"id": "o-1", "gid": "1", "to": "A", "again": True}]},
                     "claude_judge.json": {"claude": {"2": {"to": "A", "why": "テスト", "like": ["o-1"], "at": at}}},
                     "archive.json": [{"id": "2", "tier": "A", "j_from": calc}]}
            for name, d in files.items():
                with open(os.path.join(tmp, "scripts", name), "w", encoding="utf-8") as f:
                    json.dump(d, f, ensure_ascii=False)
            return subprocess.run([sys.executable, os.path.join(tmp, "tools", "judge_check.py")], capture_output=True).returncode

    check("judge_check.today_ok", run("B", 0), 0)
    check("judge_check.today_same", run("A", 0), 1)        # 今日の分:上げていない
    check("judge_check.today_two_steps", run("C", 0), 1)   # 今日の分:2段上げ
    check("judge_check.old_calc_up", run("A", 2), 0)       # 前の日の分:あとから計算が上がった
    check("judge_check.old_calc_down", run("C", 2), 0)     # 前の日の分:あとから計算が下がった


def main():
    update = "--update" in sys.argv
    for t in (lambda: test_snapshot(update), test_tiers, test_surprise, test_absence, test_text, test_news, test_quarters, test_arena_return, test_bsky, test_judge, test_judge_check, test_spot):
        try:
            t()
        except Exception as e:
            FAILS.append(f"{getattr(t, '__name__', 'snapshot')}: エラー {type(e).__name__}: {e}")
    if FAILS:
        print("テスト失敗:")
        for f in FAILS:
            print(" -", f)
        sys.exit(1)
    print("テストOK")


if __name__ == "__main__":
    main()
