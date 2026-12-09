"""
server.py — 多人連線伺服器 (M2：最小版)

規則全部在 engine.py 執行 (伺服器說了算)；網頁只送出「想做的動作」，伺服器驗證後才會真的執行。

啟動 (開發)：
    pip install fastapi "uvicorn[standard]"
    uvicorn server:app --host 0.0.0.0 --port 8000
    然後用瀏覽器開 http://localhost:8000 (內建簡陋的測試頁面，可以直接玩一整局)

流程：
    1. 建立房間 (POST /api/rooms) 得到「房間碼」與自己的「憑證 token」；朋友用房間碼加入 (POST /api/rooms/<碼>/join)
    2. 大家用 WebSocket (/ws/<房間碼>?token=...) 連線；房主按開始後，沒人坐的座位由電腦補上 (固定 4 個座位)
    3. 每位真人分配 5 點屬性，之後開打；每個回合 60 秒，逾時自動推進
    4. 玩家斷線 → 電腦立刻接手 (不會卡住別人)；用同一個憑證重新連線就能拿回座位；伺服器重啟也能還原房間

可用環境變數調整：TURN_SECONDS (回合秒數，預設 60)、DISCARD_SECONDS、SETUP_SECONDS、AI_DELAY_BASE、
AI_DELAY_PER_EVENT、ROOM_IDLE_TTL、MAX_ROOMS、DATA_DIR (房間存檔位置)、ALLOWED_ORIGINS (逗號分隔，空白=不限制)

WebSocket 訊息 (JSON)：
    連線網址：/ws/<房間碼>?token=<憑證>[&since=<最後看到的事件編號>]  (斷線重連時帶 since，可補送漏掉的事件；不帶只給目前快照)
    玩家 → 伺服器： {"t":"name","name":"小明"}  {"t":"kind","kind":"bard"}  {"t":"start"} (房主)
                    {"t":"alloc","alloc":{"str":2,"agi":3}}  {"t":"act","action":{...見 Engine.apply_action...}}
                    {"t":"leave"}  {"t":"rematch"} (房主，遊戲結束後)  {"t":"ping"}
    伺服器 → 玩家： {"t":"hello",...}  {"t":"room",...}  {"t":"update","state":快照,"legal":可做的事,"events":事件,"deadline_in":秒,"room":...}
                    {"t":"error","error":"原因"}  {"t":"pong"}
"""

import asyncio
import html
import json
import os
import random
import re
import secrets
import socket
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

import engine as E

HERE = Path(__file__).resolve().parent


def _f(name, default):
    return float(os.environ.get(name, default))


TURN_SECONDS = _f("TURN_SECONDS", 60)              # 每個回合的時間
DISCARD_SECONDS = _f("DISCARD_SECONDS", 20)        # 進入棄牌時至少保留的時間
SETUP_SECONDS = _f("SETUP_SECONDS", 90)            # 分配屬性點的時間 (逾時用隨機分配)
AI_DELAY_BASE = _f("AI_DELAY_BASE", 1.0)           # 電腦回合之間的基本間隔 (讓玩家看得到動畫)
AI_DELAY_PER_EVENT = _f("AI_DELAY_PER_EVENT", 0.35)
AI_DELAY_MAX = _f("AI_DELAY_MAX", 6.0)
AI_AFTER_HUMAN = _f("AI_AFTER_HUMAN", 0.8)         # 真人動作後，電腦至少等這麼久再行動
ROOM_IDLE_TTL = _f("ROOM_IDLE_TTL", 1800)          # 房間沒有人連線超過這麼久就刪除
MAX_ROOMS = int(_f("MAX_ROOMS", 200))
TICK = _f("TICK", 0.2)
DATA_DIR = Path(os.environ.get("DATA_DIR", HERE / "data"))
ASSET_DIR = Path(os.environ.get("ASSET_DIR", HERE / "assets"))          # 圖片素材 (和 pygame 版共用：角色、地磚、武器圖示…)
ALLOWED_ORIGINS = {o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "").split(",") if o.strip()}
MAX_MSG = 4096                                     # 單則訊息大小上限
RATE_BURST, RATE_PER_SEC = 30, 15                  # 每條連線的訊息頻率限制

