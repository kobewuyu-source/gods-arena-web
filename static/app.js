"use strict";
(() => {
  // src/sprites.ts
  var cache = /* @__PURE__ */ new Map();
  function getImage(url) {
    const e = cache.get(url);
    if (e instanceof Object) return e;
    if (e === void 0) {
      cache.set(url, "loading");
      const img = new Image();
      img.onload = () => cache.set(url, img);
      img.onerror = () => cache.set(url, "missing");
      img.src = url;
    }
    return null;
  }
  var ASSETS = "/assets";
  var FRAMES = { idle: 2, walk: 9, slash: 6, thrust: 8, shoot: 13, spellcast: 7, hurt: 6 };
  var ROW = { up: 0, left: 1, down: 2, right: 3 };
  var ANIM_DUR = { slash: 0.32, thrust: 0.34, shoot: 0.42, spellcast: 0.45, hurt: 0.3 };
  function drawFrame(ctx, img, anim, dir, i, cx, footY, size) {
    const n = FRAMES[anim];
    const cw = img.width / n, ch = img.height / (anim === "hurt" ? 1 : 4);
    const sx = Math.min(i, n - 1) * cw, sy = (anim === "hurt" ? 0 : ROW[dir]) * ch;
    const k = size / 64;
    ctx.drawImage(img, sx, sy, cw, ch, cx - cw * k / 2, footY - 26 * k - ch * k / 2, cw * k, ch * k);
  }
  function drawLPC(ctx, kind, wid, anim, dir, i, cx, footY, size) {
    let a = anim, idx = i;
    if (!getImage(`${ASSETS}/characters/${kind}/${a}.png`)) {
      if (a === "idle" && getImage(`${ASSETS}/characters/${kind}/walk.png`)) {
        a = "walk";
        idx = 0;
      } else if (a !== "walk") {
        a = "walk";
        idx = 0;
      }
    }
    const body = getImage(`${ASSETS}/characters/${kind}/${a}.png`);
    if (!body) return false;
    const wBase = wid ? `${ASSETS}/weapons/${wid}/` : null;
    const back = wBase ? getImage(`${wBase}${a}_back.png`) : null;
    const front = wBase ? getImage(`${wBase}${a}.png`) : null;
    if (back) drawFrame(ctx, back, a, dir, idx, cx, footY, size);
    drawFrame(ctx, body, a, dir, idx, cx, footY, size);
    if (front) drawFrame(ctx, front, a, dir, idx, cx, footY, size);
    return true;
  }
  function hash(x, y, salt = 0) {
    let h = x * 374761393 + y * 668265263 + salt * 1442695041 | 0;
    h = (h ^ h >>> 13) * 1274126177;
    return ((h ^ h >>> 16) >>> 0) / 4294967296;
  }
  var OBSTACLE_TILES = ["tree_1", "tree_2", "tree_3", "pine_1", "pine_2", "pine_3", "bush_1", "bush_2", "bush_3", "rock_1", "rock_2", "rock_3", "rock_4"];
  function groundName(x, y) {
    if (hash(x, y) < 0.07) return "dirt_" + (1 + Math.floor(hash(x, y, 1) * 2));
    return "grass_" + (1 + Math.floor(hash(x, y, 3) * 2));
  }
  function decorName(x, y) {
    const r = hash(x, y);
    return r >= 0.07 && r < 0.2 ? "flower_" + (1 + Math.floor(hash(x, y, 2) * 4)) : null;
  }
  function obstacleName(x, y) {
    return OBSTACLE_TILES[Math.floor(hash(x, y, 7) * OBSTACLE_TILES.length)];
  }
  function drawTile(ctx, name, x, y, size, fallback) {
    const img = getImage(`${ASSETS}/tiles/${name}.png`);
    if (img) ctx.drawImage(img, x, y, size, size);
    else if (fallback) {
      ctx.fillStyle = fallback;
      ctx.fillRect(x, y, size, size);
    }
  }
  function rrect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.arcTo(x + w, y, x + w, y + h, r);
    ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r);
    ctx.arcTo(x, y, x + w, y, r);
    ctx.closePath();
  }
  var TYPE_GLYPH = { wand: "\u2726", staff: "\u2604", axe: "\u2692", shield: "\u26E8", sword: "\u2694", spear: "\u219F", bow: "\u27B6", dagger: "\u2020", boss: "\u265B" };
  function drawWeaponIcon(ctx, wid, type, special, x, y, size) {
    const img = getImage(`${ASSETS}/weapon_icons/${wid}.png`);
    if (img) {
      ctx.drawImage(img, x, y, size, size);
      return;
    }
    ctx.fillStyle = special ? "#6b4a14" : "#2d3a5c";
    ctx.strokeStyle = special ? "#ffd54a" : "#7f8fc8";
    ctx.lineWidth = Math.max(1, size / 20);
    rrect(ctx, x + 1, y + 1, size - 2, size - 2, size / 6);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = special ? "#ffe9a8" : "#dfe6ff";
    ctx.font = `${Math.floor(size * 0.62)}px "Segoe UI Symbol","Noto Sans Symbols2",sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(TYPE_GLYPH[type] || "?", x + size / 2, y + size / 2 + 1);
  }

  // src/board.ts
  var C = 64;
  var FONT = '"Microsoft JhengHei","PingFang TC","Noto Sans CJK TC","Noto Sans TC",sans-serif';
  var rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
  var emptyOverlay = () => ({ moves: /* @__PURE__ */ new Set(), tiles: /* @__PURE__ */ new Set(), atk: /* @__PURE__ */ new Set(), pend: /* @__PURE__ */ new Set() });
  var dirOf = (dx, dy) => Math.abs(dx) >= Math.abs(dy) ? dx >= 0 ? "right" : "left" : dy >= 0 ? "down" : "up";
  var TYPE_ANIM = { wand: "spellcast", staff: "spellcast", spear: "thrust", bow: "shoot" };
  var Board = class {
    constructor(canvas, rules) {
      this.rules = rules;
      this.snap = null;
      this.overlay = emptyOverlay();
      this.onCell = null;
      this.vu = /* @__PURE__ */ new Map();
      this.queue = [];
      this.cur = null;
      this.el = 0;
      this.dirty = false;
      this.floaters = [];
      this.banner = null;
      this.hover = null;
      this.last = 0;
      this.raf = 0;
      this.grid = 10;
      this.canvas = canvas;
      this.ctx = canvas.getContext("2d");
      canvas.addEventListener("click", (e) => {
        const p = this.cellAt(e);
        if (p && this.onCell) this.onCell(p[0], p[1]);
      });
      canvas.addEventListener("mousemove", (e) => {
        this.hover = this.cellAt(e);
      });
      canvas.addEventListener("mouseleave", () => {
        this.hover = null;
      });
    }
    cellAt(e) {
      const r = this.canvas.getBoundingClientRect();
      if (!r.width) return null;
      const x = Math.floor((e.clientX - r.left) / r.width * this.grid), y = Math.floor((e.clientY - r.top) / r.height * this.grid);
      return x >= 0 && y >= 0 && x < this.grid && y < this.grid ? [x, y] : null;
    }
    get busy() {
      return this.cur !== null || this.queue.length > 0;
    }
    start() {
      const loop = (now) => {
        const dt = Math.min(0.1, (now - (this.last || now)) / 1e3);
        this.last = now;
        this.update(dt);
        this.draw(now);
        this.raf = requestAnimationFrame(loop);
      };
      this.raf = requestAnimationFrame(loop);
    }
    stop() {
      cancelAnimationFrame(this.raf);
    }
    /** 收到伺服器更新：events 只用來播動畫；animate=false (剛連線/重連) 時直接對齊快照 */
    setSnapshot(s, events, animate) {
      const first = this.snap === null;
      this.snap = s;
      this.grid = this.rules.constants.GRID;
      if (this.canvas.width !== this.grid * C) {
        this.canvas.width = this.canvas.height = this.grid * C;
      }
      for (const u of s.units) if (!this.vu.has(u.seat)) this.vu.set(u.seat, { vx: u.pos[0], vy: u.pos[1], dir: u.pos[0] < this.grid / 2 ? "right" : "left", anim: null, animT: 0, walking: false, hp: u.hp, hpTarget: u.hp, fade: u.alive ? 1 : 0, flash: 0, phase: Math.random() * 6 });
      if (first || !animate) {
        this.queue = [];
        this.cur = null;
        this.sync();
        return;
      }
      this.enqueue(events);
      this.dirty = true;
    }
    sync() {
      if (!this.snap) return;
      for (const u of this.snap.units) {
        const v = this.vu.get(u.seat);
        if (!v) continue;
        v.vx = u.pos[0];
        v.vy = u.pos[1];
        v.hp = v.hpTarget = u.hp;
        v.fade = u.alive ? 1 : 0;
        v.anim = null;
        v.walking = false;
        v.flash = 0;
      }
    }
    // ---------- 事件 → 動畫 ----------
    unit(seat) {
      return this.snap?.units[seat];
    }
    push(t) {
      this.queue.push(t);
    }
    floater(seat, text, color, dur = 0.9) {
      const v = this.vu.get(seat);
      if (!v) return;
      this.floaters.push({ text, color, x: v.vx, y: v.vy, t: 0, dur });
    }
    moveTask(seat, to, dur, walk) {
      let fx = 0, fy = 0;
      return {
        dur,
        begin: () => {
          const v = this.vu.get(seat);
          if (!v) return;
          fx = v.vx;
          fy = v.vy;
          v.dir = dirOf(to[0] - fx, to[1] - fy);
          v.walking = walk;
        },
        run: (p) => {
          const v = this.vu.get(seat);
          if (v) {
            v.vx = fx + (to[0] - fx) * p;
            v.vy = fy + (to[1] - fy) * p;
          }
        },
        end: () => {
          const v = this.vu.get(seat);
          if (v) {
            v.vx = to[0];
            v.vy = to[1];
            v.walking = false;
          }
        }
      };
    }
    animTask(seat, anim, face) {
      const dur = ANIM_DUR[anim] ?? 0.4;
      return {
        dur,
        begin: () => {
          const v = this.vu.get(seat);
          if (!v) return;
          if (face) v.dir = dirOf(face[0] - v.vx, face[1] - v.vy);
          v.anim = anim;
          v.animT = 0;
        },
        run: (p) => {
          const v = this.vu.get(seat);
          if (v) v.animT = p * dur;
        },
        end: () => {
          const v = this.vu.get(seat);
          if (v) v.anim = null;
        }
      };
    }
    textTask(seat, text, color, dur = 0.28) {
      return { dur, begin: () => this.floater(seat, text, color) };
    }
    bannerTask(text, dur) {
      return { dur, begin: () => {
        this.banner = { text, t: 0, dur };
      } };
    }
    enqueue(events) {
      const R = this.rules, attrName = (k) => R.attrs.find((a) => a.key === k)?.name ?? k;
      for (const ev of events) {
        const seat = ev.seat;
        switch (ev.type) {
          case "turn_started":
            this.push(this.bannerTask(`\u8F2A\u5230 ${this.unit(seat)?.name ?? ""}`, 0.45));
            break;
          case "moved":
            for (const p of ev.path) this.push(this.moveTask(seat, p, 0.13, true));
            break;
          case "knockback":
            this.push(this.moveTask(seat, ev.to, 0.15, false));
            break;
          case "ability": {
            const w = R.weapons[ev.weapon];
            if (ev.name === "dash") {
              for (const p of ev.path) this.push(this.moveTask(seat, p, 0.07, true));
              if (ev.hit !== null && ev.hit !== void 0) this.push(this.animTask(seat, "thrust", this.pos(ev.hit)));
            } else if (ev.name === "charge") {
              this.push(this.animTask(seat, "spellcast", null));
              this.push(this.textTask(seat, `\u5145\u80FD ${ev.charges}`, "#9ad7ff", 0.2));
            } else {
              const tg = ev.targets ?? [];
              const face = tg.length ? this.pos(tg[0]) : null;
              let anim = TYPE_ANIM[w?.type ?? ""] ?? "slash";
              if (ev.name === "cast" && (w?.type === "wand" || w?.type === "staff")) anim = "spellcast";
              this.push(this.animTask(seat, anim, face === null || face[0] === this.pos(seat)[0] && face[1] === this.pos(seat)[1] ? null : face));
            }
            break;
          }
          case "spell_cast": {
            const sp = R.spells[ev.sid];
            this.push(this.bannerTask(`${this.unit(seat)?.name ?? ""} \u65BD\u653E\u300A${sp?.name ?? ev.sid}\u300B`, 0.75));
            this.push(this.animTask(seat, "spellcast", ev.target !== seat ? this.pos(ev.target) : null));
            break;
          }
          case "damage": {
            const amount = ev.amount, hp = ev.hp, killed = ev.killed;
            this.push({
              dur: killed ? 0.7 : 0.34,
              begin: () => {
                const v = this.vu.get(seat);
                if (!v) return;
                v.hpTarget = hp;
                this.floater(seat, amount > 0 ? `-${amount}` : "0", amount >= 8 ? "#ffd24a" : amount > 0 ? "#ff5a5a" : "#cfd6ff");
                if (amount > 0 && !killed) {
                  v.anim = "hurt";
                  v.animT = 0;
                }
                v.flash = amount > 0 ? 0.3 : 0;
              },
              run: (p) => {
                const v = this.vu.get(seat);
                if (!v) return;
                if (v.anim === "hurt") v.animT = p * ANIM_DUR.hurt;
                if (killed) v.fade = 1 - p;
              },
              end: () => {
                const v = this.vu.get(seat);
                if (!v) return;
                v.anim = null;
                if (killed) v.fade = 0;
              }
            });
            break;
          }
          case "heal":
            this.push({ dur: 0.3, begin: () => {
              const v = this.vu.get(seat);
              if (v) v.hpTarget = ev.hp;
              if (ev.amount > 0) this.floater(seat, `+${ev.amount}`, "#5ee08a");
            } });
            break;
          case "rested":
            this.push({ dur: 0.45, begin: () => {
              const v = this.vu.get(seat);
              if (v) v.hpTarget = ev.hp;
              this.floater(seat, `\u4F11\u606F +${ev.amount}`, "#5ee08a");
            } });
            break;
          case "status_added": {
            const st = R.statuses[ev.status];
            this.push(this.textTask(seat, st?.name ?? String(ev.status), st ? rgb(st.color) : "#fff"));
            break;
          }
          case "status_cleared":
            this.push(this.textTask(seat, "\u72C0\u614B\u89E3\u9664", "#8fe8d8"));
            break;
          case "blocked":
            this.push(this.textTask(seat, `\u683C\u6A94 -${ev.reduced}`, "#8ab4ff"));
            break;
          case "immune_blocked":
            this.push(this.textTask(seat, "\u514D\u75AB", "#fff0a0"));
            break;
          case "prayer":
            this.push(this.textTask(seat, `${attrName(ev.attr)} +1`, "#ffe08a", 0.22));
            break;
          case "attr_changed":
            this.push(this.textTask(seat, ev.attr === "*" ? "\u5C6C\u6027\u91CD\u65B0\u5206\u914D" : `${attrName(ev.attr)}${ev.value !== void 0 ? " " + ev.value : ""}`, "#ffe08a", 0.22));
            break;
          case "weapon_equipped":
            this.push(this.textTask(seat, `\u88DD\u5099 ${R.weapons[ev.wid]?.name ?? ""}`, "#c8d4ff", 0.3));
            break;
          case "weapon_returned":
          case "weapon_discarded":
            this.push(this.textTask(seat, "\u6B66\u5668\u6536\u56DE", "#c8d4ff", 0.3));
            break;
          case "game_over":
            this.push(this.bannerTask("\u904A\u6232\u7D50\u675F", 1));
            break;
          default:
            break;
        }
      }
    }
    pos(seat) {
      const v = this.vu.get(seat);
      return v ? [v.vx, v.vy] : [0, 0];
    }
    update(dt) {
      const speed = this.queue.length > 14 ? 3.5 : this.queue.length > 7 ? 2 : 1;
      let budget = dt * speed;
      while (budget > 0) {
        if (!this.cur) {
          const t2 = this.queue.shift();
          if (!t2) break;
          this.cur = t2;
          this.el = 0;
          t2.begin?.();
        }
        const t = this.cur, left = t.dur - this.el, use = Math.min(budget, left);
        this.el += use;
        budget -= use;
        t.run?.(Math.min(1, this.el / t.dur));
        if (this.el >= t.dur - 1e-9) {
          t.end?.();
          this.cur = null;
        }
      }
      if (!this.cur && !this.queue.length && this.dirty) {
        this.sync();
        this.dirty = false;
      }
      for (const v of this.vu.values()) {
        v.hp += (v.hpTarget - v.hp) * Math.min(1, dt * 9);
        if (v.flash > 0) v.flash = Math.max(0, v.flash - dt);
      }
      for (const f of this.floaters) f.t += dt;
      this.floaters = this.floaters.filter((f) => f.t < f.dur);
      if (this.banner) {
        this.banner.t += dt;
        if (this.banner.t > this.banner.dur) this.banner = null;
      }
    }
    // ---------- 繪製 ----------
    draw(now) {
      const ctx = this.ctx, s = this.snap;
      if (!ctx || !s) return;
      const G = this.grid, W = G * C;
      ctx.imageSmoothingEnabled = false;
      ctx.clearRect(0, 0, W, W);
      for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) {
        drawTile(ctx, groundName(x, y), x * C, y * C, C, (x + y) % 2 ? "#3d5f39" : "#43673e");
        const d = decorName(x, y);
        if (d) drawTile(ctx, d, x * C, y * C, C);
      }
      const obs = new Set(s.obstacles.map((p) => p[0] + "," + p[1]));
      for (const k of obs) {
        const [x, y] = k.split(",").map(Number);
        ctx.fillStyle = "rgba(24,18,14,0.9)";
        ctx.fillRect(x * C, y * C, C, C);
        ctx.strokeStyle = "rgba(0,0,0,0.75)";
        ctx.lineWidth = 3;
        ctx.strokeRect(x * C + 1.5, y * C + 1.5, C - 3, C - 3);
      }
      for (let y = 0; y < G; y++) for (let x = 0; x < G; x++) {
        const k = x + "," + y;
        if (this.overlay.tiles.has(k)) {
          ctx.fillStyle = "rgba(255,120,60,0.16)";
          ctx.fillRect(x * C, y * C, C, C);
        }
        if (this.overlay.moves.has(k)) {
          ctx.fillStyle = "rgba(74,144,255,0.36)";
          ctx.fillRect(x * C, y * C, C, C);
          ctx.strokeStyle = "rgba(140,190,255,0.95)";
          ctx.lineWidth = 2;
          ctx.strokeRect(x * C + 2, y * C + 2, C - 4, C - 4);
        }
      }
      const items = [];
      for (const k of obs) {
        const [x, y] = k.split(",").map(Number);
        items.push({ y: y + 0.01, draw: () => drawTile(ctx, obstacleName(x, y), x * C, y * C, C, "#4a4c55") });
      }
      for (const u of s.units) {
        const v = this.vu.get(u.seat);
        if (v && v.fade > 0.01) items.push({ y: v.vy, draw: () => this.drawUnit(ctx, u, v, now) });
      }
      items.sort((a, b) => a.y - b.y);
      for (const it of items) it.draw();
      for (const u of s.units) {
        const v = this.vu.get(u.seat);
        if (!v || v.fade < 0.5) continue;
        const bx = v.vx * C, by = v.vy * C;
        if (this.overlay.atk.has(u.seat)) {
          ctx.strokeStyle = "#ff4a4a";
          ctx.lineWidth = 3;
          ctx.strokeRect(bx + 2, by + 2, C - 4, C - 4);
        }
        if (this.overlay.pend.has(u.seat)) {
          ctx.strokeStyle = "#c080ff";
          ctx.lineWidth = 3;
          ctx.strokeRect(bx + 2, by + 2, C - 4, C - 4);
        }
      }
      if (this.hover) {
        ctx.strokeStyle = "rgba(255,255,255,0.7)";
        ctx.lineWidth = 2;
        ctx.strokeRect(this.hover[0] * C + 1, this.hover[1] * C + 1, C - 2, C - 2);
      }
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (const f of this.floaters) {
        const k = f.t / f.dur;
        ctx.globalAlpha = k < 0.7 ? 1 : 1 - (k - 0.7) / 0.3;
        ctx.font = `bold 20px ${FONT}`;
        ctx.lineWidth = 4;
        ctx.strokeStyle = "rgba(0,0,0,0.85)";
        ctx.fillStyle = f.color;
        const x = (f.x + 0.5) * C, y = (f.y + 0.1) * C - k * 34;
        ctx.strokeText(f.text, x, y);
        ctx.fillText(f.text, x, y);
      }
      ctx.globalAlpha = 1;
      if (this.banner) {
        const b = this.banner, a = Math.min(1, b.t / 0.12, (b.dur - b.t) / 0.15);
        ctx.globalAlpha = Math.max(0, a);
        ctx.font = `bold 24px ${FONT}`;
        const tw = ctx.measureText(b.text).width + 40;
        ctx.fillStyle = "rgba(10,12,24,0.82)";
        rrect(ctx, (W - tw) / 2, 10, tw, 44, 10);
        ctx.fill();
        ctx.fillStyle = "#ffe9a8";
        ctx.fillText(b.text, W / 2, 33);
        ctx.globalAlpha = 1;
      }
    }
    drawUnit(ctx, u, v, now) {
      const cx = (v.vx + 0.5) * C, cy = (v.vy + 0.5) * C, foot = v.vy * C + 58, s = this.snap;
      ctx.globalAlpha = v.fade;
      ctx.fillStyle = rgb(u.color, 0.4);
      ctx.strokeStyle = rgb(u.color, 0.95);
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.ellipse(cx, foot - 2, C * 0.34, C * 0.11, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      if (s.turn === u.seat && !s.over) {
        ctx.strokeStyle = `rgba(255,255,255,${0.55 + 0.35 * Math.sin(now / 220)})`;
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.ellipse(cx, foot - 2, C * 0.42, C * 0.15, 0, 0, Math.PI * 2);
        ctx.stroke();
      }
      let anim = "idle", idx = Math.floor(now / 450 + v.phase) % FRAMES.idle;
      if (v.anim && FRAMES[v.anim]) {
        anim = v.anim;
        idx = Math.min(FRAMES[anim] - 1, Math.floor(v.animT / (ANIM_DUR[anim] ?? 0.4) * FRAMES[anim]));
      } else if (v.walking) {
        anim = "walk";
        idx = 1 + Math.floor(now / 70) % 8;
      }
      if (v.flash > 0 && Math.floor(now / 60) % 2) ctx.globalAlpha = v.fade * 0.45;
      const ok = drawLPC(ctx, u.kind, u.weapon ? u.weapon.wid : null, anim, v.dir, idx, cx, foot, C * 1.06);
      ctx.globalAlpha = v.fade;
      if (!ok) {
        ctx.fillStyle = rgb(u.color, 0.9);
        ctx.beginPath();
        ctx.arc(cx, cy, C * 0.3, 0, Math.PI * 2);
        ctx.fill();
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      const bw = C - 14, bx = v.vx * C + 7, by = v.vy * C + 2, ratio = Math.max(0, Math.min(1, v.hp / u.max_hp));
      ctx.fillStyle = "rgba(0,0,0,0.65)";
      ctx.fillRect(bx - 1, by - 1, bw + 2, 7);
      ctx.fillStyle = ratio > 0.5 ? "#4cd964" : ratio > 0.25 ? "#e6c53a" : "#e0483c";
      ctx.fillRect(bx, by, bw * ratio, 5);
      ctx.fillStyle = rgb(u.color, 1);
      ctx.beginPath();
      ctx.arc(v.vx * C + 9, v.vy * C + 17, 8, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#101320";
      ctx.lineWidth = 1.5;
      ctx.stroke();
      ctx.fillStyle = "#101320";
      ctx.font = `bold 11px ${FONT}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(u.seat + 1), v.vx * C + 9, v.vy * C + 17.5);
      const bxs = v.vx * C + C - 17;
      let bys = v.vy * C + 9;
      if (u.weapon && u.weapon.tapped) {
        ctx.fillStyle = "rgba(20,20,30,0.88)";
        ctx.fillRect(bxs, bys, 15, 14);
        ctx.fillStyle = "#c8d0ff";
        ctx.font = `bold 11px ${FONT}`;
        ctx.fillText("\u6A6B", bxs + 7.5, bys + 7.5);
        bys += 16;
      }
      for (const [sid, n] of Object.entries(u.status)) {
        const st = this.rules.statuses[sid];
        if (!st) continue;
        ctx.fillStyle = rgb(st.color, 0.95);
        ctx.fillRect(bxs, bys, 15, 14);
        ctx.fillStyle = "#101320";
        ctx.font = `bold 11px ${FONT}`;
        ctx.fillText(st.short, bxs + 7.5, bys + 7.5);
        if (n > 1) {
          ctx.fillStyle = "#fff";
          ctx.strokeStyle = "#000";
          ctx.lineWidth = 2;
          ctx.font = `bold 9px ${FONT}`;
          ctx.strokeText(String(n), bxs + 14, bys + 2);
          ctx.fillText(String(n), bxs + 14, bys + 2);
        }
        bys += 16;
      }
      ctx.globalAlpha = 1;
    }
  };

  // src/net.ts
  async function api(path, body) {
    const r = await fetch(path, {
      method: body === void 0 ? "GET" : "POST",
      headers: { "Content-Type": "application/json" },
      body: body === void 0 ? void 0 : JSON.stringify(body)
    });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || "HTTP " + r.status);
    return j;
  }
  var loadRules = () => api("/api/rules");
  var saveSession = (s) => {
    try {
      localStorage.setItem("grid_session", JSON.stringify(s));
    } catch {
    }
  };
  var clearSession = () => {
    try {
      localStorage.removeItem("grid_session");
    } catch {
    }
  };
  function readSession() {
    try {
      const s = JSON.parse(localStorage.getItem("grid_session") || "null");
      return s && s.code && s.token ? s : null;
    } catch {
      return null;
    }
  }
  var Net = class {
    constructor(session, onMsg, onStatus) {
      this.session = session;
      this.onMsg = onMsg;
      this.onStatus = onStatus;
      this.ws = null;
      this.fatal = false;
      this.lastSeq = 0;
      this.retry = 0;
    }
    connect() {
      window.clearTimeout(this.retry);
      const proto = location.protocol === "https:" ? "wss" : "ws";
      const since = this.lastSeq ? "&since=" + this.lastSeq : "";
      const ws = new WebSocket(`${proto}://${location.host}/ws/${this.session.code}?token=${encodeURIComponent(this.session.token)}${since}`);
      this.ws = ws;
      ws.onopen = () => this.onStatus("\u5DF2\u9023\u7DDA");
      ws.onmessage = (ev) => this.onMsg(JSON.parse(ev.data));
      ws.onclose = () => {
        if (this.ws !== ws || this.fatal) return;
        this.onStatus("\u9023\u7DDA\u4E2D\u65B7\uFF0C\u91CD\u65B0\u9023\u7DDA\u4E2D\u2026");
        this.retry = window.setTimeout(() => this.connect(), 1500);
      };
    }
    send(o) {
      if (this.ws && this.ws.readyState === 1) this.ws.send(JSON.stringify(o));
    }
    close() {
      this.fatal = true;
      window.clearTimeout(this.retry);
      if (this.ws) this.ws.close();
    }
  };

  // src/ui.ts
  var ATTR_KEYS = ["str", "con", "agi", "spi", "int"];
  var DIR_LABEL = { up: "\u2191 \u4E0A", down: "\u2193 \u4E0B", left: "\u2190 \u5DE6", right: "\u2192 \u53F3" };
  var $ = (id) => document.getElementById(id);
  var rgb2 = (c) => `rgb(${c[0]},${c[1]},${c[2]})`;
  function el(tag, props, ...kids) {
    const e = document.createElement(tag);
    for (const [k, v] of Object.entries(props || {})) {
      if (v == null || v === false) continue;
      if (k === "class") e.className = String(v);
      else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
      else e.setAttribute(k, String(v));
    }
    for (const k of kids) if (k !== null && k !== void 0 && k !== false) e.append(k);
    return e;
  }
  var App = class {
    constructor() {
      this.net = null;
      this.room = null;
      this.snap = null;
      this.legal = null;
      this.board = null;
      this.deadlineAt = 0;
      this.pending = null;
      this.prayer = { attr: null, type: null, weapon: null };
      this.alloc = null;
      this.kinds = {};
      this.fresh = true;
      this.modalCollapsed = false;
    }
    async init() {
      this.rules = await loadRules();
      this.kinds = this.rules.kinds;
      this.board = new Board($("board"), this.rules);
      this.board.onCell = (x, y) => this.onCell(x, y);
      this.board.start();
      $("btn-create").onclick = () => this.createRoom();
      $("btn-join").onclick = () => this.joinRoom();
      $("btn-start").onclick = () => this.net?.send({ t: "start" });
      $("mini").onclick = () => {
        this.modalCollapsed = false;
        if (this.legal) this.renderModal(this.legal);
      };
      $("btn-alloc").onclick = () => this.net?.send({ t: "alloc", alloc: this.alloc });
      $("btn-rematch").onclick = () => {
        this.alloc = null;
        this.net?.send({ t: "rematch" });
      };
      $("btn-leave").onclick = () => this.leave();
      $("btn-leave-lobby").onclick = () => this.leave();
      window.setInterval(() => this.tick(), 250);
      window.setInterval(() => this.drawPortraits(), 400);
      const s = readSession();
      if (s) this.enter(s);
    }
    // ---------- 連線與房間 ----------
    toast(msg) {
      const t = $("toast");
      t.textContent = msg;
      t.classList.remove("hidden");
      window.clearTimeout(this.toast.t);
      this.toast.t = window.setTimeout(() => t.classList.add("hidden"), 3500);
    }
    async createRoom() {
      try {
        this.enter(await api("/api/rooms", { name: $("inp-name").value }));
      } catch (e) {
        this.toast(e.message);
      }
    }
    async joinRoom() {
      try {
        const c = $("inp-code").value.trim().toUpperCase();
        this.enter(await api(`/api/rooms/${c}/join`, { name: $("inp-name").value }));
      } catch (e) {
        this.toast(e.message);
      }
    }
    enter(s) {
      saveSession(s);
      this.net?.close();
      this.fresh = true;
      this.snap = null;
      this.legal = null;
      this.room = null;
      this.net = new Net(s, (m) => this.onMsg(m), (st) => {
        $("status").textContent = st;
      });
      this.show("lobby");
      this.net.connect();
    }
    leave() {
      this.net?.send({ t: "leave" });
      this.net?.close();
      this.net = null;
      clearSession();
      this.room = this.snap = this.legal = null;
      this.alloc = null;
      this.show("home");
    }
    onMsg(m) {
      if (m.t === "hello") {
        this.kinds = m.kinds;
      } else if (m.t === "room") {
        this.room = m;
        this.render();
      } else if (m.t === "update") {
        this.snap = m.state;
        this.legal = m.legal;
        this.room = m.room;
        this.deadlineAt = Date.now() + m.deadline_in * 1e3;
        if (this.net) this.net.lastSeq = m.state.seq;
        this.pending = null;
        this.prayer = { attr: null, type: null, weapon: null };
        this.modalCollapsed = false;
        this.board?.setSnapshot(m.state, m.events, !this.fresh);
        this.fresh = false;
        this.render();
      } else if (m.t === "error") {
        this.toast(m.error);
        if (m.fatal) {
          this.net?.close();
          this.net = null;
          clearSession();
          this.show("home");
        }
      }
    }
    act(a) {
      this.pending = null;
      this.net?.send({ t: "act", action: a });
    }
    // ---------- 畫面切換 ----------
    show(name) {
      for (const id of ["home", "lobby", "setup", "game"]) $(id).classList.toggle("hidden", id !== name);
    }
    seatName(i) {
      const s = this.room?.seats[i];
      return s ? s.claimed ? s.name : "\u96FB\u8166" : "?";
    }
    kindName(k) {
      return k && this.kinds[k] || k || "-";
    }
    render() {
      if (!this.room) return;
      const ph = this.room.phase;
      if (ph === "lobby") this.renderLobby();
      else if (ph === "setup") this.renderSetup();
      else this.renderGame();
    }
    tick() {
      $("countdown").textContent = this.snap && !this.snap.over ? String(Math.max(0, Math.ceil((this.deadlineAt - Date.now()) / 1e3))) : "-";
    }
    // ---------- 角色頭像 (大廳選角用，使用 idle 動畫第一格) ----------
    drawPortraits() {
      if ($("lobby").classList.contains("hidden") && $("setup").classList.contains("hidden")) return;
      const now = performance.now();
      for (const c of Array.from(document.querySelectorAll("canvas.portrait"))) {
        const ctx = c.getContext("2d");
        if (!ctx) continue;
        ctx.clearRect(0, 0, c.width, c.height);
        const kind = c.dataset.kind || "";
        const ok = drawLPC(ctx, kind, null, "idle", "down", Math.floor(now / 450) % 2, c.width / 2, c.height * 0.94, c.width * 0.98);
        if (!ok) {
          ctx.fillStyle = "#3a4570";
          ctx.beginPath();
          ctx.arc(c.width / 2, c.height / 2, c.width * 0.3, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }
    portrait(kind, size = 64) {
      return el("canvas", { class: "portrait", width: size, height: size, "data-kind": kind });
    }
    // ---------- 大廳 ----------
    renderLobby() {
      this.show("lobby");
      const r = this.room;
      $("lobby-code").textContent = r.code;
      const t = $("seat-table");
      t.replaceChildren(el("tr", null, ...["\u5EA7\u4F4D", "\u540D\u7A31", "\u89D2\u8272", "\u72C0\u614B"].map((h) => el("th", null, h))));
      r.seats.forEach((s) => t.append(el(
        "tr",
        { class: s.seat === r.you ? "me" : "" },
        el("td", null, String(s.seat + 1) + (s.seat === r.host ? " \u{1F451}" : "")),
        el("td", null, s.claimed ? s.name : "(\u96FB\u8166)"),
        el("td", null, s.claimed ? this.kindName(s.kind) : "-"),
        el("td", null, s.claimed ? s.connected ? "\u5728\u7DDA" : "\u96E2\u7DDA" : "-")
      )));
      const taken = new Set(r.seats.filter((s) => s.claimed && s.seat !== r.you && s.kind).map((s) => s.kind));
      const me = r.seats[r.you], grid = $("kind-grid");
      grid.replaceChildren();
      for (const [k, n] of Object.entries(this.kinds)) {
        grid.append(el("button", {
          class: "kind-btn" + (me && me.kind === k ? " sel" : ""),
          "data-kind": k,
          disabled: taken.has(k) ? "disabled" : null,
          onclick: () => this.net?.send({ t: "kind", kind: k })
        }, this.portrait(k, 56), el("div", null, n)));
      }
      $("btn-start").disabled = r.you !== r.host;
      $("lobby-hint").textContent = r.you === r.host ? "\u6C92\u4EBA\u5750\u7684\u5EA7\u4F4D\u6703\u7531\u96FB\u8166\u88DC\u4E0A" : "\u7B49\u623F\u4E3B\u958B\u59CB";
      this.drawPortraits();
    }
    // ---------- 屬性分配 ----------
    renderSetup() {
      this.show("setup");
      const r = this.room;
      if (!this.alloc) this.alloc = { str: 0, con: 0, agi: 0, spi: 0, int: 0 };
      const pts = this.rules.constants.START_POINTS_BY_SEAT, total = pts[r.you] ?? pts[pts.length - 1];
      const alloc = this.alloc, left = total - Object.values(alloc).reduce((a, b) => a + b, 0);
      $("alloc-left").textContent = String(left);
      $("alloc-total").textContent = String(total);
      $("setup-left").textContent = r.setup_in != null ? `(\u5269 ${Math.ceil(r.setup_in)} \u79D2\uFF0C\u903E\u6642\u6703\u96A8\u6A5F\u5206\u914D)` : "";
      const me = r.seats[r.you];
      const box = $("alloc-rows");
      box.replaceChildren(el("div", { class: "me-char" }, this.portrait(me?.kind || "", 72), el("span", null, ` ${this.kindName(me?.kind ?? null)}`)));
      for (const a of this.rules.attrs) {
        box.append(el(
          "div",
          { class: "alloc-row" },
          `${a.name} (${a.code})\u3000`,
          el("button", { id: "alloc-minus-" + a.key, onclick: () => {
            if (alloc[a.key] > 0) {
              alloc[a.key]--;
              this.renderSetup();
            }
          } }, "\u2212"),
          el("b", { id: "alloc-val-" + a.key }, " " + (1 + alloc[a.key]) + " "),
          el("button", { id: "alloc-plus-" + a.key, onclick: () => {
            if (left > 0) {
              alloc[a.key]++;
              this.renderSetup();
            }
          } }, "\uFF0B")
        ));
      }
      $("btn-alloc").disabled = left !== 0 || !!(me && me.ready);
      $("setup-hint").textContent = r.seats.filter((s) => s.claimed).map((s) => `${s.name}:${s.ready ? "\u2714" : "\u2026"}`).join("\u3000");
      this.drawPortraits();
    }
    // ---------- 遊戲畫面 ----------
    renderGame() {
      this.show("game");
      const st = this.snap, r = this.room;
      if (!st || !this.board) return;
      const L = this.legal ?? { your_turn: false }, A = L.action, pend = this.pending;
      $("turn-info").textContent = `\u7B2C ${st.round} \u8F2A \u2027 \u8F2A\u5230 ${this.seatName(st.turn)}`;
      $("phase-info").textContent = `\u3010${st.phase}\u3011` + (L.your_turn ? " \u2190 \u8F2A\u5230\u4F60\u4E86" : "");
      $("deck-info").textContent = `\u724C\u5EAB ${st.deck_count} \u2027 \u68C4\u724C ${st.discard.length}`;
      $("over-info").textContent = st.over ? st.over_reason === "won" ? `\u904A\u6232\u7D50\u675F\uFF1A${this.seatName(st.winner ?? 0)} \u7372\u52DD\uFF01` : st.over_reason === "draw" ? "\u904A\u6232\u7D50\u675F\uFF1A\u5168\u90E8\u540C\u6642\u5012\u4E0B\uFF0C\u5E73\u624B" : "\u904A\u6232\u7D50\u675F\uFF1A\u771F\u4EBA\u73A9\u5BB6\u5168\u90E8\u5012\u4E0B" : "";
      $("btn-rematch").classList.toggle("hidden", !(st.over && r.you === r.host));
      const ov = emptyOverlay();
      if (A && !pend) {
        A.move.forEach((m) => ov.moves.add(m.to[0] + "," + m.to[1]));
        A.attack.forEach((s) => ov.atk.add(s));
      }
      if (A) A.attack_tiles.forEach((p) => ov.tiles.add(p[0] + "," + p[1]));
      if (pend && "targets" in pend) pend.targets.forEach((s) => ov.pend.add(s));
      this.board.overlay = ov;
      this.renderUnits(st);
      this.renderHand(st, L, A);
      this.renderActions(L, A);
      this.renderModal(L);
      const log = $("log");
      log.replaceChildren(...st.logs.slice(-14).map((s) => el("div", null, s)));
      log.scrollTop = log.scrollHeight;
    }
    renderUnits(st) {
      const t = $("units"), r = this.room;
      t.replaceChildren(el("tr", null, ...["", "\u540D\u7A31 / \u89D2\u8272", "HP", "\u529B \u9AD4 \u654F \u7CBE \u667A", "\u6B66\u5668", "\u72C0\u614B", "\u624B\u724C"].map((h) => el("th", null, h))));
      for (const u of st.units) {
        const w = u.weapon ? this.rules.weapons[u.weapon.wid] : null;
        const chg = w && w.abilities.charge ? ` \u5145\u80FD${u.weapon.charge_count}/${w.abilities.charge.max}` : "";
        const stt = Object.entries(u.status).map(([s, n]) => `${this.rules.statuses[s]?.name ?? s}\xD7${n}`).join(" ") || "-";
        t.append(el(
          "tr",
          { class: u.seat === st.you ? "me" : "" },
          el("td", { style: `color:${rgb2(u.color)}` }, "\u25CF" + (u.seat + 1)),
          el("td", null, `${this.seatName(u.seat)} / ${this.kindName(r.seats[u.seat].kind)}` + (u.human ? "" : r.seats[u.seat].claimed ? " (\u96FB\u8166\u4EE3\u6253)" : "")),
          el("td", null, u.alive ? `${u.hp}/${u.max_hp}` : "\u2716"),
          el("td", null, ATTR_KEYS.map((k) => u.attrs[k]).join(" ") + ` (\u7E3D${u.total_attrs})`),
          el("td", null, w ? `${w.special ? "\u2605" : ""}${w.name}${u.weapon.tapped ? "(\u6A6B\u7F6E)" : ""}${chg}` : "-"),
          el("td", null, stt),
          el("td", null, `${u.hand_count}/${u.hand_limit}`)
        ));
      }
    }
    renderHand(st, L, A) {
      const me = this.snap && st.you !== null ? st.units[st.you] : null, hand = $("hand");
      hand.replaceChildren();
      const castable = new Map((A ? A.spell : []).map((s) => [s.card, s]));
      $("hand-info").textContent = me ? `(${me.hand_count}/${me.hand_limit})` : "";
      (me?.hand ?? []).forEach((sid, i) => {
        const sp = this.rules.spells[sid];
        const cls = L.discard ? "discard" : this.pending?.kind === "charge" ? "pick" : castable.has(i) && !this.pending ? "ok" : "";
        hand.append(el(
          "div",
          { class: "card " + cls, "data-card": i, style: `border-top:4px solid ${rgb2(sp.color)}`, onclick: () => this.onCard(i, sid) },
          el("b", null, sp.name),
          el("br"),
          el("span", { class: "muted" }, sp.desc)
        ));
      });
    }
    renderActions(L, A) {
      const box = $("actions");
      box.replaceChildren();
      if (!L.your_turn) {
        box.append(el("span", { class: "muted" }, this.snap?.over ? "\u904A\u6232\u5DF2\u7D50\u675F" : "\u7B49\u5F85\u5176\u4ED6\u73A9\u5BB6 / \u96FB\u8166\u884C\u52D5\u2026"));
        return;
      }
      if (L.prayer) {
        box.append(el("span", { class: "muted" }, "\u7948\u9858\u968E\u6BB5\uFF1A\u8ACB\u5728\u756B\u9762\u4E2D\u592E\u7684\u8996\u7A97\u9078\u64C7\u5C6C\u6027\u8207\u6B66\u5668 "), el("button", { id: "btn-open-prayer", onclick: () => {
          this.modalCollapsed = false;
          this.renderModal(L);
        } }, "\u6253\u958B\u8996\u7A97"));
        return;
      }
      if (L.discard) {
        box.append(el("div", { class: "big" }, `\u624B\u724C\u8D85\u904E\u4E0A\u9650\uFF01\u8ACB\u9EDE\u624B\u724C\uFF0C\u68C4\u7F6E ${L.discard.count} \u5F35`));
        return;
      }
      if (!A) return;
      const pend = this.pending;
      const para = (this.snap?.units[this.snap.you ?? 0]?.status ?? {}).paralysis;
      box.append(el("div", null, para ? "\u9EBB\u75FA\u4E2D\uFF1A\u53EA\u80FD\u4F7F\u7528\u6062\u5FA9\u8853 (\u9EC3\u6846\u624B\u724C)\uFF1B\u4E0D\u505A\u4E8B\u7684\u8A71\uFF0C\u7D50\u675F\u5C31\u662F\u4F11\u606F" : `\u884C\u52D5\u968E\u6BB5\uFF1A\u5269 ${A.steps} \u6B65\u3002\u9EDE\u85CD\u8272\u683C\u5B50\u79FB\u52D5\u3001\u7D05\u6846\u6575\u4EBA\u653B\u64CA\uFF1B\u6B66\u5668\u80FD\u529B\u8207\u6CD5\u8853\u7528\u6309\u9215 / \u9EC3\u6846\u624B\u724C`));
      const ab = el("div", { class: "row" }, "\u6B66\u5668\u80FD\u529B\uFF1A");
      A.abilities.forEach((o) => ab.append(el("button", { class: "ability-btn" + (pend && "name" in pend && pend.name === o.name ? " sel" : ""), "data-name": o.name, title: o.text, onclick: () => this.onAbility(o) }, o.label)));
      if (!A.abilities.length) ab.append(el("span", { class: "muted" }, "(\u76EE\u524D\u6C92\u6709\u53EF\u7528\u7684)"));
      box.append(ab);
      const w = this.snap.units[this.snap.you ?? 0].weapon;
      if (w) box.append(el("div", { class: "wdesc" }, ...Object.values(this.rules.weapons[w.wid].ability_text).map((t) => el("div", null, t))));
      if (pend?.kind === "dash") {
        const d = el("div", { class: "row" }, "\u9078\u64C7\u65B9\u5411\uFF1A");
        pend.dirs.forEach((k) => d.append(el("button", { class: "dir-btn", "data-dir": k, onclick: () => this.act({ type: "ability", name: pend.name, dir: k }) }, DIR_LABEL[k])));
        box.append(d);
      }
      if (pend?.kind === "spell-attr") {
        const d = el("div", { class: "row" }, "\u63D0\u5347\u54EA\u4E00\u9805\u5C6C\u6027\uFF1F");
        this.rules.attrs.forEach((a) => d.append(el("button", { class: "spell-attr", "data-attr": a.key, onclick: () => this.act({ type: "spell", card: pend.card, attr: a.key }) }, a.name)));
        box.append(d);
      }
      if (pend?.kind === "spell-alloc") box.append(this.reallocForm(pend.card));
      box.append(el(
        "button",
        { id: "btn-end", class: A.rest ? "rest" : "", title: A.rest ? "\u9019\u56DE\u5408\u9084\u6C92\u505A\u4EFB\u4F55\u4E8B\uFF0C\u7D50\u675F\u5C31\u662F\u4F11\u606F" : "", onclick: () => this.act({ type: "end" }) },
        A.rest ? `\u4F11\u606F (\u56DE\u5FA9 ${A.rest_heal} HP)` : "\u7D50\u675F\u884C\u52D5"
      ));
      if (pend) box.append(el("button", { id: "btn-cancel", onclick: () => {
        this.pending = null;
        this.renderGame();
      } }, "\u53D6\u6D88"));
    }
    reallocForm(card) {
      const me = this.snap.units[this.snap.you ?? 0], total = Object.values(me.base).reduce((a, b) => a + b, 0);
      const d = el("div", { class: "row" }, `\u91CD\u65B0\u5206\u914D\u4E94\u9805\u5C6C\u6027 (\u6BCF\u9805\u81F3\u5C11 1\uFF0C\u7E3D\u548C ${total})\uFF1A`);
      for (const a of this.rules.attrs) d.append(el("label", null, ` ${a.name} `, el("input", { type: "number", min: "1", id: "realloc-" + a.key, value: me.base[a.key], style: "width:52px" })));
      d.append(el("button", { id: "btn-realloc", onclick: () => this.act({ type: "spell", card, alloc: Object.fromEntries(ATTR_KEYS.map((k) => [k, parseInt($("realloc-" + k).value, 10)])) }) }, "\u78BA\u5B9A"));
      return d;
    }
    /** 祈願視窗 (畫面中央、半透明背景) 與棄牌提示 (畫面上方，不擋住手牌) */
    renderModal(L) {
      const modal = $("modal"), box = $("modal-box"), mini = $("mini"), banner = $("banner");
      const active = !!(L.your_turn && L.prayer);
      modal.classList.toggle("hidden", !(active && !this.modalCollapsed));
      mini.classList.toggle("hidden", !(active && this.modalCollapsed));
      box.replaceChildren();
      if (active && !this.modalCollapsed) this.renderPrayer(box, L.prayer);
      const disc = L.your_turn && L.discard;
      banner.classList.toggle("hidden", !disc);
      if (disc) banner.textContent = `\u624B\u724C\u8D85\u904E\u4E0A\u9650\uFF01\u8ACB\u9EDE\u4E0B\u65B9\u624B\u724C\uFF0C\u68C4\u7F6E ${disc.count} \u5F35`;
    }
    renderPrayer(box, p) {
      const P = this.prayer, redo = () => this.renderModal(this.legal);
      box.append(el(
        "div",
        { class: "modal-head" },
        el("h2", null, "\u7948\u9858\u968E\u6BB5\uFF1A\u9078 1 \u9805\u5C6C\u6027 +1\uFF0C\u4E26\u53EF\u9078\u64C7\u4EFB\u4F55\u4E00\u628A\u6B66\u5668 (\u5148\u9078\u985E\u578B)"),
        el("button", { id: "btn-collapse", title: "\u5148\u6536\u8D77\u4F86\u770B\u68CB\u76E4", onclick: () => {
          this.modalCollapsed = true;
          this.renderModal(this.legal);
        } }, "\u6536\u5408 \u25BE")
      ));
      const attrs = el("div", { class: "row" }, "\u5C6C\u6027\uFF1A");
      p.attrs.forEach((a) => attrs.append(el("button", {
        class: "prayer-attr" + (P.attr === a.key ? " sel" : ""),
        "data-attr": a.key,
        onclick: () => {
          P.attr = a.key;
          if (P.weapon && !this.findPrayerWeapon(p, P.weapon)?.wearable_with[a.key]) P.weapon = null;
          redo();
        }
      }, `${a.label} ${a.now}\u2192${a.after}`)));
      box.append(attrs);
      const types = el("div", { class: "row" }, "\u6B66\u5668\u985E\u578B\uFF1A");
      p.types.forEach((t) => types.append(el("button", { class: "prayer-type" + (P.type === t.type ? " sel" : ""), "data-type": t.type, onclick: () => {
        P.type = P.type === t.type ? null : t.type;
        redo();
      } }, t.name)));
      box.append(types);
      const cur = p.types.find((t) => t.type === P.type);
      if (cur) {
        const ws = el("div", { class: "weapon-list" });
        for (const o of cur.weapons) {
          const w = this.rules.weapons[o.wid], ok = !!P.attr && o.wearable_with[P.attr];
          const ic = el("canvas", { width: 36, height: 36, class: "wicon" });
          const ctx = ic.getContext("2d");
          if (ctx) {
            const draw = () => drawWeaponIcon(ctx, o.wid, w.type, w.special, 0, 0, 36);
            draw();
            window.setTimeout(draw, 400);
          }
          ws.append(el(
            "div",
            { class: "wcard" },
            el("div", { class: "wrow" }, ic, el("button", {
              class: "prayer-weapon" + (P.weapon === o.wid ? " sel" : ""),
              "data-wid": o.wid,
              disabled: ok ? null : "disabled",
              onclick: () => {
                P.weapon = P.weapon === o.wid ? null : o.wid;
                redo();
              }
            }, `${w.special ? "\u2605" : ""}${w.name}`)),
            el(
              "div",
              { class: "wdesc" },
              el("div", null, `\u689D\u4EF6 ${w.req_text || "\u7121"}\uFF5C\u5C04\u7A0B ${w.range_text}`),
              ...Object.values(w.ability_text).map((t) => el("div", null, t))
            )
          ));
        }
        box.append(ws);
      }
      box.append(el(
        "button",
        { id: "btn-prayer", disabled: P.attr ? null : "disabled", onclick: () => this.act({ type: "prayer", attr: P.attr, weapon: P.weapon }) },
        P.weapon ? "\u78BA\u8A8D\u7948\u9858 (\u63DB\u6B66\u5668)" : "\u78BA\u8A8D\u7948\u9858 (\u4E0D\u63DB\u6B66\u5668)"
      ));
    }
    findPrayerWeapon(p, wid) {
      for (const t of p.types) for (const w of t.weapons) if (w.wid === wid) return w;
      return void 0;
    }
    // ---------- 操作 ----------
    onAbility(o) {
      if (o.area) return this.act({ type: "ability", name: o.name });
      if (o.targets) {
        this.pending = { kind: "ability", name: o.name, targets: o.targets };
        return this.renderGame();
      }
      if (o.cards) {
        this.pending = { kind: "charge", name: o.name };
        return this.renderGame();
      }
      if (o.dirs) {
        this.pending = { kind: "dash", name: o.name, dirs: o.dirs };
        return this.renderGame();
      }
    }
    onCell(x, y) {
      const st = this.snap, L = this.legal, A = L?.action;
      if (!st || !A || this.board?.busy) return;
      const u = st.units.find((q) => q.alive && q.pos[0] === x && q.pos[1] === y), pend = this.pending;
      if (pend && "targets" in pend) {
        if (u && pend.targets.includes(u.seat)) this.act(pend.kind === "spell-target" ? { type: "spell", card: pend.card, target: u.seat } : { type: "ability", name: pend.name, target: u.seat });
        return;
      }
      if (pend) return;
      if (A.move.some((m) => m.to[0] === x && m.to[1] === y)) this.act({ type: "move", to: [x, y] });
      else if (u && A.attack.includes(u.seat)) this.act({ type: "attack", target: u.seat });
    }
    onCard(i, sid) {
      const L = this.legal, pend = this.pending;
      if (L?.discard) return this.act({ type: "discard", card: i });
      if (pend?.kind === "charge") return this.act({ type: "ability", name: pend.name, card: i });
      const sp = L?.action?.spell.find((s) => s.card === i);
      if (!sp || pend) return;
      const spell = this.rules.spells[sid];
      if (spell.needs === "attr") {
        this.pending = { kind: "spell-attr", card: i };
        return this.renderGame();
      }
      if (spell.needs === "alloc") {
        this.pending = { kind: "spell-alloc", card: i };
        return this.renderGame();
      }
      if (spell.target === "self") return this.act({ type: "spell", card: i });
      this.pending = { kind: "spell-target", card: i, targets: sp.targets };
      this.renderGame();
    }
  };

  // src/main.ts
  var app = new App();
  window.app = app;
  app.init().catch((e) => {
    const t = document.getElementById("toast");
    if (t) {
      t.textContent = "\u8F09\u5165\u5931\u6557\uFF1A" + e.message;
      t.classList.remove("hidden");
    }
  });
})();
