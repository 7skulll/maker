"""Build 4 self-contained 3B1B HTML/Canvas scenes + portable render_manifest.json
for Episode 2: deepseek_v41_folded_timeline_20261215.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
JOB_SLUG = "deepseek_v41_folded_timeline_20261215"
BUNDLE_DIR = REPO_ROOT / "output" / JOB_SLUG

SHARED_CSS = r"""
:root {
  --bg0: #04070E;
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
function escapeHtml(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
const CORAL_WORDS = new Set(["百分之七十", "干等", "木桶效应", "同步等待墙"]);
const CYAN_WORDS = new Set(["强行折叠", "抽成真空", "DAG依赖调度", "同帧并发发射", "非对称切片", "错峰重叠", "高吞吐异步批处理"]);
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
function drawGrid(ctx, alpha = 0.06) {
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
const TASKS = [
  { id: "T1", label: "读取日志", think: 90, wait: 225 },
  { id: "T2", label: "检索网页", think: 85, wait: 250 },
  { id: "T3", label: "跑测试脚本", think: 95, wait: 235 },
  { id: "T4", label: "汇总输出", think: 110, wait: 195 },
];

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  // Fold animation happens between t=9.5s and t=14.5s
  const foldT = easeInOutCubic((tSec - 9.2) / 4.2);

  ctx.save();
  // Top Timeline: Traditional Serial CUA (Always visible as reference)
  const x0 = 140, barY1 = 275, barH = 92;
  ctx.font = "700 28px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#94A3B8";
  ctx.fillText("传统串行 CUA 执行时间轴（思考 → 点击 → 干等返回）", x0, barY1 - 28);

  let curX = x0;
  for (const t of TASKS) {
    // Think block (cyan)
    drawRoundedRect(ctx, curX, barY1, t.think, barH, 10);
    ctx.fillStyle = "rgba(56,189,248,0.88)";
    ctx.fill();
    ctx.font = "700 20px monospace";
    ctx.fillStyle = "#04070E";
    ctx.textAlign = "center";
    ctx.fillText(t.id, curX + t.think / 2, barY1 + 54);
    curX += t.think + 6;

    // Wait block (dark coral/grey dead time)
    drawRoundedRect(ctx, curX, barY1, t.wait, barH, 10);
    ctx.fillStyle = "rgba(100, 116, 139, 0.28)";
    ctx.fill();
    ctx.strokeStyle = "rgba(251, 113, 133, 0.50)";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 5]);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = "600 19px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#FB7185";
    ctx.fillText("空转等待 I/O", curX + t.wait / 2, barY1 + 54);
    curX += t.wait + 8;
  }
  ctx.textAlign = "left";

  // 70% Idle callout badge
  drawRoundedRect(ctx, 1455, barY1 - 68, 330, 50, 12);
  ctx.fillStyle = "rgba(251, 113, 133, 0.16)";
  ctx.fill();
  ctx.strokeStyle = "rgba(251, 113, 133, 0.65)";
  ctx.lineWidth = 2;
  ctx.stroke();
  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#FB7185";
  ctx.textAlign = "center";
  ctx.fillText("70% 时间都在暗色空转", 1620, barY1 - 35);
  ctx.textAlign = "left";

  // Bottom Timeline: DeepSeek-V4.1-Flash Folded Parallel Timeline
  const barY2 = 515;
  ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = foldT > 0.2 ? "#38BDF8" : "#CBD5E1";
  ctx.fillText("DeepSeek-V4.1-Flash 折叠并行时间轴（抽真空压缩）", x0, barY2 - 28);

  // Morph from serial horizontal positions into vertically stacked parallel beams
  let serialX = x0;
  TASKS.forEach((t, idx) => {
    const startX = serialX;
    const isFinal = idx === 3;
    const targetX = isFinal ? x0 + 430 : x0;
    const targetY = isFinal ? barY2 + 65 : barY2 + idx * 78;
    const targetH = isFinal ? 84 : 62;

    const curX2 = lerp(startX, targetX, foldT);
    const curY2 = lerp(barY2, targetY, foldT);
    const curH2 = lerp(barH, targetH, foldT);
    const waitW = lerp(t.wait, isFinal ? 135 : 210, foldT);
    const waitAlpha = lerp(0.5, 0.18, foldT);

    // Draw task active block
    const blockW = isFinal ? 168 : 162;
    const drawW = lerp(t.think, blockW, foldT);
    drawRoundedRect(ctx, curX2, curY2, drawW, curH2, 10);
    ctx.fillStyle = isFinal ? "#F59E0B" : "#38BDF8";
    ctx.fill();

    ctx.font = "800 20px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#04070E";
    ctx.textAlign = "center";
    ctx.fillText(`${t.id} ${t.label}`, curX2 + drawW / 2, curY2 + curH2 / 2 + 7);

    // Parallel execution stream bar
    drawRoundedRect(ctx, curX2 + drawW + 6, curY2, waitW, curH2, 10);
    ctx.fillStyle = isFinal ? `rgba(245,158,11,${waitAlpha + 0.12})` : `rgba(56,189,248,${waitAlpha + 0.10})`;
    ctx.fill();
    ctx.strokeStyle = isFinal ? "#F59E0B" : "#38BDF8";
    ctx.lineWidth = 1.5;
    ctx.stroke();

    ctx.font = "700 18px monospace";
    ctx.fillStyle = "#E2E8F0";
    const streamLabel = foldT > 0.6 ? (isFinal ? "COMMIT" : "PARALLEL I/O") : "WAIT";
    ctx.fillText(streamLabel, curX2 + drawW + 6 + waitW / 2, curY2 + curH2 / 2 + 6);

    serialX += t.think + t.wait + 14;
  });

  // Vacuum compression metric panel on bottom-right
  const metricAlpha = easeOutCubic((foldT - 0.35) / 0.65);
  if (metricAlpha > 0.02) {
    ctx.globalAlpha = metricAlpha;
    const mx = 1090, my = 515, mw = 695, mh = 230;
    drawRoundedRect(ctx, mx, my, mw, mh, 20);
    ctx.fillStyle = "rgba(9, 20, 38, 0.92)";
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 189, 248, 0.65)";
    ctx.lineWidth = 2.5;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.font = "700 22px monospace";
    ctx.fillStyle = "#38BDF8";
    ctx.fillText("END-TO-END LATENCY COMPRESSION", mx + 34, my + 48);

    ctx.font = "800 54px monospace";
    ctx.fillStyle = "#34D399";
    ctx.fillText("-52% 端到端耗时", mx + 34, my + 126);

    ctx.font = "600 24px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#CBD5E1";
    ctx.fillText("输出 10,000 Token 同等密度 · 暗色等待段彻底折叠", mx + 34, my + 186);
  }
  ctx.restore();
}
"""


ACT2_JS = r"""
const NODES = [
  { id: "N0", label: "解析意图", sx: 210, sy: 480, dx: 260, dy: 455, layer: 0, col: "#38BDF8" },
  { id: "N1", label: "读配置文件", sx: 460, sy: 480, dx: 680, dy: 270, layer: 1, col: "#38BDF8" },
  { id: "N2", label: "查在线文档", sx: 710, sy: 480, dx: 680, dy: 455, layer: 1, col: "#38BDF8" },
  { id: "N3", label: "跑单元检测", sx: 960, sy: 480, dx: 680, dy: 640, layer: 1, col: "#38BDF8" },
  { id: "N4", label: "依赖汇聚校验", sx: 1210, sy: 480, dx: 1140, dy: 455, layer: 2, col: "#F59E0B" },
  { id: "N5", label: "安全写入文件", sx: 1460, sy: 480, dx: 1560, dy: 455, layer: 3, col: "#34D399" },
];
const EDGES_DAG = [[0,1],[0,2],[0,3],[1,4],[2,4],[3,4],[4,5]];

