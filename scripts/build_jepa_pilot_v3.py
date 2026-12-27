#!/usr/bin/env python3
"""Build 3-act JEPA pilot bundle (v3) combining dark documentary plates with
the editorial UI system from docs/anime_explainer_template_blueprint.md:
- Proportional bouncing top chapter bar (full 6-chapter map of the 14m episode)
- Editorial warm-white paper cards & tilted sticky notes
- macOS evidence windows with animated highlighter & hand-drawn red callouts
- Bottom dark-navy pill subtitle bar synced frame-accurately to literal_cues.json
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_FULL = ROOT / "output" / "jepa_flagship_13m"
SOURCE_OPENING = ROOT / "output" / "jepa_flagship_13m_opening_v2"
SOURCE_WORK = ROOT / "output" / "jepa_flagship_13m_v2_work"
CAT_PLATE_SRC = Path(
    "/Users/macbook/.gemini/antigravity/brain/8555c1f8-4cb9-47ef-aebd-39c20ea13985/"
    "kitten_leap_documentary_plate_1797485123495.jpg"
)

JOB_SLUG = "jepa_flagship_13m_pilot_v3"
BUNDLE = ROOT / "output" / JOB_SLUG

# Full 6-chapter map across the complete 25,354-frame episode
FULL_CHAPTERS = [
    {"id": "ch1", "label": "开场", "start_frame": 0, "end_frame": 1776},
    {"id": "ch2", "label": "猫的悖论", "start_frame": 1776, "end_frame": 6195},
    {"id": "ch3", "label": "JEPA原理", "start_frame": 6195, "end_frame": 10884},
    {"id": "ch4", "label": "表征坍缩", "start_frame": 10884, "end_frame": 16786},
    {"id": "ch5", "label": "真实战局", "start_frame": 16786, "end_frame": 21848},
    {"id": "ch6", "label": "双脑终章", "start_frame": 21848, "end_frame": 25354},
]

RUNTIME_JS = r"""
const canvas = document.querySelector('canvas');
const C = canvas.getContext('2d');
const W = 1920, H = 1080;

const FONT_CN = '"PingFang SC","Hiragino Sans GB","Microsoft YaHei","Noto Sans CJK SC",sans-serif';
const FONT_MONO = '"SF Mono","JetBrains Mono","Menlo",monospace';

// Semantic palette (Dark Documentary Plates × Editorial Paper UI)
const COL = {
  bg: '#070A10',
  paper: '#F7F5EE',
  paperSoft: '#EFECE2',
  ink: '#161A23',
  inkMuted: '#505868',
  green: '#8BD161',
  greenDeep: '#3F8A36',
  red: '#D94B2B',
  blue: '#3B82C4',
  cyan: '#38BDF8',
  amber: '#E5A93B',
  goldGlow: '#F59E0B',
  subBg: 'rgba(18, 23, 36, 0.92)',
  subBorder: 'rgba(255, 255, 255, 0.16)',
  white: '#F8FAFC',
};

const images = Object.fromEntries(
  Object.entries(ASSETS).map(([k, rel]) => {
    const img = new Image();
    img.src = '../' + rel;
    return [k, img];
  })
);

const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const ease = (x) => {
  x = clamp(x);
  return x * x * (3 - 2 * x);
};
const easeOutBack = (x) => {
  x = clamp(x);
  const c1 = 1.45;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(x - 1, 3) + c1 * Math.pow(x - 1, 2);
};
const gate = (t, start, dur = 0.45) => ease((t - start) / dur);
const pop = (t, start, dur = 0.42) => easeOutBack((t - start) / dur);

function withAlpha(a, fn) {
  if (a <= 0.004) return;
  C.save();
  C.globalAlpha *= clamp(a);
  fn();
  C.restore();
}

function roundRectPath(x, y, w, h, r = 12) {
  C.beginPath();
  C.roundRect(x, y, w, h, r);
}

function drawPlate(key, { zoom = 1.04, dx = 0, dy = 0, shade = 0.16 } = {}) {
  const img = images[key];
  if (!img || !img.naturalWidth) {
    C.fillStyle = COL.bg;
    C.fillRect(0, 0, W, H);
    return;
  }
  const scale = Math.max(W / img.width, H / img.height) * zoom;
  const dw = img.width * scale;
  const dh = img.height * scale;
  C.drawImage(img, (W - dw) / 2 + dx, (H - dh) / 2 + dy, dw, dh);
  if (shade > 0) {
    C.fillStyle = `rgba(6, 9, 15, ${shade})`;
    C.fillRect(0, 0, W, H);
  }
}

function drawScrimLeft(alpha = 0.85, stopX = 1260) {
  const g = C.createLinearGradient(0, 0, stopX, 0);
  g.addColorStop(0, `rgba(7, 10, 16, ${alpha})`);
  g.addColorStop(0.58, `rgba(7, 10, 16, ${alpha * 0.68})`);
  g.addColorStop(1, 'rgba(7, 10, 16, 0)');
  C.fillStyle = g;
  C.fillRect(0, 0, W, H);
}

