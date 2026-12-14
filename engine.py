"""
engine.py — 諸神競技場 3.8 版：遊戲規則與電腦 AI (完全不依賴 pygame 或任何畫面)

用途：給網路伺服器 (server.py) 使用；也可以單獨執行做電腦對電腦的模擬 (平衡測試)。
(pygame 畫面版目前使用凍結的 engine_v2.py = 舊規則，不受這個檔案影響。)

3.8 版的規則重點：
  * 武器共 27 把 (8 類 × 3 把 + 3 把 Boss 武器)，祈願階段可以選擇「所有」武器：先選類型，再從該類型的 3 把挑一把
  * 傷害數值寫在各武器的能力裡 (不再是「威力 + 力量」)；武器能力有 攻擊 / 充能 / 施放 / 特攻 / 突擊 (使用時都要橫置武器)、
    格檔 (被攻擊時自動使用，也要橫置)、聖光 (被動，不用橫置)
  * 法術卡 7 種共 60 張，所有玩家共用一個牌庫與棄牌區
  * 狀態：中毒、衰弱、緩速、灼燒、麻痺、無法攻擊、無法移動、免疫

分工：
  Rules   規則數值 (地圖大小、血量、休息回復…)
  資料表   屬性 / 武器 / 法術 / 狀態 (新增武器、法術只改這裡)
  Unit    角色的規則資料
  Engine  遊戲狀態與全部規則：回合流程、移動、武器能力、法術、結算、AI，以及給伺服器用的對外介面
  Sink    「回報介面」：規則發生事情時通知畫面或伺服器 (預設什麼都不做)

對外介面 (給伺服器 / 任何前端)：
    apply_action(座位, 動作)   驗證並執行玩家動作；不合法只回傳錯誤、不會改變遊戲狀態
    legal_actions(座位)        目前可以做哪些事
    snapshot(座位)             可轉 JSON 的目前狀態，只包含該座位看得到的資訊
    events_since(seq, 座位)    結構化事件；私密資訊對其他人遮蔽
    step_ai() / timeout_progress() / set_controller()   電腦接手、回合逾時、玩家斷線改交電腦
    save() / Engine.load()     完整存檔 / 讀檔 (含亂數狀態)
    Engine.replay()            用種子 + 動作紀錄重現整局
    rules_json()               把資料表匯出成 JSON，前端直接讀

單獨使用範例：
    from engine import Engine
    eng = Engine(seed=1)
    eng.new_game(humans=())          # 四位都是電腦
    eng.finish_setup()
    eng.run_ai_game()                # 打到分出勝負
    print(eng.winner.name, eng.round_no)
"""

import math
import random
from collections import deque


# ============================================================
# 1. 規則數值
# ============================================================
class Rules:
    GRID = 12                      # 地圖大小 (GRID x GRID)
    OBSTACLE_COUNT = (20, 30)      # 每局隨機生成的障礙物數量範圍 (原本 8~12，現在加倍)
    OBSTACLE_MARGIN = 0            # 障礙物不會出現在最外圍 N 格 (四個出生角落永遠是空的)
    START_POINTS = 5               # 開局可分配的屬性點 (座位 1；舊程式相容用，實際依 START_POINTS_BY_SEAT)
    START_POINTS_BY_SEAT = (5, 6, 6, 6)   # 各座位開局可分配的屬性點：座位 1 有先手優勢，所以後手的座位多給 1 點
    HP_BASE = 30                   # 生命上限 = HP_BASE + HP_PER_CON * 體質：現在固定 30，不跟體質掛鉤
    HP_PER_CON = 0
    BLESS_POINTS = 2               # 神恩術提升的屬性點數 (永久)
    HEAL_AMOUNT = "con/2"          # 治療術回復量："con" = [體質] (3.8 版文件寫法)；"con/2" = [體質] 的一半；也可以填固定數字 (例如 4)
    INITIAL_HAND = 0               # 開局手牌數
    POISON_DMG = 2                 # 中毒每回合傷害
    BURN_DMG = 2                   # 灼燒每回合傷害
    REST_MULT = 4                  # 休息回復量 = REST_MULT × 體質
    UNIQUE_WEAPONS = False         # True：場上同一把武器只能有一位玩家持有 (文件沒有規定，預設不限)
    FIREBALL_DMG = 4               # 火球術傷害 (想比較 2 點或 3 點，改這裡；法術說明文字會自動跟著變)
    AI_TARGET = "lowest_hp"        # 電腦選攻擊目標：lowest_hp = 打血量最低的；leader = 能打死就打死，否則集火血量最高 (領先) 的人
    BLOCK_REQUIRES_UNTAPPED = True   # True：格檔需要橫置 (武器未橫置才能格檔，格檔後橫置，文件寫法)；False：不管武器有沒有橫置都會格檔、也不橫置
    ALLOW_BOSS_WEAPONS = False     # False：Boss 武器保留在資料表，但玩家 (與電腦) 不能在祈願階段選擇 (之後可能做 Boss 模式)


PH_PRAYER, PH_ACTION, PH_END = "祈願階段", "行動階段", "結束階段"
PLAYER_COLORS = [(90, 160, 255), (255, 100, 100), (110, 220, 130), (250, 210, 90)]
DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}


# ============================================================
# 2. 資料定義 (新增武器 / 法術 / 狀態只需改這裡)
# ============================================================
ATTRS = [("str", "力量"), ("con", "體質"), ("agi", "敏捷"), ("spi", "精神"), ("int", "智慧")]
ATTR_NAME = dict(ATTRS)
ATTR_SHORT = {"str": "力", "con": "體", "agi": "敏", "spi": "精", "int": "智"}
ATTR_CODE = {"str": "STR", "con": "CON", "agi": "DEX", "spi": "SPI", "int": "INT"}      # 文件上的屬性代號 (DEX = 敏捷)

WEAPON_TYPES = {"wand": "魔杖", "staff": "長杖", "axe": "斧", "shield": "盾", "sword": "長劍",
                "spear": "長槍", "bow": "弓", "dagger": "匕首", "boss": "Boss 武器"}
ABILITY_NAMES = {"attack": "攻擊", "charge": "充能", "cast": "施放", "special": "特攻", "dash": "突擊",
                 "block": "格檔", "holy": "聖光"}
OFFENSIVE = ("attack", "cast", "special", "dash")          # 被「無法攻擊」狀態封鎖的能力


def _w(name, type_, req, rng, abilities, lore="", **kw):
    """武器：req=使用條件 (屬性>=值，全部都要滿足)；range=(最小射程, 最大射程)，最大射程可以寫 "spi" = 目前的精神；
    abilities 見下方說明；req_total=總屬性必須大於這個值；pierce=範圍攻擊且可穿越障礙物；legend=第 3 階 / Boss (保留給 Cut-in 演出用)"""
    d = dict(name=name, type=type_, req=req, range=rng, abilities=abilities, lore=lore)
    d.update(kw)
    return d


# 能力欄位：dmg=傷害 (數字，或屬性代號 = 該屬性目前的數值)；area=射程內所有其他玩家；heal_self=自己回復；
#   self_dmg=自己受傷；status=[(狀態, 回合)] 加在目標；status_self=加在自己；perm=(屬性, 增減) 永久改變目標屬性；
#   draw=目標抽牌；knockback=擊退格數；self_ok=可以選自己當目標；max=充能上限；reduce=格檔減傷；heal=聖光回復；
#   div/dmg (突擊)=移動 [敏捷]/div 步，撞到玩家造成 dmg 點傷害
WEAPONS = {
    # ---- 魔杖 wand：條件 智慧，射程固定 3 ----
    "matchstick": _w("火柴棒", "wand", [("int", 3)], (1, 3),
                     {"attack": dict(dmg=2), "charge": dict(max=5), "cast": dict(dmg=5)}),
    "icewand": _w("冰杖", "wand", [("int", 6)], (1, 3),
                  {"attack": dict(dmg=4), "charge": dict(max=5), "cast": dict(dmg=8, perm=("agi", -1))}),
    "evildragon": _w("邪龍杖", "wand", [("int", 10)], (1, 3),
                     {"attack": dict(dmg=6), "charge": dict(max=5), "cast": dict(dmg="int", status=[("burn", 3)])},
                     "你吟唱著咒語，突然出現了一隻巨大的噴火龍，眼露兇光，朝著對手吐出火焰。", legend=True),
    # ---- 長杖 staff：射程 = 精神 ----
    "ageless": _w("歲月之杖", "staff", [("int", 2), ("spi", 2)], (1, "spi"),
                  {"attack": dict(dmg=2), "charge": dict(max=5), "cast": dict(dmg=4, perm=("str", -1))}),
    "wisdom": _w("智杖", "staff", [("int", 4), ("spi", 4)], (1, "spi"),
                 {"attack": dict(dmg=4), "charge": dict(max=5), "cast": dict(draw=3, self_ok=True)}),
    "wolfslayer": _w("屠狼聖言杖", "staff", [("int", 7), ("spi", 7)], (1, "spi"),
                     {"attack": dict(dmg=7), "charge": dict(max=5), "cast": dict(dmg="spi")}, legend=True),
    # ---- 斧 axe ----
    "forestaxe": _w("森林小小斧", "axe", [("str", 3)], (1, 1), {"attack": dict(dmg=3)}),
    "thunderaxe": _w("天雷斧", "axe", [("str", 6)], (1, 1),
                     {"attack": dict(dmg=6), "charge": dict(max=1), "special": dict(dmg=6, status=[("root", 1)])},
                     "你引動天雷之力，狠狠地朝對手砍過去，對手雙腳酥軟，已無心逃走了。"),
    "goldaxe": _w("開天闢地黃金斧", "axe", [("str", 10)], (1, 1),
                  {"attack": dict(dmg=10), "charge": dict(max=1),
                   "special": dict(dmg=10, status=[("root", 1)], self_dmg=2)},
                  "你大吼一聲，使出全力砍了過去，對手虎口一陣酸麻，一時之間握不住武器。", legend=True),
    # ---- 盾 shield ----
    "rupiah": _w("印尼盾", "shield", [("con", 3)], (1, 1), {"attack": dict(dmg=2, heal_self=1)},
                 "印尼做的盾，品質並不是很好。"),
    "umbrella": _w("保護傘", "shield", [("con", 6), ("str", 2)], (1, 1),
                   {"attack": dict(dmg=4), "holy": dict(heal=1)}, "你撐起了保護傘，覺得肉體強壯了許多。"),
    "holyshield": _w("神聖之盾", "shield", [("con", 10), ("str", 4)], (1, 1),
                     {"attack": dict(dmg=6), "holy": dict(heal=2)},
                     "你覺得舒服多了。", legend=True),
    # ---- 長劍 sword ----
    "commonsword": _w("常見的長劍", "sword", [("str", 2), ("con", 2)], (1, 1), {"attack": dict(dmg=2)},
                      "很常見的長劍，冒險者最常賣給蓋茲武器店的東西。"),
    "starburst": _w("星爆氣流斬", "sword", [("str", 4), ("con", 4)], (1, 1),
                    {"attack": dict(dmg=6), "block": dict(reduce=2)}, "幫我撐十秒。"),
    "reversed": _w("逆刃刀．真打", "sword", [("str", 7), ("con", 7)], (1, 1),
                   {"attack": dict(dmg=9), "block": dict(reduce=3)}, legend=True),
    # ---- 長槍 spear ----
    "parasol": _w("雨傘", "spear", [("str", 2), ("agi", 2)], (1, 2),
                  {"attack": dict(dmg=3), "dash": dict(div=2, dmg=2)}, "儀隊拿來練習用的槍。"),
    "nightwing": _w("夜翼羽之戟", "spear", [("str", 4), ("agi", 4)], (1, 2),
                    {"attack": dict(dmg=5), "dash": dict(div=2, dmg=3)}),
    "flameshadow": _w("炎影乍現", "spear", [("str", 7), ("agi", 7)], (1, 2),
                      {"attack": dict(dmg=8), "dash": dict(div=2, dmg=5)}, "你突然逼近對方眼前，殺個對方措手不及。", legend=True),
    # ---- 弓 bow：射程 2~精神 (距離 1 格射不到) ----
    "slingshot": _w("彈弓", "bow", [("spi", 2), ("agi", 2)], (2, "spi"), {"attack": dict(dmg=2)}),
    "darkbow": _w("黯閻之弓", "bow", [("spi", 4), ("agi", 4)], (2, "spi"),
                  {"attack": dict(dmg=4), "charge": dict(max=2), "special": dict(dmg=5, status=[("slow", 3)])}),
    "heroarrow": _w("俠骨．情詩．箭", "bow", [("spi", 7), ("agi", 7)], (2, "spi"),
                    {"attack": dict(dmg=6), "charge": dict(max=2), "special": dict(dmg=8, status=[("poison", 3)])}, legend=True),
    # ---- 匕首 dagger ----
    "toothpick": _w("小牙籤", "dagger", [("agi", 3)], (1, 1),
                    {"attack": dict(dmg=3), "charge": dict(max=2), "special": dict(dmg=7)}),
    "poisondagger": _w("劇毒匕首", "dagger", [("agi", 6)], (1, 1),
                       {"attack": dict(dmg=6), "charge": dict(max=3), "special": dict(dmg=10, status=[("poison", 3)])}),
    "cutbone": _w("削筋斷骨", "dagger", [("agi", 10)], (1, 1),
                  {"attack": dict(dmg=8), "charge": dict(max=4), "special": dict(dmg=13, status=[("root", 1)])}, legend=True),
    # ---- Boss 武器：條件是「總屬性」，攻擊射程內所有其他玩家 (可穿越障礙物) ----
    "haki": _w("霸氣", "boss", [], (1, 2), {"attack": dict(dmg=3, area=True, knockback=1)},
               "就算被包圍也臨危不亂，你運氣於丹田，使出霸氣將包圍你的人都擊退。", req_total=10, pierce=True, legend=True),
    "swordance": _w("迴天劍舞", "boss", [], (1, 3), {"attack": dict(dmg=6, area=True, heal_self=2)},
                    req_total=20, pierce=True, legend=True),
    "tenfold": _w("十方俱滅", "boss", [], (1, 4), {"attack": dict(dmg=10, area=True, status=[("root", 1)])},
                  "離火燎天、地水破軍、乾坤巽風、坤崙斷嶽、震雷霹靂、澤地歸元、地轉星移、終日乾乾、天滅地絕、十方俱滅。",
                  req_total=30, pierce=True, legend=True),
}


