"""端對端測試：啟動真正的伺服器 (uvicorn 子行程)，用機器人透過 HTTP + WebSocket 打完整局 — 開發用 (需要 pip install httpx websockets)"""
import asyncio, json, os, random, signal, subprocess, sys, tempfile, time
import httpx, websockets
OUT=os.path.join(os.path.dirname(os.path.abspath(__file__)),"..")
FAST=dict(TURN_SECONDS="3", DISCARD_SECONDS="1", SETUP_SECONDS="3", AI_DELAY_BASE="0.02", AI_DELAY_PER_EVENT="0", AI_AFTER_HUMAN="0.02", TICK="0.02", ROOM_IDLE_TTL="600")
_port=[18100]
def free_port(): _port[0]+=1; return _port[0]

class Server:
    def __init__(self, data_dir=None, **env):
        self.port=free_port()+os.getpid()%500; self.data=data_dir or tempfile.mkdtemp(prefix="srv_")
        e=dict(os.environ); e.update(FAST); e.update({k:str(v) for k,v in env.items()}); e["DATA_DIR"]=self.data; self.env=e; self.proc=None
    def start(self):
        self.proc=subprocess.Popen([sys.executable,"-m","uvicorn","server:app","--port",str(self.port),"--log-level","warning"],cwd=OUT,env=self.env,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        for _ in range(100):
            try:
                if httpx.get(f"http://127.0.0.1:{self.port}/health",timeout=1).status_code==200: return self
            except Exception: time.sleep(0.1)
        raise RuntimeError("伺服器沒有啟動: "+self.proc.stderr.read().decode()[:500])
    def stop(self, kill=False):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(signal.SIGKILL if kill else signal.SIGINT)
            try: self.proc.wait(10)
            except Exception: self.proc.kill()
        return self.proc.stderr.read().decode() if self.proc and self.proc.stderr else ""
    @property
    def http(self): return f"http://127.0.0.1:{self.port}"
    @property
    def ws(self): return f"ws://127.0.0.1:{self.port}"

class Bot:
    def __init__(self, srv, name, seed=0):
        self.srv,self.name,self.r=srv,name,random.Random(seed); self.code=self.token=self.seat=None; self.ws=None
        self.state=self.legal=self.room=self.first_state=self.hello=None; self.updates=0; self.errors=[]; self.closed=False; self.close_code=None
        self.max_seq=0; self.seq_ok=True; self.deadline_seen=False; self.leaks=0; self.events_seen=0
    async def post(self, path, body=None):
        async with httpx.AsyncClient() as c: return await c.post(self.srv.http+path, json=body or {})
    async def create(self):
        r=await self.post("/api/rooms",{"name":self.name}); assert r.status_code==200, r.text; d=r.json(); self.code,self.token,self.seat=d["code"],d["token"],d["seat"]
    async def join(self, code):
        r=await self.post(f"/api/rooms/{code}/join",{"name":self.name})
        if r.status_code==200: d=r.json(); self.code,self.token,self.seat=d["code"],d["token"],d["seat"]
        return r
    async def connect(self, token=None, code=None):
        self.closed=False; self.ws=await websockets.connect(f"{self.srv.ws}/ws/{code or self.code}?token={token or self.token}",max_size=2**22); self.reader=asyncio.ensure_future(self._read())
    async def _read(self):
        try:
            async for raw in self.ws:
                m=json.loads(raw); t=m.get("t")
                if t=="hello": self.hello=m
                elif t=="room": self.room=m
                elif t=="error": self.errors.append(m)
                elif t=="update":
                    self.state,self.legal,self.room=m["state"],m["legal"],m["room"]; self.updates+=1; self.deadline_seen|="deadline_in" in m
                    if self.first_state is None: self.first_state=m["state"]
                    me=self.state["you"]
                    for u in self.state["units"]:                                   # 隱藏資訊：別人的手牌與充能牌不可見
                        if u["seat"]!=me and (u["hand"] is not None or (u["weapon"] and u["weapon"]["charges"] is not None)): self.leaks+=1
                    for ev in m["events"]:
                        self.events_seen+=1
                        if ev["seq"]<=self.max_seq: self.seq_ok=False
                        self.max_seq=max(self.max_seq,ev["seq"])
                        if ev["type"]=="card_drawn" and ev["seat"]!=me and "sid" in ev: self.leaks+=1
                        if ev["type"]=="ability" and ev.get("name")=="charge" and ev["seat"]!=me and "sid" in ev: self.leaks+=1
        except Exception: pass
        self.closed=True
        try: self.close_code=self.ws.close_code
        except Exception: pass
    async def send(self, obj): await self.ws.send(json.dumps(obj))
    async def sendraw(self, raw): await self.ws.send(raw)
    async def close(self):
        try: await self.ws.close()
        except Exception: pass
    async def wait(self, pred, timeout=15):
        t=time.time()
        while time.time()-t<timeout:
            if pred(): return True
            await asyncio.sleep(0.01)
        return False
    def choose(self):
        L=self.legal
        if not L or not L["your_turn"]: return None
        r=self.r; me=self.state["units"][self.state["you"]]
        if "prayer" in L:
            p=L["prayer"]; key=r.choice(p["attrs"])["key"]; ok=[w["wid"] for t in p["types"] for w in t["weapons"] if w["wearable_with"][key]]
            return {"type":"prayer","attr":key,"weapon":r.choice(ok) if ok and r.random()<.85 else None}
        if "action" in L:
            A=L["action"]; opts=[]
            for o in A["abilities"]:
                if o["name"]=="charge": opts+=[{"type":"ability","name":"charge","card":c} for c in o["cards"]]
                elif o["name"]=="dash": opts+=[{"type":"ability","name":"dash","dir":d} for d in o["dirs"]]
                elif o["area"]: opts+=[{"type":"ability","name":o["name"]}]*8
                else: opts+=[{"type":"ability","name":o["name"],"target":t} for t in o["targets"]]*8
            for sp in A["spell"]:
                for t in (sp["targets"] or [self.state["you"]]):
                    a={"type":"spell","card":sp["card"],"target":t}
                    if sp["needs"]=="attr": a["attr"]=r.choice(["str","con","agi","spi","int"])
                    if sp["needs"]=="alloc":
                        tot=sum(me["base"].values()); al={k:1 for k in ("str","con","agi","spi","int")}
                        for _ in range(tot-5): al[r.choice(list(al))]+=1
                        a["alloc"]=al
                    opts.append(a)
            opts+=[{"type":"move","to":m["to"]} for m in A["move"]]
            if A["rest"]: opts.append({"type":"rest"})
            opts.append({"type":"end"}); return r.choice(opts)
        if "discard" in L: return {"type":"discard","card":r.choice(L["discard"]["cards"])}
    async def play(self, until=None, max_seconds=120):
        t0=time.time(); until=until or (lambda: self.state and self.state["over"]); n=0
        while not until() and time.time()-t0<max_seconds and not self.closed:
            act=self.choose()
            if act:
                u0=self.updates; e0=len(self.errors); await self.send({"t":"act","action":act}); n+=1
                await self.wait(lambda: self.updates>u0 or len(self.errors)>e0 or self.closed, 5)
            else:
                u0=self.updates; await self.wait(lambda: self.updates>u0 or self.closed or until(), 3)
        return n
    def kind_for(self, i): return ["heavy_knight","shield_soldier","old_mage","assassin"][i]

def rnd_alloc(r):
    a={k:0 for k in ("str","con","agi","spi","int")}
    for _ in range(5): a[r.choice(list(a))]+=1
    return a
async def lobby_start(bots):
    host=bots[0]
    for i,b in enumerate(bots): await b.send({"t":"kind","kind":b.kind_for(i)})
    await host.wait(lambda: host.room and all(s["kind"] for s in host.room["seats"] if s["claimed"]),5)
    await host.send({"t":"start"}); assert await host.wait(lambda: host.room["phase"]=="setup",5), "沒有進入分配屬性點"
    for b in bots: await b.send({"t":"alloc","alloc":rnd_alloc(b.r)})
    assert await host.wait(lambda: host.state is not None,8), "沒有開始遊戲"
OK=lambda msg: print("  ✔",msg)
def stop_ok(srv):
    err=srv.stop(); assert "Traceback" not in err, err[-800:]

async def scenario_single():
    srv=Server().start()
    try:
        b=Bot(srv,"小明",1); await b.create(); await b.connect(); assert await b.wait(lambda: b.hello,5) and b.hello["kinds"] and b.hello["you"]==0
        await lobby_start([b]); assert len({s["kind"] for s in b.room["seats"]})==4
        n=await b.play(max_seconds=150); assert b.state["over"], "沒有打完"
        assert b.leaks==0 and b.seq_ok and b.deadline_seen and b.events_seen>0
        OK(f"1 真人 + 3 電腦打完整局 (3.8 規則)：{n} 個真人動作、{b.updates} 次更新、{b.events_seen} 個事件；事件編號遞增、無隱藏資訊洩漏、有回合倒數")
    finally: stop_ok(srv)
async def scenario_multi():
    srv=Server().start()
    try:
        bots=[Bot(srv,f"玩家{i+1}",10+i) for i in range(3)]; await bots[0].create()
        for b in bots[1:]: assert (await b.join(bots[0].code)).status_code==200
        for b in bots: await b.connect()
        await asyncio.sleep(0.2); await lobby_start(bots)
        dropper=bots[1]; others=[bots[0],bots[2]]; tasks=[asyncio.ensure_future(b.play(max_seconds=170)) for b in others]
        await dropper.play(until=lambda: dropper.updates>=8 or dropper.state["over"],max_seconds=30)
        await dropper.close(); await asyncio.sleep(1.5); assert others[0].room["seats"][1]["connected"] is False
        await dropper.connect(); assert await dropper.wait(lambda: dropper.state is not None,5)
        dt=asyncio.ensure_future(dropper.play(max_seconds=170)); await asyncio.gather(*tasks,dt)
        for b in bots: assert b.state["over"] and b.leaks==0 and b.seq_ok, (b.name,b.state["over"],b.leaks,b.seq_ok,b.errors[-2:])
        assert len({(b.state['round'],b.state['winner'],b.state['over_reason']) for b in bots})==1
        OK(f"3 真人 + 1 電腦同時連線打完整局 (含中途斷線、電腦接手、用憑證重連)；三人看到的結果一致 (回合 {[b.state['round'] for b in bots]})")
    finally: stop_ok(srv)
async def scenario_timeout_and_setup():
    srv=Server(TURN_SECONDS=0.4,SETUP_SECONDS=1).start()
    try:
        b=Bot(srv,"發呆的人",3); await b.create(); await b.connect()
        await b.send({"t":"kind","kind":"bard"}); await b.send({"t":"start"}); assert await b.wait(lambda: b.room and b.room["phase"]=="setup",5)
        assert await b.wait(lambda: b.state is not None,6), "分配屬性點逾時應自動隨機分配並開局"
        assert sum(b.state["units"][0]["base"].values())==10
        assert await b.wait(lambda: b.state["over"] or b.state["round"]>=3,60), "不動作也應該靠逾時推進回合"
        assert b.leaks==0; OK(f"完全不操作：開局逾時自動隨機分配屬性點、每回合逾時自動推進 (已到第 {b.state['round']} 回合，結束={b.state['over']})")
    finally: stop_ok(srv)
async def scenario_security():
    srv=Server().start()
    try:
        async with httpx.AsyncClient() as c:
            assert (await c.get(srv.http+"/api/rooms/ZZZZZ")).status_code==404 and (await c.post(srv.http+"/api/rooms/ZZZZZ/join",json={})).status_code==404
            rules=(await c.get(srv.http+"/api/rules")).json(); assert rules["kinds"] and len(rules["weapons"])==27 and rules["weapon_types"]
            assert "spells" in rules and (await c.get(srv.http+"/")).status_code==200
        host=Bot(srv,"<script>alert(1)</script>",1); await host.create(); await host.connect(); await asyncio.sleep(0.2)
        assert "<" not in host.room["seats"][0]["name"] and host.room["seats"][0]["name"]
        for code,token in ((host.code,"wrong"),("NOPE1",host.token),(host.code,"")):
            x=Bot(srv,"x"); await x.connect(token=token,code=code); await x.wait(lambda: x.closed,3); assert x.errors and x.errors[0].get("fatal") and x.close_code==4401
        p2=Bot(srv,"乙",2); await p2.join(host.code); await p2.connect(); await asyncio.sleep(0.2)
        extra=[Bot(srv,f"丙{i}",i) for i in range(2)]
        for e in extra: assert (await e.join(host.code)).status_code==200
        assert (await Bot(srv,"滿了").join(host.code)).status_code==409
        await p2.send({"t":"start"}); await p2.send({"t":"kind","kind":"zzz"}); await host.send({"t":"kind","kind":"bard"}); await asyncio.sleep(0.2)
        await p2.send({"t":"kind","kind":"bard"}); await p2.send({"t":"act","action":{"type":"end"}}); await p2.send({"t":"alloc","alloc":{"str":5}}); await p2.send({"t":"hack"}); await p2.send({"t":"name","name":"x"*100}); await asyncio.sleep(0.4)
        errs=[e["error"] for e in p2.errors]; assert all(any(k in e for e in errs) for k in ("房主","沒有這個角色","選走","還沒開始","未知")), errs
        assert len(p2.room["seats"][1]["name"])<=16
        await p2.sendraw("not json"); await p2.sendraw("[1,2]"); await p2.sendraw("123"); await asyncio.sleep(0.2); assert sum("格式" in e["error"] for e in p2.errors)>=3
        for _ in range(120): await p2.send({"t":"ping"})
        await asyncio.sleep(0.5); assert any("頻繁" in e["error"] for e in p2.errors)
        await host.sendraw("x"*5000); await host.wait(lambda: host.closed,3); assert host.close_code==1009
        await asyncio.sleep(0.3); assert p2.room["host"]!=0 and p2.room["seats"][0]["connected"] is False
        assert httpx.get(srv.http+"/health").json()["ok"]
        OK("安全與容錯：錯誤憑證/不存在的房間被拒絕、名稱被清理、滿房 409、非房主/重複角色/未知訊息/亂格式都回錯誤、頻率限制、超大訊息斷線、房主斷線自動轉移；規則表 API 提供 27 把武器")
        codes=[(await Bot(srv,"r").post("/api/rooms",{"name":"r"})).status_code for _ in range(12)]; assert 429 in codes; OK("建立房間頻率限制 (超過每分鐘 10 個回傳 429)")
    finally: stop_ok(srv)
async def scenario_playing_security():
    srv=Server().start()
    try:
        a=Bot(srv,"甲",1); b=Bot(srv,"乙",2); await a.create(); await b.join(a.code); await a.connect(); await b.connect(); await asyncio.sleep(0.2); await lobby_start([a,b])
        turn=a.state["turn"]; other=b if turn==0 else a
        await other.send({"t":"act","seat":turn,"action":{"type":"end"}}); await other.send({"t":"act","action":{"type":"end"}}); await other.send({"t":"act","action":{"type":"move","to":[0,0]}}); await other.send({"t":"act","action":"end"})
        await other.send({"t":"act","action":{"type":"ability","name":"attack","target":turn}}); await asyncio.sleep(0.4)
        assert len(other.errors)>=4 and other.state["turn"]==turn, other.errors
        OK("遊戲中：假冒別人的座位、不是自己的回合、亂填動作 (含武器能力) 都被拒絕，回合不受影響")
        t=asyncio.ensure_future(a.play(max_seconds=170)); await b.play(until=lambda: b.updates>=6 or b.state["over"],max_seconds=20); await b.send({"t":"leave"}); await b.wait(lambda: b.closed,3)
        await t; assert a.state["over"]; assert (await Bot(srv,"x").join(a.code)).status_code==409
        OK("玩家中途離開 (leave)：座位交給電腦，另一位真人繼續打完整局")
        if a.room["host"]==0: await a.send({"t":"rematch"})
        await a.wait(lambda: a.room["phase"]=="lobby",3)
        if a.room["phase"]=="lobby":
            await a.send({"t":"kind","kind":"nun"}); await a.send({"t":"start"}); await a.wait(lambda: a.room["phase"]=="setup",5); await a.send({"t":"alloc","alloc":rnd_alloc(a.r)})
            assert await a.wait(lambda: a.room["phase"]=="playing",5); OK("再來一局 (rematch)：回到大廳 → 重新開始")
    finally: stop_ok(srv)
async def scenario_pause_and_restart():
    data=tempfile.mkdtemp(prefix="persist_"); srv=Server(data_dir=data,TURN_SECONDS=30).start()
    try:
        a=Bot(srv,"甲",21); b=Bot(srv,"乙",22); await a.create(); await b.join(a.code); await a.connect(); await b.connect(); await asyncio.sleep(0.2); await lobby_start([a,b])
        await asyncio.gather(a.play(until=lambda: a.updates>=14 or a.state["over"],max_seconds=30),b.play(until=lambda: b.updates>=14 or b.state["over"],max_seconds=30)); assert not a.state["over"]
        await a.close(); await b.close(); await asyncio.sleep(0.5)
        f=os.path.join(data,"rooms",a.code+".json"); assert os.listdir(os.path.join(data,"rooms"))==[a.code+".json"]
        s1=json.load(open(f,encoding="utf-8"))["eng"]; await asyncio.sleep(1.5); s2=json.load(open(f,encoding="utf-8"))["eng"]
        assert (s1["turn_index"],s1["round_no"],s1["seq"])==(s2["turn_index"],s2["round_no"],s2["seq"]), "沒有人連線時遊戲不該繼續"
        OK("所有真人都斷線時遊戲暫停 (電腦不會自己把牌局打完)")
        before={"round":s2["round_no"],"turn":s2["turn_index"],"hp":[u["hp"] for u in s2["units"]],"pos":[u["pos"] for u in s2["units"]],"hands":[len(u["hand"]) for u in s2["units"]],"charges":[len(u["weapon"]["charges"]) if u["weapon"] else 0 for u in s2["units"]]}
        srv.stop(kill=True); srv=Server(data_dir=data,TURN_SECONDS=30); srv.start()
        a2=Bot(srv,"甲",21); a2.code,a2.token,a2.seat=a.code,a.token,a.seat; await a2.connect(); assert await a2.wait(lambda: a2.state is not None,5)
        s=a2.first_state; assert (s["round"],s["turn"])==(before["round"],before["turn"])
        assert [u["hp"] for u in s["units"]]==before["hp"] and [u["pos"] for u in s["units"]]==before["pos"]
        assert len(s["units"][a2.seat]["hand"])==before["hands"][a2.seat] and all(u["hand"] is None for u in s["units"] if u["seat"]!=a2.seat)
        assert [u["weapon"]["charge_count"] if u["weapon"] else 0 for u in s["units"]]==before["charges"]
        b2=Bot(srv,"乙",22); b2.code,b2.token,b2.seat=b.code,b.token,b.seat; await b2.connect(); await asyncio.sleep(0.3)
        await asyncio.gather(a2.play(max_seconds=170),b2.play(max_seconds=170)); assert a2.state["over"] and b2.state["over"]
        OK("伺服器被強制關閉 (SIGKILL) 後重啟：用原本的憑證重連，牌局狀態 (回合/血量/位置/手牌/充能) 與存檔當下完全一致，並繼續打完")
    finally: stop_ok(srv)

async def main():
    table={"single":scenario_single,"multi":scenario_multi,"timeout":scenario_timeout_and_setup,"security":scenario_security,"playsec":scenario_playing_security,"restart":scenario_pause_and_restart}
    for k in (sys.argv[1:] or list(table)): print(f"[{k}]"); await table[k]()
    print("伺服器端對端測試全部通過")
asyncio.run(main())