function drawVignette() {
  // Top subtle scrim so chapter bar pops cleanly
  const gt = C.createLinearGradient(0, 0, 0, 160);
  gt.addColorStop(0, 'rgba(5, 8, 14, 0.72)');
  gt.addColorStop(1, 'rgba(5, 8, 14, 0)');
  C.fillStyle = gt;
  C.fillRect(0, 0, W, 160);

  // Bottom subtle scrim so subtitle pill pops cleanly
  const gb = C.createLinearGradient(0, H - 190, 0, H);
  gb.addColorStop(0, 'rgba(5, 8, 14, 0)');
  gb.addColorStop(1, 'rgba(5, 8, 14, 0.78)');
  C.fillStyle = gb;
  C.fillRect(0, H - 190, W, 190);
}

// =====================================================================
// 1. Top Proportional Bouncing Chapter Progress Bar
// =====================================================================
function drawTopChapterBar(globalFrame) {
  const barX = 76;
  const barW = W - 152;
  const gap = 10;
  const baseY = 26;
  const h = 38;
  const dropOffset = 10;

  // Give each chapter a visual weight proportional to duration with a readable floor
  const rawDurs = CHAPTERS.map((ch) => Math.max(2400, ch.end_frame - ch.start_frame));
  const totalWeight = rawDurs.reduce((a, b) => a + b, 0);
  const availW = barW - gap * (CHAPTERS.length - 1);

  let cx = barX;
  CHAPTERS.forEach((ch, idx) => {
    const w = (rawDurs[idx] / totalWeight) * availW;
    const isPast = globalFrame >= ch.end_frame;
    const isActive = globalFrame >= ch.start_frame && globalFrame < ch.end_frame;
    const prog = isPast
      ? 1
      : isActive
      ? clamp((globalFrame - ch.start_frame) / Math.max(1, ch.end_frame - ch.start_frame))
      : 0;

    // Smooth bounce drop when active
    const enterEase = isActive ? ease((globalFrame - ch.start_frame) / 10) : 0;
    const y = baseY + (isActive ? dropOffset * enterEase : 0);

    C.save();
    C.shadowColor = isActive ? 'rgba(139, 209, 97, 0.35)' : 'rgba(0, 0, 0, 0.35)';
    C.shadowBlur = isActive ? 18 : 10;
    C.shadowOffsetY = isActive ? 6 : 3;

    // Base warm-white pill card
    roundRectPath(cx, y, w, h, 9);
    C.fillStyle = isPast ? COL.green : 'rgba(246, 244, 238, 0.94)';
    C.fill();
    C.restore();

    // Progressive green fill inside active tab
    if (isActive && prog > 0) {
      C.save();
      roundRectPath(cx, y, w, h, 9);
      C.clip();
      C.fillStyle = COL.green;
      C.fillRect(cx, y, w * prog, h);
      C.restore();
    }

    // Crisp subtle border
    roundRectPath(cx, y, w, h, 9);
    C.strokeStyle = isActive ? 'rgba(255,255,255,0.65)' : 'rgba(22,26,35,0.12)';
    C.lineWidth = isActive ? 2 : 1;
    C.stroke();

    // Label text
    C.font = `${isActive ? 700 : 600} 19px ${FONT_CN}`;
    C.fillStyle = COL.ink;
    C.textAlign = 'center';
    C.textBaseline = 'middle';
    C.fillText(ch.label, cx + w / 2, y + h / 2 + 1);

    cx += w + gap;
  });
}

// =====================================================================
// 2. Editorial Paper Card & Sticky Note Components
// =====================================================================
function drawPaperCard(x, y, w, h, { accent = COL.red, radius = 14, shadow = 0.42 } = {}) {
  C.save();
  C.shadowColor = `rgba(0, 0, 0, ${shadow})`;
  C.shadowBlur = 34;
  C.shadowOffsetY = 14;
  roundRectPath(x, y, w, h, radius);
  C.fillStyle = COL.paper;
  C.fill();
  C.restore();

  // Left semantic accent stripe clipped to rounded rect
  C.save();
  roundRectPath(x, y, w, h, radius);
  C.clip();
  C.fillStyle = accent;
  C.fillRect(x, y, 10, h);
  C.restore();

  roundRectPath(x, y, w, h, radius);
  C.strokeStyle = 'rgba(255,255,255,0.5)';
  C.lineWidth = 1.2;
  C.stroke();
}

function drawStickyNote(x, y, w, h, text, { accent = COL.red, sub = '', angle = -0.025 } = {}) {
  C.save();
  C.translate(x + w / 2, y + h / 2);
  C.rotate(angle);
  C.translate(-w / 2, -h / 2);

  C.shadowColor = 'rgba(0, 0, 0, 0.45)';
  C.shadowBlur = 24;
  C.shadowOffsetY = 10;
  roundRectPath(0, 0, w, h, 10);
  C.fillStyle = '#FFFDF7';
  C.fill();
  C.shadowColor = 'transparent';

  // Top colored strip
  C.save();
  roundRectPath(0, 0, w, h, 10);
  C.clip();
  C.fillStyle = accent;
  C.fillRect(0, 0, w, 6);
  C.restore();

  C.font = `700 24px ${FONT_CN}`;
  C.fillStyle = accent;
  C.textAlign = 'left';
  C.textBaseline = 'middle';
  C.fillText(text, 20, sub ? h * 0.4 : h * 0.54);

  if (sub) {
    C.font = `500 18px ${FONT_CN}`;
    C.fillStyle = COL.inkMuted;
    C.fillText(sub, 20, h * 0.72);
  }
  C.restore();
}

