"""Build 4 self-contained 3B1B HTML/Canvas scenes + portable render_manifest.json
for Episode 3: apple_intel_cn_6gb_lora_20261215.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_SLUG = "apple_intel_cn_6gb_lora_20261215"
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
const CORAL_W = new Set(["瞬间杀光后台", "内存带宽墙", "搬运通道太窄", "物理缝隙"]);
const CYAN_W = new Set(["低比特量化", "丝滑流动", "三B通用底座", "动态LoRA", "低秩矩阵A和B", "毫秒级热插拔", "一底多挂", "数据不出手机"]);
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

  const prog = easeOutCubic(tSec / 6.0);
  const pulse = 0.7 + 0.3 * Math.sin(tSec * 4.0);

  ctx.save();
  // Left Card: iOS 27.3 Download Progress Card
  const lx = 140, ly = 215, lw = 640, lh = 560;
  drawRoundedRect(ctx, lx, ly, lw, lh, 24);
  ctx.fillStyle = "rgba(9, 16, 30, 0.90)"; ctx.fill();
  ctx.strokeStyle = "rgba(56, 189, 248, 0.40)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "700 22px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("2026.12.15 · iOS 27.3 CHINA MAINLAND", lx + 36, ly + 56);
  ctx.font = "800 38px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("Apple Intelligence 本地模型", lx + 36, ly + 116);

  // Progress bar
  const bx = lx + 36, by = ly + 175, bw = lw - 72, bh = 32;
  drawRoundedRect(ctx, bx, by, bw, bh, 16);
  ctx.fillStyle = "rgba(148,163,184,0.18)"; ctx.fill();
  drawRoundedRect(ctx, bx, by, bw * (0.25 + 0.75 * prog), bh, 16);
  const g = ctx.createLinearGradient(bx, by, bx + bw, by);
  g.addColorStop(0, "#38BDF8"); g.addColorStop(1, "#F59E0B");
  ctx.fillStyle = g; ctx.fill();

  ctx.font = "800 46px monospace"; ctx.fillStyle = "#F59E0B";
  ctx.fillText(`${(6.2 * (0.25 + 0.75 * prog)).toFixed(1)} GB`, lx + 36, ly + 286);
  ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#94A3B8";
  ctx.fillText("端侧常驻权重包（含基础底座 + 多任务适配器）", lx + 36, ly + 336);

  // 4 Feature chips
  const feats = ["写作工具", "通知摘要", "照片消除", "实时翻译"];
  feats.forEach((ft, i) => {
    const fx = lx + 36 + (i % 2) * 285, fy = ly + 382 + Math.floor(i / 2) * 72;
    drawRoundedRect(ctx, fx, fy, 265, 56, 12);
    ctx.fillStyle = "rgba(56,189,248,0.12)"; ctx.fill();
    ctx.strokeStyle = "rgba(56,189,248,0.35)"; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "700 23px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#E2E8F0";
    ctx.fillText(ft, fx + 132, fy + 36);
  });
  ctx.textAlign = "left";

  // Right Side: Physical RAM Cross-Section Block
  const rx = 860, ry = 215, rw = 920, rh = 560;
  drawRoundedRect(ctx, rx, ry, rw, rh, 24);
  ctx.fillStyle = "rgba(8, 13, 24, 0.92)"; ctx.fill();
  ctx.strokeStyle = "rgba(148,163,184,0.30)"; ctx.lineWidth = 2; ctx.stroke();

  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("iPhone 统一运行内存（RAM）物理剖面", rx + 36, ry + 54);

  const blocks = [
    { label: "iOS 系统内核 & 图形缓冲区", h: 115, col: "#475569", pct: "2.4 GB" },
    { label: "微信 / 社交 / 常驻前台 App", h: 120, col: "#334155", pct: "2.5 GB" },
    { label: "高清相机管线 & 后台缓存", h: 105, col: "#1E293B", pct: "1.9 GB" },
  ];
  let curY = ry + 86;
  blocks.forEach((b) => {
    drawRoundedRect(ctx, rx + 36, curY, rw - 72, b.h - 10, 12);
    ctx.fillStyle = b.col; ctx.fill();
    ctx.strokeStyle = "rgba(148,163,184,0.28)"; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#E2E8F0";
    ctx.fillText(b.label, rx + 62, curY + (b.h - 10) / 2 + 8);
    ctx.textAlign = "right"; ctx.font = "700 24px monospace"; ctx.fillStyle = "#94A3B8";
    ctx.fillText(b.pct, rx + rw - 62, curY + (b.h - 10) / 2 + 8);
    ctx.textAlign = "left";
    curY += b.h;
  });

  // Glowing Narrow AI Slit at Bottom
  const slitH = 92;
  drawRoundedRect(ctx, rx + 36, curY + 8, rw - 72, slitH, 14);
  ctx.fillStyle = `rgba(56, 189, 248, ${(0.16 + 0.14 * pulse).toFixed(2)})`; ctx.fill();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 3; ctx.stroke();
  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("★ 留给端侧 AI 常驻的发光窄缝", rx + 62, curY + 62);
  ctx.textAlign = "right"; ctx.font = "800 26px monospace"; ctx.fillStyle = "#F59E0B";
  ctx.fillText("STRICT RAM BUDGET", rx + rw - 62, curY + 62);
  ctx.restore();
}
"""