function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  const dagT = easeInOutCubic((tSec - 3.2) / 3.0);
  const pulsePhase = (tSec * 1.15) % 1.0;

  ctx.save();
  // Stage subtitle
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F8FAFC";
  ctx.fillText(dagT < 0.5 ? "单线串行链条（顺序排队阻塞）" : "DAG 有向无环图（无依赖分支同帧并发）", 140, 170);

  // Draw Edges
  if (dagT < 0.35) {
    ctx.strokeStyle = "rgba(148,163,184,0.45)";
    ctx.lineWidth = 4;
    for (let i = 0; i < NODES.length - 1; i++) {
      const a = NODES[i], b = NODES[i + 1];
      ctx.beginPath();
      ctx.moveTo(lerp(a.sx, a.dx, dagT), lerp(a.sy, a.dy, dagT));
      ctx.lineTo(lerp(b.sx, b.dx, dagT), lerp(b.sy, b.dy, dagT));
      ctx.stroke();
    }
  } else {
    const eAlpha = easeOutCubic((dagT - 0.35) / 0.65);
    for (const [ia, ib] of EDGES_DAG) {
      const a = NODES[ia], b = NODES[ib];
      const ax = lerp(a.sx, a.dx, dagT), ay = lerp(a.sy, a.dy, dagT);
      const bx = lerp(b.sx, b.dx, dagT), by = lerp(b.sy, b.dy, dagT);
      ctx.strokeStyle = ia === 0 ? `rgba(56,189,248,${0.65 * eAlpha})` : `rgba(245,158,11,${0.65 * eAlpha})`;
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.moveTo(ax, ay);
      ctx.bezierCurveTo((ax + bx) / 2, ay, (ax + bx) / 2, by, bx, by);
      ctx.stroke();

      // Animated light packet along beam
      const pt = pulsePhase;
      const px = (1-pt)**3*ax + 3*(1-pt)**2*pt*((ax+bx)/2) + 3*(1-pt)*pt**2*((ax+bx)/2) + pt**3*bx;
      const py = (1-pt)**3*ay + 3*(1-pt)**2*pt*ay + 3*(1-pt)*pt**2*by + pt**3*by;
      ctx.fillStyle = "#FFFFFF";
      ctx.beginPath(); ctx.arc(px, py, 6, 0, Math.PI * 2); ctx.fill();
    }
  }

  // Parallel Layer Highlight Bracket
  if (dagT > 0.65) {
    const ba = easeOutCubic((dagT - 0.65) / 0.35);
    ctx.globalAlpha = ba;
    drawRoundedRect(ctx, 545, 200, 270, 510, 22);
    ctx.fillStyle = "rgba(56,189,248,0.08)";
    ctx.fill();
    ctx.strokeStyle = "rgba(56,189,248,0.55)";
    ctx.lineWidth = 2;
    ctx.setLineDash([8, 6]);
    ctx.stroke();
    ctx.setLineDash([]);
    ctx.font = "700 19px monospace";
    ctx.fillStyle = "#38BDF8";
    ctx.textAlign = "center";
    ctx.fillText("CONCURRENT BATCH", 680, 735);
    ctx.globalAlpha = 1;
  }

  // Draw Nodes
  for (const n of NODES) {
    const nx = lerp(n.sx, n.dx, dagT);
    const ny = lerp(n.sy, n.dy, dagT);
    drawRoundedRect(ctx, nx - 105, ny - 44, 210, 88, 16);
    ctx.fillStyle = "rgba(9, 17, 32, 0.94)";
    ctx.fill();
    ctx.strokeStyle = n.col;
    ctx.lineWidth = 3;
    ctx.stroke();

    ctx.textAlign = "center";
    ctx.font = "700 18px monospace";
    ctx.fillStyle = n.col;
    ctx.fillText(n.id, nx, ny - 10);
    ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#F8FAFC";
    ctx.fillText(n.label, nx, ny + 24);
  }

  // Bottom HUD: 1M Context & KV Cache Compression Bar (appears t > 11.5s)
  const kvAlpha = easeOutCubic((tSec - 11.0) / 1.5);
  if (kvAlpha > 0.02) {
    ctx.globalAlpha = kvAlpha;
    const kx = 140, ky = 755, kw = 1640, kh = 105;
    drawRoundedRect(ctx, kx, ky, kw, kh, 16);
    ctx.fillStyle = "rgba(8, 16, 30, 0.92)";
    ctx.fill();
    ctx.strokeStyle = "rgba(52, 211, 153, 0.45)";
    ctx.lineWidth = 2;
    ctx.stroke();

    ctx.textAlign = "left";
    ctx.font = "800 25px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#34D399";
    ctx.fillText("1M 超长上下文 + MLA KV 缓存压缩", kx + 32, ky + 44);
    ctx.font = "600 20px monospace";
    ctx.fillStyle = "#94A3B8";
    ctx.fillText("MULTI-TOOL RETURN STREAM → VRAM FOOTPRINT STABLE (38%)", kx + 32, ky + 80);

    // VRAM Gauge
    const gx = kx + 960, gy = ky + 34, gw = 630, gh = 38;
    drawRoundedRect(ctx, gx, gy, gw, gh, 10);
    ctx.fillStyle = "rgba(148,163,184,0.16)"; ctx.fill();
    drawRoundedRect(ctx, gx, gy, gw * 0.38, gh, 10);
    ctx.fillStyle = "#34D399"; ctx.fill();
    ctx.font = "800 20px monospace";
    ctx.fillStyle = "#04070E";
    ctx.fillText("VRAM 38%", gx + 20, gy + 26);
  }
  ctx.restore();
}
"""


ACT3_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  // Switch from Bottleneck Mode to Asymmetric Overlap Mode aligned with Cue 4 (24.2s)
  const optT = easeInOutCubic((tSec - 24.0) / 2.2);
  const pulse = (tSec * 0.65) % 1.0;

  ctx.save();
  // Header Title
  ctx.font = "800 32px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#F8FAFC";
  ctx.fillText(
    optT < 0.5
      ? "异构混训痛点：等量切分引发「木桶效应」与红色同步卡顿墙"
      : "破局方案：非对称动态切片 + 计算/通信错峰重叠（同时冲线）",
    140,
    195
  );

  const trackX = 370, trackW = 1360;
  const row1Y = 290, row2Y = 530, rowH = 145;

  // Left Hardware Labels
  // Track 1: NVIDIA GPU Cluster
  drawRoundedRect(ctx, 130, row1Y, 210, rowH, 16);
  ctx.fillStyle = "rgba(52, 211, 153, 0.14)"; ctx.fill();
  ctx.strokeStyle = "#34D399"; ctx.lineWidth = 2.5; ctx.stroke();
  ctx.textAlign = "center";
  ctx.font = "800 26px monospace"; ctx.fillStyle = "#34D399";
  ctx.fillText("NVIDIA GPU", 235, row1Y + 62);
  ctx.font = "600 20px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
  ctx.fillText("高吞吐计算节点", 235, row1Y + 104);

  // Track 2: Huawei Ascend 950DT Cluster
  drawRoundedRect(ctx, 130, row2Y, 210, rowH, 16);
  ctx.fillStyle = "rgba(245, 158, 11, 0.14)"; ctx.fill();
  ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 2.5; ctx.stroke();
  ctx.font = "800 26px monospace"; ctx.fillStyle = "#F59E0B";
  ctx.fillText("ASCEND 950DT", 235, row2Y + 62);
  ctx.font = "600 20px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#CBD5E1";
  ctx.fillText("昇腾异构节点", 235, row2Y + 104);

  // Track backgrounds
  drawRoundedRect(ctx, trackX, row1Y, trackW, rowH, 16);
  ctx.fillStyle = "rgba(10, 18, 34, 0.86)"; ctx.fill();
  ctx.strokeStyle = "rgba(148,163,184,0.22)"; ctx.lineWidth = 2; ctx.stroke();

  drawRoundedRect(ctx, trackX, row2Y, trackW, rowH, 16);
  ctx.fillStyle = "rgba(10, 18, 34, 0.86)"; ctx.fill();
  ctx.strokeStyle = "rgba(148,163,184,0.22)"; ctx.lineWidth = 2; ctx.stroke();

  // Compute blocks on Track 1 (NVIDIA):
  // In Naive mode: 50% batch finishes fast (width 580), then 520px IDLE waiting at sync barrier!
  // In Opt mode: 62% batch (width 1120) fills smoothly + hidden comm wave!
  const nvCompW = lerp(560, 1180, optT);
  drawRoundedRect(ctx, trackX + 20, row1Y + 22, nvCompW, 100, 12);
  ctx.fillStyle = "rgba(52, 211, 153, 0.82)"; ctx.fill();
  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#04070E";
  ctx.fillText(
    optT < 0.5 ? "Batch 50% 计算完成" : "非对称切片 62% 满载计算 + 通信隐藏",
    trackX + 20 + nvCompW / 2,
    row1Y + 80
  );

  // Red idle wall on Track 1 when Naive
  if (optT < 0.92) {
    const idleW = lerp(600, 0, optT);
    ctx.globalAlpha = 1 - optT;
    drawRoundedRect(ctx, trackX + 28 + nvCompW, row1Y + 22, idleW, 100, 12);
    ctx.fillStyle = "rgba(251, 113, 133, 0.28)"; ctx.fill();
    ctx.strokeStyle = "#FB7185"; ctx.lineWidth = 2.5; ctx.setLineDash([8, 6]); ctx.stroke(); ctx.setLineDash([]);
    ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#FB7185";
    ctx.fillText("同步等待墙（算力白白空转）", trackX + 28 + nvCompW + idleW / 2, row1Y + 80);
    ctx.globalAlpha = 1;
  }

  // Compute blocks on Track 2 (Ascend):
  // Always finishes at sync line (1180px), but batch size adapts from 50% (overloaded) to 38% (balanced)!
  const ascCompW = 1180;
  drawRoundedRect(ctx, trackX + 20, row2Y + 22, ascCompW, 100, 12);
  ctx.fillStyle = "rgba(245, 158, 11, 0.85)"; ctx.fill();
  ctx.font = "800 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#04070E";
  ctx.fillText(
    optT < 0.5 ? "Batch 50% 负载过重（拖慢全局同步）" : "非对称切片 38% 精准匹配吞吐",
    trackX + 20 + ascCompW / 2,
    row2Y + 80
  );

  // Communication Overlap Wave between Track 1 and Track 2 when optT > 0.3
  if (optT > 0.3) {
    const wa = easeOutCubic((optT - 0.3) / 0.7);
    ctx.save();
    ctx.globalAlpha = wa;
    ctx.strokeStyle = "#38BDF8";
    ctx.lineWidth = 3.0;
    ctx.beginPath();
    for (let x = 0; x <= 1160; x += 12) {
      const y = 496 + Math.sin(x * 0.025 - tSec * 6.0) * 11;
      if (x === 0) ctx.moveTo(trackX + 30 + x, y);
      else ctx.lineTo(trackX + 30 + x, y);
    }
    ctx.stroke();
    drawRoundedRect(ctx, trackX + 310, 444, 600, 32, 8);
    ctx.fillStyle = "rgba(4, 7, 14, 0.88)";
    ctx.fill();
    ctx.font = "700 19px monospace";
    ctx.fillStyle = "#38BDF8";
    ctx.fillText("ASYNC ALL-REDUCE COMM OVERLAP WAVE (ZERO BUBBLE)", trackX + 610, 466);
    ctx.restore();
  }

  // Vertical Sync Finish Line
  const finishX = trackX + 1220;
  ctx.strokeStyle = optT > 0.6 ? "#34D399" : "#FB7185";
  ctx.lineWidth = 4;
  ctx.setLineDash([12, 8]);
  ctx.beginPath(); ctx.moveTo(finishX, row1Y - 25); ctx.lineTo(finishX, row2Y + rowH + 25); ctx.stroke();
  ctx.setLineDash([]);

  ctx.font = "800 22px monospace";
  ctx.fillStyle = optT > 0.6 ? "#34D399" : "#FB7185";
  ctx.fillText(optT > 0.6 ? "SYNC OK" : "BARRIER", finishX, row1Y - 38);

  // Bottom MoE Cost Bar
  const moeA = easeOutCubic((tSec - 13.0) / 1.4);
  if (moeA > 0.02) {
    ctx.globalAlpha = moeA;
    drawRoundedRect(ctx, 130, 745, 1600, 96, 16);
    ctx.fillStyle = "rgba(10, 20, 38, 0.92)"; ctx.fill();
    ctx.strokeStyle = "rgba(56,189,248,0.5)"; ctx.lineWidth = 2; ctx.stroke();
    ctx.textAlign = "left";
    ctx.font = "800 26px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#F8FAFC";
    ctx.fillText("MoE 稀疏路由激活 + 异构算力均衡  →  能力翻倍，API 定价纹丝不动", 170, 802);
  }
  ctx.restore();
}
"""