def weapon_reqs(d):
    return d["req"]


def req_text(d):
    parts = [f"{ATTR_CODE[a]} {v}" for a, v in d["req"]]
    if "req_total" in d:
        parts.append(f"總屬性大於 {d['req_total']}")
    return "、".join(parts)


def range_text(d):
    lo, hi = d["range"]
    hi_t = "SPI" if hi == "spi" else str(hi)
    txt = hi_t if lo == 1 else f"{lo}~{hi_t}"
    return txt + ("（可穿越障礙物）" if d.get("pierce") else "")


def is_special(d):
    """傳說武器 (每類第 3 把與 Boss 武器)：保留給 Cut-in 演出等用途"""
    return bool(d.get("legend"))


def weapons_of_type(t):
    return [wid for wid, d in WEAPONS.items() if d["type"] == t]


def _v(x):
    return f"[{ATTR_CODE[x]}]" if isinstance(x, str) else str(x)


def describe_ability(name, spec):
    """能力的說明文字 (給前端顯示)"""
    if name == "charge":
        return f"充能：將一張手牌蓋在這把武器上，最多 {spec['max']} 張。"
    if name == "block":
        return f"格檔：被攻擊時自動使用，減少 {spec['reduce']} 點傷害，需橫置 (武器已橫置時無法格檔)。"
    if name == "holy":
        return f"聖光：不用橫置；自己回合結束時，回復 {spec['heal']} 點生命。"
    if name == "dash":
        return (f"突擊：往前移動 [DEX]{'/2' if spec['div'] == 2 else ''} 步，直到撞到障礙物、玩家或邊界；"
                f"撞到玩家則對他造成 {spec['dmg']} 點傷害。")
    head = {"attack": "攻擊", "cast": "施放 (移除 1 張充能)", "special": "特攻 (移除 1 張充能)"}[name]
    who = "射程內的所有其他玩家" if spec.get("area") else "目標玩家"
    parts = []
    if "dmg" in spec:
        parts.append(f"對{who}造成 {_v(spec['dmg'])} 點傷害")
    if spec.get("draw"):
        parts.append(f"目標玩家抽 {spec['draw']} 張牌")
    if spec.get("perm"):
        a, d = spec["perm"]
        parts.append(f"永久{'減少' if d < 0 else '增加'}目標 {abs(d)} 點 {ATTR_CODE[a]}")
    for sid, turns in spec.get("status", []):
        parts.append(f"附加{STATUSES[sid]['name']} {turns} 回合")
    if spec.get("knockback"):
        parts.append(f"擊退 {spec['knockback']} 格")
    if spec.get("heal_self"):
        parts.append(f"自己回復 {spec['heal_self']} 點生命")
    if spec.get("self_dmg"):
        parts.append(f"對自己造成 {spec['self_dmg']} 點傷害")
    for sid, turns in spec.get("status_self", []):
        st = STATUSES[sid]
        parts.append(f"自己獲得「{st['name']}」({st['desc']})" if st.get("consume") else f"自己附加「{st['name']}」{turns} 回合")
    return f"{head}：" + "，".join(parts) + "。"


# 狀態：mods=存在時對屬性的修正；tick="end" 在自己回合結束時減 1 個指示物 (預設)，"start" 在自己回合開始時減 1 個
STATUSES = {
    "poison":    dict(name="中毒", short="毒", color=(120, 220, 90), mods={}, desc="每回合結束時扣 2 點生命"),
    "weaken":    dict(name="衰弱", short="弱", color=(230, 140, 80), mods={"str": -2}, desc="力量降低 2"),
    "slow":      dict(name="緩速", short="緩", color=(110, 170, 240), mods={"agi": -2}, desc="敏捷降低 2"),
    "burn":      dict(name="灼燒", short="燃", color=(255, 140, 50), mods={}, desc="每回合結束時扣 2 點生命"),
    "paralysis": dict(name="麻痺", short="麻", color=(240, 220, 90), mods={}, desc="無法行動 (只能結束回合)"),
    "noattack":  dict(name="無法攻擊", short="禁", color=(200, 90, 90), mods={}, desc="不能使用攻擊類的武器能力"),
    "root":      dict(name="無法移動", short="縛", color=(150, 120, 90), mods={}, desc="不能移動 (含突擊)"),
    "immune":    dict(name="免疫", short="免", color=(255, 240, 160), mods={}, tick="none", consume=True, max=1, desc="免疫下一次受到的傷害，用掉就沒了"),
}

# 法術卡 (所有玩家共用一個牌庫)：count=牌庫張數  target=self/enemy/any  range=法術範圍 (曼哈頓距離，需有視線)
#   needs=施放時還要選擇什麼 (attr=選一項屬性 / alloc=重新分配屬性)
SPELLS = {
    "fly":      dict(name="舞空術", count=10, kind="instant", target="self", needs=None, color=(90, 150, 200),
                     desc="自己獲得 [精神] 點的行動點數，直到本回合結束。"),
    "heal":     dict(name="治療術", count=15, kind="instant", target="self", needs=None, color=(60, 160, 90),
                     desc="自己回復同等於 [體質] 的生命點數 (不超過生命上限)。"),
    "bless":    dict(name="神恩術", count=15, kind="instant", target="self", needs="attr", color=(220, 190, 80),
                     desc="提升自己單項屬性 2 點 (永久)。"),
    "cure":     dict(name="恢復術", count=6, kind="instant", target="any", range=4, needs=None, color=(120, 200, 190),
                     desc="解除目標玩家所有的附加狀態。"),
    "rewind":   dict(name="時間反轉", count=2, kind="instant", target="self", needs=None, color=(150, 110, 200),
                     desc="所有玩家的所有屬性都變為 5，並立刻將不合條件的裝備收回手上。"),
    "reborn":   dict(name="人生重來槍", count=2, kind="instant", target="self", needs="alloc", color=(200, 110, 160),
                     desc="將自己的所有屬性重新分配 (每項至少 1)，並立刻將不合條件的裝備收回手上。"),
    "fireball": dict(name="火球術", count=10, kind="instant", target="enemy", range=4, needs=None, color=(200, 70, 50),
                     desc="對目標玩家造成 4 點傷害。"),
}
DECK_LIST = {sid: d["count"] for sid, d in SPELLS.items()}


