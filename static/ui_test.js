// M3 網頁端對端測試 (開發用)：用 jsdom + node-canvas 載入真正的網頁 (static/index.html + app.js) 與真正的伺服器，
// 兩個頁面當兩位玩家，只靠 DOM 點擊與「棋盤上的滑鼠點擊事件」打完整局。
// 執行：NODE_PATH=<有安裝 jsdom 與 canvas 的 node_modules> node dev_tests/ui_test.js
const { JSDOM, VirtualConsole } = require("jsdom");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const OUT = path.join(__dirname, "..");
const PORT = 18500 + Math.floor(Math.random() * 300), BASE = `http://127.0.0.1:${PORT}`;
const sleep = ms => new Promise(r => setTimeout(r, ms));
let seed = 424242; const rnd = () => (seed = (seed * 1664525 + 1013904223) % 4294967296) / 4294967296;
const pick = a => a[Math.floor(rnd() * a.length)];
const errors = [];

function startServer() {
  const env = { ...process.env, DATA_DIR: "/tmp/ui_data_" + PORT, TURN_SECONDS: "25", DISCARD_SECONDS: "10", SETUP_SECONDS: "25",
                AI_DELAY_BASE: "0.05", AI_DELAY_PER_EVENT: "0.02", AI_AFTER_HUMAN: "0.03", TICK: "0.02" };
  const p = spawn("python3", ["-m", "uvicorn", "server:app", "--port", String(PORT), "--log-level", "warning"], { cwd: OUT, env });
  let err = ""; p.stderr.on("data", d => err += d); p.getErr = () => err; return p;
}
async function openPage(name, session) {
  const vc = new VirtualConsole();
  // 找不到武器圖示 / 武器疊圖 (assets/weapon_icons、assets/weapons) 是預期的 404：網頁會改用程式畫的備用圖示
  const benign = m => /Could not load img.*\/assets\/(weapon_icons|weapons)\//.test(String(m));
  vc.on("jsdomError", e => { const m = e.detail || e.message; if (!benign(m) && !benign(e.message)) errors.push(name + ": " + m); });
  vc.on("error", e => { if (!benign(e)) errors.push(name + " console.error: " + e); });
  const dom = await JSDOM.fromURL(BASE + "/", { runScripts: "dangerously", resources: "usable", pretendToBeVisual: true, virtualConsole: vc,
    beforeParse(w) { w.fetch = (u, o) => fetch(new URL(u, BASE), o); if (session) w.localStorage.setItem("grid_session", session); } });
  const w = dom.window; for (let i = 0; i < 100 && !(w.app && w.app.rules); i++) await sleep(30);
  w.document.getElementById("board").getBoundingClientRect = () => ({ left: 0, top: 0, width: 640, height: 640, right: 640, bottom: 640 });
  return w;
}
const $ = (w, id) => w.document.getElementById(id);
const all = (w, sel) => [...w.document.querySelectorAll(sel)];
const visible = (w, id) => !$(w, id).classList.contains("hidden");
const text = (w, id) => $(w, id).textContent;
async function until(cond, ms = 10000, what = "") { const t = Date.now(); while (Date.now() - t < ms) { if (cond()) return; await sleep(15); } throw new Error("逾時等待：" + what); }
const clickCell = (w, x, y) => { const c = $(w, "board"); c.dispatchEvent(new w.MouseEvent("click", { clientX: (x + 0.5) * 64, clientY: (y + 0.5) * 64, bubbles: true })); };
const pixels = (w, sel) => { const c = w.document.querySelector(sel), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data; let n = 0; for (let i = 3; i < d.length; i += 4) if (d[i] > 0) n++; return n; };