function drawBadge(x, y, text, bg, fg = '#FFFFFF', fontSize = 20) {
  C.font = `700 ${fontSize}px ${FONT_CN}`;
  const tw = C.measureText(text).width;
  const padX = 16;
  const bh = fontSize + 18;
  const bw = tw + padX * 2;
  roundRectPath(x, y, bw, bh, 8);
  C.fillStyle = bg;
  C.fill();
  C.fillStyle = fg;
  C.textAlign = 'left';
  C.textBaseline = 'middle';
  C.fillText(text, x + padX, y + bh / 2 + 1);
  return bw;
}

// =====================================================================
// 3. macOS Evidence Window + Animated Highlighter & Hand-Drawn Red Box
// =====================================================================
function drawMacEvidenceWindow(x, y, w, h, imgKey, urlLabel, opts = {}) {
  const { cropTop = 0.14, cropBottom = 0.0, highlights = [], redBoxes = [], angle = 0 } = opts;
  const barH = 38;
  const img = images[imgKey];

  C.save();
  C.translate(x + w / 2, y + h / 2);
  C.rotate(angle);
  C.translate(-w / 2, -h / 2);

  // Outer shadow + frame
  C.save();
  C.shadowColor = 'rgba(0, 0, 0, 0.55)';
  C.shadowBlur = 42;
  C.shadowOffsetY = 18;
  roundRectPath(0, 0, w, h, 14);
  C.fillStyle = '#111318';
  C.fill();
  C.restore();

  // Clip window contents
  C.save();
  roundRectPath(0, 0, w, h, 14);
  C.clip();

  // macOS title bar
  C.fillStyle = '#ECEAE2';
  C.fillRect(0, 0, w, barH);
  ['#FF5F56', '#FFBD2E', '#27C93F'].forEach((col, i) => {
    C.beginPath();
    C.arc(20 + i * 20, barH / 2, 6.2, 0, Math.PI * 2);
    C.fillStyle = col;
    C.fill();
  });

  // URL pill
  roundRectPath(92, 7, w - 116, barH - 14, 6);
  C.fillStyle = '#DFDDD4';
  C.fill();
  C.font = `500 14px ${FONT_MONO}`;
  C.fillStyle = '#4A5160';
  C.textAlign = 'center';
  C.textBaseline = 'middle';
  C.fillText(urlLabel, 92 + (w - 116) / 2, barH / 2 + 1);

  // Image viewport
  const vy = barH;
  const vh = h - barH;
  if (img && img.naturalWidth) {
    const sy = img.height * cropTop;
    const sh = img.height * (1 - cropTop - cropBottom);
    const scale = Math.max(w / img.width, vh / sh);
    const dw = img.width * scale;
    const dh = sh * scale;
    C.drawImage(img, 0, sy, img.width, sh, (w - dw) / 2, vy, dw, dh);
  }

  // Animated yellow marker highlights (relative coords inside viewport 0..1)
  highlights.forEach((hl) => {
    if (hl.p <= 0) return;
    const hx = hl.x * w;
    const hy = vy + hl.y * vh;
    const hw = hl.w * w * ease(hl.p);
    const hh = hl.h * vh;
    C.fillStyle = hl.color || 'rgba(250, 204, 21, 0.36)';
    C.fillRect(hx, hy, hw, hh);
  });

  // Animated hand-drawn red callout boxes
  redBoxes.forEach((rb) => {
    if (rb.p <= 0) return;
    const p = ease(rb.p);
    const rx = rb.x * w;
    const ry = vy + rb.y * vh;
    const rw = rb.w * w;
    const rh = rb.h * vh;
    const perim = 2 * (rw + rh);
    C.save();
    C.strokeStyle = COL.red;
    C.lineWidth = 4;
    C.lineJoin = 'round';
    C.lineCap = 'round';
    C.setLineDash([perim * p, perim]);
    roundRectPath(rx, ry, rw, rh, 8);
    C.stroke();
    C.setLineDash([]);
    C.restore();
  });

  C.restore(); // end clip

  // Subtle glass border
  roundRectPath(0, 0, w, h, 14);
  C.strokeStyle = 'rgba(255, 255, 255, 0.28)';
  C.lineWidth = 1.5;
  C.stroke();
  C.restore();
}