KINDS = {"heavy_knight": "重裝騎士", "shield_soldier": "盾兵", "old_mage": "老法師", "assassin": "刺客",
         "bard": "吟遊詩人", "nun": "修女", "viking": "維京戰士", "swordsman": "劍客", "pirate": "海盜",
         "paladin": "聖騎士", "valkyrie": "女武神", "huntress": "女獵人"}
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # 不含容易看錯的 0 O 1 I
SYS_RANDOM = random.SystemRandom()


def clean_name(name, fallback):
    name = re.sub(r"[\x00-\x1f\x7f<>&\"'`]", "", name if isinstance(name, str) else "").strip()[:16]
    return name or fallback


# ============================================================
# 房間與座位
# ============================================================
class Seat:
    def __init__(self, idx):
        self.idx = idx
        self.claimed = False                        # 有真人坐 (沒坐的位置開局時由電腦補上)
        self.token = None
        self.name = ""
        self.kind = None
        self.alloc = None                           # 開局屬性點分配
        self.ws = None
        self._tokens, self._t = float(RATE_BURST), time.monotonic()

    @property
    def connected(self):
        return self.ws is not None

    def allow_message(self):                        # 簡單的 token bucket 限流
        now = time.monotonic()
        self._tokens = min(RATE_BURST, self._tokens + (now - self._t) * RATE_PER_SEC)
        self._t = now
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        return False


