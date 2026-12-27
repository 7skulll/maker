"""Build 4 self-contained 3B1B HTML/Canvas scenes + portable render_manifest.json
for Episode 5: wechat_wemm_omni_space_20261215.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_SLUG = "wechat_wemm_omni_space_20261215"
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
function seededRand(seed) { let s = seed >>> 0; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }
function escapeHtml(s) { return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"); }
const CORAL_W = new Set(["尴尬真相", "南北两极抱团", "模态鸿沟", "拆开硬拼"]);
const CYAN_W = new Set(["玻璃碎裂声", "精准撞上", "WeMM-Embedding-Omni", "引力弹簧", "共享流形", "MoE稀疏路由", "三条光路"]);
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
const rand = seededRand(20261211);
const STARS = Array.from({ length: 120 }, () => ({
  x: 180 + rand() * 1560, y: 180 + rand() * 640, r: 1.5 + rand() * 2.5, a: 0.25 + rand() * 0.55
}));

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.045);

  // Background stars
  for (const s of STARS) {
    ctx.fillStyle = `rgba(148, 163, 184, ${s.a.toFixed(2)})`;
    ctx.beginPath(); ctx.arc(s.x, s.y, s.r, 0, Math.PI * 2); ctx.fill();
  }

  // Geodesic convergence between t=2.0s and t=9.0s (stop edge-to-edge with zero card overlap)
  const conv = easeInOutCubic((tSec - 2.0) / 6.5);
  const meetX = 960, meetY = 470;
  const ax = lerp(330, meetX - 178, conv), ay = lerp(520, meetY, conv);
  const px = lerp(1590, meetX + 178, conv), py = lerp(420, meetY, conv);

  ctx.save();
  // Geodesic curved arc connecting audio & image nodes
  ctx.strokeStyle = "rgba(56, 189, 248, 0.40)"; ctx.lineWidth = 3; ctx.setLineDash([10, 8]);
  ctx.beginPath(); ctx.moveTo(ax, ay); ctx.quadraticCurveTo(960, 260, px, py); ctx.stroke();
  ctx.setLineDash([]);

  // Audio Node (Cyan Waveform)
  drawRoundedRect(ctx, ax - 155, ay - 95, 310, 190, 20);
  ctx.fillStyle = "rgba(8, 20, 38, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 3; ctx.stroke();
  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 3;
  ctx.beginPath();
  for (let i = -115; i <= 115; i += 6) {
    const h = Math.sin(i * 0.11 + tSec * 9.0) * 34 * Math.cos(i / 120 * Math.PI * 0.5);
    if (i === -115) ctx.moveTo(ax + i, ay - 12 + h); else ctx.lineTo(ax + i, ay - 12 + h);
  }
  ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#38BDF8";
  ctx.fillText("黑屏玻璃碎裂声 (Audio)", ax, ay + 66);

  // Photo Node (Amber Glass Cup Card)
  drawRoundedRect(ctx, px - 155, py - 95, 310, 190, 20);
  ctx.fillStyle = "rgba(24, 18, 10, 0.92)"; ctx.fill();
  ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 3; ctx.stroke();
  // Stylized geometric shattered cup icon
  ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 3;
  ctx.beginPath(); ctx.moveTo(px - 36, py - 50); ctx.lineTo(px + 36, py - 50); ctx.lineTo(px + 26, py + 15); ctx.lineTo(px - 26, py + 15); ctx.closePath(); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(px - 10, py - 50); ctx.lineTo(px + 6, py - 15); ctx.lineTo(px - 16, py + 15); ctx.stroke();
  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F59E0B";
  ctx.fillText("碎杯静态照片 (Image)", px, py + 66);

  // Collision Glow & Similarity Score when conv > 0.75
  if (conv > 0.7) {
    const gA = easeOutCubic((conv - 0.7) / 0.3);
    const rad = ctx.createRadialGradient(meetX, meetY, 10, meetX, meetY, 180);
    rad.addColorStop(0, `rgba(52, 211, 153, ${0.55 * gA})`);
    rad.addColorStop(1, "rgba(52, 211, 153, 0)");
    ctx.fillStyle = rad;
    ctx.beginPath(); ctx.arc(meetX, meetY, 180, 0, Math.PI * 2); ctx.fill();

    ctx.globalAlpha = gA;
    drawRoundedRect(ctx, 570, 675, 780, 118, 18);
    ctx.fillStyle = "rgba(8, 18, 34, 0.94)"; ctx.fill();
    ctx.strokeStyle = "#34D399"; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.font = "800 32px monospace"; ctx.fillStyle = "#34D399";
    ctx.fillText("COSINE SIMILARITY = 0.942", 960, 725);
    ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
    ctx.fillText("微信视觉团队开源 · WeMM-Embedding-Omni (0.9B ~ 35B-A3B)", 960, 768);
  }
  ctx.restore();
}
"""