// =====================================================================
// 4. Bottom Dark-Navy Pill Subtitle Bar
// =====================================================================
function drawSubtitlePill(globalFrame) {
  const cue = (DEFAULTS.captions || []).find(
    (c) => globalFrame >= c.start_frame && globalFrame < c.end_frame
  );
  if (!cue) return;

  const text = cue.text;
  C.font = `600 28px ${FONT_CN}`;
  const tw = C.measureText(text).width;
  const pillW = Math.min(W - 180, tw + 86);
  const pillH = 58;
  const px = (W - pillW) / 2;
  const py = H - 102;

  C.save();
  C.shadowColor = 'rgba(0, 0, 0, 0.45)';
  C.shadowBlur = 20;
  C.shadowOffsetY = 6;
  roundRectPath(px, py, pillW, pillH, 14);
  C.fillStyle = COL.subBg;
  C.fill();
  C.restore();

  roundRectPath(px, py, pillW, pillH, 14);
  C.strokeStyle = COL.subBorder;
  C.lineWidth = 1.2;
  C.stroke();

  // Blue '>' chevron prefix
  C.font = `800 26px ${FONT_MONO}`;
  C.fillStyle = COL.cyan;
  C.textAlign = 'left';
  C.textBaseline = 'middle';
  C.fillText('>', px + 24, py + pillH / 2 + 1);

  // Caption text
  C.font = `600 28px ${FONT_CN}`;
  C.fillStyle = COL.white;
  C.fillText(text, px + 50, py + pillH / 2 + 1);
}

// =====================================================================
// ACT 1: Prologue · The Misplaced Battleground (0.0s - 24.47s)
// =====================================================================
function renderAct1(t) {
  if (t < 4.85) {
    // Beat 1: Token river plate + Editorial opener card
    drawPlate('tokens', { zoom: 1.08 + t * 0.015, dx: -16 + t * 6, dy: 8 - t * 4, shade: 0.14 });
    drawScrimLeft(0.86, 1180);

    const a = gate(t, 0.25, 0.5) * (1 - gate(t, 4.35, 0.4));
    withAlpha(a, () => {
      const s = pop(t, 0.25, 0.5);
      const yOff = (1 - s) * 26;
      drawPaperCard(104, 240 + yOff, 680, 224, { accent: COL.blue });
      drawBadge(140, 272 + yOff, '序幕 · AI 路线之争', COL.blue, '#FFF', 19);
      C.font = `800 54px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.textAlign = 'left';
      C.textBaseline = 'middle';
      C.fillText('一场烧出学术圈的', 140, 354 + yOff);
      C.fillText('路线分歧', 140, 418 + yOff);
    });
  } else {
    // Beat 2+: Quartz prism splitting cyan (LLM) & amber (JEPA)
    const pt = t - 4.85;
    drawPlate('prism', { zoom: 1.05 + pt * 0.008, dx: 0, dy: 12 - pt * 2, shade: 0.18 });

    // Subtle dimming during final thesis slam
    const thesisIn = gate(t, 21.4, 0.5);
    if (thesisIn > 0) {
      C.fillStyle = `rgba(7, 10, 16, ${0.56 * thesisIn})`;
      C.fillRect(0, 0, W, H);
    }

    const cardsFadeOut = 1 - gate(t, 21.2, 0.45);

    // Left LLM Paper Card (4.9s+)
    withAlpha(gate(t, 4.95, 0.5) * cardsFadeOut, () => {
      const s = pop(t, 4.95, 0.5);
      const x = 96 - (1 - s) * 30;
      const y = 175;
      drawPaperCard(x, y, 520, 198, { accent: COL.blue });
      drawBadge(x + 32, y + 28, '阵营 A · LLM', COL.blue, '#FFF', 18);
      C.font = `800 38px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.textAlign = 'left';
      C.textBaseline = 'middle';
      C.fillText('千亿参数大语言模型', x + 32, y + 104);
      C.font = `500 22px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('预测下一个词 · 狂飙的符号智能', x + 32, y + 154);
    });

    // Right JEPA / AMI Labs Paper Card (8.5s+)
    withAlpha(gate(t, 8.5, 0.5) * cardsFadeOut, () => {
      const s = pop(t, 8.5, 0.5);
      const x = 1280 + (1 - s) * 30;
      const y = 175;
      drawPaperCard(x, y, 544, 222, { accent: COL.amber });
      drawBadge(x + 32, y + 28, '阵营 B · JEPA', COL.amber, COL.ink, 18);
      C.font = `800 38px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.textAlign = 'left';
      C.textBaseline = 'middle';
      C.fillText('杨立昆 × AMI Labs', x + 32, y + 104);
      C.font = `600 24px ${FONT_CN}`;
      C.fillStyle = COL.red;
      C.fillText('离开 Meta · 押注 10 亿美金', x + 32, y + 152);
      C.font = `500 20px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('押注抽象世界模型与物理直觉', x + 32, y + 190);
    });

    // LeCun's bold claim sticky card (14.8s - 21.2s)
    withAlpha(gate(t, 14.8, 0.5) * cardsFadeOut, () => {
      const s = pop(t, 14.8, 0.5);
      const y = 665 + (1 - s) * 24;
      drawPaperCard(420, y, 1080, 146, { accent: COL.red });
      drawBadge(454, y + 22, '与整个硅谷为敌的判断', COL.red, '#FFF', 18);
      C.font = `800 38px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.textAlign = 'left';
      C.textBaseline = 'middle';
      C.fillText('「大语言模型，走不通真正的通用智能」', 454, y + 96);

      // Animated red underline under 走不通真正的通用智能
      const ul = gate(t, 17.5, 0.6);
      if (ul > 0) {
        C.strokeStyle = COL.red;
        C.lineWidth = 4;
        C.beginPath();
        C.moveTo(735, y + 122);
        C.lineTo(735 + 370 * ul, y + 122);
        C.stroke();
      }
    });

    // Final Thesis Paper Card Slam (21.5s - 24.47s)
    withAlpha(thesisIn, () => {
      const s = pop(t, 21.5, 0.45);
      C.save();
      C.translate(W / 2, 495);
      C.scale(0.92 + 0.08 * s, 0.92 + 0.08 * s);
      C.translate(-560, -130);
      drawPaperCard(0, 0, 1120, 260, { accent: COL.red, radius: 18 });
      drawBadge(46, 36, '核心破题', COL.red, '#FFF', 20);
      C.font = `900 58px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.textAlign = 'left';
      C.textBaseline = 'middle';
      C.fillText('双方争论的焦点，可能放错了位置', 46, 138);
      C.font = `500 25px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('LLM 与 JEPA 并不是同一条赛道上的替代品', 46, 206);
      C.restore();
    });
  }
}