ACT2_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  ctx.save();
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("大模型推理物理瓶颈：内存带宽墙（每秒权重搬运通道）", 140, 180);

  // Top Pipe: 6GB Legacy iPhone (Jammed FP16 blocks)
  const px = 140, py1 = 235, pw = 1640, ph = 240;
  drawRoundedRect(ctx, px, py1, pw, ph, 20);
  ctx.fillStyle = "rgba(18, 10, 16, 0.90)"; ctx.fill();
  ctx.strokeStyle = "rgba(251, 113, 133, 0.65)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "800 26px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#FB7185";
  ctx.fillText("6GB 老机型（如 iPhone 15 标准版）— 狭窄通道权重堵死", px + 32, py1 + 46);

  // Narrow pipe throat
  const pipeY1 = py1 + 92, pipeH1 = 96;
  ctx.strokeStyle = "rgba(251,113,133,0.45)"; ctx.lineWidth = 3;
  ctx.strokeRect(px + 280, pipeY1, 1040, pipeH1);

  // Jammed red blocks piling up
  for (let i = 0; i < 8; i++) {
    const jitter = Math.sin(tSec * 8 + i) * 3;
    const bx = px + 300 + i * 74 + jitter;
    drawRoundedRect(ctx, bx, pipeY1 + 14, 62, 68, 8);
    ctx.fillStyle = "rgba(251, 113, 133, 0.80)"; ctx.fill();
  }
  ctx.font = "800 24px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("RAM", px + 115, pipeY1 + 56);
  ctx.fillText("NPU 饥饿空等", px + 1350, pipeY1 + 56);

  // Bottom Pipe: 8GB+ Unified Memory + 2-bit/4-bit Quantization (Smooth High-Speed Stream)
  const py2 = 525;
  drawRoundedRect(ctx, px, py2, pw, ph, 20);
  ctx.fillStyle = "rgba(8, 18, 34, 0.92)"; ctx.fill();
  ctx.strokeStyle = "rgba(56, 189, 248, 0.65)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "800 26px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("8GB+ 统一内存 + 混合低比特量化 — 权重流束畅通无阻", px + 32, py2 + 46);

  const pipeY2 = py2 + 86, pipeH2 = 112;
  ctx.strokeStyle = "rgba(56,189,248,0.45)"; ctx.lineWidth = 3;
  ctx.strokeRect(px + 280, pipeY2, 1040, pipeH2);

  // Fast flowing sleek quantized packets
  for (let lane = 0; lane < 2; lane++) {
    for (let i = 0; i < 9; i++) {
      const flow = ((tSec * 320 + i * 120 + lane * 60) % 980);
      const bx = px + 295 + flow;
      const by = pipeY2 + 16 + lane * 46;
      drawRoundedRect(ctx, bx, by, 44, 34, 6);
      ctx.fillStyle = lane === 0 ? "#38BDF8" : "#34D399"; ctx.fill();
    }
  }
  ctx.font = "800 24px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("8GB+ RAM", px + 85, pipeY2 + 64);
  ctx.fillStyle = "#34D399";
  ctx.fillText("NPU 满速吐字", px + 1350, pipeY2 + 64);
  ctx.restore();
}
"""


ACT3_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  // Cycle active LoRA magazine every 5 seconds
  const mags = [
    { name: "LoRA #1 · 写作润色", col: "#38BDF8", size: "38 MB" },
    { name: "LoRA #2 · 通知摘要", col: "#F59E0B", size: "32 MB" },
    { name: "LoRA #3 · 照片消除", col: "#34D399", size: "44 MB" },
  ];
  const idx = Math.floor(tSec / 5.5) % 3;
  const active = mags[idx];
  const localT = (tSec % 5.5);
  const slideIn = easeOutCubic(localT / 0.7);

  ctx.save();
  // Left: Frozen 3B Base Matrix W0
  const wx = 170, wy = 240, ww = 420, wh = 420;
  drawRoundedRect(ctx, wx, wy, ww, wh, 20);
  ctx.fillStyle = "rgba(30, 41, 59, 0.88)"; ctx.fill();
  ctx.strokeStyle = "rgba(148, 163, 184, 0.55)"; ctx.lineWidth = 3; ctx.stroke();

  // Subtle matrix grid inside W0
  ctx.strokeStyle = "rgba(148,163,184,0.16)"; ctx.lineWidth = 1;
  for (let i = 1; i < 6; i++) {
    ctx.beginPath(); ctx.moveTo(wx + i * 70, wy + 20); ctx.lineTo(wx + i * 70, wy + wh - 20); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(wx + 20, wy + i * 70); ctx.lineTo(wx + ww - 20, wy + i * 70); ctx.stroke();
  }
  ctx.textAlign = "center";
  ctx.font = "800 54px monospace"; ctx.fillStyle = "#E2E8F0";
  ctx.fillText("W₀", wx + ww / 2, wy + 200);
  ctx.font = "700 26px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#94A3B8";
  ctx.fillText("常驻 3B 通用基础底座", wx + ww / 2, wy + 260);
  ctx.font = "600 22px monospace"; ctx.fillStyle = "#64748B";
  ctx.fillText("FROZEN BASE WEIGHTS", wx + ww / 2, wy + 305);

  // Plus Sign
  ctx.font = "800 68px monospace"; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("+", 680, 470);

  // Center-Right: Thin Low-Rank Matrices A (tall & thin) x B (wide & thin)
  const dropY = lerp(-80, 0, slideIn);
  const ax = 770, ay = 240 + dropY, aw = 82, ah = 420;
  drawRoundedRect(ctx, ax, ay, aw, ah, 14);
  ctx.fillStyle = active.col; ctx.fill();
  ctx.font = "800 36px monospace"; ctx.fillStyle = "#04070E";
  ctx.fillText("A", ax + aw / 2, ay + ah / 2 + 12);

  ctx.font = "800 44px monospace"; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("×", 905, 465 + dropY);

  const bx = 955, by = 410 + dropY, bw = 420, bh = 82;
  drawRoundedRect(ctx, bx, by, bw, bh, 14);
  ctx.fillStyle = active.col; ctx.fill();
  ctx.font = "800 36px monospace"; ctx.fillStyle = "#04070E";
  ctx.fillText("B", bx + bw / 2, by + bh / 2 + 12);

  // Active LoRA callout
  ctx.font = "800 30px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = active.col;
  ctx.fillText(active.name, 1165, 315 + dropY);
  ctx.font = "700 24px monospace"; ctx.fillStyle = "#CBD5E1";
  ctx.fillText(`ΔW = A × B  |  仅占 ${active.size}（毫秒级热插拔）`, 1165, 360 + dropY);

  // Right Magazine Rack showing all 3 cartridges
  const rx = 1455, ry = 240, rw = 330;
  ctx.textAlign = "left";
  ctx.font = "700 22px monospace"; ctx.fillStyle = "#94A3B8";
  ctx.fillText("ADAPTER MAGAZINE RACK", rx, ry - 18);

  mags.forEach((m, i) => {
    const my = ry + i * 145;
    const isSel = i === idx;
    drawRoundedRect(ctx, rx, my, rw, 120, 16);
    ctx.fillStyle = isSel ? "rgba(15, 29, 54, 0.95)" : "rgba(10, 16, 28, 0.72)"; ctx.fill();
    ctx.strokeStyle = isSel ? m.col : "rgba(148,163,184,0.22)"; ctx.lineWidth = isSel ? 3 : 1.5; ctx.stroke();
    ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = isSel ? m.col : "#94A3B8";
    ctx.fillText(m.name, rx + 24, my + 52);
    ctx.font = "600 20px monospace"; ctx.fillStyle = isSel ? "#F8FAFC" : "#64748B";
    ctx.fillText(isSel ? `● LOADED (${m.size})` : `○ STANDBY (${m.size})`, rx + 24, my + 90);
  });

  // Bottom Summary Formula Bar
  drawRoundedRect(ctx, 170, 720, 1615, 92, 16);
  ctx.fillStyle = "rgba(8, 16, 30, 0.90)"; ctx.fill();
  ctx.strokeStyle = "rgba(56,189,248,0.40)"; ctx.lineWidth = 2; ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("一底多挂几何魔法：1 个 3B 底座 + N 片 30MB 低秩弹夹 = 十项系统级 AI 零杀后台", 977, 775);
  ctx.restore();
}
"""