class Room:
    def __init__(self, code):
        self.code = code
        self.seats = [Seat(i) for i in range(4)]
        self.host = 0
        self.phase = "lobby"                        # lobby / setup / playing / over
        self.eng = None
        self.lock = asyncio.Lock()
        self.last_active = time.monotonic()
        self.deadline = 0.0                         # 目前回合的截止時間 (monotonic)
        self.setup_deadline = 0.0
        self.ai_ready = 0.0                         # 電腦下一次可以行動的時間
        self._key = None
        self.closed = False
        self.task = None
        self.last_seq = {}                          # 座位 -> 已經送出的事件編號

    # ---------- 查詢 ----------
    def claimed(self):
        return [s for s in self.seats if s.claimed]

    def any_connected(self):
        return any(s.connected for s in self.claimed())

    def seat_by_token(self, token):
        for s in self.seats:
            if s.claimed and s.token and isinstance(token, str) and secrets.compare_digest(s.token, token):
                return s
        return None

    def info(self, viewer):
        now = time.monotonic()
        seats = []
        for s in self.seats:
            kind = s.kind
            if self.eng is not None and self.phase in ("setup", "playing", "over"):
                kind = self.eng.units[s.idx].kind
            seats.append({"seat": s.idx, "name": s.name if s.claimed else "電腦", "claimed": s.claimed,
                          "connected": s.connected, "kind": kind if (s.claimed or self.eng is not None) else None,
                          "ready": s.alloc is not None})
        return {"code": self.code, "phase": self.phase, "host": self.host, "you": viewer, "seats": seats,
                "setup_in": round(max(0.0, self.setup_deadline - now), 1) if self.phase == "setup" else None}

    # ---------- 傳送 ----------
    async def send(self, seat, obj):
        ws = seat.ws
        if ws is None:
            return
        try:
            await asyncio.wait_for(ws.send_text(json.dumps(obj, ensure_ascii=False)), 3.0)
        except Exception:
            self.drop(seat, ws)

    def drop(self, seat, ws):
        """連線壞掉：標記斷線，遊戲中由電腦接手"""
        if seat.ws is ws:
            seat.ws = None
            self.on_disconnected(seat)

    def on_disconnected(self, seat):
        if self.phase == "playing" and self.eng is not None and self.eng.units[seat.idx].is_human:
            self.eng.set_controller(seat.idx, False)
        if self.phase in ("lobby", "over") and seat.idx == self.host:
            others = [s for s in self.claimed() if s.connected and s.idx != seat.idx]
            if others:
                self.host = others[0].idx

    async def broadcast_room(self):
        for s in self.claimed():
            if s.connected:
                await self.send(s, {"t": "room", **self.info(s.idx)})

    async def broadcast_update(self):
        eng = self.eng
        now = time.monotonic()
        for s in self.claimed():
            if not s.connected:
                continue
            events = eng.events_since(self.last_seq.get(s.idx, 0), s.idx)
            self.last_seq[s.idx] = eng._seq
            await self.send(s, {"t": "update", "state": eng.snapshot(s.idx), "legal": eng.legal_actions(s.idx),
                                "events": events, "deadline_in": round(max(0.0, self.deadline - now), 1),
                                "room": self.info(s.idx)})
        self.persist()

    # ---------- 流程 ----------
    def after_change(self):
        """引擎狀態改變之後：重設回合計時、遊戲結束時切換階段"""
        eng, now = self.eng, time.monotonic()
        key = (eng.turn_index, eng.round_no)
        if key != self._key:
            self._key = key
            self.deadline = now + TURN_SECONDS
        if eng.awaiting == "discard":
            self.deadline = max(self.deadline, now + DISCARD_SECONDS)
        if eng.over and self.phase == "playing":
            self.phase = "over"

    def start_setup(self):
        """房主按開始：沒人坐的座位補上電腦與角色外觀，建立引擎，進入分配屬性點"""
        taken = {s.kind for s in self.claimed() if s.kind}
        free = [k for k in KINDS if k not in taken]
        SYS_RANDOM.shuffle(free)
        kinds = []
        for s in self.seats:
            if s.claimed and not s.kind:
                s.kind = free.pop()
            kinds.append(s.kind if s.claimed else free.pop())
        self.eng = E.Engine()
        self.eng.new_game(kinds=kinds, humans=tuple(s.idx for s in self.claimed()), players=4)
        for s in self.seats:
            s.alloc = None
        self.phase = "setup"
        self.setup_deadline = time.monotonic() + SETUP_SECONDS

    def begin_play(self):
        eng = self.eng
        for s in self.claimed():                    # 逾時沒分配的人：隨機分配
            if s.alloc is None:
                s.alloc = {k: 0 for k, _ in E.ATTRS}
                for _ in range(eng.start_points(s.idx)):
                    s.alloc[SYS_RANDOM.choice(list(s.alloc))] += 1
        eng.finish_setup({s.idx: s.alloc for s in self.claimed()}, strict=True)
        for s in self.claimed():
            if not s.connected:                     # 開局時已斷線的人由電腦先代打
                eng.set_controller(s.idx, False)
        self.phase = "playing"
        self.last_seq = {}
        self._key = None
        self.ai_ready = time.monotonic() + AI_AFTER_HUMAN
        self.after_change()

    def ai_delay(self, events):
        n = sum(1 for e in events if e["type"] in ("moved", "attack", "spell_cast", "rested"))
        return min(AI_DELAY_MAX, AI_DELAY_BASE + AI_DELAY_PER_EVENT * n)

    async def tick(self):
        """房間的背景工作：電腦行動、回合逾時、分配屬性逾時、清理沒人的房間"""
        now = time.monotonic()
        if not self.any_connected():                # 沒有真人連線：遊戲暫停 (不讓電腦自己打完)，閒置太久就刪除
            if now - self.last_active > ROOM_IDLE_TTL:
                self.close()
            return
        if self.phase == "setup" and now >= self.setup_deadline:
            self.begin_play()
            await self.broadcast_update()
        elif self.phase == "playing":
            eng = self.eng
            if not eng.current.is_human:
                if now >= self.ai_ready:
                    ev = eng.step_ai()
                    self.ai_ready = now + self.ai_delay(ev)
                    self.after_change()
                    await self.broadcast_update()
            elif now >= self.deadline:              # 真人逾時：替他做最少的事讓遊戲繼續
                eng.timeout_progress()
                self.after_change()
                await self.broadcast_update()

    def close(self):
        self.closed = True
        ROOMS.pop(self.code, None)
        try:
            (DATA_DIR / "rooms" / f"{self.code}.json").unlink()
        except OSError:
            pass
        for s in self.seats:
            if s.ws is not None:
                asyncio.ensure_future(s.ws.close())
                s.ws = None

    # ---------- 存檔 (伺服器重啟後還原) ----------
    def persist(self):
        try:
            d = DATA_DIR / "rooms"
            d.mkdir(parents=True, exist_ok=True)
            data = {"code": self.code, "host": self.host, "phase": self.phase,
                    "seats": [{"idx": s.idx, "claimed": s.claimed, "token": s.token, "name": s.name, "kind": s.kind,
                               "alloc": s.alloc} for s in self.seats],
                    "eng": self.eng.save() if self.eng is not None else None}
            tmp = d / f"{self.code}.tmp"
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(d / f"{self.code}.json")
        except Exception:
            pass

    @classmethod
    def restore(cls, data):
        room = cls(data["code"])
        room.host, room.phase = data["host"], data["phase"]
        for s, d in zip(room.seats, data["seats"]):
            s.claimed, s.token, s.name, s.kind, s.alloc = d["claimed"], d["token"], d["name"], d["kind"], d["alloc"]
        if data["eng"] is not None:
            room.eng = E.Engine.load(data["eng"])
            for s in room.claimed():                # 重啟後沒人連線：先當成電腦控制，有人回來再還給他
                if room.eng.units[s.idx].is_human and room.phase == "playing":
                    room.eng.set_controller(s.idx, False)
        room.setup_deadline = time.monotonic() + SETUP_SECONDS
        room.after_change() if room.phase == "playing" else None
        return room


