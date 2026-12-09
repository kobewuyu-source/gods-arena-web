"""3.8 版引擎：對外介面測試 (隨機合法動作對局、亂填輸入、隱藏資訊、存檔/重播、逾時/斷線接手) — 開發用"""
import sys, os, json, random
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import engine as E

TOTAL=sum(E.DECK_LIST.values()); dump=lambda e: json.dumps(e.save(),sort_keys=True)
def check(e):
    pos=[]; cards=len(e.deck)+len(e.discard)
    for u in e.units:
        assert all(u.attr(k)>=1 and u.base[k]>=1 for k,_ in E.ATTRS)
        assert 0<=u.hp<=u.max_hp and u.alive==(u.hp>0), (u.name,u.hp,u.max_hp)
        cards+=len(u.hand)+(len(u.weapon.charges) if u.weapon else 0)
        if u.weapon: assert len(u.weapon.charges)<=u.weapon.data["abilities"].get("charge",{"max":0})["max"]
        if u.alive: assert u.pos not in e.obstacles; pos.append(u.pos)
    assert cards==TOTAL, f"卡牌數量不守恆 {cards}"; assert len(pos)==len(set(pos)), "角色重疊"

def realloc(u,r):
    tot=sum(u.base.values()); a={k:1 for k,_ in E.ATTRS}
    for _ in range(tot-5): a[r.choice(list(a))]+=1
    return a
def policy(e,seat,r):
    L=e.legal_actions(seat)
    if not L["your_turn"]: return None
    u=e.units[seat]
    if "prayer" in L:
        p=L["prayer"]; key=r.choice(p["attrs"])["key"]
        ok=[w["wid"] for t in p["types"] for w in t["weapons"] if w["wearable_with"][key]]
        return {"type":"prayer","attr":key,"weapon":r.choice(ok) if ok and r.random()<.85 else None}
    if "action" in L:
        A=L["action"]; opts=[]
        for o in A["abilities"]:
            if o["name"]=="charge": opts+=[{"type":"ability","name":"charge","card":c} for c in o["cards"]]
            elif o["name"]=="dash": opts+=[{"type":"ability","name":"dash","dir":d} for d in o["dirs"]]*2
            elif o["area"]: opts+=[{"type":"ability","name":o["name"]}]*12
            else: opts+=[{"type":"ability","name":o["name"],"target":t} for t in o["targets"]]*(12 if o["name"] in ("attack","special") else 3)
        for sp in A["spell"]:
            for t in (sp["targets"] if sp["targets"] else [seat]):
                a={"type":"spell","card":sp["card"],"target":t}
                if sp["needs"]=="attr": a["attr"]=r.choice([k for k,_ in E.ATTRS])
                if sp["needs"]=="alloc": a["alloc"]=realloc(u,r)
                opts.append(a)
        opts+=[{"type":"move","to":m["to"]} for m in A["move"]]
        if A["rest"]: opts.append({"type":"rest"})
        opts.append({"type":"end"}); return r.choice(opts)
    if "discard" in L: return {"type":"discard","card":r.choice(L["discard"]["cards"])}

tk={"prayer":0,"action":0,"discard":0}; to={"prayer":0,"action":0,"discard":0}; seen={"abilities":set(),"spells":set(),"weapons":set(),"status":set()}
def play(seed,players,humans,stop_at=None,extras=True,max_steps=40000):
    r=random.Random(seed*13+1); e=E.Engine(seed=seed); e.new_game(humans=humans,players=players)
    alloc={}
    for i in humans:
        a={k:0 for k,_ in E.ATTRS}
        for _ in range(e.cfg.START_POINTS): a[r.choice(list(a))]+=1
        alloc[i]=a
    e.finish_setup(alloc,strict=True); n=0
    for step in range(max_steps):
        if e.over or (stop_at is not None and step>=stop_at): break
        check(e); seat=e.turn_index
        for u in e.units:
            if u.weapon: seen["weapons"].add(u.weapon.wid)
            seen["status"].update(u.status)
        if extras and e.units[seat].is_human and r.random()<.03:
            aw=e.awaiting
            if r.random()<.5: to[aw if aw in to else "prayer"]+=1; e.timeout_progress()
            else:
                tk[aw if aw in tk else "prayer"]+=1; e.set_controller(seat,False); e.step_ai()
                if not e.over: e.set_controller(seat,True)
            continue
        if e.units[seat].is_human:
            act=policy(e,seat,r); res=e.apply_action(seat,act); assert res["ok"],(act,res); n+=1
            if act["type"]=="ability": seen["abilities"].add((E.WEAPONS[e.units[seat].weapon.wid]["type"] if e.units[seat].weapon else "?",act["name"]))
            if act["type"]=="spell": seen["spells"].add(e.discard[-1].sid if e.discard else "?")
        else: e.step_ai()
    return e,n