def manhattan(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


# ============================================================
# 3. 資料物件：卡牌 / 武器 / 角色
# ============================================================
class Card:
    """法術卡實例"""
    def __init__(self, sid):
        self.sid = sid
        self.data = SPELLS[sid]


class Weapon:
    """武器實例；tapped=True 表示橫置；charges=蓋在武器上的充能牌 (面朝下)"""
    def __init__(self, wid):
        self.wid = wid
        self.data = WEAPONS[wid]
        self.tapped = False
        self.charges = []


class Unit:
    """一名角色的規則資料"""
    cfg = Rules                                  # 引擎建立角色時會換成實際使用的設定

    def __init__(self, name, color, gx, gy, is_human=False, kind=""):
        self.name = name
        self.color = color
        self.kind = kind                         # 外觀代號 (只有畫面用得到)
        self.gx, self.gy = gx, gy
        self.is_human = is_human
        self.alive = True
        self.base = {k: 1 for k, _ in ATTRS}     # 基礎屬性 (初始皆 1)
        self.hp = 1
        self.weapon = None                       # 裝備中的 Weapon
        self.status = {}                         # 狀態指示物 {狀態代號: 數量}
        self.hand = []                           # 手牌 (Card)
        self.steps = 0                           # 本回合剩餘行動步數

    def raw(self, a):
        """基礎值 + 狀態修正 (可能小於 1)"""
        v = self.base[a]
        for sid, n in self.status.items():
            if n > 0:
                v += STATUSES[sid]["mods"].get(a, 0)
        return v

    def attr(self, a):
        """有效屬性：任何效應造成小於 1 時仍保持 1"""
        return max(1, self.raw(a))

    def total_attrs(self):
        return sum(self.attr(k) for k, _ in ATTRS)

    def meets_weapon(self, d):
        """是否滿足武器的使用條件 (各項屬性，以及 Boss 武器的總屬性)"""
        return all(self.attr(a) >= v for a, v in d["req"]) and self.total_attrs() > d.get("req_total", -1)

    @property
    def max_hp(self):
        return self.cfg.HP_BASE + self.cfg.HP_PER_CON * self.attr("con")

    @property
    def hand_limit(self):
        return self.attr("spi")

    @property
    def pos(self):
        return (self.gx, self.gy)

    def move_to(self, gx, gy):
        self.gx, self.gy = gx, gy

    def move_along(self, path):
        """沿著路徑 (不含起點的格子清單) 移動：邏輯座標直接到終點"""
        if path:
            self.gx, self.gy = path[-1]


# ============================================================
# 4. 回報介面：規則發生事情時通知畫面 / 伺服器 (預設什麼都不做)
# ============================================================
class Sink:
    """有「回傳值」的 ability / spell 回傳特效的命中時間 (秒)，沒有畫面時用預設值 0 即可"""

    def turn_started(self, u):
        pass

    def need_discard(self, u):
        pass

    def game_over(self):
        pass

    def ability(self, user, name, target, wid):
        return 0.0

    def spell(self, caster, card, target):
        return 0.0

    def damage(self, target, amount, delay, killed):
        pass

    def heal(self, target, amount, delay):
        pass

    def status(self, target, sid, delay):
        pass

    def poison_burst(self, u):
        pass

    def burn_burst(self, u):
        pass

    def rest(self, u, amount):
        pass


# ============================================================
# 5. 引擎：遊戲狀態與全部規則
# ============================================================
class Engine:
    ACTIONS = ("prayer", "move", "attack", "ability", "spell", "rest", "end", "discard")

    def __init__(self, cfg=Rules, rng=None, unit_cls=Unit, sink=None, obstacles=None, seed=None):
        self.cfg = cfg
        if rng is None:                              # 沒指定亂數來源：用種子建立 (沒給就用系統安全亂數)，之後可用同一個種子重播
            seed = seed if seed is not None else random.SystemRandom().getrandbits(64)
            rng = random.Random(seed)
        self.seed = seed
        self.rng = rng
        self.unit_cls = unit_cls
        self.sink = sink if sink is not None else Sink()
        self.obstacles = obstacles if obstacles is not None else set()
        self.units = []
        self.deck, self.discard = [], []             # 所有玩家共用的法術牌庫與棄牌區
        self.turn_index, self.round_no = 0, 1
        self.phase = ""
        self.acted = False                           # 本行動階段是否已做過任何動作 (決定能否休息)
        self.ai_moved = False
        self.logs = []
        self.over, self.winner, self.over_reason = False, None, None
        self.awaiting = None                         # "prayer"/"ai"/"action"/"discard"/"over"
        self.events, self._seq = [], 0
        self.action_log = []
        self.setup_record = {}

    # ---------- 基本查詢 ----------
    @property
    def current(self):
        return self.units[self.turn_index]

    def alive_units(self):
        return [u for u in self.units if u.alive]

    def unit_at(self, pos):
        for u in self.units:
            if u.alive and u.pos == pos:
                return u
        return None

    def seat_of(self, u):
        return self.units.index(u)

    def log(self, text):
        self.logs.append(text)
        self.logs = self.logs[-30:]

    def emit(self, type, **data):
        """記錄一個結構化事件 (可 JSON 序列化)。帶 private_to + hidden 的事件，hidden 列出的欄位只有該座位看得到"""
        self._seq += 1
        ev = {"seq": self._seq, "type": type, "round": self.round_no}
        ev.update(data)
        self.events.append(ev)
        if len(self.events) > 3000:
            del self.events[:1000]
        return ev

    def events_since(self, seq=0, seat=None):
        """seq 之後的事件。seat 不是 None 時，只有該座位看得到的欄位會對其他座位遮蔽 (標上 masked=True)"""
        out = []
        for ev in self.events:
            if ev["seq"] <= seq:
                continue
            if seat is not None and ev.get("private_to") not in (None, seat):
                ev = {k: v for k, v in ev.items() if k not in ev["hidden"] and k not in ("hidden", "private_to")}
                ev["masked"] = True
            out.append(ev)
        return out

    def in_bounds(self, p):
        return 0 <= p[0] < self.cfg.GRID and 0 <= p[1] < self.cfg.GRID

    # ---------- 開局 ----------
    def build_deck(self):
        deck = [Card(sid) for sid, n in DECK_LIST.items() for _ in range(n)]
        self.rng.shuffle(deck)
        return deck

    def _fully_connected(self, blocked):
        G = self.cfg.GRID
        free = [(x, y) for x in range(G) for y in range(G) if (x, y) not in blocked]
        seen, q = {free[0]}, deque([free[0]])
        while q:
            cx, cy = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (cx + dx, cy + dy)
                if 0 <= n[0] < G and 0 <= n[1] < G and n not in blocked and n not in seen:
                    seen.add(n)
                    q.append(n)
        return len(seen) == len(free)

    def generate_obstacles(self):
        """隨機挑選中間區域的格子當障礙物 (逐一加入，每次都確認地圖仍然連通，所以數量一定達標)；四個出生角落永遠是空的"""
        G, m = self.cfg.GRID, self.cfg.OBSTACLE_MARGIN
        corners = {(0, 0), (G - 1, 0), (G - 1, G - 1), (0, G - 1)}                        # 四個出生角落永遠是空的 (邊距設成 0 時也一樣)
        cells = [(x, y) for x in range(m, G - m) for y in range(m, G - m) if (x, y) not in corners]
        self.rng.shuffle(cells)
        target = self.rng.randint(*self.cfg.OBSTACLE_COUNT)
        pick = set()
        for c in cells:
            if len(pick) >= target:
                break
            pick.add(c)
            if not self._fully_connected(pick):
                pick.discard(c)
        self.obstacles.clear()
        self.obstacles.update(pick)

    def start_points(self, seat):
        """這個座位開局可以分配的屬性點 (依 Rules.START_POINTS_BY_SEAT；超出的座位用最後一個數字)"""
        pts = self.cfg.START_POINTS_BY_SEAT
        return pts[seat] if seat < len(pts) else pts[-1]

    def new_game(self, kinds=None, humans=(0,), players=4):
        """建立新的一局：障礙物、角色 (2~4 人，分佈在角落)、共用牌庫、電腦的隨機屬性。humans=真人玩家的座位編號"""
        cfg = self.cfg
        if not 2 <= players <= 4:
            raise ValueError("players 必須是 2~4")
        self.over, self.winner, self.over_reason, self.awaiting = False, None, None, None
        self.events, self._seq, self.action_log = [], 0, []
        self.generate_obstacles()
        last = cfg.GRID - 1
        corners = [(0, 0), (last, 0), (last, last), (0, last)]
        starts = [corners[i] for i in {2: (0, 2), 3: (0, 1, 2), 4: (0, 1, 2, 3)}[players]]
        kinds = kinds or [""] * players
        self.units = []
        for i, (gx, gy) in enumerate(starts):
            name = ("P" if i in humans else "C") + str(i + 1)
            u = self.unit_cls(name, PLAYER_COLORS[i], gx, gy, is_human=(i in humans), kind=kinds[i])
            u.cfg = cfg
            self.units.append(u)
        self.deck, self.discard = self.build_deck(), []
        for i, u in enumerate(self.units):            # 電腦隨機分配屬性點 (各座位點數不同)
            if not u.is_human:
                for _ in range(self.start_points(i)):
                    u.base[self.rng.choice([k for k, _ in ATTRS])] += 1
        self.turn_index, self.round_no, self.phase, self.acted = 0, 1, "", False
        self.ai_moved = False
        self.logs = []
        for u in self.units:
            u.hp = u.max_hp
        self.setup_record = {"seed": self.seed, "players": players, "humans": list(humans), "kinds": list(kinds)}

    def validate_alloc(self, alloc, seat=0):
        """檢查開局屬性點分配：屬性代號正確、整數、不為負、總和剛好是這個座位的起始點數。回傳錯誤訊息，沒問題回傳 None"""
        if not isinstance(alloc, dict):
            return "屬性點分配格式錯誤"
        keys = {k for k, _ in ATTRS}
        total = 0
        for k, v in alloc.items():
            if k not in keys:
                return f"未知的屬性 {k}"
            if not isinstance(v, int) or isinstance(v, bool) or v < 0:
                return "點數必須是不小於 0 的整數"
            total += v
        need = self.start_points(seat)
        if total != need:
            return f"屬性點必須剛好分配 {need} 點 (目前 {total} 點)"
        return None

    def finish_setup(self, alloc=None, strict=False):
        """套用真人玩家分配的屬性點 {座位: {屬性: 點數}}、補滿血、發起手牌，然後開始第一個回合。
        strict=True (伺服器用)：每位真人都必須有合法的分配，否則丟出 ValueError"""
        alloc = alloc or {}
        if strict:
            for i, u in enumerate(self.units):
                if u.is_human and i not in alloc:
                    raise ValueError(f"座位 {i} 尚未分配屬性點")
            for i, a in alloc.items():
                msg = self.validate_alloc(a, i)
                if msg:
                    raise ValueError(f"座位 {i}：{msg}")
        for idx, a in alloc.items():
            for k, v in a.items():
                self.units[idx].base[k] += v
        self.setup_record["alloc"] = {str(i): dict(a) for i, a in alloc.items()}
        for u in self.units:
            u.hp = u.max_hp
            self.draw_cards(u, self.cfg.INITIAL_HAND)
        self.emit("game_started", players=len(self.units))
        self.log("遊戲開始！")
        self.start_turn()

    # ---------- 移動 / 範圍計算 ----------
    def compute_reachable(self, unit, steps):
        """BFS：不可穿越障礙物與其他角色，也不可停在他們的格子；「無法移動」時回傳空。回傳 {格子: 步數}"""
        if "root" in unit.status or "paralysis" in unit.status:
            return {}
        start = unit.pos
        seen = {start: 0}
        q = deque([start])
        while q:
            cur = q.popleft()
            if seen[cur] >= steps:
                continue
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nxt = (cur[0] + dx, cur[1] + dy)
                if not self.in_bounds(nxt) or nxt in seen or nxt in self.obstacles or self.unit_at(nxt):
                    continue
                seen[nxt] = seen[cur] + 1
                q.append(nxt)
        seen.pop(start)
        return seen

    def find_path(self, unit, dest):
        """BFS 找出從目前位置到 dest 的最短路徑；回傳不含起點的格子清單"""
        start = unit.pos
        prev = {start: None}
        q = deque([start])
        while q:
            cur = q.popleft()
            if cur == dest:
                break
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nb = (cur[0] + dx, cur[1] + dy)
                if self.in_bounds(nb) and nb not in prev and nb not in self.obstacles and not self.unit_at(nb):
                    prev[nb] = cur
                    q.append(nb)
        if dest not in prev:
            return []
        path, c = [], dest
        while c != start:
            path.append(c)
            c = prev[c]
        return path[::-1]

    def range_of(self, u):
        """目前武器的射程 (最小, 最大)；最大射程 "spi" 代表目前的精神"""
        lo, hi = u.weapon.data["range"]
        return lo, (u.attr("spi") if hi == "spi" else hi)

    def line_tiles(self, pos, lo, hi):
        """從 pos 往四個方向、距離 lo~hi 的格子 (遇障礙物即停止)"""
        tiles = []
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for dist in range(1, hi + 1):
                p = (pos[0] + dx * dist, pos[1] + dy * dist)
                if not self.in_bounds(p) or p in self.obstacles:
                    break
                if dist >= lo:
                    tiles.append(p)
        return tiles

    def attack_tiles(self, unit, pos=None):
        """武器射程內的格子 (畫面用來標示範圍)；Boss 武器是範圍攻擊，可穿越障礙物"""
        if not unit.weapon:
            return []
        lo, hi = self.range_of(unit)
        pos = pos or unit.pos
        if unit.weapon.data.get("pierce"):
            return [(x, y) for x in range(self.cfg.GRID) for y in range(self.cfg.GRID)
                    if 0 < manhattan((x, y), pos) <= hi and (x, y) not in self.obstacles]
        return self.line_tiles(pos, lo, hi)

    def weapon_targets(self, unit, pos=None):
        """武器射程內可以攻擊的其他玩家 (不管武器是否橫置)"""
        if not unit.weapon:
            return []
        pos = pos or unit.pos
        if unit.weapon.data.get("pierce"):
            lo, hi = self.range_of(unit)
            return [v for v in self.alive_units() if v is not unit and 0 < manhattan(v.pos, pos) <= hi]
        out = []
        for p in self.attack_tiles(unit, pos):
            v = self.unit_at(p)
            if v and v is not unit:
                out.append(v)
        return out

    def line_clear(self, a, b):
        """兩格之間的直線是否沒有障礙物 (法術的視線檢查)"""
        n = max(abs(b[0] - a[0]), abs(b[1] - a[1]))
        for i in range(1, n):
            x = a[0] + (b[0] - a[0]) * i / n
            y = a[1] + (b[1] - a[1]) * i / n
            if (int(math.floor(x + .5)), int(math.floor(y + .5))) in self.obstacles:
                return False
        return True

    # ---------- 武器能力 ----------
    def _val(self, x, u):
        """能力數值：數字，或屬性代號 (該屬性目前的數值)"""
        return u.attr(x) if isinstance(x, str) else x

    def ability_block_reason(self, u, name):
        """這個武器能力現在為什麼不能用；可以用則回傳 None"""
        w = u.weapon
        if w is None:
            return "沒有裝備武器"
        if name in ("block", "holy") or name not in w.data["abilities"]:
            return "這把武器沒有這個能力"
        if "paralysis" in u.status:
            return "麻痺中，無法行動"
        if w.tapped:
            return "武器已經橫置"
        if name in OFFENSIVE and "noattack" in u.status:
            return "目前無法攻擊"
        if name == "dash" and "root" in u.status:
            return "目前無法移動"
        spec = w.data["abilities"][name]
        if name == "charge":
            if len(w.charges) >= spec["max"]:
                return "充能已滿"
            if not u.hand:
                return "沒有手牌可以充能"
        elif name in ("cast", "special") and not w.charges:
            return "沒有充能"
        return None

    def _dash_steps(self, u, spec):
        return u.attr("agi") // spec["div"]

    def _dash_trace(self, u, spec, direction):
        """突擊的移動結果：(經過的格子, 撞到的玩家或 None)"""
        dx, dy = DIRS[direction]
        x, y = u.pos
        path, hit = [], None
        for _ in range(self._dash_steps(u, spec)):
            nx, ny = x + dx, y + dy
            if not self.in_bounds((nx, ny)) or (nx, ny) in self.obstacles:
                break
            other = self.unit_at((nx, ny))
            if other and other is not u:
                hit = other
                break
            x, y = nx, ny
            path.append((x, y))
        return path, hit

    def ability_options(self, u):
        """目前可以使用的武器能力：[{name, label, text, area, targets, cards, dirs}] (targets/cards/dirs 為 None 代表不需要選)"""
        res = []
        w = u.weapon
        if not w:
            return res
        for name, spec in w.data["abilities"].items():
            if self.ability_block_reason(u, name):
                continue
            opt = {"name": name, "label": ABILITY_NAMES[name], "text": describe_ability(name, spec),
                   "area": bool(spec.get("area")), "targets": None, "cards": None, "dirs": None}
            if name in ("attack", "cast", "special"):
                targets = self.weapon_targets(u)
                if spec.get("self_ok"):
                    targets = targets + [u]
                if not targets:
                    continue
                opt["targets"] = [self.seat_of(t) for t in targets]
            elif name == "charge":
                opt["cards"] = list(range(len(u.hand)))
            elif name == "dash":
                if self._dash_steps(u, spec) < 1:
                    continue
                dirs = [d for d in DIRS if self._dash_trace(u, spec, d)[0] or self._dash_trace(u, spec, d)[1]]
                if not dirs:
                    continue
                opt["dirs"] = dirs
            res.append(opt)
        return res

    def _strike(self, attacker, target, amount, delay=0.0):
        """武器造成的傷害：先自動格檔 (有未橫置的格檔武器就橫置並減傷)，再結算免疫與扣血"""
        w = target.weapon
        need_untapped = self.cfg.BLOCK_REQUIRES_UNTAPPED
        if w and (not need_untapped or not w.tapped) and "block" in w.data["abilities"] and target is not attacker and target.alive:
            reduce = w.data["abilities"]["block"]["reduce"]
            blocked = min(amount, reduce)
            if need_untapped:
                w.tapped = True
            amount -= blocked
            self.log(f"{target.name} 用{w.data['name']}格檔，減少 {blocked} 點傷害")
            self.emit("blocked", seat=self.seat_of(target), weapon=w.wid, reduced=blocked)
        self.damage(target, amount, attacker, delay)

    def _knockback(self, attacker, target, n):
        dx, dy = target.gx - attacker.gx, target.gy - attacker.gy
        if abs(dx) >= abs(dy):
            dx, dy = (1 if dx > 0 else -1), 0
        else:
            dx, dy = 0, (1 if dy > 0 else -1)
        path = []
        x, y = target.pos
        for _ in range(n):
            nxt = (x + dx, y + dy)
            if not self.in_bounds(nxt) or nxt in self.obstacles or self.unit_at(nxt):
                break
            x, y = nxt
            path.append(nxt)
        if path:
            target.move_along(path)
            self.emit("knockback", seat=self.seat_of(target), to=list(path[-1]))
            self.log(f"{target.name} 被擊退")

    def _perm_change(self, t, attr, delta):
        t.base[attr] = max(1, t.base[attr] + delta)
        self.emit("attr_changed", seat=self.seat_of(t), attr=attr, value=t.base[attr], permanent=True)
        self.log(f"{t.name} 的{ATTR_NAME[attr]}永久{'減少' if delta < 0 else '增加'}，變為 {t.base[attr]}")

    def do_ability(self, u, name, target=None, card=None, direction=None):
        """使用武器能力 (呼叫前要先確認合法：apply_action 會檢查)。使用時橫置武器"""
        w = u.weapon
        spec = w.data["abilities"][name]
        w.tapped = True
        self.acted = True
        seat = self.seat_of(u)
        if name == "charge":
            u.hand.remove(card)
            w.charges.append(card)
            self.log(f"{u.name} 為{w.data['name']}充能 ({len(w.charges)}/{spec['max']})")
            self.emit("ability", seat=seat, name=name, weapon=w.wid, charges=len(w.charges), sid=card.sid,
                      private_to=seat, hidden=["sid"])
            return
        if name == "dash":
            path, hit = self._dash_trace(u, spec, direction)
            if path:
                u.move_along(path)
            self.log(f"{u.name} 突擊" + (f"，撞到 {hit.name}" if hit else ""))
            self.emit("ability", seat=seat, name=name, weapon=w.wid, path=[list(p) for p in path],
                      hit=self.seat_of(hit) if hit else None)
            if hit:
                self._strike(u, hit, spec["dmg"], self.sink.ability(u, name, hit, w.wid))
            self.check_game_over()
            return
        if name in ("cast", "special"):                  # 消耗 1 張充能牌
            self.discard.append(w.charges.pop(0))
        targets = self.weapon_targets(u) if spec.get("area") else [target]
        self.log(f"{u.name} 使用{w.data['name']}的{ABILITY_NAMES[name]}" + ("" if spec.get("area") else f" → {target.name}"))
        self.emit("ability", seat=seat, name=name, weapon=w.wid, targets=[self.seat_of(t) for t in targets], charges=len(w.charges))
        for t in targets:
            delay = self.sink.ability(u, name, t, w.wid)
            if "dmg" in spec:
                self._strike(u, t, self._val(spec["dmg"], u), delay)
            if t.alive:
                for sid, turns in spec.get("status", []):
                    self.add_status(t, sid, turns, delay)
                if spec.get("perm"):
                    self._perm_change(t, *spec["perm"])
                if spec.get("draw"):
                    self.draw_cards(t, spec["draw"])
                if spec.get("knockback"):
                    self._knockback(u, t, spec["knockback"])
        if spec.get("heal_self"):
            self.heal(u, spec["heal_self"])
        if spec.get("self_dmg"):
            self.damage(u, spec["self_dmg"], None)
        for sid, turns in spec.get("status_self", []):
            self.add_status(u, sid, turns)
        self.clamp_hp()
        if not self.check_game_over():
            self._after_death()

    def _after_death(self):
        """正在行動的角色在自己的回合中倒下 (例如黃金斧特攻的反噬)：沒有結束階段可以做，直接換下一位"""
        if not self.over and not self.current.alive:
            self.log(f"{self.current.name} 在自己的回合倒下，換下一位")
            self.next_turn()

    # ---------- 法術 ----------
    def spell_blocked(self, u, card):
        if "paralysis" in u.status and card.sid != "cure":
            return "麻痺中，只能使用恢復術"
        return None

    def spell_targets(self, u, card):
        d = card.data
        if d["target"] == "self":
            return [u]
        out = []
        for v in self.alive_units():
            if d["target"] == "enemy" and v is u:
                continue
            if manhattan(v.pos, u.pos) <= d["range"] and self.line_clear(u.pos, v.pos):
                out.append(v)
        return out

    def castable_cards(self, u):
        """手牌中現在可以施放的法術卡 (有合法目標)"""
        return [c for c in u.hand if self.spell_blocked(u, c) is None and self.spell_targets(u, c)]

    def cast_spell(self, caster, card, target, attr=None, alloc=None):
        """施放法術 (呼叫前要先確認合法)；用過的牌進共用棄牌區"""
        d, sid = card.data, card.sid
        caster.hand.remove(card)
        self.discard.append(card)
        self.acted = True
        who = "" if target is caster else f" → {target.name}"
        self.log(f"{caster.name} 施放《{d['name']}》{who}")
        delay = self.sink.spell(caster, card, target)
        self.emit("spell_cast", seat=self.seat_of(caster), sid=sid, target=self.seat_of(target))
        if sid == "fly":
            caster.steps += caster.attr("spi")
            self.emit("steps_changed", seat=self.seat_of(caster), steps=caster.steps)
        elif sid == "heal":
            h = self.cfg.HEAL_AMOUNT
            amt = caster.attr("con") if h == "con" else max(1, caster.attr("con") // 2) if h == "con/2" else h
            self.heal(caster, amt, delay)
        elif sid == "bless":
            caster.base[attr] += self.cfg.BLESS_POINTS
            self.emit("attr_changed", seat=self.seat_of(caster), attr=attr, value=caster.base[attr], permanent=True)
        elif sid == "cure":
            cleared = list(target.status)
            target.status.clear()
            self.emit("status_cleared", seat=self.seat_of(target), statuses=cleared)
        elif sid == "rewind":
            for v in self.alive_units():
                for k, _ in ATTRS:
                    v.base[k] = 5
            self._return_invalid_weapons(self.alive_units())
        elif sid == "reborn":
            caster.base = dict(alloc)
            self.emit("attr_changed", seat=self.seat_of(caster), attr="*", value=dict(alloc), permanent=True)
            self._return_invalid_weapons([caster])
        elif sid == "fireball":
            self.damage(target, self.cfg.FIREBALL_DMG, caster, delay)
        self.clamp_hp()
        self.check_game_over()

    def _return_invalid_weapons(self, units):
        """不符合條件的裝備收回手上 (武器回到供應區，蓋在上面的充能牌回到手牌)"""
        for u in units:
            if u.weapon and not u.meets_weapon(u.weapon.data):
                w = u.weapon
                u.hand += w.charges
                u.weapon = None
                self.log(f"{u.name} 不符合條件，{w.data['name']} 被收回")
                self.emit("weapon_returned", seat=self.seat_of(u), wid=w.wid, charges=len(w.charges))

    # ---------- 卡牌 ----------
    def draw_cards(self, u, n):
        for _ in range(n):
            if not self.deck:
                if not self.discard:
                    return
                self.deck, self.discard = self.discard, []
                self.rng.shuffle(self.deck)
                self.log("牌庫用完，棄牌區洗回牌庫")
                self.emit("deck_reshuffled")
            card = self.deck.pop()
            u.hand.append(card)
            seat = self.seat_of(u)
            self.emit("card_drawn", seat=seat, sid=card.sid, private_to=seat, hidden=["sid"])

    # ---------- 傷害 / 治療 / 狀態 ----------
    def damage(self, target, amount, source=None, delay=0.0):
        """扣血。免疫時傷害變 0。delay=特效命中的時間 (畫面用來延後顯示血條與飄字)"""
        if amount > 0 and "immune" in target.status:
            amount = 0
            self.emit("immune_blocked", seat=self.seat_of(target))
            if STATUSES["immune"].get("consume"):                 # 免疫下一次受到的傷害：擋掉這一次就用掉了
                del target.status["immune"]
                self.emit("status_removed", seat=self.seat_of(target), status="immune")
        target.hp = max(0, target.hp - amount)
        killed = target.hp == 0 and target.alive
        if killed:
            target.alive = False
        self.sink.damage(target, amount, delay, killed)
        self.emit("damage", seat=self.seat_of(target), amount=amount, hp=target.hp, killed=killed,
                  source=self.seat_of(source) if source is not None else None)
        if killed:
            self.log(f"{target.name} 被擊敗了！")
            self.emit("defeated", seat=self.seat_of(target))

    def heal(self, target, amount, delay=0.0):
        h = max(0, min(amount, target.max_hp - target.hp))
        target.hp += h
        self.sink.heal(target, h, delay)
        self.emit("heal", seat=self.seat_of(target), amount=h, hp=target.hp)

    def add_status(self, target, sid, tokens, delay=0.0):
        """附加狀態。加在「正在行動的自己」身上時多給 1 個指示物 (因為這個回合結束時會先減 1，要涵蓋之後的整個回合)"""
        if STATUSES[sid].get("tick", "end") == "end" and target is self.current:
            tokens += 1
        total = target.status.get(sid, 0) + tokens
        cap = STATUSES[sid].get("max")                            # 有些狀態不疊加 (例如免疫最多 1 個)
        target.status[sid] = min(total, cap) if cap else total
        self.sink.status(target, sid, delay)
        self.emit("status_added", seat=self.seat_of(target), status=sid, tokens=tokens, total=target.status[sid])

    def clamp_hp(self):
        """生命上限下降時，讓目前生命不超過上限"""
        for u in self.units:
            if u.alive:
                u.hp = min(u.hp, u.max_hp)

    # ============================================================
    # 回合流程：祈願 → 行動 → 結束
    # ============================================================
    def start_turn(self):
        """【祈願階段】自己的「回合開始」狀態減 1、重置武器、抽 1 張牌；之後由玩家或 AI 選擇屬性/武器 (apply_prayer)"""
        u = self.current
        self.phase = PH_PRAYER
        self.acted = False
        u.steps = 0
        for sid in list(u.status):                        # 免疫這類「到自己下個回合開始」的狀態
            if STATUSES[sid].get("tick") == "start":
                u.status[sid] -= 1
                if u.status[sid] <= 0:
                    del u.status[sid]
                    self.emit("status_removed", seat=self.turn_index, status=sid)
        if u.weapon:
            u.weapon.tapped = False
        self.emit("turn_started", seat=self.turn_index)
        self.draw_cards(u, 1)
        self.log(f"── 第{self.round_no}輪 {u.name} 的回合 ──")
        self.awaiting = "prayer" if u.is_human else "ai"
        self.sink.turn_started(u)

    def held_elsewhere(self, u, wid):
        """UNIQUE_WEAPONS 規則：這把武器是否已被別人拿走"""
        return self.cfg.UNIQUE_WEAPONS and any(v is not u and v.alive and v.weapon and v.weapon.wid == wid for v in self.units)

    def wearable_after(self, u, key, wid):
        """假設把屬性 key 提升 1 點之後，能不能裝備武器 wid (含總屬性條件與唯一性)"""
        d = WEAPONS[wid]
        if d["type"] == "boss" and not self.cfg.ALLOW_BOSS_WEAPONS:
            return False                                  # Boss 武器保留在資料表，但目前不開放選擇

        def pv(a):
            return max(1, u.raw(a) + (1 if a == key else 0))
        if any(pv(a) < v for a, v in d["req"]):
            return False
        if sum(pv(k) for k, _ in ATTRS) <= d.get("req_total", -1):
            return False
        return not self.held_elsewhere(u, wid)

    def apply_prayer(self, u, attr_key, wid):
        """套用祈願結果：屬性 +1 → (可選) 換武器 → 步數 = 敏捷，進入行動階段"""
        u.base[attr_key] += 1
        self.log(f"{u.name} 的{ATTR_NAME[attr_key]}提升為 {u.base[attr_key]}")
        self.emit("prayer", seat=self.seat_of(u), attr=attr_key, value=u.base[attr_key])
        if wid is not None:
            old = u.weapon
            if old:                                       # 換下舊武器：蓋在上面的充能牌進棄牌區
                self.discard += old.charges
            u.weapon = Weapon(wid)
            self.log(f"{u.name} 取得 {WEAPONS[wid]['name']}")
            self.emit("weapon_equipped", seat=self.seat_of(u), wid=wid, replaced=old.wid if old else None)
        u.steps = u.attr("agi")
        self.phase = PH_ACTION
        self.acted = False
        self.awaiting = "action"
        self.emit("phase_changed", phase=PH_ACTION, seat=self.seat_of(u), steps=u.steps)
        if "paralysis" in u.status:
            if self.castable_cards(u):                    # 手上有恢復術：留在行動階段，這回合只能施放恢復術
                self.log(f"{u.name} 麻痺中，只能使用恢復術")
            else:                                         # 沒辦法解除：這回合視為休息
                self.log(f"{u.name} 麻痺中，無法行動，視為休息")
                self.do_rest(u)
                self.end_phase()

    def end_phase(self):
        """【結束階段】① 檢查武器使用條件 ② 手牌上限 ③ 聖光 ④ 狀態結算 ⑤ 清空步數"""
        u = self.current
        self.phase = PH_END
        self.emit("phase_changed", phase=PH_END, seat=self.turn_index)
        self.validate_weapon(u)
        if len(u.hand) > u.hand_limit:
            if u.is_human:
                self.awaiting = "discard"                 # 等玩家用 discard_card() 選牌棄置
                self.emit("discard_required", seat=self.turn_index, count=len(u.hand) - u.hand_limit)
                self.sink.need_discard(u)
                return
            self.ai_discard(u)
        self.finish_end_phase()

    def discard_card(self, u, card):
        """結束階段手牌超過上限時，棄置一張；傳回還需要再棄幾張 (0 代表已完成並進入下一回合)"""
        u.hand.remove(card)
        self.discard.append(card)
        self.log(f"{u.name} 棄置《{card.data['name']}》")
        self.emit("card_discarded", seat=self.seat_of(u), sid=card.sid)
        left = len(u.hand) - u.hand_limit
        if left > 0:
            return left
        self.finish_end_phase()
        return 0

    def finish_end_phase(self):
        u = self.current
        w = u.weapon
        if w and u.alive and "holy" in w.data["abilities"]:           # 聖光：不用橫置
            self.heal(u, w.data["abilities"]["holy"]["heal"])
        self.settle_status(u)
        u.steps = 0
        if self.check_game_over():
            return
        self.next_turn()

    def validate_weapon(self, u):
        """結束階段：不符合使用條件的武器要棄置 (蓋在上面的充能牌一起進棄牌區)"""
        w = u.weapon
        if w and not u.meets_weapon(w.data):
            self.log(f"{u.name} 不符合使用條件，{w.data['name']} 被棄置")
            self.discard += w.charges
            self.emit("weapon_discarded", seat=self.seat_of(u), wid=w.wid, reason="requirement")
            u.weapon = None
        self.clamp_hp()

    # 手牌太多時電腦先丟哪些牌 (越前面越優先丟)
    DISCARD_ORDER = ["rewind", "reborn", "fly", "cure", "fireball", "bless", "heal"]

    def ai_discard(self, u):
        while len(u.hand) > u.hand_limit:
            worst = min(self.DISCARD_ORDER.index(c.sid) for c in u.hand)
            c = self.rng.choice([c for c in u.hand if self.DISCARD_ORDER.index(c.sid) == worst])
            u.hand.remove(c)
            self.discard.append(c)
            self.log(f"{u.name} 棄置一張手牌")
            self.emit("card_discarded", seat=self.seat_of(u), sid=c.sid)

    def settle_status(self, u):
        """每種狀態：先結算效果 (中毒/灼燒扣血)，再移除 1 個指示物 (「回合開始」類的狀態不在這裡減)"""
        for sid in list(u.status):
            if sid == "poison":
                self.sink.poison_burst(u)
                self.damage(u, self.cfg.POISON_DMG, delay=.35)
                self.log(f"{u.name} 因中毒損失 {self.cfg.POISON_DMG} HP")
                self.emit("status_tick", seat=self.seat_of(u), status="poison", damage=self.cfg.POISON_DMG)
            elif sid == "burn":
                self.sink.burn_burst(u)
                self.damage(u, self.cfg.BURN_DMG, delay=.35)
                self.log(f"{u.name} 因灼燒損失 {self.cfg.BURN_DMG} HP")
                self.emit("status_tick", seat=self.seat_of(u), status="burn", damage=self.cfg.BURN_DMG)
            if STATUSES[sid].get("tick", "end") != "end":
                continue
            u.status[sid] -= 1
            if u.status[sid] <= 0:
                del u.status[sid]
                self.log(f"{u.name} 的{STATUSES[sid]['name']}解除")
                self.emit("status_removed", seat=self.seat_of(u), status=sid)
        self.clamp_hp()

    def next_turn(self):
        old = self.turn_index
        for _ in range(len(self.units)):
            self.turn_index = (self.turn_index + 1) % len(self.units)
            if self.current.alive:
                break
        if self.turn_index <= old:
            self.round_no += 1
        self.start_turn()

    def check_game_over(self):
        """真人玩家全部倒下 -> 失敗 (defeated)；場上只剩一人 -> 勝利 (won)；全部同時倒下 -> 平手 (draw)。沒有真人時只看最後一人"""
        if self.over:
            return True
        humans = [u for u in self.units if u.is_human]
        alive = self.alive_units()
        if humans and not any(u.alive for u in humans):
            self.over_reason = "defeated"
        elif len(alive) <= 1:
            self.over_reason = "won" if alive else "draw"      # 同時全部倒下 (例如黃金斧特攻同歸於盡) = 平手
        else:
            return False
        self.over = True
        self.winner = alive[0] if len(alive) == 1 else None
        self.awaiting = "over"
        self.emit("game_over", reason=self.over_reason, winner=self.seat_of(self.winner) if self.winner else None)
        self.sink.game_over()
        return True

    # ---------- 基本行動 ----------
    def can_act(self, unit):
        """行動階段是否還有事可做 (沒做過任何事時至少能休息)"""
        if "paralysis" in unit.status:                      # 麻痺：只剩恢復術可以用 (castable_cards 已經排除其他法術)
            return bool(self.castable_cards(unit))
        if not self.acted:
            return True
        return bool((unit.steps > 0 and self.compute_reachable(unit, unit.steps))
                    or self.ability_options(unit) or self.castable_cards(unit))

    def do_move(self, u, dest, cost):
        u.steps -= cost
        path = self.find_path(u, dest)
        if path:
            u.move_along(path)
        else:
            u.move_to(*dest)
        self.acted = True
        self.log(f"{u.name} 移動 {cost} 步 (剩 {u.steps} 步)")
        self.emit("moved", seat=self.seat_of(u), path=[list(p) for p in path] if path else [list(dest)], cost=cost, steps_left=u.steps)

    def end_action(self, u):
        """結束行動階段：這個回合什麼都沒做，結束就是休息 (回復 REST_MULT × 體質)；做過事就單純結束"""
        if not self.acted:
            self.do_rest(u)
        self.end_phase()

    def do_rest(self, u):
        h = max(0, min(self.cfg.REST_MULT * u.attr("con"), u.max_hp - u.hp))
        u.hp += h
        self.acted = True
        self.sink.rest(u, h)
        self.log(f"{u.name} 休息，回復 {h} HP")
        self.emit("rested", seat=self.seat_of(u), amount=h, hp=u.hp)

    # ============================================================
    # 對外介面：給網路伺服器 / 任何前端使用
    # ============================================================
    def _unit_arg(self, v):
        """動作裡的座位編號 -> 存活的角色；不合法回傳 None"""
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v < len(self.units):
            return None
        return self.units[v] if self.units[v].alive else None

    @staticmethod
    def _int(v):
        return isinstance(v, int) and not isinstance(v, bool)

    def apply_action(self, seat, action, force=False):
        """驗證並執行一個玩家動作。
        回傳 {"ok": True, "events": [...新事件...]} 或 {"ok": False, "error": "原因"}。
        不合法的輸入 (不是你的回合、階段不對、目標不合法、格式亂填…) 一律只回傳錯誤，不會改變遊戲狀態。
        動作格式：
          {"type": "prayer", "attr": "str", "weapon": 武器代號或 None}      祈願：屬性 +1，並可選任何一把裝得起的武器
          {"type": "move", "to": [x, y]}
          {"type": "ability", "name": "attack|charge|cast|special|dash", "target": 座位, "card": 手牌編號, "dir": "up|down|left|right"}
              (attack 的 target、charge 的 card、dash 的 dir 需要填；範圍攻擊 (Boss 武器) 不用選目標)
          {"type": "attack", "target": 座位}                                 = 武器的「攻擊」能力
          {"type": "spell", "card": 手牌編號, "target": 座位, "attr": "str" (神恩術), "alloc": {...五項屬性} (人生重來槍)}
          {"type": "rest"}   {"type": "end"}   {"type": "discard", "card": 手牌編號}
        """
        def err(msg):
            return {"ok": False, "error": msg}
        if self.over:
            return err("遊戲已結束")
        if not self._int(seat) or not 0 <= seat < len(self.units):
            return err("座位不存在")
        if not isinstance(action, dict) or not isinstance(action.get("type"), str):
            return err("動作格式錯誤")
        u = self.units[seat]
        if not u.alive:
            return err("你已經倒下")
        if not (u.is_human or force):
            return err("這個座位由電腦控制")
        if seat != self.turn_index:
            return err("還沒輪到你")
        kind = action["type"]
        if kind not in self.ACTIONS:
            return err(f"未知的動作 {kind}")
        before = self._seq
        msg = getattr(self, "_act_" + kind)(u, action)
        if msg:
            return err(msg)
        self.action_log.append({"seat": seat, "action": json_safe(action)})
        if self.awaiting == "action" and not self.over and self.current is u and kind in ("move", "attack", "ability", "spell") \
                and not self.can_act(u):
            self.log(f"{u.name} 已無可執行的動作")           # 行動階段已無事可做 -> 自動進入結束階段
            self.end_phase()
        return {"ok": True, "events": self.events_since(before)}

    # --- 各動作的驗證 (通過才會真的改變狀態；回傳錯誤訊息或 None) ---
    def _act_prayer(self, u, a):
        if self.awaiting not in ("prayer", "ai"):
            return "現在不是祈願階段"
        key, wid = a.get("attr"), a.get("weapon")
        if key not in {k for k, _ in ATTRS}:
            return "請選擇要提升的屬性"
        if wid is not None:
            if not isinstance(wid, str) or wid not in WEAPONS:
                return "沒有這把武器"
            if not self.wearable_after(u, key, wid):
                return "屬性不足 (或已被別人持有)，無法裝備這把武器"
        self.apply_prayer(u, key, wid)

    def _act_move(self, u, a):
        if self.awaiting != "action":
            return "現在不是行動階段"
        to = a.get("to")
        if not (isinstance(to, (list, tuple)) and len(to) == 2 and all(self._int(c) for c in to)):
            return "目標格式錯誤"
        to = (to[0], to[1])
        reach = self.compute_reachable(u, u.steps)
        if to not in reach:
            return "無法移動到那一格"
        self.do_move(u, to, reach[to])

    def _act_attack(self, u, a):
        return self._act_ability(u, {"name": "attack", "target": a.get("target")})

    def _act_ability(self, u, a):
        if self.awaiting != "action":
            return "現在不是行動階段"
        name = a.get("name")
        if not isinstance(name, str):
            return "請指定武器能力"
        opts = {o["name"]: o for o in self.ability_options(u)}
        if name not in opts:
            return self.ability_block_reason(u, name) or "目前無法使用這個能力 (沒有目標或路線)"
        o = opts[name]
        target = card = direction = None
        if o["targets"] is not None and not o["area"]:
            target = self._unit_arg(a.get("target"))
            if target is None or self.seat_of(target) not in o["targets"]:
                return "目標不合法"
        if o["cards"] is not None:
            i = a.get("card")
            if not self._int(i) or not 0 <= i < len(u.hand):
                return "請選擇要充能的手牌"
            card = u.hand[i]
        if o["dirs"] is not None:
            direction = a.get("dir")
            if direction not in o["dirs"]:
                return "這個方向不能突擊"
        self.do_ability(u, name, target, card, direction)

    def _act_spell(self, u, a):
        if self.awaiting != "action":
            return "現在不是行動階段"
        i = a.get("card")
        if not self._int(i) or not 0 <= i < len(u.hand):
            return "沒有這張手牌"
        card = u.hand[i]
        if card not in self.castable_cards(u):
            return "這張法術現在不能施放"
        d = card.data
        t = u if d["target"] == "self" else self._unit_arg(a.get("target"))
        if t is None or t not in self.spell_targets(u, card):
            return "法術目標不合法"
        attr = alloc = None
        if d["needs"] == "attr":
            attr = a.get("attr")
            if attr not in {k for k, _ in ATTRS}:
                return "請選擇要提升的屬性"
        elif d["needs"] == "alloc":
            alloc = a.get("alloc")
            keys = {k for k, _ in ATTRS}
            if not isinstance(alloc, dict) or set(alloc) != keys or not all(self._int(v) and v >= 1 for v in alloc.values()):
                return "請重新分配五項屬性 (每項至少 1)"
            if sum(alloc.values()) != sum(u.base.values()):
                return f"屬性總和必須維持 {sum(u.base.values())} 點"
        self.cast_spell(u, card, t, attr=attr, alloc=alloc)

    def _act_rest(self, u, a):
        if self.awaiting != "action":
            return "現在不是行動階段"
        if self.acted:
            return "已經做過其他動作，不能休息"
        self.do_rest(u)
        self.end_phase()                                  # 休息之後行動階段結束

    def _act_end(self, u, a):
        if self.awaiting != "action":
            return "現在不是行動階段"
        self.end_action(u)                                # 還沒做任何事 = 休息；做過事 = 單純結束

    def _act_discard(self, u, a):
        if self.awaiting != "discard":
            return "現在不需要棄牌"
        i = a.get("card")
        if not self._int(i) or not 0 <= i < len(u.hand):
            return "沒有這張手牌"
        self.discard_card(u, u.hand[i])

    def legal_actions(self, seat):
        """該座位現在可以做哪些事 (給前端畫選項與可點的格子；apply_action 用同一份判斷驗證)"""
        res = {"seat": seat, "awaiting": self.awaiting, "your_turn": False}
        if self.over or not self._int(seat) or not 0 <= seat < len(self.units):
            return res
        u = self.units[seat]
        if seat != self.turn_index or not u.alive or not u.is_human:
            return res
        res["your_turn"] = True
        if self.awaiting == "prayer":
            res["prayer"] = {
                "attrs": [{"key": k, "label": n, "now": u.attr(k), "after": max(1, u.raw(k) + 1)} for k, n in ATTRS],
                "types": [{"type": t, "name": tn,
                           "weapons": [{"wid": wid, "wearable_with": {k: self.wearable_after(u, k, wid) for k, _ in ATTRS}}
                                       for wid in weapons_of_type(t)]} for t, tn in WEAPON_TYPES.items()
                          if t != "boss" or self.cfg.ALLOW_BOSS_WEAPONS]}
        elif self.awaiting == "action":
            reach = self.compute_reachable(u, u.steps) if u.steps > 0 else {}
            abil = self.ability_options(u)
            atk = next((o for o in abil if o["name"] == "attack"), None)
            res["action"] = {
                "steps": u.steps,
                "move": [{"to": list(p), "cost": c} for p, c in sorted(reach.items())],
                "abilities": abil,
                "attack": atk["targets"] if atk and atk["targets"] else [],
                "attack_tiles": [list(p) for p in self.attack_tiles(u)],
                "spell": [{"card": i, "sid": c.sid, "needs": c.data["needs"], "targets": [self.seat_of(t) for t in self.spell_targets(u, c)]}
                          for i, c in enumerate(u.hand) if c in self.castable_cards(u)],
                "rest": not self.acted, "rest_heal": max(0, min(self.cfg.REST_MULT * u.attr("con"), u.max_hp - u.hp)), "end": True}
        elif self.awaiting == "discard":
            res["discard"] = {"count": len(u.hand) - u.hand_limit, "cards": list(range(len(u.hand)))}
        return res

    def snapshot(self, seat=None):
        """可轉成 JSON 的目前狀態，只包含 seat 這位玩家看得到的資訊 (seat=None 代表旁觀者)：
        自己的手牌與蓋在武器上的充能牌看得到、別人的只有張數；牌庫順序一律隱藏；棄牌區 (面朝上) 公開"""
        units = []
        for i, u in enumerate(self.units):
            w = u.weapon
            units.append({
                "seat": i, "name": u.name, "kind": u.kind, "color": list(u.color), "human": u.is_human, "alive": u.alive,
                "pos": [u.gx, u.gy], "hp": u.hp, "max_hp": u.max_hp, "base": dict(u.base),
                "attrs": {k: u.attr(k) for k, _ in ATTRS}, "total_attrs": u.total_attrs(),
                "weapon": ({"wid": w.wid, "tapped": w.tapped, "charge_count": len(w.charges),
                            "charges": [c.sid for c in w.charges] if seat == i else None} if w else None),
                "status": dict(u.status), "steps": u.steps,
                "hand": [c.sid for c in u.hand] if seat == i else None, "hand_count": len(u.hand), "hand_limit": u.hand_limit})
        return {"v": 2, "you": seat, "round": self.round_no, "turn": self.turn_index, "phase": self.phase,
                "awaiting": self.awaiting, "over": self.over, "over_reason": self.over_reason,
                "winner": self.seat_of(self.winner) if self.winner else None,
                "obstacles": sorted([list(p) for p in self.obstacles]), "units": units,
                "deck_count": len(self.deck), "discard": [c.sid for c in self.discard],
                "logs": list(self.logs), "seq": self._seq}

    # --- 電腦接手 / 逾時 / 斷線 ---
    def step_ai(self):
        """輪到電腦時，打完它目前這個回合 (從目前的階段接著做)；回傳新事件。輪到真人時什麼都不做"""
        if self.over or self.current.is_human:
            return []
        before = self._seq
        self.action_log.append({"seat": self.turn_index, "action": {"type": "ai_turn"}})
        self.ai_play_turn(self.current)
        return self.events_since(before)

    def timeout_progress(self):
        """回合計時到了：替目前的玩家做最少的事讓遊戲繼續 (祈願 → 電腦式選擇後直接結束；行動 → 直接結束；棄牌 → 自動棄)"""
        if self.over:
            return []
        u, before = self.current, self._seq
        self.action_log.append({"seat": self.turn_index, "action": {"type": "timeout"}})
        if self.awaiting in ("prayer", "ai"):
            self.ai_prayer(u)
            if self.current is u and self.awaiting == "action" and not self.over:
                self.end_action(u)
        elif self.awaiting == "action":
            self.end_action(u)
        if self.current is u and self.awaiting == "discard" and not self.over:
            self.ai_discard(u)
            self.finish_end_phase()
        return self.events_since(before)

    def set_controller(self, seat, human):
        """把座位交給真人 (True) 或電腦 (False)：玩家斷線時改交電腦，回來再交還。之後呼叫 step_ai() 讓電腦從目前階段接手"""
        u = self.units[seat]
        u.is_human = bool(human)
        self.action_log.append({"seat": seat, "action": {"type": "controller", "human": bool(human)}})
        self.emit("controller_changed", seat=seat, human=bool(human))
        if seat == self.turn_index and self.awaiting in ("prayer", "ai"):
            self.awaiting = "prayer" if human else "ai"
        self.check_game_over()

    # --- 存檔 / 讀檔 / 重播 ---
    def save(self):
        """完整存檔 (可 JSON 序列化，含亂數狀態)：伺服器重啟後可用 Engine.load() 繼續同一局"""
        st = self.rng.getstate()
        units = [{"name": u.name, "color": list(u.color), "kind": u.kind, "pos": [u.gx, u.gy], "human": u.is_human,
                  "alive": u.alive, "base": dict(u.base), "hp": u.hp, "steps": u.steps,
                  "weapon": ({"wid": u.weapon.wid, "tapped": u.weapon.tapped, "charges": [c.sid for c in u.weapon.charges]}
                             if u.weapon else None),
                  "status": dict(u.status), "hand": [c.sid for c in u.hand]} for u in self.units]
        return {"v": 2, "seed": self.seed, "rng": [st[0], list(st[1]), st[2]], "setup": self.setup_record,
                "units": units, "obstacles": sorted([list(p) for p in self.obstacles]),
                "deck": [c.sid for c in self.deck], "discard": [c.sid for c in self.discard],
                "turn_index": self.turn_index, "round_no": self.round_no, "phase": self.phase, "acted": self.acted,
                "ai_moved": self.ai_moved, "awaiting": self.awaiting, "over": self.over, "over_reason": self.over_reason,
                "winner": self.seat_of(self.winner) if self.winner else None, "logs": list(self.logs), "seq": self._seq,
                "events": self.events[-500:], "action_log": self.action_log}

    @classmethod
    def load(cls, data, cfg=Rules, unit_cls=Unit, sink=None, rng=None):
        """從 save() 的內容還原；還原後的下一步與從沒中斷過的遊戲完全相同"""
        eng = cls(cfg=cfg, rng=rng if rng is not None else random.Random(), unit_cls=unit_cls, sink=sink, seed=data.get("seed"))
        st = data["rng"]
        eng.rng.setstate((st[0], tuple(st[1]), st[2]))
        eng.units = []
        for d in data["units"]:
            u = unit_cls(d["name"], tuple(d["color"]), d["pos"][0], d["pos"][1], is_human=d["human"], kind=d["kind"])
            u.cfg = cfg
            u.alive, u.base, u.hp, u.steps = d["alive"], dict(d["base"]), d["hp"], d["steps"]
            u.weapon = None
            if d["weapon"]:
                u.weapon = Weapon(d["weapon"]["wid"])
                u.weapon.tapped = d["weapon"]["tapped"]
                u.weapon.charges = [Card(s) for s in d["weapon"]["charges"]]
            u.status = dict(d["status"])
            u.hand = [Card(s) for s in d["hand"]]
            eng.units.append(u)
        eng.obstacles.clear()
        eng.obstacles.update(tuple(p) for p in data["obstacles"])
        eng.deck, eng.discard = [Card(s) for s in data["deck"]], [Card(s) for s in data["discard"]]
        eng.turn_index, eng.round_no, eng.phase = data["turn_index"], data["round_no"], data["phase"]
        eng.acted, eng.ai_moved, eng.awaiting = data["acted"], data["ai_moved"], data["awaiting"]
        eng.over, eng.over_reason = data["over"], data["over_reason"]
        eng.winner = eng.units[data["winner"]] if data["winner"] is not None else None
        eng.logs, eng._seq, eng.events = list(data["logs"]), data["seq"], list(data["events"])
        eng.setup_record, eng.action_log = dict(data["setup"]), list(data["action_log"])
        return eng

    @classmethod
    def replay(cls, record, cfg=Rules, unit_cls=Unit):
        """用「開局設定 + 動作紀錄」重現整局：record = {"setup": eng.setup_record, "actions": eng.action_log}"""
        st = record["setup"]
        eng = cls(cfg=cfg, unit_cls=unit_cls, seed=st["seed"])
        eng.new_game(kinds=st.get("kinds"), humans=tuple(st["humans"]), players=st.get("players", 4))
        eng.finish_setup({int(k): v for k, v in st.get("alloc", {}).items()})
        for item in record["actions"]:
            kind, seat = item["action"]["type"], item["seat"]
            if kind == "ai_turn":
                eng.step_ai()
            elif kind == "timeout":
                eng.timeout_progress()
            elif kind == "controller":
                eng.set_controller(seat, item["action"]["human"])
            else:
                r = eng.apply_action(seat, item["action"])
                if not r["ok"]:
                    raise RuntimeError(f"重播失敗：{r['error']}")
        return eng

    # ============================================================
    # 電腦 AI
    # ============================================================
    NEGATIVE = ("poison", "burn", "slow", "weaken", "paralysis", "noattack", "root")

    def ai_weapon_value(self, wid, pv):
        """粗略估計一把武器對某組屬性 (pv: 屬性代號 -> 數值) 的價值：傷害、特殊能力、射程"""
        d = WEAPONS[wid]
        ab = d["abilities"]

        def val(x):
            return pv(x) if isinstance(x, str) else x
        v = 0.0
        a = ab.get("attack")
        if a:
            n = val(a.get("dmg", 0)) * (1.8 if a.get("area") else 1.0)
            v += n + a.get("heal_self", 0) * 0.5 + (2 if a.get("status_self") else 0) + (1 if a.get("status") else 0)
        s = ab.get("special") or ab.get("cast")
        if s:
            v += 0.45 * (val(s.get("dmg", 0)) + (2 if s.get("status") else 0) + (2 if s.get("perm") else 0)) + (1.0 if s.get("draw") else 0)
        if "block" in ab:
            v += ab["block"]["reduce"] * 0.8
        if "holy" in ab:
            v += ab["holy"]["heal"] * 1.2
        if "dash" in ab:
            v += ab["dash"]["dmg"] * 0.25
        hi = d["range"][1]
        return v + 0.25 * min(pv(hi) if isinstance(hi, str) else hi, 5)

    def ai_choose_prayer(self, u):
        """挑「屬性 +1 之後」價值最高的 (屬性, 武器)；沒有更好的就只提升屬性、保留原武器"""
        cands = []
        for k, _ in ATTRS:
            def pv(a, k=k):
                return max(1, u.raw(a) + (1 if a == k else 0))
            keep = 0.0
            if u.weapon and u.weapon.data["req"] is not None and self._meets_pv(u.weapon.data, pv):
                keep = self.ai_weapon_value(u.weapon.wid, pv)
            bias = 0.15 if (u.weapon and k in [a for a, _ in u.weapon.data["req"]]) else 0.0
            bias += 0.1 if k == "agi" else 0.05 if k == "spi" else 0.0          # 血量固定後體質不再加血；敏捷 = 更多步數，精神 = 手牌上限
            cands.append((keep + bias, k, None))
            for wid in WEAPONS:
                if (u.weapon and wid == u.weapon.wid) or not self.wearable_after(u, k, wid):
                    continue
                swap = 0.4 * len(u.weapon.charges) if u.weapon else 0.0
                wb = 0.15 if k in [a for a, _ in WEAPONS[wid]["req"]] else 0.0
                cands.append((self.ai_weapon_value(wid, pv) - swap + bias + wb + 0.001, k, wid))
        top = max(c[0] for c in cands)
        _, k, wid = self.rng.choice([c for c in cands if c[0] >= top - 1e-9])
        return k, wid

    @staticmethod
    def _meets_pv(d, pv):
        return all(pv(a) >= v for a, v in d["req"]) and sum(pv(k) for k, _ in ATTRS) > d.get("req_total", -1)

    def ai_prayer(self, u):
        """電腦的祈願階段：選屬性、選武器、套用"""
        k, wid = self.ai_choose_prayer(u)
        self.apply_prayer(u, k, wid)

    def _walk_dist(self, src):
        """從 src 出發、繞過障礙物的走路距離 (規劃用，角色不算阻擋)：{格子: 步數}"""
        dist = {src: 0}
        q = deque([src])
        while q:
            cx, cy = q.popleft()
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                n = (cx + dx, cy + dy)
                if self.in_bounds(n) and n not in dist and n not in self.obstacles:
                    dist[n] = dist[(cx, cy)] + 1
                    q.append(n)
        return dist

    def ai_move_choice(self, u):
        """挑一個能攻擊到敵人、或走路距離離敵人最理想的格子 (會繞過障礙物，不會被一格牆擋住就停下)；回傳 (格子, 步數)"""
        foes = [e for e in self.alive_units() if e is not u]
        if not foes:
            return None
        reach = self.compute_reachable(u, u.steps)
        dmaps = [self._walk_dist(f.pos) for f in foes]
        pref = 3
        if u.weapon:
            lo, hi = self.range_of(u)
            pref = max(lo, min(hi, 4))

        def score(pos):
            s = 100 if self.weapon_targets(u, pos) else 0
            dmin = min(dm.get(pos, 99) for dm in dmaps)
            return s - abs(dmin - pref)

        best, best_s = [], score(u.pos)
        for pos in reach:
            sc = score(pos)
            if sc > best_s:
                best, best_s = [pos], sc
            elif sc == best_s and best:
                best.append(pos)
        if not best:
            return None
        p = self.rng.choice(best)
        return (p, reach[p])

    def ai_pick_action(self, u):
        """優先順序：法術 > 武器能力 (特攻/施放 > 攻擊 > 突擊 > 充能) > 移動(一次) > 休息；沒事可做回傳 None
        回傳 ("spell", 卡, 目標, 選項) / ("ability", 名稱, 參數) / ("move", (格子, 步數)) / ("rest",)"""
        enemies = [t for t in self.weapon_targets(u)]
        negative = [s for s in u.status if s in self.NEGATIVE]
        fire = None
        for c in self.castable_cards(u):
            sid = c.sid
            if sid == "heal" and u.hp <= u.max_hp * 0.6:
                return ("spell", c, u, {})
            if sid == "cure" and negative:
                return ("spell", c, u, {})
            if sid == "bless":
                return ("spell", c, u, {"attr": self.ai_bless_attr(u)})
            if sid == "fly" and not enemies and u.steps > 0:
                foes = [e for e in self.alive_units() if e is not u]
                if foes and min(manhattan(u.pos, f.pos) for f in foes) > u.steps + 1:
                    return ("spell", c, u, {})
            if sid == "fireball" and fire is None:
                ts = self.spell_targets(u, c)
                if ts:
                    fire = ("spell", c, self._ai_target(u, ts, self.cfg.FIREBALL_DMG), {})
        if fire:
            return fire
        opts = {o["name"]: o for o in self.ability_options(u)}
        w = u.weapon
        for name in ("special", "cast"):
            if name in opts:
                spec = w.data["abilities"][name]
                if spec.get("draw"):
                    if len(u.hand) + spec["draw"] <= u.hand_limit + 1:
                        return ("ability", name, {"target": u})
                    continue
                ts = [self.units[s] for s in opts[name]["targets"] if self.units[s] is not u]
                if ts:
                    return ("ability", name, {"target": self._ai_target(u, ts, self._val(spec.get("dmg", 0), u))})
        if "attack" in opts:
            if opts["attack"]["area"]:
                return ("ability", "attack", {})
            return ("ability", "attack", {"target": self._ai_target(u, [self.units[s] for s in opts["attack"]["targets"]],
                                                                     self._val(w.data["abilities"]["attack"].get("dmg", 0), u))})
        if "dash" in opts:
            for d in opts["dash"]["dirs"]:
                if self._dash_trace(u, w.data["abilities"]["dash"], d)[1] is not None:
                    return ("ability", "dash", {"dir": d})
        if "charge" in opts and ("special" in w.data["abilities"] or "cast" in w.data["abilities"]) and not enemies:
            i = min(range(len(u.hand)), key=lambda j: self.DISCARD_ORDER.index(u.hand[j].sid))
            return ("ability", "charge", {"card": i})
        if not self.ai_moved and u.steps > 0:
            self.ai_moved = True
            dest = self.ai_move_choice(u)
            if dest:
                return ("move", dest)
        if not self.acted:
            return ("rest",)
        return None

    def _ai_target(self, u, targets, dmg=0):
        """電腦選攻擊目標。lowest_hp：打血量最低的 (耐打的人永遠不被集火)；leader：能打死的先打，否則集火血量最高的人 (像真人圍攻領先者)"""
        if getattr(self.cfg, "AI_TARGET", "lowest_hp") == "leader":
            killable = [t for t in targets if t.hp <= dmg]
            return min(killable, key=lambda t: t.hp) if killable else max(targets, key=lambda t: t.hp)
        return min(targets, key=lambda t: t.hp)

    def ai_bless_attr(self, u):
        """神恩術：提升對目前武器 / 想要的武器最有幫助的屬性"""
        if u.weapon:
            need = [a for a, v in u.weapon.data["req"] if u.attr(a) <= v + 1]
            if need:
                return self.rng.choice(need)
            for sp in ("special", "cast", "attack"):
                dmg = u.weapon.data["abilities"].get(sp, {}).get("dmg")
                if isinstance(dmg, str):
                    return dmg
        return self.rng.choice(["con", "spi", "agi", "str", "int"])

    def ai_execute(self, u, act):
        """執行 ai_pick_action 回傳的動作"""
        if act[0] == "spell":
            self.cast_spell(u, act[1], act[2], **act[3])
        elif act[0] == "ability":
            p = act[2]
            card = u.hand[p["card"]] if "card" in p else None
            self.do_ability(u, act[1], p.get("target"), card, p.get("dir"))
        elif act[0] == "move":
            self.do_move(u, act[1][0], act[1][1])
        elif act[0] == "rest":
            self.do_rest(u)

    def ai_play_turn(self, u):
        """一口氣打完電腦的整個回合 (模擬用)。也可以在回合中途接手 (玩家斷線改交電腦)：從目前的階段 (祈願 / 行動 / 棄牌) 接著做完"""
        if self.awaiting == "discard":
            self.ai_discard(u)
            self.finish_end_phase()
            return
        if self.awaiting in ("prayer", "ai"):
            self.ai_prayer(u)
            if self.over or self.current is not u or self.awaiting != "action":
                return                                    # 麻痺等情況：祈願後行動階段已被直接結束
        self.ai_moved = False
        for _ in range(30):
            if self.over or not u.alive:
                return
            act = self.ai_pick_action(u)
            if act is None:
                break
            self.ai_execute(u, act)
            if self.over or self.current is not u:
                return
            if act[0] == "rest":
                break
        if not self.over and u.alive:
            self.end_phase()

    def run_ai_game(self, max_rounds=200):
        """所有電腦玩家的對戰：一直打到分出勝負 (或超過 max_rounds)；回傳是否正常結束"""
        while not self.over and self.round_no <= max_rounds:
            u = self.current
            if u.is_human:
                raise RuntimeError("run_ai_game 只適用於沒有真人玩家的對戰 (new_game(humans=()))")
            self.ai_play_turn(u)
        return self.over


def json_safe(x):
    """把動作字典轉成可 JSON 的樣子 (tuple -> list)"""
    if isinstance(x, dict):
        return {k: json_safe(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [json_safe(v) for v in x]
    return x


def rules_json(cfg=Rules):
    """把規則資料表轉成可 JSON 序列化的字典 (前端直接讀，不用在兩邊各寫一份)"""
    import json
    weapons = {}
    for wid, d in WEAPONS.items():
        w = json.loads(json.dumps({k: v for k, v in d.items()}))
        w["req"] = [[a, v] for a, v in d["req"]]
        w["special"] = is_special(d)
        w["range_text"], w["req_text"] = range_text(d), req_text(d)
        w["ability_text"] = {n: describe_ability(n, s) for n, s in d["abilities"].items()}
        w["tap_abilities"] = [n for n in d["abilities"] if n != "holy"]
        weapons[wid] = w
    spells = {sid: {k: (list(v) if k == "color" else v) for k, v in d.items() if k != "effect"} for sid, d in SPELLS.items()}
    spells["fireball"]["desc"] = f"對目標玩家造成 {cfg.FIREBALL_DMG} 點傷害。"
    spells["bless"]["desc"] = f"提升自己單項屬性 {cfg.BLESS_POINTS} 點 (永久)。"
    spells["heal"]["desc"] = ("自己回復同等於 [體質] 的生命點數 (不超過生命上限)。" if cfg.HEAL_AMOUNT == "con"
                              else "自己回復 [體質] 一半 (至少 1) 的生命點數 (不超過生命上限)。" if cfg.HEAL_AMOUNT == "con/2"
                              else f"自己回復 {cfg.HEAL_AMOUNT} 點生命 (不超過生命上限)。")                   # 說明文字跟著規則數值走
    statuses = {sid: {**d, "color": list(d["color"])} for sid, d in STATUSES.items()}
    consts = {k: getattr(cfg, k) for k in ("GRID", "OBSTACLE_COUNT", "OBSTACLE_MARGIN", "START_POINTS", "HP_BASE", "HP_PER_CON",
                                           "INITIAL_HAND", "POISON_DMG", "BURN_DMG", "REST_MULT", "UNIQUE_WEAPONS",
                                           "START_POINTS_BY_SEAT", "ALLOW_BOSS_WEAPONS", "FIREBALL_DMG", "HEAL_AMOUNT", "BLOCK_REQUIRES_UNTAPPED", "BLESS_POINTS")}
    consts["OBSTACLE_COUNT"] = list(consts["OBSTACLE_COUNT"])
    consts["START_POINTS_BY_SEAT"] = list(consts["START_POINTS_BY_SEAT"])
    return {"v": 2, "attrs": [{"key": k, "name": n, "short": ATTR_SHORT[k], "code": ATTR_CODE[k]} for k, n in ATTRS],
            "weapon_types": dict(WEAPON_TYPES), "ability_names": dict(ABILITY_NAMES), "weapons": weapons, "spells": spells,
            "statuses": statuses, "deck_list": dict(DECK_LIST), "constants": consts,
            "player_colors": [list(c) for c in PLAYER_COLORS], "phases": [PH_PRAYER, PH_ACTION, PH_END]}


if __name__ == "__main__":
    import json
    import sys
    if len(sys.argv) > 2 and sys.argv[1] == "--export-rules":          # python engine.py --export-rules rules.json
        with open(sys.argv[2], "w", encoding="utf-8") as f:
            json.dump(rules_json(), f, ensure_ascii=False, indent=1)
        print("已輸出規則表：", sys.argv[2])
        sys.exit(0)
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    wins, rounds, ended = [0, 0, 0, 0], [], 0
    for seed in range(n):
        e = Engine(seed=seed)
        e.new_game(humans=())
        e.finish_setup()
        ended += bool(e.run_ai_game())
        if e.winner:
            wins[e.units.index(e.winner)] += 1
        rounds.append(e.round_no)
    print(f"{n} 場電腦對戰：各座位勝場 {wins}，平均 {sum(rounds) / n:.1f} 回合，正常結束 {ended} 場")