ACT4_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  const pulse = (tSec * 0.9) % 1.0;

  ctx.save();
  // Left Node: User Prompt
  const ux = 160, uy = 420, uw = 280, uh = 170;
  drawRoundedRect(ctx, ux, uy, uw, uh, 20);
  ctx.fillStyle = "rgba(10, 18, 34, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 2.5; ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("用户指令 / 屏幕内容", ux + uw / 2, uy + 72);
  ctx.font = "600 21px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("INTENT ROUTER", ux + uw / 2, uy + 120);

  // Center Ring: On-Device Silicon Loop (Green Privacy Circle)
  const cx = 870, cy = 505;
  ctx.strokeStyle = "#34D399"; ctx.lineWidth = 4;
  ctx.beginPath(); ctx.arc(cx, cy, 215, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = "rgba(52, 211, 153, 0.10)";
  ctx.beginPath(); ctx.arc(cx, cy, 215, 0, Math.PI * 2); ctx.fill();

  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#34D399";
  ctx.fillText("端侧芯片内循环", cx, cy - 52);
  ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("改写 · 摘要 · 照片消除", cx, cy + 6);
  ctx.font = "700 22px monospace"; ctx.fillStyle = "#34D399";
  ctx.fillText("100% ON-DEVICE · 数据不出手机", cx, cy + 62);

  // Right Box: Cloud Qwen Encrypted Channel
  const qx = 1320, qy = 335, qw = 450, qh = 340;
  drawRoundedRect(ctx, qx, qy, qw, qh, 22);
  ctx.fillStyle = "rgba(22, 16, 10, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 3; ctx.stroke();
  ctx.font = "700 21px monospace"; ctx.fillStyle = "#F59E0B";
  ctx.fillText("ENCRYPTED CLOUD CHANNEL", qx + qw / 2, qy + 56);
  ctx.font = "800 34px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("本土合作 · 阿里千问云端", qx + qw / 2, qy + 125);
  ctx.font = "600 23px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
  ctx.fillText("· 开放世界知识问答", qx + qw / 2, qy + 195);
  ctx.fillText("· 复杂跨模态深度推理", qx + qw / 2, qy + 245);
  ctx.fillText("· 显式授权加密传输", qx + qw / 2, qy + 295);

  // Animated Beams
  ctx.strokeStyle = "#34D399"; ctx.lineWidth = 4;
  ctx.beginPath(); ctx.moveTo(ux + uw, 505); ctx.lineTo(cx - 215, 505); ctx.stroke();
  const px1 = lerp(ux + uw, cx - 215, pulse);
  ctx.fillStyle = "#FFFFFF"; ctx.beginPath(); ctx.arc(px1, 505, 7, 0, Math.PI * 2); ctx.fill();

  ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 4; ctx.setLineDash([10, 8]);
  ctx.beginPath(); ctx.moveTo(cx + 215, 505); ctx.lineTo(qx, 505); ctx.stroke();
  ctx.setLineDash([]);
  const px2 = lerp(cx + 215, qx, pulse);
  ctx.fillStyle = "#F59E0B"; ctx.beginPath(); ctx.arc(px2, 505, 7, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}
"""


def main() -> None:
    timeline = json.loads((BUNDLE_DIR / "_audio_timeline.json").read_text(encoding="utf-8"))
    (BUNDLE_DIR / "scenes").mkdir(parents=True, exist_ok=True)
    scripts = {
        "act1_ram_slit": ("01 · 6.2GB 进度条与内存发光窄缝", "APPLE INTELLIGENCE CN · 3B1B LAB", ACT1_JS),
        "act2_bandwidth_wall": ("02 · 物理死局：内存带宽墙", "MEMORY BANDWIDTH WALL", ACT2_JS),
        "act3_lora_magazine": ("03 · 动态 LoRA 低秩换弹夹", "DYNAMIC LORA ADAPTERS", ACT3_JS),
        "act4_qwen_routing": ("04 · 国行端云三级隐私路由", "ON-DEVICE × QWEN CLOUD", ACT4_JS),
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
        "subtitles": timeline["subtitles"], "contact_sheet_cols": 4, "contact_sheet_rows": 3, "cover_time_sec": 62.0,
    }
    (BUNDLE_DIR / "render_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(BUNDLE_DIR / "_audio_work", ignore_errors=True)
    print(f"[OK] Built Apple bundle at {BUNDLE_DIR}")


if __name__ == "__main__":
    main()