def test_games():
    acts=0; c={2:0,3:0,4:0}
    for seed in range(120):
        players=[2,3,4][seed%3]; humans=tuple(sorted(random.Random(seed).sample(range(players),1+seed%players)))
        e,n=play(seed,players,humans); assert e.over,f"seed {seed} 沒有結束"; check(e); acts+=n; c[players]+=1
    names={a for _,a in seen["abilities"]}
    assert names>={"attack","charge","cast","special","dash"}, names
    assert len(seen["weapons"])>=20 and {"poison","slow","root","immune","noattack"}<=seen["status"], (len(seen["weapons"]),seen["status"])
    print(f"  ✔ 隨機合法動作 120 場 (2/3/4 人各 {c[2]}/{c[3]}/{c[4]} 場，含全真人與混合)：全部正常結束；每個動作都被接受 ({acts} 個)；卡牌數量永遠守恆 60 張、屬性/血量/位置/充能上限不變式通過")
    print(f"    對局中實際用到：{len(seen['weapons'])}/27 種武器、能力 {sorted(names)}、狀態 {sorted(seen['status'])}")
    print(f"  ✔ 中途接手 (斷線) {tk}；回合逾時 {to} (三種等待狀態都涵蓋)"); assert all(v>0 for v in tk.values()) and all(v>0 for v in to.values())

def test_garbage():
    r=random.Random(7); e=E.Engine(seed=11); e.new_game(humans=(0,1,2,3)); e.finish_setup({i:{"str":5} for i in range(4)},strict=True)
    junk=[None,True,False,0,1,-1,99,3.5,"","x","str","move","attack","charge","up",[],[0,0],[1,2,3],{},{"a":1},float("inf"),(1,2),"🙂","haki","fly"]
    n=ok=0
    for _ in range(4000):
        act=r.choice([{"type":r.choice(list(E.Engine.ACTIONS)+junk)} if r.random()<.7 else r.choice(junk)])
        if isinstance(act,dict):
            for k in r.sample(["attr","weapon","to","target","card","name","dir","alloc"],r.randint(0,4)): act[k]=r.choice(junk)
        seat=r.choice([0,1,2,3]+junk); before=dump(e); res=e.apply_action(seat,act)
        if not res["ok"]: assert dump(e)==before,(seat,act); n+=1
        else:
            ok+=1
            if e.over: break
            check(e)
    print(f"  ✔ 亂填的輸入 {n+ok} 次：從不丟出例外；{n} 次被拒絕且狀態完全不變，{ok} 次剛好是合法動作 (已通過不變式檢查)")

def test_privacy():
    e,_=play(4,4,(0,1,2,3),stop_at=250,extras=False); charged=0
    for seat in range(4):
        s=e.snapshot(seat); json.dumps(s)
        for u in s["units"]:
            assert (u["hand"] is not None)==(u["seat"]==seat) and u["hand_count"]==len(e.units[u["seat"]].hand)
            if u["weapon"]:
                assert (u["weapon"]["charges"] is not None)==(u["seat"]==seat); charged+=u["weapon"]["charge_count"]
    assert all(u["hand"] is None and (not u["weapon"] or u["weapon"]["charges"] is None) for u in e.snapshot(None)["units"])
    masked=plain=0
    for seat in range(4):
        evs=e.events_since(0,seat); json.dumps(evs)
        for ev in evs:
            if ev["type"]=="card_drawn":
                if ev["seat"]==seat: assert "sid" in ev and not ev.get("masked"); plain+=1
                else: assert "sid" not in ev and ev["masked"] and "private_to" not in ev and "hidden" not in ev; masked+=1
            if ev["type"]=="ability" and ev["name"]=="charge" and ev["seat"]!=seat: assert "sid" not in ev
    assert masked>0 and plain>0; json.dumps(e.save())
    print(f"  ✔ 隱藏資訊：別人的手牌、蓋在武器上的充能牌、抽到的牌在快照與事件中都不會洩漏 (遮蔽 {masked} 筆、本人可見 {plain} 筆)；快照/事件/存檔都可 JSON 序列化")