ACT2_JS = r"""
const rand = seededRand(8888);
const NORTH = Array.from({ length: 65 }, () => {
  const a = rand() * Math.PI * 2, r = rand() * 145;
  return { x: Math.cos(a) * r, y: -155 + Math.sin(a) * (r * 0.45), sz: 4 + rand() * 3 };
});
const SOUTH = Array.from({ length: 65 }, () => {
  const a = rand() * Math.PI * 2, r = rand() * 145;
  return { x: Math.cos(a) * r, y: 155 + Math.sin(a) * (r * 0.45), sz: 4 + rand() * 3 };
});

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  const cx = 690, cy = 520, R = 300;
  const pulse = 0.65 + 0.35 * Math.sin(tSec * 3.5);

  ctx.save();
  ctx.translate(cx, cy);
  // Hypersphere wireframe
  ctx.strokeStyle = "rgba(148,163,184,0.32)"; ctx.lineWidth = 2.5;
  ctx.beginPath(); ctx.arc(0, 0, R, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.ellipse(0, 0, R, 85, 0, 0, Math.PI * 2); ctx.stroke();

  // Glowing Coral Equator Rift (Modality Gap)
  const riftGrad = ctx.createLinearGradient(-R, 0, R, 0);
  riftGrad.addColorStop(0, "rgba(251,113,133,0)");
  riftGrad.addColorStop(0.5, `rgba(251,113,133,${0.48 * pulse})`);
  riftGrad.addColorStop(1, "rgba(251,113,133,0)");
  ctx.fillStyle = riftGrad;
  ctx.fillRect(-R, -42, R * 2, 84);

  ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 3; ctx.setLineDash([12, 8]);
  ctx.beginPath(); ctx.moveTo(-R - 30, 0); ctx.lineTo(R + 30, 0); ctx.stroke();
  ctx.setLineDash([]);

  // North Hemisphere: Images (Amber)
  for (const p of NORTH) {
    ctx.fillStyle = "#F59E0B";
    ctx.beginPath(); ctx.arc(p.x, p.y, p.sz, 0, Math.PI * 2); ctx.fill();
  }
  // South Hemisphere: Text & Audio (Cyan)
  for (const p of SOUTH) {
    ctx.fillStyle = "#38BDF8";
    ctx.beginPath(); ctx.arc(p.x, p.y, p.sz, 0, Math.PI * 2); ctx.fill();
  }

  ctx.textAlign = "center";
  ctx.font = "800 26px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F59E0B"; ctx.fillText("北半球：图像点云死死抱团", 0, -250);
  ctx.fillStyle = "#38BDF8"; ctx.fillText("南半球：文字与音频抱团", 0, 270);
  ctx.fillStyle = "#FB7185"; ctx.fillText("⚡ 模态鸿沟（MODALITY GAP）", 0, 10);
  ctx.restore();

  // Right Explanation Card
  const rx = 1140, ry = 260, rw = 650, rh = 510;
  ctx.save();
  drawRoundedRect(ctx, rx, ry, rw, rh, 22);
  ctx.fillStyle = "rgba(10, 15, 28, 0.92)"; ctx.fill();
  ctx.strokeStyle = "rgba(251, 113, 133, 0.55)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "700 22px monospace"; ctx.fillStyle = "#FB7185";
  ctx.fillText("LEGACY TWO-TOWER DEFECT", rx + 36, ry + 56);
  ctx.font = "800 34px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("为什么跨模态检索频频失真？", rx + 36, ry + 114);

  const pts = [
    ["1. 同模态距离 < 跨模态真爱", "两张无关照片的向量夹角，反而比图文配对更近"],
    ["2. 视频音画被迫割裂硬拼", "传统方案把音轨剥离成二等公民，丢失同步语义"],
    ["3. 空间利用率严重塌陷", "大量高维球面区域荒废，检索分辨率受限"],
  ];
  pts.forEach(([h, d], i) => {
    const py = ry + 185 + i * 105;
    ctx.font = "800 25px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F59E0B";
    ctx.fillText(h, rx + 36, py);
    ctx.font = "500 22px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
    ctx.fillText(d, rx + 36, py + 38);
  });
  ctx.restore();
}
"""