ROOMS = {}


def new_code():
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(5))
        if code not in ROOMS:
            return code


async def room_loop(room):
    try:
        while not room.closed:
            await asyncio.sleep(TICK)
            async with room.lock:
                if not room.closed:
                    await room.tick()
    except asyncio.CancelledError:
        pass


def add_room(room):
    ROOMS[room.code] = room
    room.task = asyncio.ensure_future(room_loop(room))


# ============================================================
# 玩家訊息
# ============================================================
async def handle(room, seat, msg):
    t = msg.get("t") if isinstance(msg, dict) else None
    err = lambda e: room.send(seat, {"t": "error", "error": e})          # noqa: E731
    room.last_active = time.monotonic()
    if t == "ping":
        await room.send(seat, {"t": "pong"})
    elif t == "name":
        if room.phase == "lobby":
            seat.name = clean_name(msg.get("name"), f"玩家{seat.idx + 1}")
            await room.broadcast_room()
    elif t == "kind":
        kind = msg.get("kind")
        if room.phase != "lobby":
            await err("開始之後不能換角色")
        elif kind not in KINDS:
            await err("沒有這個角色")
        elif any(o.kind == kind and o is not seat for o in room.claimed()):
            await err("這個角色已經被別人選走了")
        else:
            seat.kind = kind
            await room.broadcast_room()
    elif t == "start":
        if room.phase != "lobby":
            await err("遊戲已經開始")
        elif seat.idx != room.host:
            await err("只有房主可以開始")
        else:
            room.start_setup()
            await room.broadcast_room()
    elif t == "alloc":
        if room.phase != "setup":
            await err("現在不是分配屬性點的時間")
            return
        bad = room.eng.validate_alloc(msg.get("alloc"), seat.idx)
        if bad:
            await err(bad)
            return
        seat.alloc = dict(msg["alloc"])
        if all(s.alloc is not None for s in room.claimed()):
            room.begin_play()
            await room.broadcast_update()
        else:
            await room.broadcast_room()
    elif t == "act":
        if room.phase != "playing":
            await err("遊戲還沒開始或已經結束")
            return
        res = room.eng.apply_action(seat.idx, msg.get("action"))
        if not res["ok"]:
            await err(res["error"])
            return
        room.ai_ready = max(room.ai_ready, time.monotonic() + AI_AFTER_HUMAN)
        room.after_change()
        await room.broadcast_update()
    elif t == "leave":
        await leave(room, seat)
    elif t == "rematch":
        if room.phase != "over" or seat.idx != room.host:
            await err("只有房主能在遊戲結束後再來一局")
        else:
            room.phase, room.eng, room.last_seq = "lobby", None, {}
            for s in room.seats:
                s.alloc = None
            await room.broadcast_room()
            room.persist()
    else:
        await err("未知的訊息")


