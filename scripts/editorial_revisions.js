const ctx = document.querySelector("canvas").getContext("2d");
const assets = Object.fromEntries([...document.querySelectorAll("[data-asset]")].map(img => [img.dataset.asset, img]));
const paper = "#f5f0e7";
const ink = "#19231f";
const muted = "#58645d";
const rule = "#d7d4c7";
const green = "#17694e";
const leaf = "#bdec8e";
const ochre = "#a54925";
const faded = "#e9e0d2";
const font = '"PingFang SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif';
const clamp = value => Math.max(0, Math.min(1, value));
const lerp = (a, b, t) => a + (b - a) * t;
const ease = t => { const p = clamp(t); return p * p * (3 - 2 * p); };
const cueAt = scene.cues.map(cue => cue.start_sec);
const motion = (t, start, duration = 1) => ease((t - start) / duration);

function rect(x, y, w, h, fill, radius = 0) {
  ctx.fillStyle = fill;
  ctx.beginPath();
  ctx.roundRect(x, y, Math.max(0, w), Math.max(0, h), radius);
  ctx.fill();
}
function line(x, y, xx, yy, color = rule, width = 2) {
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(xx, yy);
  ctx.stroke();
}
function circle(x, y, r, color) {
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(x, y, Math.max(0, r), 0, Math.PI * 2);
  ctx.fill();
}
function text(label, x, y, size, color = ink, weight = 600, align = "left") {
  ctx.font = `${weight} ${size}px ${font}`;
  ctx.fillStyle = color;
  ctx.textBaseline = "middle";
  ctx.textAlign = align;
  ctx.fillText(label, x, y);
}
function image(name, x, y, w, h, { contain = false, zoom = 1, focus = 0.5 } = {}) {
  const img = assets[name];
  if (!img?.complete || !img.naturalWidth || w < 1 || h < 1) return;
  const scale = (contain ? Math.min(w / img.naturalWidth, h / img.naturalHeight) :
    Math.max(w / img.naturalWidth, h / img.naturalHeight)) * zoom;
  const dw = img.naturalWidth * scale;
  const dh = img.naturalHeight * scale;
  ctx.save();
  ctx.beginPath();
  ctx.rect(x, y, w, h);
  ctx.clip();
  ctx.drawImage(img, x + (w - dw) * 0.5, y + (h - dh) * focus, dw, dh);
  ctx.restore();
}
function stage(tag, title, { dark = false, note = "" } = {}) {
  const fg = dark ? paper : ink;
  const second = dark ? leaf : green;
  rect(0, 0, 1920, 1080, dark ? ink : paper);
  text(tag, 108, 112, 29, second, 700);
  line(108, 149, 1812, 149, dark ? "#4a5950" : rule);
  text(title, 108, 236, 83, fg, 760);
  if (note) text(note, 108, 871, 25, dark ? "#ccd6c9" : muted, 500);
}
function label(labelText, x, y, color = green, align = "left") {
  text(labelText, x, y, 35, color, 680, align);
}
function titleBlock(lines, x, y, size, color = ink) {
  lines.forEach((item, i) => text(item, x, y + i * size * 1.22, size, color, 750));
}
function subtitleLayout(value) {
  ctx.font = `630 40px ${font}`;
  const widthOf = item => ctx.measureText(item).width;
  let lines = [value];
  if (widthOf(value) > 1510) {
    const tokens = value.match(/[A-Za-z][A-Za-z0-9.-]* +|[A-Za-z][A-Za-z0-9.-]*|[^]/gu);
    const allBreaks = tokens.slice(1).map((_, i) => [
      tokens.slice(0, i + 1).join("").trim(), tokens.slice(i + 1).join("").trim(),
    ]);
    const fit = allBreaks.filter(([a, b]) =>
      a && b && widthOf(a) <= 1510 && widthOf(b) <= 1510 && !/^[，。！？、；：,.!?]/u.test(b));
    const score = ([a, b]) =>
      Math.abs(widthOf(a) - widthOf(b)) + (/[，。！？、；：,.!?]$/u.test(a) ? 0 : 320);
    fit.sort((a, b) => score(a) - score(b));
    if (fit.length) lines = fit[0];
  }
  return { lines, width: Math.max(...lines.map(widthOf)) + 72 };
}
const subtitles = scene.cues.map(cue => ({ ...cue, ...subtitleLayout(cue.text) }));
function caption(t) {
  const cue = subtitles.find(c => c.start_sec <= t && t < c.end_sec);
  if (!cue) return;
  const { lines, width } = cue;
  const height = lines.length * 48 + 22;
  const top = 1006 - height;
  rect((1920 - width) / 2, top, width, height, "#19231ff5", 12);
  lines.forEach((item, i) => text(item.trim(), 960, top + 35 + 48 * i, 40, "#ffffff", 630, "center"));
}