ACT4_JS = r"""
function drawScene(tSec) {
  const canvas = document.getElementById("main");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, 1920, 1080);
  drawGrid(ctx, 0.055);

  const a1 = easeOutCubic((tSec - 1.5) / 1.2);
  const a2 = easeOutCubic((tSec - 5.0) / 1.2);

  // 2D Phase Space Quadrant Diagram
  const ox = 250, oy = 780, axW = 1420, axH = 540;
  ctx.save();

  // Axes
  ctx.strokeStyle = "rgba(226, 232, 240, 0.55)";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(ox, oy - axH);
  ctx.lineTo(ox, oy);
  ctx.lineTo(ox + axW, oy);
  ctx.stroke();

  // Quadrant dashed midlines
  ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
  ctx.lineWidth = 2;
  ctx.setLineDash([8, 8]);
  ctx.beginPath(); ctx.moveTo(ox + axW / 2, oy - axH); ctx.lineTo(ox + axW / 2, oy); ctx.stroke();
  ctx.beginPath(); ctx.moveTo(ox, oy - axH / 2); ctx.lineTo(ox + axW, oy - axH / 2); ctx.stroke();
  ctx.setLineDash([]);

  // Axis Labels
  ctx.font = "700 24px " + getComputedStyle(document.body).fontFamily;
  ctx.fillStyle = "#CBD5E1";
  ctx.fillText("↑ 单次任务算力成本（高）", ox - 120, oy - axH - 22);
  ctx.textAlign = "right";
  ctx.fillText("交互延迟：毫秒级实时 ← ─────────── → 分钟级后台异步 →", ox + axW, oy + 46);
  ctx.textAlign = "left";

  // Node 1: DeepSeek-V4.1-Flash (Bottom-Right: Low Cost, High-Throughput Async Batch)
  if (a1 > 0.01) {
    const dx = ox + axW * 0.74, dy = oy - axH * 0.24;
    ctx.save();
    ctx.globalAlpha = a1;
    const g1 = ctx.createRadialGradient(dx, dy, 10, dx, dy, 140);
    g1.addColorStop(0, "rgba(56, 189, 248, 0.42)");
    g1.addColorStop(1, "rgba(56, 189, 248, 0)");
    ctx.fillStyle = g1;
    ctx.beginPath(); ctx.arc(dx, dy, 140, 0, Math.PI * 2); ctx.fill();

    ctx.fillStyle = "#38BDF8";
    ctx.beginPath(); ctx.arc(dx, dy, 16, 0, Math.PI * 2); ctx.fill();

    drawRoundedRect(ctx, dx - 265, dy - 145, 530, 118, 16);
    ctx.fillStyle = "rgba(8, 18, 36, 0.92)"; ctx.fill();
    ctx.strokeStyle = "#38BDF8"; ctx.lineWidth = 2.5; ctx.stroke();

    ctx.textAlign = "center";
    ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#38BDF8";
    ctx.fillText("DeepSeek-V4.1-Flash", dx, dy - 100);
    ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#E2E8F0";
    ctx.fillText("后台低成本 · 高吞吐 DAG 异步批处理", dx, dy - 56);
    ctx.restore();
  }

  // Node 2: OpenAI Skydive (Top-Left: Ultra-Low Latency Real-Time Video Stream)
  if (a2 > 0.01) {
    const sx = ox + axW * 0.26, sy = oy - axH * 0.72;
    ctx.save();
    ctx.globalAlpha = a2;
    const g2 = ctx.createRadialGradient(sx, sy, 10, sx, sy, 140);
    g2.addColorStop(0, "rgba(245, 158, 11, 0.38)");
    g2.addColorStop(1, "rgba(245, 158, 11, 0)");
    ctx.fillStyle = g2;
    ctx.beginPath(); ctx.arc(sx, sy, 140, 0, Math.PI * 2); ctx.fill();

    ctx.fillStyle = "#F59E0B";
    ctx.beginPath(); ctx.arc(sx, sy, 16, 0, Math.PI * 2); ctx.fill();

    drawRoundedRect(ctx, sx - 255, sy + 28, 510, 118, 16);
    ctx.fillStyle = "rgba(20, 16, 10, 0.92)"; ctx.fill();
    ctx.strokeStyle = "#F59E0B"; ctx.lineWidth = 2.5; ctx.stroke();

    ctx.textAlign = "center";
    ctx.font = "800 28px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#F59E0B";
    ctx.fillText("OpenAI Skydive（下期拆解）", sx, sy + 74);
    ctx.font = "600 22px " + getComputedStyle(document.body).fontFamily;
    ctx.fillStyle = "#E2E8F0";
    ctx.fillText("前台 250ms 实时视频流 · 人机共驾", sx, sy + 116);
    ctx.restore();
  }

  // Core metric formula pill at top-right
  const fA = easeOutCubic((tSec - 9.0) / 1.2);
  if (fA > 0.02) {
    ctx.globalAlpha = fA;
    drawRoundedRect(ctx, 1055, 225, 615, 100, 16);
    ctx.fillStyle = "rgba(10, 22, 40, 0.92)"; ctx.fill();
    ctx.strokeStyle = "rgba(52, 211, 153, 0.65)"; ctx.lineWidth = 2.5; ctx.stroke();
    ctx.textAlign = "center";
    ctx.font = "700 21px monospace"; ctx.fillStyle = "#34D399";
    ctx.fillText("NORTH STAR METRIC FOR CUA", 1362, 260);
    ctx.font = "800 27px " + getComputedStyle(document.body).fontFamily; ctx.fillStyle = "#F8FAFC";
    ctx.fillText("有效动作吞吐 / 美元（Actions per Dollar）", 1362, 302);
  }
  ctx.restore();
}
"""