// =====================================================================
// ACT 2: Community Buzz · macOS Evidence Windows & Hero Card (34.73s)
// =====================================================================
function renderAct2(t) {
  drawPlate('desk', { zoom: 1.05 + t * 0.005, dx: -10 + t * 0.8, dy: 0, shade: 0.24 });

  const splitAt = 20.2; // 44.7s global ("今天，让我们把情绪和热搜全部关掉...")
  const evidenceOut = 1 - gate(t, splitAt, 0.55);

  // Part A: Dual macOS Evidence Windows (0s - 20.2s)
  withAlpha(evidenceOut, () => {
    // Left Tweet Window (0.4s+)
    withAlpha(gate(t, 0.4, 0.55), () => {
      const s = pop(t, 0.4, 0.55);
      drawMacEvidenceWindow(
        130,
        155 + (1 - s) * 32,
        680,
        690,
        'post1',
        'x.com/DavidSunok47 · 归档实录',
        {
          cropTop: 0.145,
          cropBottom: 0.02,
          angle: -0.014,
          highlights: [
            { x: 0.025, y: 0.258, w: 0.45, h: 0.056, p: (t - 4.0) / 0.55 },
          ],
          redBoxes: [
            { x: 0.295, y: 0.512, w: 0.225, h: 0.056, p: (t - 2.4) / 0.5 },
          ],
        }
      );
    });

    // Left floating sticky note (4.5s+)
    withAlpha(gate(t, 4.5, 0.45), () => {
      const s = pop(t, 4.5, 0.45);
      drawStickyNote(610, 122 + (1 - s) * 18, 360, 102, '101万浏览 · 宣称解决 JEPA', {
        accent: COL.red,
        sub: '浙大博一学生发帖 · 承诺即将开源',
        angle: 0.022,
      });
    });

    // Right Tweet Window (9.4s+, "开源社区的极客更是顺着线索连夜复现")
    withAlpha(gate(t, 9.4, 0.55), () => {
      const s = pop(t, 9.4, 0.55);
      drawMacEvidenceWindow(
        1060,
        155 + (1 - s) * 32,
        710,
        690,
        'post2',
        'x.com/HaoZhang623 · 社区复现记录',
        {
          cropTop: 0.12,
          cropBottom: 0.16,
          angle: 0.014,
          highlights: [
            { x: 0.02, y: 0.272, w: 0.94, h: 0.115, p: (t - 10.6) / 0.6 },
            { x: 0.02, y: 0.455, w: 0.88, h: 0.095, p: (t - 11.4) / 0.5, color: 'rgba(56, 189, 248, 0.30)' },
          ],
          redBoxes: [
            { x: 0.02, y: 0.268, w: 0.94, h: 0.122, p: (t - 11.0) / 0.55 },
          ],
        }
      );
    });

    // Right floating sticky note (11.2s+) — top-right to balance layout cleanly
    withAlpha(gate(t, 11.2, 0.45), () => {
      const s = pop(t, 11.2, 0.45);
      drawStickyNote(1475, 116 + (1 - s) * 18, 340, 96, '开源极客连夜复现 ↗', {
        accent: COL.blue,
        sub: '杨立昆本人现身围观',
        angle: -0.02,
      });
    });

    // Split opinion badges (13.2s+, "舆论瞬间裂成两半")
    withAlpha(gate(t, 13.6, 0.45), () => {
      drawStickyNote(150, 745, 340, 92, '「大模型时代即将终结！」', {
        accent: COL.red,
        sub: '狂热派欢呼',
        angle: -0.028,
      });
    });
    withAlpha(gate(t, 16.4, 0.45), () => {
      drawStickyNote(1410, 745, 340, 92, '「又一次学术造神？」', {
        accent: COL.inkMuted,
        sub: '冷静派质疑',
        angle: 0.024,
      });
    });
  });

  // Part B: Calm Editorial Hero Title Card (20.4s - 34.73s)
  const heroIn = gate(t, splitAt + 0.25, 0.6);
  if (heroIn > 0) {
    C.fillStyle = `rgba(7, 10, 16, ${0.62 * heroIn})`;
    C.fillRect(0, 0, W, H);
  }
  withAlpha(heroIn, () => {
    const s = pop(t, splitAt + 0.25, 0.55);
    const cy = 435 + (1 - s) * 28;
    drawPaperCard(310, cy - 170, 1300, 340, { accent: COL.amber, radius: 20 });
    drawBadge(362, cy - 128, '13 分钟深度拆解 · 关掉热搜情绪', COL.ink, COL.amber, 20);

    C.font = `900 84px ${FONT_CN}`;
    C.fillStyle = COL.ink;
    C.textAlign = 'left';
    C.textBaseline = 'middle';
    C.fillText('JEPA 终极解码', 362, cy - 22);

    C.font = `600 34px ${FONT_CN}`;
    C.fillStyle = COL.red;
    C.fillText('为什么说「JEPA 取代 LLM」本身就是伪命题？', 362, cy + 72);

    // Two sub-agenda pills below hero card
    withAlpha(gate(t, splitAt + 3.6, 0.5), () => {
      drawPaperCard(310, cy + 204, 625, 108, { accent: COL.blue, radius: 12 });
      C.font = `700 24px ${FONT_CN}`;
      C.fillStyle = COL.blue;
      C.fillText('01 · 它在解什么死题？', 344, cy + 242);
      C.font = `500 20px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('信息熵陷阱、潜空间预测与表征坍缩', 344, cy + 280);
    });
    withAlpha(gate(t, splitAt + 7.2, 0.5), () => {
      drawPaperCard(985, cy + 204, 625, 108, { accent: COL.greenDeep, radius: 12 });
      C.font = `700 24px ${FONT_CN}`;
      C.fillStyle = COL.greenDeep;
      C.fillText('02 · 终局不是替代，而是咬合', 1019, cy + 242);
      C.font = `500 20px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('物理世界模型底座 × 语言符号外脑', 1019, cy + 280);
    });
  });
}