const samples = Array.from({ length: 54 }, (_, i) => ({
  angle: i * 2.399963,
  radius: Math.sqrt((i + 0.5) / 54),
}));
function cloud(x, y, spread, color, t, tilt = 1) {
  samples.forEach(({ angle, radius }, i) => {
    const a = angle + Math.sin(t * 0.9 + i) * 0.08;
    circle(x + Math.cos(a) * radius * spread, y + Math.sin(a) * radius * spread * tilt,
      5 + (i % 3) * 1.2, color);
  });
}
function grid(x, y, w, h, dark = false) {
  const tone = dark ? "#394940" : "#e1dcd0";
  for (let i = 1; i < 12; i++) line(x + i * w / 12, y, x + i * w / 12, y + h, tone);
  for (let i = 1; i < 5; i++) line(x, y + i * h / 5, x + w, y + i * h / 5, tone);
}
function marker(x, y, t, color = green) {
  circle(x, y, 14, color);
  ctx.save();
  ctx.globalAlpha = 1 - t;
  circle(x, y, 22 + 37 * t, color);
  ctx.restore();
}

function collapse(t, beat) {
  const photoEnd = cueAt[0] + 2.6;
  if (t < photoEnd) {
    const split = lerp(900, 960, motion(t, 0, 2.6));
    rect(0, 0, 1920, 1080, ink);
    image("cat.jpg", 0, 0, split - 5, 1080, { zoom: 1.04 + t * 0.024, focus: 0.39 });
    image("car.jpg", split + 5, 0, 1920 - split, 1080, { zoom: 1.03 + t * 0.025 });
    const shade = ctx.createLinearGradient(0, 400, 0, 1080);
    shade.addColorStop(0, "#11181300");
    shade.addColorStop(1, "#111813ea");
    rect(0, 400, 1920, 680, shade);
    text("猫", 110, 765, 114, paper, 800);
    text("汽车", split + 88, 765, 114, paper, 800);
    text("Halved sandwich · Public domain", 111, 853, 23, paper);
    text("Throwawayacc222 · CC0", split + 92, 853, 23, paper);
    return;
  }
  if (beat < 2) {
    stage("JEPA / 表征坍缩", beat === 0 ? "两种输入，一个点" : "差异消失了", {
      dark: beat === 0, note: "表征空间示意 · 每个点代表一张图的编码",
    });
    grid(180, 340, 1560, 490, beat === 0);
    const reveal = t < cueAt[1];
    const p = reveal ? motion(t, photoEnd + 0.15, 2.4) :
      motion(t, cueAt[1] + 2, 2.8);
    const spread = lerp(202, 6, p);
    const left = lerp(592, 960, p);
    const right = lerp(1328, 960, p);
    cloud(left, 580, spread, reveal ? leaf : green, t, 0.76);
    cloud(right, 580, spread, reveal ? "#f4ad72" : ochre, t, 0.76);
    if (p > 0.82) marker(960, 580, motion(p, 0.82, 0.18), reveal ? paper : green);
    if (p < 0.45) {
      label("猫", left, 786, reveal ? leaf : green, "center");
      label("汽车", right, 786, reveal ? "#f4ad72" : ochre, "center");
    }
    return;
  }
  stage("SADL / 研究来源", "只看输出，会漏掉什么？", { note: "Sun 等 · arXiv:2611.21596 · 2026" });
  rect(110, 342, 1700, 487, "#e7e1d5");
  const offset = 40 * (1 - motion(t, cueAt[2], 0.75));
  line(177, 448 + offset, 302, 448 + offset, green, 8);
  text("SADL", 178, 551 + offset, 146, ink, 800);
  text("表征坍缩的供需几何", 187, 690 + offset, 53, green, 700);
  line(925, 425, 925, 754, "#c8c3b4");
  titleBlock(["问题在内部", "答案也要往里找"], 1010, 522, 63);
}

