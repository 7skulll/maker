"""Build 4 self-contained 3B1B HTML/Canvas scenes + portable render_manifest.json
for Episode 1: jepa_sadl_supply_demand_20261215.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_SLUG = "jepa_sadl_supply_demand_20261215"
BUNDLE_DIR = REPO_ROOT / "output" / JOB_SLUG

SHARED_CSS = r"""
:root {
  --bg0: #04070E;
  --bg1: #0B1324;
  --cyan: #38BDF8;
  --amber: #F59E0B;
  --coral: #FB7185;
  --emerald: #34D399;
  --text: #F8FAFC;
  --muted: #94A3B8;
  --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", -apple-system, sans-serif;
  --font-mono: "SF Mono", "Consolas", "Menlo", "Monaco", monospace;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body {
  width: 1920px; height: 1080px; overflow: hidden;
  background: var(--bg0); color: var(--text);
  font-family: var(--font-sans);
}
.stage {
  position: relative; width: 1920px; height: 1080px; overflow: hidden;
  background: radial-gradient(ellipse 80% 70% at 50% 45%, #0D182E 0%, #050912 68%, #020408 100%);
}
canvas#main {
  position: absolute; inset: 0; width: 1920px; height: 1080px; display: block;
}
.hud-top {
  position: absolute; top: 60px; left: 96px; right: 96px;
  display: flex; justify-content: space-between; align-items: center;
  pointer-events: none; z-index: 20;
}
.chapter-pill {
  display: inline-flex; align-items: center; gap: 12px;
  padding: 10px 22px; border-radius: 999px;
  background: rgba(10, 18, 34, 0.78);
  border: 1px solid rgba(56, 189, 248, 0.28);
  font-size: 22px; font-weight: 600; letter-spacing: 0.03em; color: #E2E8F0;
}
.chapter-dot {
  width: 10px; height: 10px; border-radius: 50%;
  background: var(--cyan); box-shadow: 0 0 12px var(--cyan);
}
.brand-tag {
  font-family: var(--font-mono); font-size: 20px; font-weight: 600;
  color: rgba(148, 163, 184, 0.82); letter-spacing: 0.08em;
  padding: 8px 18px; border-radius: 8px;
  background: rgba(10, 18, 34, 0.62);
  border: 1px solid rgba(148, 163, 184, 0.18);
}
.hud-sub-wrap {
  position: absolute; left: 108px; right: 108px; bottom: 68px;
  display: flex; justify-content: center; pointer-events: none; z-index: 30;
}
.hud-sub-pill {
  padding: 12px 30px; border-radius: 10px;
  background: rgba(4, 7, 14, 0.82);
  border: 1px solid rgba(148, 163, 184, 0.20);
  font-size: 33px; font-weight: 600; line-height: 1.34;
  color: #F8FAFC; text-align: center;
  text-shadow: 0 2px 10px rgba(0, 0, 0, 0.9);
  max-width: 1580px; opacity: 0;
}
.sub-hl { color: #F59E0B; font-weight: 800; }
.sub-hl-coral { color: #FB7185; font-weight: 800; }
.sub-hl-cyan { color: #38BDF8; font-weight: 800; }
"""

SHARED_JS = r"""
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const lerp = (a, b, t) => a + (b - a) * clamp(t, 0, 1);
const easeOutCubic = (t) => 1 - Math.pow(1 - clamp(t, 0, 1), 3);
const easeInOutCubic = (t) => {
  const x = clamp(t, 0, 1);
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
};
function seededRand(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 4294967296;
  };
}
function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
const CORAL_WORDS = new Set(["坍缩成同一个白点", "彻底变傻", "表征坍缩", "悄悄死掉", "死灰噪点", "暴力美颜滤镜", "假繁荣"]);
const CYAN_WORDS = new Set(["SADL", "供给", "单边撑杆", "三维球体", "INTACT", "稳定性地基", "物理公理"]);
function renderSub(tSec, cues) {
  const pill = document.getElementById("hud-sub-pill");
  let active = null;
  for (const c of cues) {
    if (tSec >= c.start_sec - 0.04 && tSec <= c.end_sec + 0.14) { active = c; break; }
  }
  if (!active) { pill.style.opacity = "0"; return; }
  const fi = easeOutCubic((tSec - (active.start_sec - 0.04)) / 0.14);
  const fo = easeOutCubic(((active.end_sec + 0.14) - tSec) / 0.12);
  pill.style.opacity = Math.min(fi, fo).toFixed(3);
  let html = escapeHtml(active.text);
  for (const w of (active.highlights || [])) {
    const cls = CORAL_WORDS.has(w) ? "sub-hl-coral" : (CYAN_WORDS.has(w) ? "sub-hl-cyan" : "sub-hl");
    html = html.replace(escapeHtml(w), `<span class="${cls}">${escapeHtml(w)}</span>`);
  }
  pill.innerHTML = html;
}
function drawGrid(ctx, alpha = 0.07) {
  ctx.save();
  ctx.strokeStyle = `rgba(148, 163, 184, ${alpha})`;
  ctx.lineWidth = 1;
  for (let x = 96; x <= 1824; x += 64) {
    ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, 1080); ctx.stroke();
  }
  for (let y = 54; y <= 1026; y += 64) {
    ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(1920, y); ctx.stroke();
  }
  ctx.restore();
}
function drawRoundedRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}
"""


def wrap_html(chapter_label: str, brand_tag: str, act_meta: dict[str, Any], draw_script: str) -> str:
    cfg = json.dumps(
        {
            "act_id": act_meta["act_id"],
            "duration_frames": act_meta["duration_frames"],
            "duration_sec": act_meta["duration_sec"],
            "cues": act_meta["cues"],
        },
        ensure_ascii=False,
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<title>{act_meta["act_id"]}</title>
<style>{SHARED_CSS}</style>
</head>
<body>
<div class="stage">
  <canvas id="main" width="1920" height="1080"></canvas>
  <div class="hud-top">
    <div class="chapter-pill"><span class="chapter-dot"></span><span>{chapter_label}</span></div>
    <div class="brand-tag">{brand_tag}</div>
  </div>
  <div class="hud-sub-wrap"><div id="hud-sub-pill" class="hud-sub-pill"></div></div>
</div>
<script>
const CFG = {cfg};
{SHARED_JS}
{draw_script}
window.seekFrame = function(frame, fps, props) {{
  const f = Math.max(0, Number(frame) || 0);
  const rate = Number(fps) || 30;
  const tSec = f / rate;
  drawScene(tSec, f, rate);
  renderSub(tSec, CFG.cues);
}};
window.seekFrame(0, 30, {{}});
</script>
</body>
</html>
"""


ACT1_JS = r"""
const rand = seededRand(20261215);
const POINTS = [];
for (let i = 0; i < 160; i++) {
  const isCat = i < 80;
  const theta = rand() * Math.PI * 2;
  const phi = Math.acos(2 * rand() - 1);
  const r = 135 + rand() * 95;
  const cx = isCat ? -210 : 210;
  const cy = isCat ? -45 : 55;
  POINTS.push({
    x: cx + r * Math.sin(phi) * Math.cos(theta),
    y: cy + r * Math.sin(phi) * Math.sin(theta),
    z: r * Math.cos(phi),
    isCat,
    size: 3.0 + rand() * 3.2,
  });
}

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  const dur = CFG.duration_sec;
  // Collapse happens strongly between 1.0s and 8.5s
  const collapseT = easeInOutCubic((tSec - 0.8) / 7.2);
  const rotY = tSec * 0.32;
  const centerX = 720, centerY = 535;

  // 3D Coordinate Axes
  ctx.save();
  ctx.translate(centerX, centerY);
  ctx.strokeStyle = "rgba(148,163,184,0.22)";
  ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.moveTo(-430, 0); ctx.lineTo(430, 0); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(0, -310); ctx.lineTo(0, 310); ctx.stroke();
  // Equatorial ellipse
  ctx.strokeStyle = "rgba(56,189,248,0.16)";
  ctx.beginPath(); ctx.ellipse(0, 0, 360, 118, 0, 0, Math.PI * 2); ctx.stroke();
  ctx.beginPath(); ctx.ellipse(0, 0, 360, 310, 0, 0, Math.PI * 2); ctx.stroke();

  // Draw 3D collapsing nebula
  const scale = lerp(1.0, 0.025, collapseT);
  const projPts = POINTS.map((p) => {
    const px = p.x * scale;
    const py = p.y * scale;
    const pz = p.z * scale;
    const rx = px * Math.cos(rotY) - pz * Math.sin(rotY);
    const rz = px * Math.sin(rotY) + pz * Math.cos(rotY);
    const persp = 820 / (820 + rz);
    return { sx: rx * persp, sy: py * persp, rz, p, persp };
  }).sort((a, b) => b.rz - a.rz);

  for (const pt of projPts) {
    const baseCol = pt.p.isCat ? [56, 189, 248] : [245, 158, 11];
    const r = Math.round(lerp(baseCol[0], 255, collapseT * 0.85));
    const g = Math.round(lerp(baseCol[1], 255, collapseT * 0.85));
    const b = Math.round(lerp(baseCol[2], 255, collapseT * 0.85));
    ctx.fillStyle = `rgba(${r},${g},${b},${(0.45 + 0.55 * pt.persp).toFixed(2)})`;
    ctx.beginPath();
    ctx.arc(pt.sx, pt.sy, pt.p.size * pt.persp, 0, Math.PI * 2);
    ctx.fill();
  }

  // Blinding singularity white core as collapse completes
  if (collapseT > 0.35) {
    const glow = easeOutCubic((collapseT - 0.35) / 0.65);
    const grad = ctx.createRadialGradient(0, 0, 2, 0, 0, 95 * glow + 10);
    grad.addColorStop(0, `rgba(255,255,255,${0.95 * glow})`);
    grad.addColorStop(0.28, `rgba(251,113,133,${0.65 * glow})`);
    grad.addColorStop(1, "rgba(251,113,133,0)");
    ctx.fillStyle = grad;
    ctx.beginPath(); ctx.arc(0, 0, 95 * glow + 10, 0, Math.PI * 2); ctx.fill();
  }

  // Cluster labels fade into collapse label
  const lblAlpha = 1 - easeOutCubic((collapseT - 0.15) / 0.55);
  if (lblAlpha > 0.02) {
    ctx.font = "700 26px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = `rgba(56,189,248,${lblAlpha.toFixed(2)})`;
    ctx.fillText("CAT 语义簇", -340, -195);
    ctx.fillStyle = `rgba(245,158,11,${lblAlpha.toFixed(2)})`;
    ctx.fillText("CAR 语义簇", 160, 210);
  }
  if (collapseT > 0.65) {
    const a2 = easeOutCubic((collapseT - 0.65) / 0.35);
    ctx.font = "700 28px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = `rgba(251,113,133,${a2.toFixed(2)})`;
    ctx.textAlign = "center";
    ctx.fillText("REPRESENTATION COLLAPSE  z(cat) = z(car) = c", 0, 140);
    ctx.textAlign = "left";
  }
  ctx.restore();

  // Right Panel: Deceptive Loss Curve -> 0.000 + News Card
  const px = 1230, py = 185, pw = 580, ph = 330;
  ctx.save();
  drawRoundedRect(ctx, px, py, pw, ph, 18);
  ctx.fillStyle = "rgba(9, 15, 29, 0.88)";
  ctx.fill();
  ctx.strokeStyle = collapseT > 0.7 ? "rgba(251,113,133,0.55)" : "rgba(56,189,248,0.32)";
  ctx.lineWidth = 2;
  ctx.stroke();

  ctx.font = "700 24px monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("JEPA TRAINING LOSS", px + 28, py + 44);
  const lossVal = Math.max(0.0, 2.4 * Math.pow(1 - collapseT, 2.6));
  ctx.font = "800 44px monospace";
  ctx.fillStyle = lossVal < 0.05 ? "#34D399" : "#38BDF8";
  ctx.fillText(lossVal.toFixed(3), px + 390, py + 52);

  // Plot curve
  const gx = px + 36, gy = py + 275, gw = pw - 72, gh = 175;
  ctx.strokeStyle = "rgba(148,163,184,0.24)";
  ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.moveTo(gx, gy - gh); ctx.lineTo(gx, gy); ctx.lineTo(gx + gw, gy); ctx.stroke();

  const prog = clamp(tSec / 9.0, 0.02, 1.0);
  ctx.strokeStyle = "#34D399";
  ctx.lineWidth = 4;
  ctx.beginPath();
  for (let i = 0; i <= 80; i++) {
    const u = (i / 80) * prog;
    const x = gx + u * gw;
    const y = gy - gh * Math.exp(-5.2 * u);
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();

  if (lossVal < 0.08) {
    ctx.font = "700 22px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#FB7185";
    ctx.fillText("⚠ 误差归零，但表征方差 = 0（彻底失效）", px + 34, py + 308);
  }

  // Bottom-Right Event Card (appears after t=11s)
  const cardAlpha = easeOutCubic((tSec - 10.5) / 1.2);
  if (cardAlpha > 0.01) {
    ctx.globalAlpha = cardAlpha;
    const cy2 = 555, ch2 = 240;
    drawRoundedRect(ctx, px, cy2, pw, ch2, 18);
    ctx.fillStyle = "rgba(12, 22, 42, 0.90)";
    ctx.fill();
    ctx.strokeStyle = "rgba(245, 158, 11, 0.45)";
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.font = "700 22px monospace";
    ctx.fillStyle = "#F59E0B";
    ctx.fillText("2026.12 · ZJU CAD&CG LAB · VIRAL PAPER", px + 28, cy2 + 46);
    ctx.font = "700 32px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#F8FAFC";
    ctx.fillText("Junhan Sun — SADL 供需几何", px + 28, cy2 + 104);
    ctx.font = "500 24px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#CBD5E1";
    ctx.fillText("· 一条单边几何约束直击隐性表征坍缩", px + 28, cy2 + 156);
    ctx.fillText("· 引来 Yann LeCun 与社区深度围观", px + 28, cy2 + 200);
  }
  ctx.restore();
}
"""


ACT2_JS = r"""
const rand = seededRand(90210);
const SAMPLES = [];
for (let i = 0; i < 110; i++) {
  const a = rand() * Math.PI * 2;
  const r = 35 + rand() * 175;
  SAMPLES.push({
    ox: Math.cos(a) * r,
    oy: Math.sin(a) * r,
    hue: i % 3 === 0 ? "#38BDF8" : (i % 3 === 1 ? "#F59E0B" : "#34D399"),
    sz: 3.5 + rand() * 3.0,
  });
}

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  // Reveal xray scan back into Encoder around t=8.0s
  const xrayT = easeInOutCubic((tSec - 7.5) / 2.2);
  const rot = tSec * 0.25;

  // Left Box: Encoder Latent Space
  const lx = 130, ly = 210, bw = 590, bh = 560;
  // Right Box: Projector Output Space
  const rx = 1200, ry = 210;
  // Center Prism: Projector (MLP + BatchNorm)
  const mx = 835, my = 310, mw = 250, mh = 360;

  ctx.save();
  // Right Box (Fake Prosperity)
  drawRoundedRect(ctx, rx, ry, bw, bh, 22);
  ctx.fillStyle = "rgba(8, 17, 32, 0.90)";
  ctx.fill();
  ctx.strokeStyle = "rgba(52, 211, 153, 0.55)";
  ctx.lineWidth = 2.5;
  ctx.stroke();

  ctx.font = "700 26px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#34D399";
  ctx.fillText("OUTPUT 监控空间（Projector 之后）", rx + 30, ry + 48);
  ctx.font = "600 21px monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("STD = 1.00  |  COV = OK  |  STATUS: GREEN", rx + 30, ry + 84);

  // Draw vibrant starry cloud on right
  const rcx = rx + bw / 2, rcy = ry + bh / 2 + 30;
  for (const s of SAMPLES) {
    const x = rcx + s.ox * Math.cos(rot) - s.oy * Math.sin(rot);
    const y = rcy + s.ox * Math.sin(rot) + s.oy * Math.cos(rot);
    ctx.fillStyle = s.hue;
    ctx.beginPath(); ctx.arc(x, y, s.sz, 0, Math.PI * 2); ctx.fill();
  }

  // Center Prism: Projector Beauty Filter
  drawRoundedRect(ctx, mx, my, mw, mh, 20);
  const pGrad = ctx.createLinearGradient(mx, my, mx + mw, my + mh);
  pGrad.addColorStop(0, "rgba(251, 113, 133, 0.24)");
  pGrad.addColorStop(1, "rgba(245, 158, 11, 0.20)");
  ctx.fillStyle = pGrad;
  ctx.fill();
  ctx.strokeStyle = "rgba(251, 113, 133, 0.75)";
  ctx.lineWidth = 2.5;
  ctx.stroke();

  ctx.textAlign = "center";
  ctx.font = "800 28px monospace";
  ctx.fillStyle = "#F8FAFC";
  ctx.fillText("PROJECTOR", mx + mw / 2, my + 120);
  ctx.font = "600 22px monospace";
  ctx.fillStyle = "#F59E0B";
  ctx.fillText("MLP + BatchNorm", mx + mw / 2, my + 162);
  ctx.font = "700 25px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#FB7185";
  ctx.fillText("「暴力美颜滤镜」", mx + mw / 2, my + 230);
  ctx.font = "500 21px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#E2E8F0";
  ctx.fillText("强行放大微弱噪声", mx + mw / 2, my + 272);
  ctx.textAlign = "left";

  // Connecting beams Left -> Prism -> Right
  ctx.strokeStyle = "rgba(251, 113, 133, 0.45)";
  ctx.lineWidth = 3;
  ctx.setLineDash([10, 8]);
  ctx.beginPath(); ctx.moveTo(lx + bw, 490); ctx.lineTo(mx, 490); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(mx + mw, 490); ctx.lineTo(rx, 490); ctx.stroke();
  ctx.setLineDash([]);

  // Left Box: Encoder True Internal Space (dark veiled before xrayT, exposed coral after)
  drawRoundedRect(ctx, lx, ly, bw, bh, 22);
  ctx.fillStyle = "rgba(8, 13, 24, 0.92)";
  ctx.fill();
  ctx.strokeStyle = xrayT > 0.2 ? `rgba(251, 113, 133, ${0.35 + 0.65 * xrayT})` : "rgba(148,163,184,0.28)";
  ctx.lineWidth = 2.5;
  ctx.stroke();

  ctx.font = "700 26px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = xrayT > 0.3 ? "#FB7185" : "#94A3B8";
  ctx.fillText("ENCODER 真实内部表征（源头大脑）", lx + 30, ly + 48);
  ctx.font = "600 21px monospace";
  ctx.fillStyle = xrayT > 0.3 ? "#FB7185" : "#64748B";
  ctx.fillText(xrayT > 0.3 ? "IMPLICIT COLLAPSE DETECTED  |  σ ≈ 0.002" : "MONITORING: BLIND (UNOBSERVED)", lx + 30, ly + 84);

  // Collapsed micro-cluster inside Encoder
  const lcx = lx + bw / 2, lcy = ly + bh / 2 + 30;
  // Magnifier ring appears during X-ray
  if (xrayT > 0.05) {
    ctx.strokeStyle = `rgba(251,113,133,${0.8 * xrayT})`;
    ctx.lineWidth = 3;
    ctx.beginPath(); ctx.arc(lcx, lcy, 120 * xrayT + 20, 0, Math.PI * 2); ctx.stroke();

    const g2 = ctx.createRadialGradient(lcx, lcy, 2, lcx, lcy, 50);
    g2.addColorStop(0, `rgba(251,113,133,${0.85 * xrayT})`);
    g2.addColorStop(1, "rgba(251,113,133,0)");
    ctx.fillStyle = g2;
    ctx.beginPath(); ctx.arc(lcx, lcy, 50, 0, Math.PI * 2); ctx.fill();
  }
  const encScale = 0.065;
  for (const s of SAMPLES) {
    const x = lcx + s.ox * encScale;
    const y = lcy + s.oy * encScale;
    ctx.fillStyle = xrayT > 0.3 ? "rgba(251,113,133,0.9)" : "rgba(148,163,184,0.45)";
    ctx.beginPath(); ctx.arc(x, y, 2.5, 0, Math.PI * 2); ctx.fill();
  }
  if (xrayT > 0.5) {
    ctx.textAlign = "center";
    ctx.font = "700 26px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = `rgba(251,113,133,${easeOutCubic((xrayT - 0.5) / 0.5)})`;
    ctx.fillText("所有点挤成微米级死灰噪点！", lcx, lcy + 185);
    ctx.textAlign = "left";
  }
  ctx.restore();
}
"""


ACT3_JS = r"""
const rand = seededRand(314159);
const SPHERE_PTS = [];
for (let i = 0; i < 150; i++) {
  const theta = rand() * Math.PI * 2;
  const phi = Math.acos(2 * rand() - 1);
  const r = 190 + rand() * 55;
  SPHERE_PTS.push({
    x: r * Math.sin(phi) * Math.cos(theta),
    y: r * Math.sin(phi) * Math.sin(theta),
    z: r * Math.cos(phi),
    col: i % 2 === 0 ? "#38BDF8" : "#34D399",
    sz: 3.2 + rand() * 2.8,
  });
}

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  // Timeline:
  // 0..8.5s: Supply >= Demand (Silent mode, Loss=0)
  // 8.5..12.5s: Supply dips below Demand -> SADL strut fires!
  // 12.5s..end: Strut pushes cloud back to lush 3D sphere + 3 engineering badges
  const dip = easeInOutCubic((tSec - 7.8) / 2.2);
  const recover = easeInOutCubic((tSec - 11.0) / 3.2);

  // Supply bar value: starts 0.82 -> dips to 0.28 -> pushed back to 0.88
  const demandVal = 0.72;
  const supplyVal = lerp(lerp(0.84, 0.26, dip), 0.88, recover);
  const strutActive = supplyVal < demandVal - 0.01;
  const deficit = Math.max(0, demandVal - supplyVal);

  // Left Side: Supply vs Demand Dynamic Gauge Panel
  const px = 120, py = 200, pw = 660, ph = 570;
  ctx.save();
  drawRoundedRect(ctx, px, py, pw, ph, 22);
  ctx.fillStyle = "rgba(8, 15, 29, 0.90)";
  ctx.fill();
  ctx.strokeStyle = strutActive ? "rgba(56,189,248,0.85)" : "rgba(148,163,184,0.28)";
  ctx.lineWidth = strutActive ? 3 : 2;
  ctx.stroke();

  ctx.font = "700 28px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F8FAFC";
  ctx.fillText("SADL 供需几何单边约束", px + 34, py + 54);
  ctx.font = "600 22px monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("L_SADL = max( 0,  Demand - Supply )", px + 34, py + 96);

  // Vertical Gauges
  const barBaseY = py + 440, barMaxH = 280;
  const supX = px + 140, demX = px + 390, barW = 120;

  // Supply Bar (Cyan)
  const supH = supplyVal * barMaxH;
  drawRoundedRect(ctx, supX, barBaseY - barMaxH, barW, barMaxH, 12);
  ctx.fillStyle = "rgba(56,189,248,0.10)"; ctx.fill();
  drawRoundedRect(ctx, supX, barBaseY - supH, barW, supH, 12);
  ctx.fillStyle = "#38BDF8"; ctx.fill();

  // Demand Bar (Amber)
  const demH = demandVal * barMaxH;
  drawRoundedRect(ctx, demX, barBaseY - barMaxH, barW, barMaxH, 12);
  ctx.fillStyle = "rgba(245,158,11,0.10)"; ctx.fill();
  drawRoundedRect(ctx, demX, barBaseY - demH, barW, demH, 12);
  ctx.fillStyle = "#F59E0B"; ctx.fill();

  // Demand threshold dashed line
  ctx.strokeStyle = "rgba(245,158,11,0.75)";
  ctx.lineWidth = 2;
  ctx.setLineDash([8, 6]);
  ctx.beginPath();
  ctx.moveTo(supX - 35, barBaseY - demH);
  ctx.lineTo(demX + barW + 35, barBaseY - demH);
  ctx.stroke();
  ctx.setLineDash([]);

  // Single-sided Strut Arrow when Supply < Demand
  if (strutActive) {
    const gapTop = barBaseY - demH;
    const gapBot = barBaseY - supH;
    ctx.strokeStyle = "#38BDF8";
    ctx.lineWidth = 6;
    ctx.beginPath();
    ctx.moveTo(supX + barW / 2, gapBot - 6);
    ctx.lineTo(supX + barW / 2, gapTop + 8);
    ctx.stroke();
    // Arrow head
    ctx.fillStyle = "#38BDF8";
    ctx.beginPath();
    ctx.moveTo(supX + barW / 2, gapTop);
    ctx.lineTo(supX + barW / 2 - 14, gapTop + 22);
    ctx.lineTo(supX + barW / 2 + 14, gapTop + 22);
    ctx.closePath();
    ctx.fill();
  }

  ctx.textAlign = "center";
  ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#38BDF8";
  ctx.fillText("蓝色 · 供给", supX + barW / 2, barBaseY + 38);
  ctx.font = "600 18px monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("Encoder 间距", supX + barW / 2, barBaseY + 68);

  ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F59E0B";
  ctx.fillText("金色 · 需求", demX + barW / 2, barBaseY + 38);
  ctx.font = "600 18px monospace";
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("Projector 区分度", demX + barW / 2, barBaseY + 68);

  // Status Banner inside Panel
  drawRoundedRect(ctx, px + 34, py + 516, pw - 68, 40, 10);
  ctx.fillStyle = strutActive ? "rgba(56,189,248,0.22)" : "rgba(52,211,153,0.16)";
  ctx.fill();
  ctx.font = "700 21px monospace";
  ctx.fillStyle = strutActive ? "#38BDF8" : "#34D399";
  ctx.fillText(
    strutActive
      ? `STRUT ACTIVE  |  PUSH FORCE = +${(deficit * 10).toFixed(2)}`
      : "SUPPLY ≥ DEMAND  |  SILENT MODE (LOSS = 0.00)",
    px + pw / 2,
    py + 543
  );
  ctx.textAlign = "left";
  ctx.restore();

  // Right Side: 3D Encoder Point Cloud Expanded by Strut
  const cx = 1355, cy = 460;
  const sphereScale = lerp(lerp(0.85, 0.22, dip), 1.02, recover);
  const rotY = tSec * 0.42;

  ctx.save();
  ctx.translate(cx, cy);
  // Outer protective sphere wireframe
  ctx.strokeStyle = strutActive ? "rgba(56,189,248,0.55)" : "rgba(52,211,153,0.32)";
  ctx.lineWidth = strutActive ? 3 : 2;
  ctx.beginPath(); ctx.arc(0, 0, 260 * sphereScale + 20, 0, Math.PI * 2); ctx.stroke();

  // Radial outward strut beams when active
  if (strutActive) {
    ctx.strokeStyle = "rgba(56,189,248,0.75)";
    ctx.lineWidth = 3;
    for (let k = 0; k < 8; k++) {
      const ang = (k / 8) * Math.PI * 2 + tSec * 0.5;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ang) * 45, Math.sin(ang) * 45);
      ctx.lineTo(Math.cos(ang) * (170 + 60 * deficit), Math.sin(ang) * (170 + 60 * deficit));
      ctx.stroke();
    }
  }

  for (const p of SPHERE_PTS) {
    const px3 = p.x * sphereScale, py3 = p.y * sphereScale, pz3 = p.z * sphereScale;
    const rx = px3 * Math.cos(rotY) - pz3 * Math.sin(rotY);
    const rz = px3 * Math.sin(rotY) + pz3 * Math.cos(rotY);
    const persp = 760 / (760 + rz);
    ctx.fillStyle = p.col;
    ctx.globalAlpha = 0.45 + 0.55 * persp;
    ctx.beginPath(); ctx.arc(rx * persp, py3 * persp, p.sz * persp, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
  ctx.restore();

  // 3 Engineering Highlight Pills at Bottom Right (appear after t=14s)
  const badgeAlpha = easeOutCubic((tSec - 13.5) / 1.2);
  if (badgeAlpha > 0.02) {
    const badges = [
      ["0 辅助网络", "#38BDF8"],
      ["0 新增参数", "#34D399"],
      ["仅 1 个超参", "#F59E0B"],
    ];
    ctx.save();
    ctx.globalAlpha = badgeAlpha;
    badges.forEach(([label, col], idx) => {
      const bx = 930 + idx * 295, by = 775, bw2 = 270, bh2 = 72;
      drawRoundedRect(ctx, bx, by, bw2, bh2, 14);
      ctx.fillStyle = "rgba(10, 18, 34, 0.90)";
      ctx.fill();
      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.stroke();
      ctx.textAlign = "center";
      ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily;
      ctx.fillStyle = col;
      ctx.fillText(label, bx + bw2 / 2, by + 46);
    });
    ctx.restore();
  }
}
"""


ACT4_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  // Title banner inside canvas center-top
  ctx.save();
  ctx.textAlign = "center";
  ctx.font = "800 42px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F8FAFC";
  ctx.fillText("通往通用世界模型（World Model）的四大拼图", 960, 215);
  ctx.font = "500 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("理性视角：从 SADL 表征几何稳定性出发，看清已解决与未竟之路", 960, 262);

  const cards = [
    {
      title: "01 · 表征几何稳定性",
      sub: "SADL 供需单边撑杆",
      status: "已突破 · 稳住隐性坍缩",
      litAt: 1.5,
      done: true,
      col: "#38BDF8",
    },
    {
      title: "02 · 无搜索世界模型控制",
      sub: "INTACT 具身决策映射",
      status: "已推进 · 迈向机器人控制",
      litAt: 4.5,
      done: true,
      col: "#34D399",
    },
    {
      title: "03 · 长程物理因果推演",
      sub: "多步反事实与物理守恒",
      status: "待攻克 · 下一阶段硬仗",
      litAt: 8.5,
      done: false,
      col: "#F59E0B",
    },
    {
      title: "04 · 跨尺度开放世界泛化",
      sub: "Scaling Law & 真实环境",
      status: "待攻克 · 通往通用智能",
      litAt: 10.5,
      done: false,
      col: "#94A3B8",
    },
  ];

  const startX = 140, cardW = 385, gap = 33, cardY = 345, cardH = 400;
  cards.forEach((c, i) => {
    const x = startX + i * (cardW + gap);
    const appear = easeOutCubic((tSec - c.litAt) / 1.0);
    const pulse = c.done ? (0.85 + 0.15 * Math.sin(tSec * 2.4 + i)) : 0.72;

    ctx.save();
    ctx.globalAlpha = 0.25 + 0.75 * appear;
    drawRoundedRect(ctx, x, cardY, cardW, cardH, 22);
    ctx.fillStyle = c.done ? "rgba(11, 24, 46, 0.92)" : "rgba(10, 15, 26, 0.76)";
    ctx.fill();
    ctx.strokeStyle = c.done ? c.col : "rgba(148,163,184,0.34)";
    ctx.lineWidth = c.done ? 3 : 2;
    if (!c.done) ctx.setLineDash([10, 8]);
    ctx.stroke();
    ctx.setLineDash([]);

    // Top geometric emblem
    const ecx = x + cardW / 2, ecy = cardY + 110;
    ctx.strokeStyle = c.col;
    ctx.lineWidth = 3;
    ctx.globalAlpha = (0.25 + 0.75 * appear) * pulse;
    ctx.beginPath();
    ctx.arc(ecx, ecy, 44, 0, Math.PI * 2);
    ctx.stroke();
    if (c.done) {
      ctx.fillStyle = c.col;
      ctx.beginPath(); ctx.arc(ecx, ecy, 14, 0, Math.PI * 2); ctx.fill();
    } else {
      ctx.font = "800 34px monospace";
      ctx.fillStyle = c.col;
      ctx.fillText("?", ecx, ecy + 12);
    }

    ctx.globalAlpha = 0.25 + 0.75 * appear;
    ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#F8FAFC";
    ctx.fillText(c.title, ecx, cardY + 215);

    ctx.font = "600 23px monospace";
    ctx.fillStyle = c.col;
    ctx.fillText(c.sub, ecx, cardY + 266);

    drawRoundedRect(ctx, x + 36, cardY + 314, cardW - 72, 48, 12);
    ctx.fillStyle = c.done ? "rgba(56,189,248,0.16)" : "rgba(148,163,184,0.12)";
    ctx.fill();
    ctx.font = "700 20px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = c.done ? c.col : "#CBD5E1";
    ctx.fillText(c.status, ecx, cardY + 345);
    ctx.restore();
  });

  // Subtle connecting arrow line
  ctx.strokeStyle = "rgba(56,189,248,0.35)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(startX + cardW, cardY + 110);
  ctx.lineTo(startX + cardW + gap, cardY + 110);
  ctx.stroke();
  ctx.restore();
}
"""


def main() -> None:
    timeline = json.loads((BUNDLE_DIR / "_audio_timeline.json").read_text(encoding="utf-8"))
    scenes_dir = BUNDLE_DIR / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)

    scripts = {
        "act1_collapse_miracle": ("01 · 表征坍缩奇观", "AI 视觉实验室 · 3B1B GEOMETRY", ACT1_JS),
        "act2_projector_illusion": ("02 · Projector 美颜滤镜骗局", "IMPLICIT COLLAPSE X-RAY", ACT2_JS),
        "act3_sadl_geometry": ("03 · SADL 供需单边几何撑杆", "SUPPLY-DEMAND GEOMETRY", ACT3_JS),
        "act4_world_model_horizon": ("04 · 世界模型的未竟拼图", "JEPA · SADL · INTACT", ACT4_JS),
    }

    manifest_acts = []
    for act in timeline["acts"]:
        act_id = act["act_id"]
        ch_lbl, b_tag, js_code = scripts[act_id]
        html_rel = f"scenes/{act_id}.html"
        (BUNDLE_DIR / html_rel).write_text(
            wrap_html(ch_lbl, b_tag, act, js_code), encoding="utf-8"
        )
        manifest_acts.append(
            {
                "act_id": act_id,
                "mode": "opaque_html",
                "html_path": html_rel,
                "duration_frames": act["duration_frames"],
                "props": {},
                "transition_in": act["transition_in"],
                "transition_sec": act["transition_sec"],
            }
        )

    manifest = {
        "schema_version": 1,
        "project_name": timeline["project_name"],
        "job_slug": JOB_SLUG,
        "trace_id": timeline["trace_id"],
        "width": 1920,
        "height": 1080,
        "fps": timeline["fps"],
        "render_mode": "final",
        "encoder": "auto",
        "alpha_codec": "qtrle",
        "crf": 19,
        "preset": "medium",
        "workers": 4,
        "acts": manifest_acts,
        "audio": {
            "master_audio_path": "audio/master.m4a",
            "target_lufs": -14.0,
            "audio_bitrate": "192k",
        },
        "color_grade": {
            "enabled": True,
            "brightness": 0.0,
            "contrast": 1.04,
            "saturation": 1.06,
            "gamma": 1.0,
            "vignette": 0.18,
            "grain": 4.0,
        },
        "subtitles": timeline["subtitles"],
        "contact_sheet_cols": 4,
        "contact_sheet_rows": 3,
        "cover_time_sec": 38.0,
    }
    (BUNDLE_DIR / "render_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    # Remove raw wav temp directory so bundle stays lean and git-clean
    shutil.rmtree(BUNDLE_DIR / "_audio_work", ignore_errors=True)
    print(f"[OK] Built JEPA bundle at {BUNDLE_DIR} ({len(manifest_acts)} acts)")


if __name__ == "__main__":
    main()
