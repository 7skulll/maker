const viewport = {width: 1920, height: 1080};
const baseline = 718;
const unit = 3.8;
const barWidth = 146;
const groups = [
  {id: "unlevered", name: "无借债", x: 550, debt: 0},
  {id: "levered", name: "有借债", x: 1370, debt: 80},
];
const world = document.querySelector("#world");
const annotations = document.querySelector("#annotations");
const svg = (parent, tag, attrs = {}) => {
  const element = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, value);
  parent.append(element);
  return element;
};
const overviewArea = {x: 260, y: 255, width: 1400, height: 480};
const detailArea = {x: 145, y: 222, width: 1630, height: 528};
function bounds(group) {
  return {x: group.x - 220, y: baseline - 100 * unit, width: 440, height: 100 * unit};
}
const left = bounds(groups[0]);
const right = bounds(groups[1]);
const wide = camera2d.fit({...left, width: right.x + right.width - left.x}, overviewArea, viewport);
const close = camera2d.fit(right, detailArea, viewport);
const cameraAt = camera2d.track([
  {time: 0, ...wide}, {time: 6, ...wide}, {time: 9, ...close},
  {time: 18, ...close}, {time: 21, ...wide}, {time: 30, ...wide},
]);

const diagrams = groups.map(group => {
  const layer = svg(world, "g", {id: group.id});
  const labels = svg(annotations, "g", {"data-group": group.id});
  const columns = [
    {role: "asset", name: "资产", x: group.x - 170, initial: 100, below: 0},
    ...(group.debt ? [{role: "liability", name: "负债", x: group.x + 24,
      initial: group.debt, below: 0}] : []),
    {role: "equity", name: "权益", x: group.x + 24, initial: 100 - group.debt, below: group.debt},
  ];
  const bars = columns.map(column => {
    const bottom = baseline - column.below * unit;
    const box = {x: column.x, width: barWidth};
    const bar = svg(layer, "rect", {...box, class: `bar ${column.role}`});
    const reference = svg(layer, "rect", {...box, class: "reference",
      y: bottom - column.initial * unit, height: column.initial * unit});
    const label = svg(labels, "text", {class: column.role, "data-label": "",
      "text-anchor": "middle", "dominant-baseline": "central"});
    return {...column, bottom, bar, reference, label};
  });
  svg(layer, "path", {class: "rule", d: `M${group.x - 212} ${baseline} h424`});
  const title = svg(labels, "text", {"text-anchor": "middle", class: "secondary"});
  title.textContent = group.name;
  return {group, layer, labels, bars, title};
});

const arrow = svg(annotations, "line", {class: "arrow",
  "marker-start": "url(#tip)", "marker-end": "url(#tip)"});
const delta = svg(annotations, "text", {class: "change", "data-label": ""});
delta.textContent = "少了 10";
const caption = document.querySelector("#caption");
const comparison = document.querySelector("#comparison");
comparison.querySelectorAll("text").forEach((label, index) => {
  label.setAttribute("x", camera2d.project({x: groups[index].x, y: baseline}, wide, viewport).x);
});
const beats = [
  [0, "两组资产都从 100 开始，右边借了 80。"],
  [6, "先看有借债的一组，资产从 100 跌到 90。"],
  [13, "负债保持 80，权益从 20 缩到 10。"],
  [18, "拉回来看，两组都损失了 10 的权益。"],
  [24, "同样少了 10，权益跌幅分别是 10% 和 50%。"],
];

function move(element, point) {
  element.setAttribute("x", point.x);
  element.setAttribute("y", point.y);
}

function ramp(time, start, end) {
  const t = Math.max(0, Math.min(1, (time - start) / (end - start)));
  return t * t * (3 - 2 * t);
}

function seekTime(time) {
  const camera = cameraAt(time);
  const origin = camera2d.project({x: 0, y: 0}, camera, viewport);
  world.setAttribute("transform", `translate(${origin.x} ${origin.y}) scale(${camera.zoom})`);
  const loss = 10 * ramp(time, 10, 14);
  const overviewOpacity = 1 - ramp(time, 6, 9) + ramp(time, 18, 21);
  for (const {group, layer, labels, bars, title} of diagrams) {
    if (group.id === "unlevered") {
      layer.setAttribute("opacity", overviewOpacity);
      labels.setAttribute("opacity", overviewOpacity);
    }
    move(title, camera2d.project({x: group.x, y: baseline + 48}, camera, viewport));
    for (const item of bars) {
      const value = item.role === "liability" ? item.initial : item.initial - loss;
      const height = value * unit;
      item.bar.setAttribute("y", item.bottom - height);
      item.bar.setAttribute("height", height);
      item.reference.setAttribute("visibility", loss > 0 && item.role !== "liability" ? "visible" : "hidden");
      const anchor = camera2d.project({x: item.x + barWidth / 2, y: item.bottom - height / 2}, camera, viewport);
      // The short equity segment uses an outside label. The debt label stays inside its own segment.
      if (item.role === "equity" && group.debt) anchor.x += barWidth * camera.zoom / 2 + 67;
      move(item.label, anchor);
      item.label.textContent = `${item.name} ${Math.round(value)}`;
    }
  }
  const asset = diagrams[1].bars[0];
  const start = camera2d.project({x: asset.x, y: baseline - 100 * unit}, camera, viewport);
  const end = camera2d.project({x: asset.x, y: baseline - 90 * unit}, camera, viewport);
  for (const [key, value] of Object.entries({x1: start.x - 28, x2: end.x - 28, y1: start.y, y2: end.y})) {
    arrow.setAttribute(key, value);
  }
  move(delta, {x: start.x - 155, y: (start.y + end.y) / 2 + 10});
  const showDelta = time >= 14 && time < 18;
  arrow.setAttribute("visibility", showDelta ? "visible" : "hidden");
  delta.setAttribute("visibility", showDelta ? "visible" : "hidden");
  comparison.setAttribute("visibility", time >= 24 ? "visible" : "hidden");
  caption.textContent = beats.findLast(([start]) => time >= start)?.[1] ?? "";
}

window.seekFrame = (frame, fps) => seekTime(frame / fps);
window.seekFrame(0, 30);