function projector(t, beat) {
  const tags = ["投影头的输出", "回到编码器", "同一批输入，两种观察位置"];
  const dark = beat === 1;
  stage("JEPA / 隐性坍缩", tags[beat], { dark, note: "示意 · 两边是同一批输入的不同处理阶段" });
  if (beat < 2) {
    grid(185, 320, 1550, 522, dark);
    const start = beat === 1 ? cueAt[1] : cueAt[0];
    const reveal = motion(t, start + (beat === 1 ? 0.6 : 0.3), 1.65);
    const spread = beat === 0 ? lerp(55, 450, reveal) : lerp(338, 26, reveal);
    cloud(960, 567, spread, dark ? leaf : green, t, beat === 0 ? 0.49 : 0.66);
    if (beat === 1 && reveal > 0.82) {
      line(1001, 564, 1216, 456, leaf, 2);
      label("样本差异已经很小", 1235, 451, leaf);
    }
    return;
  }
  rect(111, 357, 783, 465, "#eae3d8");
  rect(1026, 357, 783, 465, "#e4eadf");
  label("编码器 H", 172, 420);
  label("投影头输出 Z", 1087, 420);
  const drive = motion(t, cueAt[2] + 0.46, 1.6);
  cloud(475, 632, 26, ochre, t);
  cloud(1425, 632, lerp(32, 239, drive), green, t, 0.58);
  line(484, 632, 1030, 632, "#8b978f", 3);
  marker(lerp(495, 1046, drive), 632, drive);
  text("批归一化", 960, 510, 38, ink, 680, "center");
}

function supply(t, beat) {
  if (beat === 2) {
    stage("SADL / 原模型结构", "把约束加回编码器", { dark: true, note: "Sun 等 · SADL · arXiv:2611.21596" });
    const pulse = motion(t, cueAt[2] + 0.35, 1.3);
    const node = (x, title, primary) => {
      rect(x, 444, 450, 207, primary ? leaf : "#293c32", 14);
      text(title, x + 225, 548, 61, primary ? ink : paper, 700, "center");
    };
    node(215, "编码器 H", true);
    node(1255, "投影头 Z", false);
    line(670, 545, 1255, 545, "#9cae9f", 4);
    line(1245, 732, lerp(1245, 444, pulse), 732, leaf, 6);
    line(444, 732, 444, 651, leaf, 6);
    label("从输出读取需求，约束加在 H", 958, 793, leaf, "center");
    return;
  }
  const sub = cueAt[1];
  const fall = beat === 1 ? motion(t, sub + 1.5, 1.22) : 0;
  stage("SADL / 供需几何", beat === 0 ? "把差异画成两把标尺" : "低于需求，约束才启动", {
    note: "机制示意 · 供给低于需求时，单边约束才生效",
  });
  const wanted = 930;
  const actual = lerp(1140, 545, fall);
  const start = 492;
  const reveal = motion(t, cueAt[0] + 0.26, 1.45);
  label("供给", 152, 478);
  label("需求", 152, 676, ochre);
  rect(start, 439, 1200, 83, faded, 8);
  rect(start, 637, 1200, 83, faded, 8);
  rect(start, 439, actual * reveal, 83, green, 8);
  rect(start, 637, wanted * reveal, 83, ochre, 8);
  if (beat === 1 && actual < wanted) {
    const left = start + actual + 10;
    const right = start + wanted;
    line(left, 472, right, 472, ochre, 4);
    line(right, 456, right, 521, ochre, 4);
    if (right - left > 125) label("缺口", (left + right) / 2, 566, ochre, "center");
  } else if (reveal > 0.8) {
    label("惩罚为 0", 1505, 780, green, "center");
  }
}

