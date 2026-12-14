const camera2d = (() => {
  function project(point, camera, viewport) {
    return {
      x: viewport.width / 2 + (point.x - camera.x) * camera.zoom,
      y: viewport.height / 2 + (point.y - camera.y) * camera.zoom,
    };
  }

  function unproject(point, camera, viewport) {
    return {
      x: camera.x + (point.x - viewport.width / 2) / camera.zoom,
      y: camera.y + (point.y - viewport.height / 2) / camera.zoom,
    };
  }

  function fit(box, area, viewport) {
    const values = [box.x, box.y, box.width, box.height, area.x, area.y,
      area.width, area.height, viewport.width, viewport.height];
    if (!values.every(Number.isFinite) || Math.min(box.width, box.height, area.width,
      area.height, viewport.width, viewport.height) <= 0 || area.x < 0 || area.y < 0 ||
      area.x + area.width > viewport.width || area.y + area.height > viewport.height) {
      throw new RangeError("Invalid world bounds or camera safe area");
    }
    const zoom = Math.min(area.width / box.width, area.height / box.height);
    const x = box.x + box.width / 2 - (area.x + area.width / 2 - viewport.width / 2) / zoom;
    const y = box.y + box.height / 2 - (area.y + area.height / 2 - viewport.height / 2) / zoom;
    return {x, y, zoom};
  }

  function track(keyframes) {
    if (!keyframes.length || keyframes.some(({time, x, y, zoom}, index) =>
      ![time, x, y, zoom].every(Number.isFinite) || time < 0 || zoom <= 0 ||
      (index > 0 && time <= keyframes[index - 1].time))) {
      throw new RangeError("Camera keyframes require finite states and increasing times");
    }
    const states = keyframes.map(state => ({...state}));
    return time => {
      if (!Number.isFinite(time)) throw new RangeError("Invalid camera time");
      const next = states.findIndex(state => state.time >= time);
      if (next === -1) return states.at(-1);
      if (next === 0 || time === states[next].time) return states[next];
      const start = states[next - 1], end = states[next];
      const t = (time - start.time) / (end.time - start.time);
      const eased = t * t * (3 - 2 * t);
      return {
        x: start.x + (end.x - start.x) * eased,
        y: start.y + (end.y - start.y) * eased,
        zoom: Math.exp(Math.log(start.zoom) + (Math.log(end.zoom) - Math.log(start.zoom)) * eased),
      };
    };
  }

  return {project, unproject, fit, track};
})();