ACT3_JS = r"""
const rand = seededRand(4242);
const PAIRS = Array.from({ length: 24 }, (_, i) => {
  const ang = (i / 24) * Math.PI * 2;
  const r = 115 + (i % 3) * 58;
  return {
    tx: Math.cos(ang) * r,
    ty: Math.sin(ang) * r,
    startY1: -185 + (rand() - 0.5) * 60,
    startY2: 185 + (rand() - 0.5) * 60,
    startX: (rand() - 0.5) * 320,
  };
});

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx);

  // Fusion happens between t=4.0s and t=12.5s
  const fuse = easeInOutCubic((tSec - 4.0) / 8.0);
  const cx = 670, cy = 475;

  ctx.save();
  ctx.translate(cx, cy);
  ctx.strokeStyle = fuse > 0.6 ? "rgba(52,211,153,0.45)" : "rgba(56,189,248,0.28)";
  ctx.lineWidth = 2.5;
  ctx.beginPath(); ctx.arc(0, 0, 265, 0, Math.PI * 2); ctx.stroke();

  for (const p of PAIRS) {
    const x1 = lerp(p.startX, p.tx - 7, fuse);
    const y1 = lerp(p.startY1, p.ty, fuse);
    const x2 = lerp(p.startX, p.tx + 7, fuse);
    const y2 = lerp(p.startY2, p.ty, fuse);

    // Cyan attraction spring line between positive pair
    ctx.strokeStyle = `rgba(56, 189, 248, ${(0.25 + 0.55 * (1 - fuse)).toFixed(2)})`;
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();

    ctx.fillStyle = "#F59E0B";
    ctx.beginPath(); ctx.arc(x1, y1, 6, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#38BDF8";
    ctx.beginPath(); ctx.arc(x2, y2, 6, 0, Math.PI * 2); ctx.fill();
  }
  ctx.textAlign = "center";
  ctx.font = "800 26px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = fuse > 0.7 ? "#34D399" : "#38BDF8";
  ctx.fillText(fuse > 0.7 ? "南北两极熔合 → 平滑共享全模态流形" : "对比学习粒子力学：正样本引力拉近 · 负样本斥力推开", 0, 315);
  ctx.restore();

  // Right Side: MoE 35B-A3B Sparse Routing Panel
  const rx = 1120, ry = 215, rw = 670, rh = 575;
  ctx.save();
  drawRoundedRect(ctx, rx, ry, rw, rh, 22);
  ctx.fillStyle = "rgba(8, 17, 32, 0.92)"; ctx.fill();
  ctx.strokeStyle = "rgba(56, 189, 248, 0.45)"; ctx.lineWidth = 2.5; ctx.stroke();

  ctx.font = "700 22px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("THREE-STEP GEOMETRIC SURGERY", rx + 36, ry + 54);
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("全模态对齐 + MoE 稀疏路由", rx + 36, ry + 106);

  const steps = [
    ["01 · 原生音视频联合编码", "画面与音轨同帧进入统一编码器"],
    ["02 · 引力 / 斥力粒子对齐", "填平模态鸿沟，重构跨感官度量"],
    ["03 · 0.9B → 35B-A3B 稀疏激活", "动态门控只点亮 3B 活跃专家"],
  ];
  steps.forEach(([t, d], i) => {
    const sy = ry + 165 + i * 92;
    ctx.font = "800 25px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#34D399";
    ctx.fillText(t, rx + 36, sy);
    ctx.font = "500 21px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
    ctx.fillText(d, rx + 36, sy + 34);
  });

  // 8 MoE Expert blocks (2 active lit up)
  const activeExp = Math.floor(tSec * 1.5) % 8;
  const activeExp2 = (activeExp + 3) % 8;
  for (let e = 0; e < 8; e++) {
    const ex = rx + 36 + e * 76, ey = ry + 455;
    const isLit = e === activeExp || e === activeExp2;
    drawRoundedRect(ctx, ex, ey, 64, 78, 10);
    ctx.fillStyle = isLit ? "#38BDF8" : "rgba(30,41,59,0.75)"; ctx.fill();
    ctx.strokeStyle = isLit ? "#FFFFFF" : "rgba(148,163,184,0.28)"; ctx.lineWidth = 1.5; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "800 18px monospace"; ctx.fillStyle = isLit ? "#04070E" : "#64748B";
    ctx.fillText(`E${e + 1}`, ex + 32, ey + 46);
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

  const pulse = (tSec * 0.85) % 1.0;

  ctx.save();
  // Left Unified Omni Vector Sphere
  const sx = 390, sy = 500;
  const rad = ctx.createRadialGradient(sx, sy, 15, sx, sy, 185);
  rad.addColorStop(0, "rgba(56, 189, 248, 0.35)");
  rad.addColorStop(1, "rgba(56, 189, 248, 0)");
  ctx.fillStyle = rad; ctx.beginPath(); ctx.arc(sx, sy, 185, 0, Math.PI * 2); ctx.fill();

  ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 3.5;
  ctx.beginPath(); ctx.arc(sx, sy, 150, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.ellipse(sx, sy, 150, 52, 0, 0, Math.PI * 2); ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "800 30px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
  ctx.fillText("统一全模态", sx, sy - 10);
  ctx.fillText("向量地图", sx, sy + 34);
  ctx.font = "700 19px monospace"; ctx.fillStyle = "#38BDF8";
  ctx.fillText("WeMM-Omni", sx, sy + 78);

  // 3 Parallel Target Beams to WeChat Ecosystem
  const targets = [
    { y: 265, title: "01 · 跨模态全局搜索", sub: "文字 / 语音 / 截图共用同一套距离坐标", col: "#38BDF8" },
    { y: 500, title: "02 · 视频号原生音画理解", sub: "画面与配乐声效联合建模，不再割裂", col: "#34D399" },
    { y: 735, title: "03 · WeMM-Ecom 电商同款核验", sub: "14 亿用户生态商品图视频毫秒级检索", col: "#F59E0B" },
  ];

  targets.forEach((tg) => {
    // Bezier light beam
    ctx.strokeStyle = tg.col; ctx.lineWidth = 4;
    ctx.beginPath();
    ctx.moveTo(sx + 150, sy);
    ctx.bezierCurveTo(750, sy, 790, tg.y, 1020, tg.y);
    ctx.stroke();

    // Animated light packet
    const t = pulse;
    const px = (1-t)**3*(sx+150) + 3*(1-t)**2*t*750 + 3*(1-t)*t**2*790 + t**3*1020;
    const py = (1-t)**3*sy + 3*(1-t)**2*t*sy + 3*(1-t)*t**2*tg.y + t**3*tg.y;
    ctx.fillStyle = "#FFFFFF"; ctx.beginPath(); ctx.arc(px, py, 7, 0, Math.PI * 2); ctx.fill();

    // Target Card
    drawRoundedRect(ctx, 1030, tg.y - 76, 750, 152, 20);
    ctx.fillStyle = "rgba(9, 17, 32, 0.92)"; ctx.fill();
    ctx.strokeStyle = tg.col; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.textAlign = "left";
    ctx.font = "800 30px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = tg.col;
    ctx.fillText(tg.title, 1070, tg.y - 12);
    ctx.font = "600 23px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
    ctx.fillText(tg.sub, 1070, tg.y + 38);
  });
  ctx.restore();
}
"""


def main() -> None:
    timeline = json.loads((BUNDLE_DIR / "_audio_timeline.json").read_text(encoding="utf-8"))
    (BUNDLE_DIR / "scenes").mkdir(parents=True, exist_ok=True)
    scripts = {
        "act1_sound_hits_photo": ("01 · 声音在高维宇宙撞上照片", "WEMM-EMBEDDING-OMNI · 3B1B LAB", ACT1_JS),
        "act2_modality_gap": ("02 · 双塔模型的「模态鸿沟」", "MODALITY GAP ON HYPERSPHERE", ACT2_JS),
        "act3_gravity_springs": ("03 · 引力弹簧对齐与 35B-A3B MoE", "CONTRASTIVE GEOMETRY & MOE", ACT3_JS),
        "act4_wechat_tri_beam": ("04 · 14 亿人生态的三条统一光路", "OMNI VECTOR MAP IN PRODUCTION", ACT4_JS),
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
    print(f"[OK] Built WeMM bundle at {BUNDLE_DIR}")


if __name__ == "__main__":
    main()