function results(t, beat) {
  if (beat === 1) {
    stage("SADL / 官方实验图", "早期控制表现", { note: "来源 · zju3dv/SADL · Epoch-1 Control Success" });
    rect(108, 311, 1704, 542, "#ffffff");
    image("results.svg", 138, 332, 1644, 501, { contain: true, zoom: 1 + motion(t, cueAt[1], 8) * 0.03 });
    return;
  }
  if (beat === 2) {
    stage("SADL / 结论", "回到表征本身", { dark: true });
    grid(175, 330, 1570, 492, true);
    const spread = lerp(43, 283, motion(t, cueAt[2] + 0.47, 2.6));
    cloud(1116, 594, spread, leaf, t, 0.68);
    cloud(690, 594, spread * 0.66, "#f0ae80", t, 0.68);
    label("还能区分不同输入吗？", 960, 825, paper, "center");
    return;
  }
  stage("SADL / 论文四任务诊断", "十个随机种子里的坍缩次数", {
    note: "来源 · Sun 等，论文 Table 1 · LeWM / Flash 后端 / 四任务 SIGReg",
  });
  text("原方案", 175, 425, 42, ink);
  text("加入 SADL", 175, 705, 42, ink);
  const p = motion(t, cueAt[0] + 0.55, 2.5);
  const q = motion(t, cueAt[0] + 3.8, 1.1);
  for (let i = 0; i < 10; i++) {
    const x = 564 + i * 120;
    circle(x, 425, 38, i < Math.round(5 * p) ? ochre : faded);
    circle(x, 705, 38, q > i / 11 ? "#a4c9ae" : faded);
  }
  label("5 / 10", 1730, 425, ochre, "center");
  label("0 / 10", 1730, 705, green, "center");
}

const tasks = ["读文件", "查资料", "跑检查"];
function terminal(t) {
  stage("DEEPSEEK / 工具调用", "三件事，为什么要等三次？", { dark: true, note: "任务流程演示" });
  rect(332, 331, 1256, 505, "#0e1713", 17);
  rect(332, 331, 1256, 77, "#2d4036", 17);
  [397, 436, 475].forEach((x, i) => circle(x, 370, 8, ["#f2a680", "#dfc284", leaf][i]));
  text("任务日志", 960, 370, 27, paper, 600, "center");
  tasks.forEach((task, i) => {
    const start = cueAt[0] + [0, 2.15, 4.55][i];
    const p = motion(t, start + 0.35, 1.65);
    const y = 483 + 110 * i;
    line(385, y + 52, 1532, y + 52, "#33473a");
    text(task, 390, y, 38, t >= start ? paper : "#89968a");
    rect(716, y - 9, 470, 19, "#304436", 9);
    rect(716, y - 9, 470 * p, 19, leaf, 9);
    text(t < start ? "排队" : p < 1 ? "等待工具返回" : "返回完成", 1516, y, 32, p === 1 ? leaf : paper, 600, "right");
  });
}