def main() -> None:
    timeline = json.loads((BUNDLE_DIR / "_audio_timeline.json").read_text(encoding="utf-8"))
    scenes_dir = BUNDLE_DIR / "scenes"
    scenes_dir.mkdir(parents=True, exist_ok=True)

    scripts = {
        "act1_idle_vacuum": ("01 · 折叠时间轴：抽干 70% 空转等待", "DEEPSEEK-V4.1-FLASH · 3B1B LAB", ACT1_JS),
        "act2_dag_parallel": ("02 · DAG 并发光束与 1M 显存压缩", "PARALLEL TOOL EXECUTION", ACT2_JS),
        "act3_hetero_cluster": ("03 · 英伟达 + 昇腾 950DT 异构混训", "HETEROGENEOUS CLUSTER", ACT3_JS),
        "act4_cua_bifurcation": ("04 · CUA 双路线生态位与下期预告", "ASYNC BATCH vs REAL-TIME", ACT4_JS),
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
        "cover_time_sec": 12.5,
    }
    (BUNDLE_DIR / "render_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    shutil.rmtree(BUNDLE_DIR / "_audio_work", ignore_errors=True)
    print(f"[OK] Built DeepSeek bundle at {BUNDLE_DIR} ({len(manifest_acts)} acts)")


if __name__ == "__main__":
    main()