const races = { n: 0, last: "" };
async function playUI(w, name, stats) {
  const t0 = Date.now();
  while (Date.now() - t0 < 170000) {
    try {
      if (text(w, "over-info")) return;
      const pa = all(w, ".prayer-attr");
      if (pa.length) {                                                 // 祈願：屬性 → 武器類型 → 武器 → 確認
        pick(pa).click(); await sleep(3);
        const ty = all(w, ".prayer-type"); if (ty.length) pick(ty).click(); await sleep(3);
        const ok = all(w, ".prayer-weapon").filter(b => !b.disabled); if (ok.length && rnd() < .8) pick(ok).click();
        const bp = $(w, "btn-prayer"); if (bp) { bp.click(); stats.prayer++; } await sleep(40); continue;
      }
      const dc = all(w, ".card.discard"); if (dc.length) { pick(dc).click(); stats.discard++; await sleep(40); continue; }
      if ($(w, "btn-end")) {
        if (w.app.board.busy) { await sleep(30); continue; }          // 動畫播放中：棋盤不接受點擊
        const A = w.app.legal.action, opts = [];
        A.attack.forEach(s => { opts.push(["atk", s], ["atk", s]); });
        all(w, ".ability-btn").forEach(b => opts.push(["abil", b], ["abil", b], ["abil", b]));
        all(w, ".card.ok").forEach(c => opts.push(["spell", c], ["spell", c]));
        A.move.forEach(m => opts.push(["move", m.to]));
        const br = $(w, "btn-rest"); if (br && !br.disabled) opts.push(["rest", br]); opts.push(["end", $(w, "btn-end")]);
        const [kind, node] = pick(opts); stats[kind]++;
        if (kind === "move") clickCell(w, node[0], node[1]);
        else if (kind === "atk") { const u = w.app.snap.units[node]; clickCell(w, u.pos[0], u.pos[1]); }
        else node.click();
        await sleep(8);
        for (let i = 0; i < 4; i++) {                                  // 需要追加選擇：方向、棋盤上的目標、充能的牌、屬性、重新分配
          const dir = all(w, ".dir-btn"), pk = all(w, ".card.pick"), sa = all(w, ".spell-attr"), ra = $(w, "btn-realloc"), P = w.app.pending;
          if (dir.length) { pick(dir).click(); stats.dir++; }
          else if (P && P.targets && P.targets.length) { const u = w.app.snap.units[pick(P.targets)]; clickCell(w, u.pos[0], u.pos[1]); stats.target++; }
          else if (pk.length) { pick(pk).click(); stats.pickcard++; }
          else if (sa.length) { pick(sa).click(); stats.spellattr++; }
          else if (ra) { ra.click(); stats.realloc++; }
          else break;
          await sleep(8);
        }
        if ($(w, "btn-cancel")) $(w, "btn-cancel").click();
        await sleep(40); continue;
      }
      await sleep(30);
    } catch (e) { if (!(e instanceof TypeError)) throw e; races.n++; races.last = e.stack.split("\n").slice(0, 2).join(" | "); await sleep(30); }
  }
  throw new Error(name + " 超過時間仍未結束｜" + text(w, "turn-info") + " " + text(w, "phase-info") + "｜" + JSON.stringify(stats));
}