function queue(t, beat) {
  if (beat === 0) { terminal(t); return; }
  if (beat === 2) {
    stage("DEEPSEEK / 1214 更新", "输出长度接近，工具往返更少", { dark: true, note: "来源 · DeepSeek-V4.1-Flash-1214 官方模型卡" });
    const tick = motion(t, cueAt[2], 1.2);
    line(160, 662, 1745, 662, "#415a4a", 9);
    for (let i = 0; i < 3; i++) {
      const x = 263 + i * lerp(540, 150, tick);
      rect(x, 554 - i * tick * 81, 115, 115, leaf, 16);
      text(String(i + 1), x + 57.5, 612 - i * tick * 81, 52, ink, 700, "center");
    }
    label("并行调用", 425, 750, leaf, "center");
    rect(1488, 586, 262, 150, "#314b3b", 12);
    text("合并结果", 1619, 663, 42, paper, 700, "center");
    return;
  }
  stage("DEEPSEEK / 等待时间", "把独立的调用叠到一起", { note: "时间轴示意 · 任务时长仅作演示" });
  const p = motion(t, cueAt[1] + 0.8, 2.2);
  [395, 552, 709].forEach(y => line(161, y + 82, 1760, y + 82));
  const outputX = lerp(1435, 1005, p);
  tasks.forEach((task, i) => {
    const x = lerp(170 + 406 * i, 170, p);
    const y = 394 + i * 157 * p;
    const width = 261 + 26 * i;
    rect(x, y, width, 82, green, 8);
    text(task, x + width / 2, y + 41, 42, paper, 670, "center");
    if (p > 0.65) line(x + width, y + 41, outputX, y + 41, "#9cad9e", 4);
  });
  rect(outputX, lerp(395, 544, p), 303, 82, ink, 8);
  text("写结论", outputX + 151, lerp(437, 586, p), 42, paper, 700, "center");
}

function dependency(t, beat) {
  stage("DEEPSEEK / 依赖调度", ["三路同时出发", "结果齐了，再写报告", "并发可以省掉哪些等待？"][beat], {
    dark: beat === 1, note: "任务依赖示意",
  });
  const dark = beat === 1;
  const track = dark ? "#708577" : "#9bb0a1";
  const active = dark ? leaf : green;
  const step = t - cueAt[beat];
  const delivered = tasks.map((_, i) => motion(step, i === 2 ? 1.1 : 0.4, [1.4, 2.3, 3.3][i]));
  const joined = motion(step, 4.4, 1.1);
  line(391, 581, 523, 581, track, 4);
  line(523, 368, 523, 794, track, 4);
  line(1280, 368, 1280, 794, track, 4);
  line(1280, 581, 1496, 581, track, 4);
  tasks.forEach((task, i) => {
    const y = 368 + 213 * i;
    line(523, y, 1280, y, track, 4);
    rect(655, y - 42, 234, 84, dark ? "#304438" : "#e0e9de", 9);
    text(task, 772, y, 37, dark ? paper : ink, 700, "center");
    marker(lerp(900, 1280, delivered[i]), y, delivered[i], active);
  });
  rect(115, 518, 276, 126, dark ? leaf : green, 12);
  text("下发任务", 253, 581, 44, dark ? ink : paper, 700, "center");
  rect(1463, 503, 338, 156, joined > 0.3 ? active : dark ? "#304438" : "#e3ded1", 12);
  text("写报告", 1632, 559, 48, dark ? (joined > 0.3 ? ink : paper) : (joined > 0.3 ? paper : ink), 700, "center");
  text(joined > 0.3 ? "已汇合" : "等待结果", 1632, 611, 29,
    joined > 0.3 ? (dark ? ink : paper) : (dark ? paper : muted), 600, "center");
}