// =====================================================================
// ACT 3: Cat's Paradox · Moravec's Paradox (42.17s)
// =====================================================================
function renderAct3(t) {
  // Cinematic dark documentary kitten plate (right 55% kitten + water glass, left 45% dark space)
  drawPlate('cat', { zoom: 1.04 + t * 0.004, dx: 18 - t * 0.5, dy: 0, shade: 0.1 });
  drawScrimLeft(0.84, 1060);

  const paradoxPhase = gate(t, 21.8, 0.55); // 81.0s global ("这就是人工智能史上最著名的莫拉维克悖论")
  const listOut = 1 - paradoxPhase;

  // Phase 1 (0s - 21.8s): Left 3-row Editorial Paper Checklist Card
  withAlpha(gate(t, 0.3, 0.5) * listOut, () => {
    const s = pop(t, 0.3, 0.5);
    const x = 96;
    const y = 165 + (1 - s) * 24;
    drawPaperCard(x, y, 710, 446, { accent: COL.blue, radius: 16 });
    drawBadge(x + 34, y + 32, '第一幕 · 人类眼中的高难抽象任务', COL.blue, '#FFF', 19);

    const rows = [
      { idx: '01', title: '律师资格考试', tag: '§ 42.1', at: 1.5 },
      { idx: '02', title: '编写复杂系统代码', tag: 'return ✓', at: 3.1 },
      { idx: '03', title: '一分钟读完量子力学教材', tag: 'ψ(x)', at: 5.0 },
    ];
    rows.forEach((r, i) => {
      const ry = y + 126 + i * 102;
      const ra = gate(t, r.at, 0.45);
      withAlpha(0.2 + 0.8 * ra, () => {
        roundRectPath(x + 34, ry - 32, 642, 78, 10);
        C.fillStyle = '#EFECE2';
        C.fill();

        C.font = `800 22px ${FONT_MONO}`;
        C.fillStyle = COL.blue;
        C.textAlign = 'left';
        C.textBaseline = 'middle';
        C.fillText(r.idx, x + 54, ry + 7);

        C.font = `700 30px ${FONT_CN}`;
        C.fillStyle = COL.ink;
        C.fillText(r.title, x + 106, ry + 7);

        // Animated green checkmark badge
        if (ra > 0.3) {
          drawBadge(x + 564, ry - 14, '通关 ✓', COL.greenDeep, '#FFF', 18);
        }
      });
    });
  });

  // Robot failure sticky warning (18.2s - 21.8s, "它大概率会当场失控")
  withAlpha(gate(t, 18.0, 0.45) * listOut, () => {
    const s = pop(t, 18.0, 0.45);
    drawStickyNote(120, 650 + (1 - s) * 20, 640, 128, '搭载最强大模型的机器人：当场失控 ✕', {
      accent: COL.red,
      sub: '无法在 0.1 秒内完成实时重心与避障闭环',
      angle: -0.015,
    });
  });

  // Right-side Physics HUD over Kitten & Water Glass (10.8s+, stays visible throughout)
  withAlpha(gate(t, 10.8, 0.6), () => {
    // Subtle luminous amber parabolic trajectory arc above the kitten's leap
    const arcProg = gate(t, 12.2, 1.1);
    if (arcProg > 0) {
      C.save();
      C.strokeStyle = COL.goldGlow;
      C.lineWidth = 4;
      C.setLineDash([12, 10]);
      C.beginPath();
      const steps = 40;
      const maxI = Math.floor(steps * arcProg);
      for (let i = 0; i <= maxI; i++) {
        const u = i / steps;
        const ax = 875 + 625 * u;
        const ay = 470 - 255 * Math.sin(Math.PI * u * 0.95);
        if (i === 0) C.moveTo(ax, ay);
        else C.lineTo(ax, ay);
      }
      C.stroke();
      C.setLineDash([]);
      C.restore();
    }

    // 0.1s physics intuition callout badge (top-right, cleanly clear of kitten face)
    withAlpha(gate(t, 14.8, 0.5), () => {
      drawStickyNote(1435, 124, 390, 114, '0.1 秒 · 实时物理直觉', {
        accent: COL.amber,
        sub: '重心微调 · 避开水杯 · 稳稳落地',
        angle: 0.018,
      });
    });

    // Subtle target ring around water glass edge (15.5s+)
    withAlpha(gate(t, 15.5, 0.5), () => {
      C.save();
      C.strokeStyle = COL.red;
      C.lineWidth = 3;
      C.setLineDash([8, 6]);
      roundRectPath(1522, 548, 262, 332, 16);
      C.stroke();
      C.setLineDash([]);
      C.restore();
      drawBadge(1555, 892, '障碍物：边缘水杯', COL.red, '#FFF', 18);
    });
  });

  // Phase 2 (21.8s - 42.17s): Left Moravec's Paradox Editorial Thesis Card
  withAlpha(paradoxPhase, () => {
    const s = pop(t, 21.8, 0.5);
    const x = 96;
    const y = 165 + (1 - s) * 24;
    drawPaperCard(x, y, 730, 470, { accent: COL.red, radius: 18 });
    drawBadge(x + 36, y + 34, "MORAVEC'S PARADOX", COL.red, '#FFF', 18);

    C.font = `900 62px ${FONT_CN}`;
    C.fillStyle = COL.ink;
    C.textAlign = 'left';
    C.textBaseline = 'middle';
    C.fillText('莫拉维克悖论', x + 36, y + 128);

    // Row 1: Abstract reasoning -> Easy for AI (preview dim at 21.8s, full pop at 24.8s)
    const r1 = gate(t, 24.8, 0.5);
    withAlpha(0.32 + 0.68 * r1, () => {
      roundRectPath(x + 36, y + 194, 658, 102, 12);
      C.fillStyle = '#E8F4E3';
      C.fill();
      C.font = `700 28px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.fillText('人类觉得极难的抽象推理', x + 58, y + 232);
      C.font = `500 20px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('律师考试 / 写代码 / 量子力学', x + 58, y + 268);
      drawBadge(x + 516, y + 225, '机器反而简单', COL.greenDeep, '#FFF', 20);
    });

    // Row 2: Physical intuition -> Hard for AI (preview dim at 21.8s, full pop at 29.0s)
    const r2 = gate(t, 29.0, 0.5);
    withAlpha(0.32 + 0.68 * r2, () => {
      roundRectPath(x + 36, y + 322, 658, 102, 12);
      C.fillStyle = '#FCEAE5';
      C.fill();
      C.font = `700 28px ${FONT_CN}`;
      C.fillStyle = COL.ink;
      C.fillText('哺乳动物与生俱来的物理直觉', x + 58, y + 360);
      C.font = `500 20px ${FONT_CN}`;
      C.fillStyle = COL.inkMuted;
      C.fillText('跃桌避障 / 重力预判 / 空间平衡', x + 58, y + 396);
      drawBadge(x + 516, y + 353, 'AI 难如登天', COL.red, '#FFF', 20);
    });
  });

  // Closing bridge sticky note (35.0s+, "大模型和真实世界之间，隔着一道被忽略的鸿沟")
  withAlpha(gate(t, 35.0, 0.5), () => {
    const s = pop(t, 35.0, 0.5);
    drawStickyNote(118, 675 + (1 - s) * 20, 680, 122, '大模型 ↔ 真实世界：被忽略的鸿沟', {
      accent: COL.amber,
      sub: '下一幕：为什么「预测下一帧像素」会撞上信息熵灾难？',
      angle: -0.012,
    });
  });
}