(async () => {
  const srv = startServer();
  try {
    for (let i = 0; i < 100; i++) { try { if ((await fetch(BASE + "/health")).ok) break; } catch (e) {} await sleep(100); }
    const A = await openPage("A"), B = await openPage("B");
    $(A, "inp-name").value = "愛麗絲"; $(A, "btn-create").click();
    await until(() => visible(A, "lobby") && text(A, "lobby-code").length === 5, 8000, "大廳"); const code = text(A, "lobby-code"); console.log("  ✔ 建立房間，房間碼", code);
    $(B, "inp-name").value = "<b>鮑伯</b>"; $(B, "inp-code").value = code.toLowerCase(); $(B, "btn-join").click();
    await until(() => visible(B, "lobby"), 8000, "B 進入大廳");
    await until(() => all(A, "#seat-table tr").length === 5 && all(A, "#seat-table tr")[2].textContent.includes("鮑伯"), 8000, "A 看到 B");
    if (all(A, "#seat-table tr")[2].textContent.includes("<")) throw new Error("名稱沒有被清理");
    console.log("  ✔ 朋友用房間碼加入，雙方大廳都看到對方；名稱中的 HTML 標籤已被清除");
    await until(() => all(A, ".kind-btn").length === 12 && all(B, ".kind-btn").length === 12, 5000, "12 個角色");
    await sleep(1200);
    const loaded = pixels(A, 'canvas.portrait[data-kind="heavy_knight"]');
    if (loaded < 300) throw new Error("角色頭像沒有畫出圖片 (有效像素 " + loaded + ")");
    console.log(`  ✔ 大廳顯示 12 個角色頭像 (LPC 圖片已載入並畫出，重裝騎士頭像 ${loaded} 個像素)`);
    A.document.querySelector('.kind-btn[data-kind="bard"]').click();
    await until(() => B.document.querySelector('.kind-btn[data-kind="bard"]').disabled, 5000, "B 看到 bard 被選走");
    B.document.querySelector('.kind-btn[data-kind="nun"]').click();
    if (!$(B, "btn-start").disabled) throw new Error("非房主的開始按鈕應該停用");
    await until(() => A.document.querySelector('.kind-btn[data-kind="nun"]').disabled, 5000, "A 看到 nun 被選走");
    $(A, "btn-start").click(); await until(() => visible(A, "setup") && visible(B, "setup"), 8000, "進入分配屬性點");
    console.log("  ✔ 選角 (已被選走的角色對另一人停用)、非房主不能開始、房主開始後雙方進入分配屬性點");
    const allocate = (w, plan) => { for (const [k, n] of plan) for (let i = 0; i < n; i++) $(w, "alloc-plus-" + k).click(); };
    allocate(A, [["str", 3], ["agi", 2]]); allocate(B, [["int", 5]]);
    if (text(A, "alloc-left") !== "0" || text(A, "alloc-val-str").trim() !== "4") throw new Error("屬性分配畫面數字不對");
    $(A, "alloc-plus-con").click(); if (text(A, "alloc-left") !== "0") throw new Error("點數用完後不該還能增加");
    $(A, "btn-alloc").click(); $(B, "btn-alloc").click();
    await until(() => visible(A, "game") && visible(B, "game") && A.app.snap && B.app.snap, 8000, "進入遊戲");
    if (A.app.snap.units.length !== 4 || $(A, "board").width !== 640) throw new Error("棋盤應該 640x640 並有 4 個角色");
    console.log("  ✔ 分配屬性點 → 雙方進入遊戲：640×640 棋盤、4 個角色");
    await sleep(1500);
    const first = [A, B].find(w => all(w, ".prayer-attr").length) || (await until(() => [A, B].some(w => all(w, ".prayer-attr").length), 8000, "祈願面板"), [A, B].find(w => all(w, ".prayer-attr").length));
    const types = all(first, ".prayer-type"); if (types.length !== 9) throw new Error("武器類型應該有 9 種");
    all(first, ".prayer-attr")[0].click(); let total = 0, enabled = 0;
    for (let i = 0; i < 9; i++) { all(first, ".prayer-type")[i].click(); const ws = all(first, ".prayer-weapon"); if (ws.length !== 3) throw new Error("每種類型應該有 3 把武器"); total += 3; enabled += ws.filter(b => !b.disabled).length; }
    if (total !== 27 || enabled < 1 || enabled === 27) throw new Error(`祈願選單武器數不對：總 ${total}、可選 ${enabled}`);
    console.log(`  ✔ 祈願選單：9 種類型 × 3 把 = ${total} 把全部列出；屬性不夠的已停用 (目前可選 ${enabled} 把)；武器圖示用備用圖示`);
    let sawBusy = false; const watch = setInterval(() => { if (A.app.board.busy || B.app.board.busy) sawBusy = true; }, 20);
    const mk = () => ({ prayer: 0, discard: 0, atk: 0, abil: 0, spell: 0, move: 0, rest: 0, end: 0, dir: 0, target: 0, pickcard: 0, spellattr: 0, realloc: 0 });
    const stA = mk(), stB = mk();
    await Promise.all([playUI(A, "A", stA), playUI(B, "B", stB)]); clearInterval(watch);
    await until(() => text(A, "over-info") && text(B, "over-info"), 8000, "結束訊息");
    console.log("  ✔ 兩個頁面只靠點擊 (含棋盤上的滑鼠點擊) 打完整局：A", JSON.stringify(stA)); console.log("                                              B", JSON.stringify(stB));
    console.log("    A 看到：" + text(A, "over-info") + " ｜ B 看到：" + text(B, "over-info"));
    if (text(A, "over-info") !== text(B, "over-info")) throw new Error("兩邊看到的結果不同");
    if (!sawBusy) throw new Error("動畫佇列從來沒有運作過 (應該要播放移動/攻擊動畫)");
    await until(() => !A.app.board.busy && !B.app.board.busy, 15000, "動畫播完");
    await sleep(300);
    for (const [n, w] of [["A", A], ["B", B]]) {                        // 動畫播完後，棋盤上的角色必須回到伺服器快照的位置與血量
      for (const u of w.app.snap.units) { const v = w.app.board.vu.get(u.seat); if (u.alive && (Math.abs(v.vx - u.pos[0]) > 1e-6 || Math.abs(v.vy - u.pos[1]) > 0.01 || Math.abs(v.hp - u.hp) > 0.6)) throw new Error(`${n}：座位 ${u.seat} 畫面位置/血量與伺服器不一致`); if (!u.alive && v.fade !== 0) throw new Error(n + "：倒下的角色應該淡出"); }
    }
    console.log("  ✔ 動畫佇列有運作 (播放過移動/攻擊/受傷動畫)，播完後棋盤的位置、血量、倒下的角色都和伺服器快照一致");
    if (!$(B, "btn-rematch").classList.contains("hidden")) throw new Error("只有房主才該看到再來一局");
    if ($(A, "btn-rematch").classList.contains("hidden")) throw new Error("房主應該看到再來一局");
    $(A, "btn-rematch").click(); await until(() => visible(A, "lobby") && visible(B, "lobby"), 8000, "回到大廳");
    console.log("  ✔ 房主按「再來一局」→ 雙方回到大廳");
    const sessionB = B.localStorage.getItem("grid_session"); if (!sessionB) throw new Error("沒有把憑證存起來");
    const B2 = await openPage("B2", sessionB);
    await until(() => visible(B2, "lobby") && text(B2, "lobby-code") === code, 8000, "重新整理後自動回到房間");
    console.log("  ✔ 重新整理頁面：用瀏覽器存的憑證自動回到原本的房間與座位", code);
    B2.app.net.ws.close(); await sleep(200); if (!text(B2, "status").includes("重新連線")) throw new Error("斷線時應顯示重新連線中：" + text(B2, "status"));
    await until(() => text(B2, "status").includes("已連線") && B2.app.net.ws.readyState === 1, 8000, "自動重連");
    console.log("  ✔ WebSocket 連線中斷後，頁面顯示「重新連線中」並自動重連成功");
    if (errors.length) throw new Error("頁面出現 JavaScript 錯誤：\n" + errors.join("\n"));
    console.log(`網頁端對端測試全部通過 (0 個 JavaScript 錯誤；測試腳本點擊時畫面剛好重畫而重試的次數：${races.n}${races.n ? " → " + races.last : ""})`);
  } catch (e) { console.log("失敗：", e.message, "\n", (e.stack || "").split("\n").slice(1, 4).join("\n")); console.log(srv.getErr().slice(-600)); process.exitCode = 1; }
  finally { srv.kill("SIGINT"); setTimeout(() => process.exit(), 300); }
})();
