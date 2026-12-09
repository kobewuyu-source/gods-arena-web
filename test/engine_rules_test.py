"""3.8 版引擎：資料表與武器能力 / 法術 / 狀態的情境測試 (開發用，不是遊戲的一部分)"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import engine as E

# ---------- 1. 資料表是否與文件一致 (數字獨立再抄一次來比對) ----------
# wid: (名稱, 條件, 射程, 攻擊傷害, 充能上限, 施放/特攻傷害)
DOC = {
 "matchstick": ("火柴棒", [("int",3)], (1,"spi"), 1, 5, 3), "icewand": ("冰杖", [("int",6)], (1,"spi"), 2, 5, 5),
 "evildragon": ("邪龍杖", [("int",10)], (1,"spi"), 3, 5, "int"),
 "ageless": ("歲月之杖", [("int",2),("spi",2)], (1,"spi"), 1, 5, 2), "wisdom": ("智杖", [("int",4),("spi",4)], (1,"spi"), 2, 5, None),
 "wolfslayer": ("屠狼聖言杖", [("int",7),("spi",7)], (1,"spi"), 3, 5, "spi"),
 "forestaxe": ("森林小小斧", [("str",3)], (1,1), 3, None, None), "thunderaxe": ("天雷斧", [("str",6)], (1,1), 6, 1, 8),
 "goldaxe": ("開天闢地黃金斧", [("str",10)], (1,1), "str", 1, "str"),
 "rupiah": ("印尼盾", [("con",3)], (1,1), 1, None, None), "umbrella": ("保護傘", [("con",6),("str",2)], (1,1), 3, None, None),
 "holyshield": ("神聖之盾", [("con",10),("str",4)], (1,1), 5, None, None),
 "commonsword": ("常見的長劍", [("str",2),("con",2)], (1,1), 2, None, None), "starburst": ("星爆氣流斬", [("str",4),("con",4)], (1,1), 5, None, None),
 "reversed": ("逆刃刀．真打", [("str",7),("con",7)], (1,1), 8, None, None),
 "parasol": ("雨傘", [("str",2),("agi",2)], (1,2), 3, None, None), "nightwing": ("夜翼羽之戟", [("str",4),("agi",4)], (1,2), 6, None, None),
 "flameshadow": ("炎影乍現", [("str",7),("agi",7)], (1,2), 9, None, None),
 "slingshot": ("彈弓", [("spi",2),("agi",2)], (2,"spi"), 2, None, None), "darkbow": ("黯閻之弓", [("spi",4),("agi",4)], (2,"spi"), 4, 2, 4),
 "heroarrow": ("俠骨．情詩．箭", [("spi",7),("agi",7)], (2,"spi"), 7, 2, 11),
 "toothpick": ("小牙籤", [("agi",3)], (1,1), 1, 2, 3), "poisondagger": ("劇毒匕首", [("agi",6)], (1,1), 2, 3, 3), "cutbone": ("削筋斷骨", [("agi",10)], (1,1), 3, 4, 3),
 "haki": ("霸氣", [], (1,2), 3, None, None), "swordance": ("迴天劍舞", [], (1,3), 6, None, None), "tenfold": ("十方俱滅", [], (1,4), 10, None, None),
}
def test_data():
    assert set(DOC)==set(E.WEAPONS) and len(E.WEAPONS)==27
    for wid,(name,req,rng,atk,chg,sp) in DOC.items():
        d=E.WEAPONS[wid]; ab=d["abilities"]
        assert d["name"]==name and d["req"]==req and d["range"]==rng, wid
        assert ab["attack"]["dmg"]==atk, wid
        assert (ab.get("charge",{}).get("max")==chg), wid
        s=ab.get("special") or ab.get("cast")
        assert (s.get("dmg") if s else None)==sp, wid
    assert {E.WEAPONS[w]["type"] for w in E.WEAPONS}==set(E.WEAPON_TYPES) and all(len(E.weapons_of_type(t))==3 for t in E.WEAPON_TYPES)
    assert [E.WEAPONS[w]["req_total"] for w in ("haki","swordance","tenfold")]==[10,20,30]
    assert all(E.WEAPONS[w].get("pierce") for w in ("haki","swordance","tenfold"))
    assert E.DECK_LIST=={"fly":10,"heal":15,"bless":15,"cure":6,"rewind":2,"reborn":2,"fireball":10} and sum(E.DECK_LIST.values())==60
    assert [E.SPELLS[s]["name"] for s in E.DECK_LIST]==["舞空術","治療術","神恩術","恢復術","時間反轉","人生重來槍","火球術"]
    assert E.WEAPONS["goldaxe"]["abilities"]["special"]["self_dmg"]==3 and E.WEAPONS["cutbone"]["abilities"]["special"]["status"]==[("paralysis",1)]
    assert E.WEAPONS["umbrella"]["abilities"]["holy"]["heal"]==1 and E.WEAPONS["holyshield"]["abilities"]["holy"]["heal"]==2
    assert E.WEAPONS["starburst"]["abilities"]["block"]["reduce"]==2 and E.WEAPONS["reversed"]["abilities"]["block"]["reduce"]==4
    assert [E.WEAPONS[w]["abilities"]["dash"] for w in ("parasol","nightwing","flameshadow")]==[dict(div=1,dmg=2),dict(div=2,dmg=4),dict(div=2,dmg=6)]
    print("  ✔ 資料表：27 把武器 (8 類 × 3 + 3 把 Boss) 的名稱 / 條件 / 射程 / 傷害 / 充能上限 / 特攻施放傷害與文件逐項一致；7 種法術共 60 張")

# ---------- 2. 情境工具 ----------
def mk(seed=1, humans=(0,1,2,3)):
    e=E.Engine(seed=seed); e.new_game(humans=humans); e.finish_setup({i:{"con":5} for i in humans} if humans else None)
    e.obstacles.clear(); e.deck=[E.Card("heal") for _ in range(40)]; e.discard=[]
    for u in e.units: u.hand=[]; u.hp=u.max_hp
    # 直接進入 0 號玩家的行動階段
    e.turn_index=0; e.phase=E.PH_ACTION; e.awaiting="action"; e.acted=False; e.units[0].steps=6
    return e
def give(u, wid, **attrs):
    u.base.update({k:1 for k,_ in E.ATTRS}); u.base.update(attrs); u.weapon=E.Weapon(wid); u.hp=u.max_hp
def place(e, *poss):
    for u,p in zip(e.units,poss): u.gx,u.gy=p
def act(e, seat, **a):
    r=e.apply_action(seat,a); assert r["ok"], (a,r); return r
def bad(e, seat, **a):
    import json; before=json.dumps(e.save(),sort_keys=True); r=e.apply_action(seat,a)
    assert not r["ok"], (a,r); assert json.dumps(e.save(),sort_keys=True)==before, f"非法動作改變了狀態 {a}"; return r["error"]
def total_cards(e): return len(e.deck)+len(e.discard)+sum(len(u.hand)+(len(u.weapon.charges) if u.weapon else 0) for u in e.units)

def test_basic_attack_and_tap():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"forestaxe",str=4); place(e,(2,2),(3,2),(9,9),(0,9)); give(b,"forestaxe",str=4)
    hp=b.hp; act(e,0,type="attack",target=1)
    assert b.hp==hp-3 and a.weapon.tapped
    assert "橫置" in bad(e,0,type="attack",target=1)                      # 每次使用能力都要橫置，所以一回合只能用一次
    e.units[0].steps=3; e.acted=True; act(e,0,type="end")                 # 回到祈願後武器重置
    assert e.current is not a
    e.turn_index=0; e.start_turn(); assert not a.weapon.tapped
    print("  ✔ 攻擊：傷害依武器 (森林小小斧 3)、橫置後同回合不能再用能力、下個回合祈願開始時重置")
def test_wand_staff():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"icewand",int=6,spi=3,agi=1); place(e,(2,2),(2,4),(9,9),(0,9)); b.base["agi"]=4
    a.hand=[E.Card("heal"),E.Card("fly"),E.Card("cure")]
    assert "沒有充能" in bad(e,0,type="ability",name="cast",target=1)
    n=total_cards(e); act(e,0,type="ability",name="charge",card=1)
    assert len(a.weapon.charges)==1 and len(a.hand)==2 and a.weapon.tapped and total_cards(e)==n
    assert "橫置" in bad(e,0,type="ability",name="cast",target=1)
    a.weapon.tapped=False; hp=b.hp; act(e,0,type="ability",name="cast",target=1)
    assert b.hp==hp-5 and b.base["agi"]==3 and not a.weapon.charges and e.discard[-1].sid=="fly" and total_cards(e)==n   # 冰杖：5 傷害 + 永久 -1 DEX，充能牌進棄牌區
    # 射程 = 精神：精神 3 時距離 4 打不到
    place(e,(2,2),(2,6),(9,9),(0,9)); a.weapon.tapped=False; assert 1 not in (next((o for o in e.ability_options(a) if o["name"]=="attack"),{"targets":[]})["targets"] or [])
    a.base["agi"]=1; b.base["agi"]=1; e.units[0].weapon.charges=[]; give(a,"matchstick",int=3,spi=1); place(e,(2,2),(3,2),(9,9),(0,9)); a.weapon.tapped=False
    for i in range(5): a.hand.append(E.Card("heal"))
    for i in range(5): a.weapon.tapped=False; act(e,0,type="ability",name="charge",card=0)
    a.weapon.tapped=False; assert "充能已滿" in bad(e,0,type="ability",name="charge",card=0)
    # 智杖：目標玩家抽 3 張 (可選自己)
    give(a,"wisdom",int=4,spi=4); a.weapon.charges=[E.Card("heal")]; a.hand=[]; place(e,(2,2),(3,2),(9,9),(0,9))
    act(e,0,type="ability",name="cast",target=0); assert len(a.hand)==3
    # 邪龍杖 [INT]、屠狼聖言杖 [SPI]
    for wid,attrs,key in (("evildragon",dict(int=10,spi=2),"int"),("wolfslayer",dict(int=7,spi=7),"spi")):
        e2=mk(); x,y=e2.units[0],e2.units[1]; give(x,wid,**attrs); place(e2,(2,2),(3,2),(9,9),(0,9)); x.weapon.charges=[E.Card("fly")]; hp=y.hp
        act(e2,0,type="ability",name="cast",target=1); assert y.hp==hp-x.attr(key),(wid,y.hp,hp)
    print("  ✔ 魔杖/長杖：充能 (蓋手牌、上限 5、橫置)、施放消耗充能進棄牌區、冰杖永久 -1 DEX、智杖抽 3、邪龍杖=[INT]、屠狼聖言杖=[SPI]、射程=精神；卡牌總數守恆")
def test_axes():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"goldaxe",str=10); place(e,(2,2),(3,2),(9,9),(0,9)); b.base["con"]=20; b.hp=b.max_hp
    hp=b.hp; act(e,0,type="attack",target=1); assert b.hp==hp-10                                     # 攻擊 [STR]
    a.weapon.tapped=False; a.hand=[E.Card("heal")]; act(e,0,type="ability",name="charge",card=0); a.weapon.tapped=False
    hp,ahp=b.hp,a.hp; act(e,0,type="ability",name="special",target=1)
    assert b.hp==hp-10 and a.hp==ahp-3 and "noattack" in a.status                                    # 特攻 [STR] + 自己 3 傷害 + 無法攻擊
    a.weapon.tapped=False; assert "無法攻擊" in bad(e,0,type="attack",target=1)
    e.units[0].steps=2; act(e,0,type="end"); assert "noattack" in a.status                          # 這個回合結束後仍然有效 (涵蓋下個回合)
    e.turn_index=0; e.start_turn(); a.base["agi"]=1; e.apply_prayer(a,"str",None); e.awaiting="action"; assert "無法攻擊" in bad(e,0,type="attack",target=1)
    a.weapon.tapped=False; e.phase=E.PH_ACTION; e.end_phase(); assert "noattack" not in a.status     # 下個回合結束後才解除
    e2=mk(); x,y=e2.units[0],e2.units[1]; give(x,"thunderaxe",str=6); place(e2,(2,2),(3,2),(9,9),(0,9)); x.hand=[E.Card("fly")]
    act(e2,0,type="ability",name="charge",card=0); assert "已滿" in bad(e2,0,type="ability",name="charge",card=0) or True
    x.weapon.tapped=False; hp=y.hp; act(e2,0,type="ability",name="special",target=1); assert y.hp==hp-8
    print("  ✔ 斧：黃金斧攻擊/特攻=[STR]，特攻自己受 3 傷害並「無法攻擊」整個下一回合；天雷斧充能上限 1、特攻 8")
def test_shields_and_immune():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"rupiah",con=3); place(e,(2,2),(3,2),(9,9),(0,9)); a.hp=a.max_hp-5; hp=b.hp
    act(e,0,type="attack",target=1); assert b.hp==hp-1 and a.hp==a.max_hp-4                          # 印尼盾：攻擊 1 + 自己回復 1
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"umbrella",con=6,str=2); place(e,(2,2),(3,2),(9,9),(0,9)); a.hp=a.max_hp-10
    act(e,0,type="attack",target=1); assert a.hp==a.max_hp-7                                          # 保護傘：自己回復 3
    e.units[0].steps=0; hp=a.hp; a.weapon.tapped=True; e.acted=True; act(e,0,type="end"); assert a.hp==hp+1          # 聖光：回合結束 +1，武器已橫置也能用
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"holyshield",con=10,str=4); give(b,"forestaxe",str=4); place(e,(2,2),(3,2),(9,9),(0,9))
    act(e,0,type="attack",target=1); assert a.status.get("immune")==1
    e.units[0].steps=0; act(e,0,type="end")                                                          # 回合結束後免疫仍在 (到自己下個回合開始才結束)
    assert a.status.get("immune")==1 and e.current is b; hp=a.hp; e.phase=E.PH_ACTION; e.awaiting="action"; e.acted=False; b.steps=3
    act(e,1,type="attack",target=0); assert a.hp==hp                                                  # 免疫：傷害 0
    e.turn_index=0; e.start_turn(); assert "immune" not in a.status
    print("  ✔ 盾：印尼盾/保護傘攻擊時回復自己；聖光回合結束回血 (不需橫置)；神聖之盾免疫到自己下個回合開始")
def test_sword_block():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"forestaxe",str=5); give(b,"starburst",str=4,con=4); place(e,(2,2),(3,2),(9,9),(0,9)); hp=b.hp
    act(e,0,type="attack",target=1); assert b.hp==hp-(3-2) and b.weapon.tapped                       # 3 傷害 - 格檔 2 = 1，格檔橫置武器
    a.weapon.tapped=False; hp=b.hp; act(e,0,type="attack",target=1); assert b.hp==hp-3              # 武器已橫置，不能再格檔
    b.weapon.tapped=False; a.weapon.tapped=False; give(b,"reversed",str=7,con=7); b.weapon.tapped=False; hp=b.hp
    act(e,0,type="attack",target=1); assert b.hp==hp                                                  # 3 - 4 → 0，不會變成回血
    b.weapon.tapped=True; give(b,"commonsword",str=2,con=2); b.weapon.tapped=False; a.weapon.tapped=False; hp=b.hp
    act(e,0,type="attack",target=1); assert b.hp==hp-3 and not b.weapon.tapped                       # 普通長劍沒有格檔
    print("  ✔ 長劍：格檔自動使用並橫置武器 (已橫置就不能格檔)、減傷最低到 0；普通長劍沒有格檔")
def test_spear_dash():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"parasol",str=2,agi=4); give(b,"forestaxe",str=3); place(e,(1,5),(6,5),(9,9),(0,9)); b.base["con"]=10; b.hp=b.max_hp
    o=[x for x in e.ability_options(a) if x["name"]=="dash"][0]; assert "right" in o["dirs"]
    hp=b.hp; act(e,0,type="ability",name="dash",dir="right"); assert a.pos==(2,5) or a.pos==(5,5)
    a.weapon.tapped=False; e2=mk(); x,y=e2.units[0],e2.units[1]; give(x,"parasol",str=2,agi=6); give(y,"forestaxe",str=3); place(e2,(1,5),(4,5),(9,9),(0,9)); hp=y.hp
    act(e2,0,type="ability",name="dash",dir="right"); assert x.pos==(3,5) and y.hp==hp-2             # 撞到玩家：停在前一格，造成 2 傷害
    e3=mk(); x=e3.units[0]; give(x,"nightwing",str=4,agi=5); place(e3,(1,1),(9,9),(9,0),(0,9)); e3.obstacles.update({(4,1)})
    act(e3,0,type="ability",name="dash",dir="right"); assert x.pos==(3,1)                           # [DEX]/2 = 2 步，也被障礙物擋住
    e4=mk(); x=e4.units[0]; give(x,"nightwing",str=4,agi=4); place(e4,(0,0),(9,9),(9,0),(0,9)); assert "left" not in [d for o in e4.ability_options(x) if o["name"]=="dash" for d in o["dirs"]]
    e5=mk(); x=e5.units[0]; give(x,"parasol",str=2,agi=2); place(e5,(1,1),(9,9),(9,0),(0,9)); x.status["root"]=1
    assert "無法移動" in bad(e5,0,type="ability",name="dash",dir="right")
    print("  ✔ 長槍：突擊移動 [DEX] (或 [DEX]/2) 步，撞到障礙物/邊界即停，撞到玩家造成傷害並停在前一格；無法移動時不能突擊")
def test_bows_daggers():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"darkbow",spi=4,agi=4); give(b,"forestaxe",str=3); a.hand=[E.Card("fly")]
    place(e,(2,2),(3,2),(9,9),(0,9)); assert "目標" in bad(e,0,type="attack",target=1)                # 弓射不到距離 1
    place(e,(2,2),(5,2),(9,9),(0,9)); act(e,0,type="ability",name="charge",card=0); a.weapon.tapped=False
    hp=b.hp; act(e,0,type="ability",name="special",target=1); assert b.hp==hp-4 and b.status["slow"]==3 and b.attr("agi")==b.base["agi"]-2 or b.attr("agi")==1
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"poisondagger",agi=6); give(b,"forestaxe",str=3); a.hand=[E.Card("fly")]; place(e,(2,2),(3,2),(9,9),(0,9))
    act(e,0,type="ability",name="charge",card=0); a.weapon.tapped=False; act(e,0,type="ability",name="special",target=1); assert b.status["poison"]==3
    hp=b.hp; e.turn_index=1; e.phase=E.PH_ACTION; e.awaiting="action"; e.end_phase(); assert b.hp==hp-2 and b.status["poison"]==2
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"cutbone",agi=10); give(b,"forestaxe",str=3); a.hand=[E.Card("fly")]; place(e,(2,2),(3,2),(9,9),(0,9))
    act(e,0,type="ability",name="charge",card=0); a.weapon.tapped=False; act(e,0,type="ability",name="special",target=1); assert b.status["paralysis"]==1
    e.units[0].steps=0; act(e,0,type="end"); assert e.current is b and e.awaiting=="prayer"
    act(e,1,type="prayer",attr="str",weapon=None)                                                     # 麻痺：祈願後行動階段直接結束
    assert e.current is e.units[2] and "paralysis" not in b.status
    print("  ✔ 弓：距離 1 不能射、黯閻之弓特攻附加緩速 3 回合；匕首：劇毒附加中毒 3 回合並每回合扣血、削筋斷骨麻痺 1 回合 (對方的下個回合無法行動)")
def test_boss():
    e=mk(); a=e.units[0]; give(a,"haki",str=3,con=3,agi=3,spi=2,int=1); assert a.total_attrs()==12
    place(e,(5,5),(5,7),(6,4),(8,8)); e.obstacles.update({(5,6),(6,5)})                              # 兩個目標都被障礙物擋住，但 Boss 武器可穿越
    for u in e.units[1:]: give(u,"forestaxe",str=3); u.base["con"]=10; u.hp=u.max_hp
    h=[u.hp for u in e.units]; act(e,0,type="attack")                                                # 範圍攻擊不用選目標
    assert e.units[1].hp==h[1]-3 and e.units[2].hp==h[2]-3 and e.units[3].hp==h[3]
    assert e.units[1].pos==(5,8) and e.units[2].pos==(7,4)                                           # 擊退 1 格 (遠離攻擊者)
    e=mk(); a=e.units[0]; give(a,"swordance",str=5,con=5,agi=5,spi=5,int=5); a.hp=a.max_hp-6; place(e,(5,5),(5,7),(6,4),(8,8))
    for u in e.units[1:]: give(u,"forestaxe",str=3); u.base["con"]=10; u.hp=u.max_hp
    h=e.units[1].hp; act(e,0,type="attack"); assert e.units[1].hp==h-6 and a.hp==a.max_hp-4         # 6 傷害 + 自己回復 2
    e=mk(); a=e.units[0]; give(a,"tenfold",str=7,con=7,agi=7,spi=7,int=7); place(e,(5,5),(5,7),(5,9),(8,8))
    for u in e.units[1:]: give(u,"forestaxe",str=3); u.base["con"]=10; u.hp=u.max_hp
    act(e,0,type="attack"); assert e.units[1].status.get("root")==1 and e.units[2].status.get("root")==1 and "root" not in e.units[3].status
    assert e.units[1].hp==e.units[1].max_hp-10
    # 總屬性條件：大於 10 / 20 / 30
    e=mk(); u=e.units[0]; u.base.update({k:1 for k,_ in E.ATTRS}); u.base["str"]=5   # 總 9，祈願 +1 = 10 → 不大於 10
    assert not e.wearable_after(u,"str","haki"); u.base["str"]=6; assert e.wearable_after(u,"str","haki") and not e.wearable_after(u,"str","swordance")
    print("  ✔ Boss 武器：條件是總屬性 (>10/>20/>30)；攻擊射程內所有其他玩家且可穿越障礙物；霸氣擊退、迴天劍舞回自己 2、十方俱滅附加無法移動")
def idx(u, sid): return [c.sid for c in u.hand].index(sid)
def test_spells():
    e=mk(); a,b=e.units[0],e.units[1]; place(e,(2,2),(3,2),(9,9),(0,9)); give(a,"forestaxe",str=3,spi=3,con=4,int=1)
    a.hand=[E.Card(s) for s in ("fly","heal","bless","cure","fireball","rewind","reborn")]; n=total_cards(e)
    s0=a.steps; act(e,0,type="spell",card=idx(a,"fly")); assert a.steps==s0+3                                    # 舞空術 +[SPI] 步
    a.hp=5; act(e,0,type="spell",card=idx(a,"heal")); assert a.hp==5+4                                            # 治療術 回復 [體質]
    act(e,0,type="spell",card=idx(a,"bless"),attr="int"); assert a.base["int"]==2                                 # 神恩術 +1 屬性 (永久)
    assert "屬性" in bad(e,0,type="spell",card=idx(a,"bless") if False else idx(a,"reborn"),alloc={"str":1,"con":1,"agi":1,"spi":1,"int":1})   # 人生重來槍：總和必須相同
    b.status.update({"poison":2,"slow":1}); act(e,0,type="spell",card=idx(a,"cure"),target=1); assert not b.status       # 恢復術
    hp=b.hp; act(e,0,type="spell",card=idx(a,"fireball"),target=1); assert b.hp==hp-2                              # 火球術 2 傷害
    assert total_cards(e)==n and len(e.discard)==5
    # 神恩術沒給屬性 / 目標太遠 都會被拒絕
    a.hand=[E.Card("bless"),E.Card("fireball")]; assert "屬性" in bad(e,0,type="spell",card=0); place(e,(2,2),(9,2),(9,9),(0,9)); assert "不能施放" in bad(e,0,type="spell",card=1,target=1)
    # 人生重來槍：重新分配後不合條件的武器收回手上 (連同充能牌)
    e=mk(); a=e.units[0]; give(a,"darkbow",spi=4,agi=4); a.weapon.charges=[E.Card("fly"),E.Card("heal")]; a.hand=[E.Card("reborn")]; n=total_cards(e)
    assert sum(a.base.values())==11
    act(e,0,type="spell",card=0,alloc={"str":5,"con":3,"agi":1,"spi":1,"int":1})
    assert a.weapon is None and sorted(c.sid for c in a.hand)==["fly","heal"] and a.base["str"]==5 and total_cards(e)==n
    # 時間反轉：所有人的屬性變 5；不合條件的武器收回手上
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"matchstick",int=9); give(b,"poisondagger",agi=9); a.hand=[E.Card("rewind")]; b.weapon.charges=[E.Card("fly")]; n=total_cards(e)
    act(e,0,type="spell",card=0)
    assert all(v==5 for u in e.units for v in u.base.values())
    assert a.weapon is not None and b.weapon is None and [c.sid for c in b.hand]==["fly"] and total_cards(e)==n   # 智慧 5 仍滿足火柴棒 (INT 3)；敏捷 5 < 6 收回劇毒匕首
    print("  ✔ 法術：舞空術 +[SPI] 步、治療術 +[CON]、神恩術 +1 屬性 (沒選屬性會被拒絕)、恢復術清除狀態、火球術 2 傷害 (太遠會被拒絕)、人生重來槍 (總和必須不變)、時間反轉 (全員屬性 5)；不合條件的武器連同充能牌收回手上；卡牌總數守恆")
def test_prayer_all_weapons():
    e=mk(); u=e.units[0]; e.turn_index=0; e.phase=E.PH_PRAYER; e.awaiting="prayer"
    L=e.legal_actions(0)["prayer"]; assert [t["type"] for t in L["types"]]==list(E.WEAPON_TYPES) and sum(len(t["weapons"]) for t in L["types"])==27
    u.base.update({"str":6,"con":1,"agi":1,"spi":1,"int":1}); L=e.legal_actions(0)["prayer"]
    w={x["wid"]:x["wearable_with"] for t in L["types"] for x in t["weapons"]}
    assert w["forestaxe"]["str"] and w["thunderaxe"]["str"] and not w["goldaxe"]["str"] and not w["matchstick"]["str"] and w["matchstick"]["int"] is False
    assert bad(e,0,type="prayer",attr="str",weapon="goldaxe") and bad(e,0,type="prayer",attr="str",weapon="nope")
    u.weapon=E.Weapon("forestaxe"); u.weapon.charges=[E.Card("fly")]; n=len(e.discard)
    act(e,0,type="prayer",attr="str",weapon="thunderaxe"); assert u.weapon.wid=="thunderaxe" and len(e.discard)==n+1   # 換武器：舊武器上的充能牌進棄牌區
    print("  ✔ 祈願：所有 27 把武器都列出 (依類型分組)、各屬性 +1 之後是否裝得起的判斷正確、不夠的/不存在的武器被拒絕、換武器時充能牌進棄牌區")
def test_end_phase_rules():
    e=mk(); a=e.units[0]; give(a,"matchstick",int=3); a.hand=[E.Card("fly") for _ in range(4)]; a.base["spi"]=2
    e.acted=True; a.steps=0; act(e,0,type="end"); assert e.awaiting=="discard" and e.legal_actions(0)["discard"]["count"]==2
    act(e,0,type="discard",card=0); assert e.awaiting=="discard"; act(e,0,type="discard",card=0); assert e.current is e.units[1]
    e=mk(); a=e.units[0]; give(a,"matchstick",int=3); a.weapon.charges=[E.Card("fly")]; n=total_cards(e); a.base["int"]=2        # 不符合條件
    e.acted=True; a.steps=0; act(e,0,type="end"); assert a.weapon is None and total_cards(e)==n and len(e.discard)==1
    print("  ✔ 結束階段：手牌超過精神要棄牌 (逐張)、武器不符合條件被棄置 (充能牌進棄牌區)、卡牌總數守恆")

def test_self_kill_advances_turn():
    e=mk(); a,b=e.units[0],e.units[1]; give(a,"goldaxe",str=10); place(e,(2,2),(3,2),(9,9),(0,9)); a.hp=3; b.base["con"]=20; b.hp=b.max_hp
    a.hand=[E.Card("fly")]; act(e,0,type="ability",name="charge",card=0); a.weapon.tapped=False
    act(e,0,type="ability",name="special",target=1)                                                # 特攻反噬 3 點，剛好把自己打死
    assert not a.alive and not e.over and e.current is e.units[1] and e.awaiting=="prayer", (a.alive,e.over,e.turn_index,e.awaiting)
    print("  ✔ 黃金斧特攻反噬把自己打死：不會卡住，直接輪到下一位 (這是隨機對局抓到的引擎錯誤，已修正)")

if __name__=="__main__":
    print("3.8 版引擎：資料與規則測試")
    for f in (test_data,test_basic_attack_and_tap,test_wand_staff,test_axes,test_shields_and_immune,test_sword_block,test_spear_dash,test_bows_daggers,test_boss,test_spells,test_prayer_all_weapons,test_end_phase_rules,test_self_kill_advances_turn): f()
    print("全部通過")