function hardware(t, beat) {
  if (beat === 0) {
    rect(0, 0, 1920, 1080, ink);
    image("rack.jpg", 510, 0, 1410, 1080, { zoom: 1.04 + Math.min(t, 12) * 0.009 });
    const blend = ctx.createLinearGradient(335, 0, 1450, 0);
    blend.addColorStop(0, ink);
    blend.addColorStop(1, "#19231f00");
    rect(0, 0, 1920, 1080, blend);
    text("DEEPSEEK / 训练硬件", 108, 114, 32, leaf, 700);
    titleBlock(["英伟达", "与昇腾 950DT"], 108, 398, 108, paper);
    label("官方更新日志 · 联合训练", 116, 690, leaf);
    text("机房示意 · Derrick Coetzee / NERSC · CC0", 116, 866, 25, paper, 560);
    return;
  }
  stage("异构训练 / 通用示意", beat === 1 ? "均分任务，快卡先到" : "按吞吐重分任务", {
    note: "机制示意 · 条长代表任务量与等待关系，数值未按比例",
  });
  const start = 423;
  const width = 1160;
  const p = motion(t, cueAt[beat] + 0.6, 3.3);
  const end = 1583;
  [466, 708].forEach((y, i) => {
    label(i ? "较慢加速卡" : "较快加速卡", 124, y + 47);
    rect(start, y, width, 94, faded, 8);
    const length = i === 0 ? lerp(width, 730, Number(beat === 1)) : width;
    const prog = i === 0 ? clamp(p * (beat === 1 ? 1.5 : 1.08)) : p;
    rect(start, y, length * prog, 94, i ? "#729f81" : green, 8);
    if (beat === 1 && i === 0 && prog === 1) {
      rect(start + length, y, width - length, 94, "#efc6b0");
      text("等待同步", start + length + (width - length) / 2, y + 47, 33, ochre, 700, "center");
    }
    if (beat === 2 && prog > 0.2) {
      const chips = i ? 3 : 5;
      for (let n = 1; n < chips; n++) line(start + length * prog * n / chips, y + 12,
        start + length * prog * n / chips, y + 82, "#f5f0e7aa", 4);
    }
  });
  line(end, 396, end, 831, ink, 4);
  label("同步点", end + 25, 418, ink);
}

function evidence(t, beat) {
  if (beat === 0) {
    stage("DEEPSEEK / 1214 官方评测", "速度和成绩，放在同一张图里", {
      note: "来源 · DeepSeek-V4.1-Flash-1214 模型卡 · DeepSWE v1.1 与 Terminal-Bench 4.1",
    });
    rect(111, 311, 1698, 541, "#ffffff");
    image("pareto.png", 132, 329, 1656, 510, { contain: true });
    return;
  }
  if (beat === 2) {
    stage("DEEPSEEK / 复测自己的任务", "一起记录用时和成功率", { dark: true });
    line(960, 400, 960, 802, "#587061");
    text("总用时", 545, 552, 115, leaf, 730, "center");
    text("成功率", 1375, 552, 115, paper, 730, "center");
    label("从下发任务到交付", 545, 717, paper, "center");
    label("最终结果能不能用", 1375, 717, paper, "center");
    return;
  }
  stage("DEEPSEEK / Terminal-Bench 4.1", "同一评测框架下的模型得分", {
    note: "官方模型卡 · Claude Code harness · 同一基准的分数",
  });
  const p = motion(t, cueAt[1] + 1.1, 1.7);
  const q = motion(t, cueAt[1] + 3.7, 1.7);
  const scores = [["1017", 39.2, p, "#728677"], ["1214", 61.1, q, green]];
  scores.forEach(([model, value, progress, color], i) => {
    const y = 427 + i * 245;
    label(model, 140, y + 54, ink);
    rect(383, y, 1220, 108, "#e6dfd3", 10);
    rect(383, y, progress * value * 12.2, 108, color, 10);
    if (progress > 0.22) text(value.toFixed(1), 420 + value * 12.2, y + 54, 83, ink, 710);
  });
}

const draw = { collapse, projector, supply, results, queue, dependency, hardware, evidence }[scene.act_id];
const ready = Promise.all(Object.values(assets).map(asset => asset.decode()));
window.seekFrame = async (frame, fps) => {
  await ready;
  const t = frame / fps;
  const beat = t >= cueAt[2] ? 2 : t >= cueAt[1] ? 1 : 0;
  draw(t, beat);
  caption(t);
};
window.seekFrame(0, 30);
