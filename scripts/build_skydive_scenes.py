"""Build 4 self-contained 3B1B HTML/Canvas scenes + portable render_manifest.json
for Episode 4: openai_skydive_realtime_26x_20261215.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_SLUG = "openai_skydive_realtime_26x_20261215"
BUNDLE_DIR = REPO_ROOT / "output" / JOB_SLUG

SHARED_CSS = r"""
:root {
  --bg0: #04070E;
  --cyan: #38BDF8;
  --amber: #F59E0B;
  --coral: #FB7185;
  --emerald: #34D399;
  --text: #F8FAFC;
  --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", -apple-system, sans-serif;
  --font-mono: "SF Mono", "Consolas", "Menlo", "Monaco", monospace;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { width: 1920px; height: 1080px; overflow: hidden; background: var(--bg0); color: var(--text); font-family: var(--font-sans); }
.stage { position: relative; width: 1920px; height: 1080px; overflow: hidden; background: radial-gradient(ellipse 80% 70% at 50% 45%, #0D182E 0%, #050912 68%, #020408 100%); }
canvas#main { position: absolute; inset: 0; width: 1920px; height: 1080px; display: block; }
.hud-top { position: absolute; top: 60px; left: 96px; right: 96px; display: flex; justify-content: space-between; align-items: center; pointer-events: none; z-index: 20; }
.chapter-pill { display: inline-flex; align-items: center; gap: 12px; padding: 10px 22px; border-radius: 999px; background: rgba(10, 18, 34, 0.78); border: 1px solid rgba(56, 189, 248, 0.28); font-size: 22px; font-weight: 600; color: #E2E8F0; }
.chapter-dot { width: 10px; height: 10px; border-radius: 50%; background: var(--cyan); box-shadow: 0 0 12px var(--cyan); }
.brand-tag { font-family: var(--font-mono); font-size: 20px; font-weight: 600; color: rgba(148, 163, 184, 0.82); letter-spacing: 0.08em; padding: 8px 18px; border-radius: 8px; background: rgba(10, 18, 34, 0.62); border: 1px solid rgba(148, 163, 184, 0.18); }
.hud-sub-wrap { position: absolute; left: 108px; right: 108px; bottom: 68px; display: flex; justify-content: center; pointer-events: none; z-index: 30; }
.hud-sub-pill { padding: 12px 30px; border-radius: 10px; background: rgba(4, 7, 14, 0.82); border: 1px solid rgba(148, 163, 184, 0.20); font-size: 33px; font-weight: 600; line-height: 1.34; color: #F8FAFC; text-align: center; text-shadow: 0 2px 10px rgba(0,0,0,0.9); max-width: 1580px; opacity: 0; }
.sub-hl { color: #F59E0B; font-weight: 800; }
.sub-hl-coral { color: #FB7185; font-weight: 800; }
.sub-hl-cyan { color: #38BDF8; font-weight: 800; }
"""

SHARED_JS = r"""
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const lerp = (a, b, t) => a + (b - a) * clamp(t, 0, 1);
const easeOutCubic = (t) => 1 - Math.pow(1 - clamp(t, 0, 1), 3);
const easeInOutCubic = (t) => { const x = clamp(t, 0, 1); return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2; };
function escapeHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
const CORAL_W = new Set(["卡顿的PPT", "次次扑空", "串联死锁", "二百五十毫秒", "强制降速停泊"]);
const CYAN_W = new Set(["二十六倍", "时间维度", "连续桌面视频流", "增量变化", "三条平行光轨", "半空掰弯", "硬件级中断"]);
function renderSub(tSec, cues) {
  const pill = document.getElementById("hud-sub-pill");
  let active = null;
  for (const c of cues) { if (tSec >= c.start_sec - 0.04 && tSec <= c.end_sec + 0.14) { active = c; break; } }
  if (!active) { pill.style.opacity = "0"; return; }
  const fi = easeOutCubic((tSec - (active.start_sec - 0.04)) / 0.14);
  const fo = easeOutCubic(((active.end_sec + 0.14) - tSec) / 0.12);
  pill.style.opacity = Math.min(fi, fo).toFixed(3);
  let html = escapeHtml(active.text);
  for (const w of (active.highlights || [])) {
    const cls = CORAL_W.has(w) ? "sub-hl-coral" : (CYAN_W.has(w) ? "sub-hl-cyan" : "sub-hl");
    html = html.replace(escapeHtml(w), `<span class="${cls}">${escapeHtml(w)}</span>`);
  }
  pill.innerHTML = html;
}
function drawGrid(ctx, alpha = 0.055) {
  ctx.save(); ctx.strokeStyle = `rgba(148,163,184,${alpha})`; ctx.lineWidth = 1;
  for (let x = 96; x <= 1824; x += 64) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 1080); ctx.stroke(); }
  for (let y = 54; y <= 1026; y += 64) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(1920, y); ctx.stroke(); }
  ctx.restore();
}
function drawRoundedRect(ctx, x, y, w, h, r) {
  ctx.beginPath(); ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r); ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}
"""


def wrap_html(ch: str, tag: str, act_meta: dict[str, Any], js: str) -> str:
    cfg = json.dumps({"act_id": act_meta["act_id"], "duration_frames": act_meta["duration_frames"], "duration_sec": act_meta["duration_sec"], "cues": act_meta["cues"]}, ensure_ascii=False)
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="UTF-8" /><title>{act_meta["act_id"]}</title><style>{SHARED_CSS}</style></head>
<body><div class="stage"><canvas id="main" width="1920" height="1080"></canvas>
<div class="hud-top"><div class="chapter-pill"><span class="chapter-dot"></span><span>{ch}</span></div><div class="brand-tag">{tag}</div></div>
<div class="hud-sub-wrap"><div id="hud-sub-pill" class="hud-sub-pill"></div></div></div>
<script>const CFG = {cfg};{SHARED_JS}{js}
window.seekFrame = function(frame, fps, props) {{ const f = Math.max(0, Number(frame)||0); const r = Number(fps)||30; const t = f/r; drawScene(t, f, r); renderSub(t, CFG.cues); }};
window.seekFrame(0, 30, {{}});</script></body></html>"""


ACT1_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  const lx = 120, rx = 995, py = 210, pw = 805, ph = 580;

  ctx.save();
  // LEFT: Legacy Discrete Screenshot CUA
  drawRoundedRect(ctx, lx, py, pw, ph, 22);
  ctx.fillStyle = "rgba(16, 11, 18, 0.90)"; ctx.fill();
  ctx.strokeStyle = "rgba(251, 113, 133, 0.50)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#FB7185";
  ctx.fillText("传统截图式 Computer Use（离散 PPT 模式）", lx + 32, py + 52);
  ctx.font = "600 20px monospace"; ctx.fillStyle = "#94A3B8";
  ctx.fillText("SCREENSHOT → WAIT 3.0s → CLICK → FREEZE", lx + 32, py + 88);

  // 3 Stuttering broken frames
  const stepIdx = Math.floor(tSec / 2.5) % 3;
  for (let i = 0; i < 3; i++) {
    const fx = lx + 55 + i * 245, fy = py + 175;
    drawRoundedRect(ctx, fx, fy, 200, 145, 14);
    ctx.fillStyle = i === stepIdx ? "rgba(251,113,133,0.25)" : "rgba(30,41,59,0.55)"; ctx.fill();
    ctx.strokeStyle = i === stepIdx ? "#FB7185" : "rgba(148,163,184,0.28)"; ctx.lineWidth = 2; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "700 22px monospace"; ctx.fillStyle = i === stepIdx ? "#FB7185" : "#64748B";
    ctx.fillText(`FRAME #${i + 1}`, fx + 100, fy + 64);
    ctx.font = "600 19px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#94A3B8";
    ctx.fillText(i === stepIdx ? "停顿推理中..." : "静止黑区", fx + 100, fy + 105);
  }
  ctx.textAlign = "center";
  ctx.font = "800 56px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("1× BASELINE", lx + pw / 2, py + 475);
  ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#94A3B8";
  ctx.fillText("每步盲等数秒 · 高动态界面极易点偏", lx + pw / 2, py + 525);
  ctx.textAlign = "left";

  // RIGHT: OpenAI Skydive Continuous Video Stream
  drawRoundedRect(ctx, rx, py, pw, ph, 22);
  ctx.fillStyle = "rgba(7, 17, 32, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 3; ctx.stroke();

  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("OpenAI Skydive（macOS 连续视频流控制环）", rx + 32, py + 52);
  ctx.font = "600 20px monospace"; ctx.fillStyle = "#34D399";
  ctx.fillText("CONTINUOUS VIDEO STREAM · REAL-TIME ACTION LOOP", rx + 32, py + 88);

  // Smooth glowing ribbon with 26 trailing afterimages
  const cx0 = rx + 85, cy0 = py + 260;
  for (let k = 0; k < 26; k++) {
    const u = k / 25;
    const x = cx0 + u * 635;
    const y = cy0 + Math.sin(u * Math.PI * 2.5 - tSec * 4.5) * 75;
    ctx.fillStyle = `rgba(56, 189, 248, ${(0.12 + 0.85 * u).toFixed(2)})`;
    ctx.beginPath(); ctx.arc(x, y, 5 + 9 * u, 0, Math.PI * 2); ctx.fill();
  }

  ctx.textAlign = "center";
  ctx.font = "800 68px monospace"; ctx.fillStyle = "#34D399";
  ctx.fillText("26× SPEEDUP", rx + pw / 2, py + 475);
  ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
  ctx.fillText("官方实测对比传统 CUA · 改写时间采样几何", rx + pw / 2, py + 525);
  ctx.restore();
}
"""


ACT2_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  const cycle = (tSec % 4.0) / 4.0;
  const flash = (tSec % 2.0) < 0.18;

  ctx.save();
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("物理直觉：每 2 秒闪一次频闪灯，去接一颗高速飞球", 140, 180);

  // Arena box
  const ax = 140, ay = 220, aw = 1640, ah = 540;
  drawRoundedRect(ctx, ax, ay, aw, ah, 22);
  ctx.fillStyle = flash ? "rgba(248, 250, 252, 0.10)" : "rgba(6, 10, 18, 0.92)"; ctx.fill();
  ctx.strokeStyle = flash ? "#F8FAFC" : "rgba(148,163,184,0.28)"; ctx.lineWidth = 2.5; ctx.stroke();

  // True continuous parabola (dashed faint)
  ctx.strokeStyle = "rgba(56, 189, 248, 0.35)"; ctx.lineWidth = 3; ctx.setLineDash([10, 8]);
  ctx.beginPath();
  for (let i = 0; i <= 60; i++) {
    const u = i / 60;
    const x = ax + 140 + u * 1340;
    const y = ay + 440 - 340 * Math.sin(u * Math.PI);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
  ctx.setLineDash([]);

  // Actual Ball Position (moving continuously)
  const bx = ax + 140 + cycle * 1340;
  const by = ay + 440 - 340 * Math.sin(cycle * Math.PI);
  ctx.fillStyle = "#38BDF8";
  ctx.beginPath(); ctx.arc(bx, by, 22, 0, Math.PI * 2); ctx.fill();
  ctx.font = "700 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("真实画面状态 (t)", bx + 30, by + 8);

  // Stale Snapshot Position (quantized to 0.5 steps — always lagging behind!)
  const staleU = Math.floor(cycle * 2) / 2;
  const sx = ax + 140 + staleU * 1340;
  const sy = ay + 440 - 340 * Math.sin(staleU * Math.PI);
  ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 4;
  ctx.beginPath(); ctx.arc(sx, sy, 34, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(sx - 44, sy); ctx.lineTo(sx + 44, sy); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(sx, sy - 44); ctx.lineTo(sx, sy + 44); ctx.stroke();

  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#FB7185";
  ctx.fillText("Agent 旧截图瞄准点（次次扑空）", sx - 60, sy - 50);

  // Error vector between stale aim and real ball
  ctx.strokeStyle = "rgba(251, 113, 133, 0.75)"; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(sx, sy); ctx.lineTo(bx, by); ctx.stroke();

  // Bottom status bar inside arena
  drawRoundedRect(ctx, ax + 40, ay + ah - 82, aw - 80, 54, 12);
  ctx.fillStyle = "rgba(251, 113, 133, 0.14)"; ctx.fill();
  ctx.textAlign = "center";
  ctx.font = "700 23px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("SERIAL DEADLOCK: CAPTURE(400ms) → ENCODE(800ms) → LLM(1600ms) → STALE CLICK", ax + aw / 2, ay + ah - 48);
  ctx.restore();
}
"""


ACT3_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  // Voice interrupt pulse peaks around t=10s..18s
  const interrupt = easeInOutCubic((tSec - 10.0) / 1.5);

  const lanes = [
    { label: "VIDEO STREAM", sub: "增量桌面视频流", y: 300, col: "#38BDF8" },
    { label: "ACTION STREAM", sub: "实时光标动作轨", y: 510, col: "#34D399" },
    { label: "VOICE STREAM", sub: "全双工语音打断", y: 720, col: "#F59E0B" },
  ];

  ctx.save();
  ctx.font = "800 30px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("Skydive 三轨全双工控制环（类比汽车 L2 辅助驾驶）", 140, 185);

  lanes.forEach((ln, idx) => {
    // Left badge
    drawRoundedRect(ctx, 130, ln.y - 52, 260, 104, 16);
    ctx.fillStyle = "rgba(10, 18, 34, 0.92)"; ctx.fill();
    ctx.strokeStyle = ln.col; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "800 22px monospace"; ctx.fillStyle = ln.col;
    ctx.fillText(ln.label, 260, ln.y - 10);
    ctx.font = "600 21px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#E2E8F0";
    ctx.fillText(ln.sub, 260, ln.y + 28);

    // Track wave
    ctx.strokeStyle = ln.col; ctx.lineWidth = 4;
    ctx.beginPath();
    for (let x = 0; x <= 1340; x += 8) {
      const wx = 430 + x;
      let wy = ln.y;
      if (idx === 0) {
        wy += Math.sin(x * 0.02 - tSec * 5.0) * 26 + Math.cos(x * 0.05 - tSec * 3.0) * 10;
      } else if (idx === 1) {
        // Action curve bends sharply upward/downward when voice interrupt hits at x > 620
        const bend = x > 620 ? Math.min(1, (x - 620) / 180) * (-62 * interrupt) : 0;
        wy += Math.sin(x * 0.015 - tSec * 4.0) * 16 + bend;
      } else {
        // Voice pulse spike centered around x=620
        const dist = Math.abs(x - 620);
        const env = Math.exp(-(dist * dist) / (2 * 95 * 95)) * interrupt;
        wy += Math.sin(x * 0.14 - tSec * 12.0) * 55 * env;
      }
      if (x === 0) ctx.moveTo(wx, wy); else ctx.lineTo(wx, wy);
    }
    ctx.stroke();
  });

  // Interrupt vertical coupling beam
  if (interrupt > 0.15) {
    ctx.globalAlpha = interrupt;
    ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 3; ctx.setLineDash([8, 6]);
    ctx.beginPath(); ctx.moveTo(430 + 620, 720); ctx.lineTo(430 + 620, 448); ctx.stroke();
    ctx.setLineDash([]);
    drawRoundedRect(ctx, 430 + 650, 392, 465, 62, 14);
    ctx.fillStyle = "rgba(245, 158, 11, 0.18)"; ctx.fill();
    ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 2; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F59E0B";
    ctx.fillText("语音「别点那个」→ 动作曲线半空掰弯！", 430 + 650 + 232, 431);
  }
  ctx.restore();
}
"""


ACT4_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  const carT = easeInOutCubic((tSec % 7.0) / 3.5);
  const stopX = lerp(240, 1060, carT);

  ctx.save();
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("人机控制权状态机：当 AI 手速快过人类 250ms 视觉极限", 140, 185);

  // Top Metric Comparison Bar
  drawRoundedRect(ctx, 140, 235, 780, 115, 18);
  ctx.fillStyle = "rgba(56,189,248,0.12)"; ctx.fill();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 2; ctx.stroke();
  ctx.font = "700 22px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("SKYDIVE ACTION LATENCY", 175, 276);
  ctx.font = "800 42px monospace"; ctx.fillStyle = "#34D399";
  ctx.fillText("< 100 ms（毫秒级连招）", 175, 326);

  drawRoundedRect(ctx, 980, 235, 800, 115, 18);
  ctx.fillStyle = "rgba(251,113,133,0.12)"; ctx.fill();
  ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 2; ctx.stroke();
  ctx.font = "700 22px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("HUMAN VISUAL REACTION FLOOR", 1015, 276);
  ctx.font = "800 42px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("≈ 250 ms（人类眨眼极限）", 1015, 326);

  // High-Speed Track + Red Irreversible Gate
  const ty = 540;
  ctx.strokeStyle = "#34D399"; ctx.lineWidth = 10;
  ctx.beginPath(); ctx.moveTo(180, ty); ctx.lineTo(1160, ty); ctx.stroke();

  ctx.strokeStyle = "rgba(251,113,133,0.45)"; ctx.lineWidth = 10; ctx.setLineDash([14, 10]);
  ctx.beginPath(); ctx.moveTo(1160, ty); ctx.lineTo(1740, ty); ctx.stroke();
  ctx.setLineDash([]);

  // Moving AI Agent Capsule decelerating before Gate
  drawRoundedRect(ctx, stopX - 80, ty - 34, 160, 68, 16);
  ctx.fillStyle = carT > 0.85 ? "#F59E0B" : "#34D399"; ctx.fill();
  ctx.textAlign = "center";
  ctx.font = "800 23px monospace"; ctx.fillStyle = "#04070E";
  ctx.fillText(carT > 0.85 ? "HOLDING" : "AI AGENT", stopX, ty + 8);

  // Red Irreversible Operation Gate
  ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 6;
  ctx.beginPath(); ctx.moveTo(1180, ty - 110); ctx.lineTo(1180, ty + 110); ctx.stroke();

  drawRoundedRect(ctx, 1220, ty - 95, 520, 190, 20);
  ctx.fillStyle = "rgba(26, 10, 16, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 3; ctx.stroke();
  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#FB7185";
  ctx.fillText("不可逆操作安全闸门", 1480, ty - 42);
  ctx.font = "600 23px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#E2E8F0";
  ctx.fillText("支付付款 · 删除文件 · 发送消息", 1480, ty + 8);
  ctx.font = "700 21px monospace"; ctx.fillStyle = "#F59E0B";
  ctx.fillText("FORCE BRAKE → HUMAN CONFIRMATION", 1480, ty + 58);

  // Bottom Hardware Override Pill
  drawRoundedRect(ctx, 140, 725, 1640, 88, 16);
  ctx.fillStyle = "rgba(9, 18, 34, 0.92)"; ctx.fill();
  ctx.strokeStyle = "rgba(56, 189, 248, 0.50)"; ctx.lineWidth = 2; ctx.stroke();
  ctx.font = "800 27px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("硬件级刹车片：物理微动鼠标 / 双击 ESC → 0.01s 立即抢回最高控制权", 960, 778);
  ctx.restore();
}
"""


def main() -> None:
    timeline = json.loads((BUNDLE_DIR / "_audio_timeline.json").read_text(encoding="utf-8"))
    (BUNDLE_DIR / "scenes").mkdir(parents=True, exist_ok=True)
    scripts = {
        "act1_26x_split": ("01 · 26 倍鸿沟：从 PPT 到实时直播", "OPENAI SKYDIVE · 3B1B LAB", ACT1_JS),
        "act2_strobe_ball": ("02 · 频闪灯下接飞球与离散死锁", "DISCRETE SAMPLING BLINDNESS", ACT2_JS),
        "act3_three_streams": ("03 · 三轨并行全双工控制环", "REAL-TIME MULTIMODAL LOOP", ACT3_JS),
        "act4_250ms_brake": ("04 · 250ms 物理边界与人机刹车片", "HUMAN-IN-THE-LOOP SAFETY", ACT4_JS),
    }
    manifest_acts = []
    for act in timeline["acts"]:
        aid = act["act_id"]
        ch, tag, js = scripts[aid]
        rel = f"scenes/{aid}.html"
        (BUNDLE_DIR / rel).write_text(wrap_html(ch, tag, act, js), encoding="utf-8")
        manifest_acts.append({"act_id": aid, "mode": "opaque_html", "html_path": rel, "duration_frames": act["duration_frames"], "props": {}, "transition_in": act["transition_in"], "transition_sec": act["transition_sec"]})

    manifest = {
        "schema_version": 1, "project_name": timeline["project_name"], "job_slug": JOB_SLUG, "trace_id": timeline["trace_id"],
        "width": 1920, "height": 1080, "fps": timeline["fps"], "render_mode": "final", "encoder": "auto", "alpha_codec": "qtrle",
        "crf": 19, "preset": "medium", "workers": 4, "acts": manifest_acts,
        "audio": {"master_audio_path": "audio/master.m4a", "target_lufs": -14.0, "audio_bitrate": "192k"},
        "color_grade": {"enabled": True, "brightness": 0.0, "contrast": 1.04, "saturation": 1.06, "gamma": 1.0, "vignette": 0.18, "grain": 4.0},
        "subtitles": timeline["subtitles"], "contact_sheet_cols": 4, "contact_sheet_rows": 3, "cover_time_sec": 12.0,
    }
    (BUNDLE_DIR / "render_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(BUNDLE_DIR / "_audio_work", ignore_errors=True)
    print(f"[OK] Built Skydive bundle at {BUNDLE_DIR}")


if __name__ == "__main__":
    main()