// =====================================================================
// Deterministic Frame Entry Point
// =====================================================================
window.seekFrame = function seekFrame(frame, fps = 30, props = {}) {
  const f = Math.max(0, Number(frame) || 0);
  const t = f / (Number(fps) || 30);
  const globalFrame = (DEFAULTS.frameOffset || 0) + f;

  C.clearRect(0, 0, W, H);
  C.fillStyle = COL.bg;
  C.fillRect(0, 0, W, H);

  if (SHOT === 0) renderAct1(t);
  else if (SHOT === 1) renderAct2(t);
  else renderAct3(t);

  drawVignette();
  drawTopChapterBar(globalFrame);
  drawSubtitlePill(globalFrame);
};

// Initial render on load
window.addEventListener('load', () => window.seekFrame(0, 30, DEFAULTS));
"""


def build_bundle() -> None:
    if BUNDLE.exists():
        shutil.rmtree(BUNDLE)
    for sub in ("scenes", "plates", "assets", "audio"):
        (BUNDLE / sub).mkdir(parents=True, exist_ok=True)

    # 1. Copy archival tweet assets
    shutil.copytree(SOURCE_FULL / "assets", BUNDLE / "assets", dirs_exist_ok=True)

    # 2. Copy existing 3 dark documentary plates + new Act 3 kitten plate
    for plate_name in ("tokens.jpg", "prism.jpg", "desk.jpg"):
        shutil.copy2(SOURCE_OPENING / "plates" / plate_name, BUNDLE / "plates" / plate_name)
    if not CAT_PLATE_SRC.exists():
        raise FileNotFoundError(f"Missing generated Act 3 plate: {CAT_PLATE_SRC}")
    shutil.copy2(CAT_PLATE_SRC, BUNDLE / "plates" / "cat.jpg")

    assets_map = {
        "tokens": "plates/tokens.jpg",
        "prism": "plates/prism.jpg",
        "desk": "plates/desk.jpg",
        "cat": "plates/cat.jpg",
        "post1": "assets/01_junhan_sun_tweet.png",
        "post2": "assets/03_haozhang_repro_tweet.png",
    }

    # 3. Load full manifest & frame-accurate dialogue cues
    full_manifest = json.loads((SOURCE_FULL / "render_manifest.json").read_text(encoding="utf-8"))
    cues = json.loads((SOURCE_WORK / "literal_cues.json").read_text(encoding="utf-8"))

    pilot_acts = full_manifest["acts"][:3]
    offset = 0
    for idx, act in enumerate(pilot_acts):
        dur = int(act["duration_frames"])
        end = offset + dur
        act_cues = [c for c in cues if c["end_frame"] > offset and c["start_frame"] < end]
        props = {
            "frameOffset": offset,
            "durationFrames": dur,
            "captions": act_cues,
        }
        act["props"] = props
        act["transition_in"] = "hard_cut"
        act["transition_sec"] = 0

        html_content = f"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>{act['act_id']}</title>
  <style>
    html, body {{
      margin: 0;
      width: 100%;
      height: 100%;
      overflow: hidden;
      background: #070A10;
    }}
    canvas {{
      display: block;
      width: 100vw;
      height: 100vh;
    }}
  </style>
</head>
<body>
  <canvas width="1920" height="1080" aria-label="{act['act_id']}"></canvas>
  <script>
    const SHOT = {idx};
    const ASSETS = {json.dumps(assets_map, ensure_ascii=False)};
    const CHAPTERS = {json.dumps(FULL_CHAPTERS, ensure_ascii=False)};
    const DEFAULTS = {json.dumps(props, ensure_ascii=False)};
    {RUNTIME_JS}
  </script>
</body>
</html>
"""
        (BUNDLE / act["html_path"]).write_text(html_content, encoding="utf-8")
        offset = end

    # 4. Slice master audio to exact 3-act duration (3041 frames @ 30fps = 101.367s)
    total_sec = offset / 30.0
    master_out = BUNDLE / "audio" / "master.m4a"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-v",
            "error",
            "-i",
            str(SOURCE_FULL / "audio" / "master.m4a"),
            "-t",
            f"{total_sec:.3f}",
            "-c:a",
            "copy",
            str(master_out),
        ],
        check=True,
    )

    # 5. Write render_manifest.json
    pilot_manifest = {
        "project_name": "JEPA 旗舰片 · v3 样段（前3幕 · 暗色纪录片×编辑部UI）",
        "job_slug": JOB_SLUG,
        "trace_id": "handoff_20261217_jepa_pilot_v3",
        "width": 1920,
        "height": 1080,
        "fps": 30,
        "render_mode": "final",
        "encoder": "auto",
        "alpha_codec": "qtrle",
        "workers": 4,
        "acts": pilot_acts,
        "audio": {
            "master_audio_path": "audio/master.m4a",
            "target_lufs": -14,
            "audio_bitrate": "192k",
        },
        "color_grade": {"enabled": False},
        "subtitles": [
            {
                "start_sec": round(c["start_frame"] / 30.0, 3),
                "end_sec": round(min(offset, c["end_frame"]) / 30.0, 3),
                "text": c["text"],
            }
            for c in cues
            if c["start_frame"] < offset
        ],
        "cover_time_sec": 49.0,
        "contact_sheet_cols": 4,
        "contact_sheet_rows": 3,
    }
    (BUNDLE / "render_manifest.json").write_text(
        json.dumps(pilot_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Built {BUNDLE}: {len(pilot_acts)} acts, {offset} frames ({total_sec:.2f}s)")


if __name__ == "__main__":
    build_bundle()