async def leave(room, seat):
    ws = seat.ws
    if room.phase == "playing" and room.eng is not None and room.eng.units[seat.idx].is_human:
        room.eng.set_controller(seat.idx, False)
    seat.claimed, seat.token, seat.ws, seat.kind, seat.alloc = False, None, None, None, None
    if ws is not None:
        try:
            await ws.close()
        except Exception:
            pass
    if room.phase in ("lobby", "over") and seat.idx == room.host:
        others = room.claimed()
        if others:
            room.host = others[0].idx
    if not room.claimed():
        room.close()
    else:
        await room.broadcast_room()


# ============================================================
# 網路介面
# ============================================================
def lan_ips():
    """這台電腦在區域網路的 IP (給同一個 Wi-Fi / 網路的朋友連線用)"""
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))                  # 不會真的送出任何資料，只是用來查出對外使用的網卡位址
        ips.add(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    try:
        ips.update(i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except Exception:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def listen_port():
    for i, a in enumerate(sys.argv):
        if a == "--port" and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
        if a.startswith("--port="):
            return a.split("=", 1)[1]
    return os.environ.get("PORT", "8000")


def print_banner():
    port, page = listen_port(), HERE / "static" / "index.html"
    print("=" * 60)
    print(" 諸神競技場 伺服器已啟動")
    print(f"  你自己 (房主) 開：  http://localhost:{port}")
    for ip in lan_ips():
        print(f"  同一個網路的朋友：  http://{ip}:{port}")
    print("  網際網路上的朋友：  需要 Cloudflare Tunnel 或 ngrok (見使用說明)")
    if not ASSET_DIR.is_dir():
        print(f"  (找不到圖片資料夾 {ASSET_DIR}：網頁會改用程式畫的備用外觀；把 assets 資料夾放在 server.py 旁邊就會有角色圖)")
    if not page.is_file():
        print(f"  !! 找不到網頁檔案 {page}\n  !! 請把 static 資料夾 (裡面有 index.html) 放在 server.py 旁邊")
    print("  關閉伺服器：在這個視窗按 Ctrl+C")
    print("=" * 60, flush=True)


@asynccontextmanager
async def lifespan(app):
    print_banner()
    rooms_dir = DATA_DIR / "rooms"
    if rooms_dir.is_dir():
        for p in rooms_dir.glob("*.json"):
            try:
                add_room(Room.restore(json.loads(p.read_text(encoding="utf-8"))))
            except Exception:
                pass
    yield
    for room in list(ROOMS.values()):
        room.persist()
        if room.task:
            room.task.cancel()


app = FastAPI(title="棋盤對戰伺服器", lifespan=lifespan)
(HERE / "static").mkdir(exist_ok=True)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
if ASSET_DIR.is_dir():
    app.mount("/assets", StaticFiles(directory=ASSET_DIR), name="assets")
CREATE_LOG = {}


def _client_ip(request):
    return request.client.host if request.client else "?"


async def _body(request):
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


@app.get("/")
async def index():
    page = HERE / "static" / "index.html"
    if not page.is_file():
        return HTMLResponse("<meta charset='utf-8'><h2>找不到網頁檔案</h2><p>伺服器在這個位置找不到 <code>" + html.escape(str(page)) +
                            "</code></p><p>請把 <b>static</b> 資料夾 (裡面要有 <b>index.html</b>) 放在 <b>server.py</b> 的旁邊，然後重新整理。</p>", status_code=500)
    return FileResponse(page)


@app.get("/health")
async def health():
    return {"ok": True, "rooms": len(ROOMS)}


@app.get("/api/rules")
async def rules():
    return {**E.rules_json(), "kinds": KINDS, "turn_seconds": TURN_SECONDS}


@app.post("/api/rooms")
async def create_room(request: Request):
    ip, now = _client_ip(request), time.time()
    CREATE_LOG[ip] = [t for t in CREATE_LOG.get(ip, []) if now - t < 60]
    if len(CREATE_LOG[ip]) >= 10:
        return JSONResponse({"error": "建立房間太頻繁，請稍後再試"}, status_code=429)
    if len(ROOMS) >= MAX_ROOMS:
        return JSONResponse({"error": "伺服器房間已滿，請稍後再試"}, status_code=503)
    CREATE_LOG[ip].append(now)
    body = await _body(request)
    room = Room(new_code())
    seat = room.seats[0]
    seat.claimed, seat.token = True, secrets.token_urlsafe(16)
    seat.name = clean_name(body.get("name"), "玩家1")
    add_room(room)
    room.persist()
    return {"code": room.code, "token": seat.token, "seat": 0}


@app.get("/api/rooms/{code}")
async def room_info(code: str):
    room = ROOMS.get(code.upper())
    if room is None:
        return JSONResponse({"error": "找不到這個房間"}, status_code=404)
    return {"code": room.code, "phase": room.phase, "players": len(room.claimed()), "full": len(room.claimed()) >= 4}


@app.post("/api/rooms/{code}/join")
async def join_room(code: str, request: Request):
    room = ROOMS.get(code.upper())
    if room is None:
        return JSONResponse({"error": "找不到這個房間"}, status_code=404)
    body = await _body(request)
    async with room.lock:
        if room.phase != "lobby":
            return JSONResponse({"error": "遊戲已經開始，無法加入 (斷線的人請用原本的憑證重新連線)"}, status_code=409)
        free = [s for s in room.seats if not s.claimed]
        if not free:
            return JSONResponse({"error": "房間已滿"}, status_code=409)
        seat = free[0]
        seat.claimed, seat.token = True, secrets.token_urlsafe(16)
        seat.name = clean_name(body.get("name"), f"玩家{seat.idx + 1}")
        seat.kind, seat.alloc = None, None
        room.last_active = time.monotonic()
        await room.broadcast_room()
        room.persist()
    return {"code": room.code, "token": seat.token, "seat": seat.idx}


@app.websocket("/ws/{code}")
async def ws_endpoint(ws: WebSocket, code: str):
    origin = ws.headers.get("origin")
    if ALLOWED_ORIGINS and origin not in ALLOWED_ORIGINS:
        await ws.close(code=4403)
        return
    room = ROOMS.get(code.upper())
    seat = room.seat_by_token(ws.query_params.get("token", "")) if room else None
    await ws.accept()
    if seat is None:
        await ws.send_text(json.dumps({"t": "error", "error": "房間或憑證不存在", "fatal": True}, ensure_ascii=False))
        await ws.close(code=4401)
        return
    async with room.lock:
        old, seat.ws = seat.ws, ws
        room.last_active = time.monotonic()
        if old is not None:
            try:
                await old.close(code=4000)
            except Exception:
                pass
        if room.phase == "playing" and room.eng is not None:
            if not room.eng.units[seat.idx].is_human:
                room.eng.set_controller(seat.idx, True)             # 回來了：把座位還給他
            room.deadline = time.monotonic() + TURN_SECONDS
            room.ai_ready = max(room.ai_ready, time.monotonic() + 1.0)
        await room.send(seat, {"t": "hello", "you": seat.idx, "code": room.code, "kinds": KINDS,
                               "turn_seconds": TURN_SECONDS})
        await room.broadcast_room()
        if room.phase in ("playing", "over"):
            cur = room.eng._seq                                     # 重連只給目前快照；帶 ?since=<最後看到的事件編號> 才會補送漏掉的事件
            try:
                since = max(0, min(int(ws.query_params["since"]), cur)) if "since" in ws.query_params else cur
            except ValueError:
                since = cur
            room.last_seq[seat.idx] = since
            await room.broadcast_update()
    bad = 0
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > MAX_MSG:
                await ws.close(code=1009)
                break
            if not seat.allow_message():
                await room.send(seat, {"t": "error", "error": "操作太頻繁"})
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = None
            if not isinstance(msg, dict):
                bad += 1
                await room.send(seat, {"t": "error", "error": "訊息格式錯誤"})
                if bad > 20:
                    await ws.close(code=1008)
                    break
                continue
            async with room.lock:
                if not room.closed and seat.ws is ws:
                    await handle(room, seat, msg)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        async with room.lock:
            if seat.ws is ws:
                seat.ws = None
                room.on_disconnected(seat)
                await room.broadcast_room()
                if room.phase in ("playing", "over") and room.eng is not None:
                    room.persist()


if __name__ == "__main__":                                  # 也可以直接 python server.py 啟動
    import uvicorn
    uvicorn.run(app, host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")))