def test_save_replay():
    ok=0
    for seed in range(60):
        players=[2,3,4][seed%3]; humans=tuple(range(0,players,2))
        a,_=play(seed,players,humans,stop_at=10+(seed*7)%80,extras=False)
        if a.over: continue
        b=E.Engine.load(json.loads(json.dumps(a.save()))); assert dump(a)==dump(b)
        for x in (a,b):
            for i in range(players): x.set_controller(i,False)
            for _ in range(3000):
                if x.over: break
                x.step_ai()
            assert x.over
        assert dump(a)==dump(b),f"seed {seed}"; ok+=1
    rp=0
    for seed in range(40):
        players=[2,3,4][seed%3]; humans=tuple(sorted(random.Random(seed+1).sample(range(players),1+seed%players)))
        a,_=play(seed,players,humans); rec=json.loads(json.dumps({"setup":a.setup_record,"actions":a.action_log}))
        assert dump(a)==dump(E.Engine.replay(rec)),f"重播 seed {seed}"; rp+=1
    print(f"  ✔ 存檔/讀檔 {ok} 次 (中途存檔 → JSON → 讀回 → 繼續打完)：與從沒中斷的完全相同 (含亂數)；重播 {rp} 場 (種子 + 動作紀錄) 每一場都與原本完全相同")

def test_setup_and_json():
    for n,corners in ((2,[(0,0),(9,9)]),(3,[(0,0),(9,0),(9,9)]),(4,[(0,0),(9,0),(9,9),(0,9)])):
        e=E.Engine(seed=1); e.new_game(players=n,humans=(0,)); assert [u.pos for u in e.units]==corners and e.units[0].name=="P1"
    e=E.Engine(seed=1); e.new_game(humans=(0,1))
    for bad in ({"str":4},{"str":6},{"zzz":5},{"str":-1,"con":6},{"str":2.5,"con":2.5},{"str":True,"con":4},"x",None): assert e.validate_alloc(bad),bad
    assert e.validate_alloc({"str":5}) is None
    for ba in ({},{0:{"str":5}},{0:{"str":5},1:{"str":4}}):
        try: e.finish_setup(ba,strict=True); raise AssertionError
        except ValueError: pass
    d=E.rules_json(); json.dumps(d,ensure_ascii=False)
    assert set(d["weapons"])==set(E.WEAPONS) and set(d["spells"])==set(E.SPELLS) and d["weapon_types"]==E.WEAPON_TYPES and "effect" not in d["spells"]["fireball"]
    assert d["weapons"]["goldaxe"]["ability_text"]["special"].startswith("特攻") and "總屬性大於 10" in d["weapons"]["haki"]["req_text"] and d["weapons"]["slingshot"]["range_text"]=="2~SPI"
    print(f"  ✔ 2/3/4 人開局位置；屬性點分配檢查；規則表匯出 JSON ({len(d['weapons'])} 武器 / {len(d['spells'])} 法術 / {len(d['statuses'])} 狀態，含能力說明文字)")

def test_ai_games():
    rounds=[]; wins=[0]*4
    for seed in range(100):
        e=E.Engine(seed=seed); e.new_game(humans=()); e.finish_setup(); assert e.run_ai_game(); check(e); rounds.append(e.round_no)
        if e.winner: wins[e.units.index(e.winner)]+=1
    print(f"  ✔ 電腦對電腦 100 場全部正常結束 (平均 {sum(rounds)/100:.1f} 回合，最短 {min(rounds)}、最長 {max(rounds)}；各座位勝場 {wins})")

if __name__=="__main__":
    print("3.8 版引擎：對外介面測試")
    for f in (test_setup_and_json,test_garbage,test_privacy,test_ai_games,test_games,test_save_replay): f()
    print("全部通過")
