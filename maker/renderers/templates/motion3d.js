// Seconds in, pure geometry out. Projection uses positive Z towards the camera.
const motion3d = (() => {
  const clamp = v => Math.max(0, Math.min(1,v));
  const mix = (a,b,u) => a+(b-a)*u;
  function ramp(t,a,b) {
    const u=clamp((t-a)/(b-a));
    return u*u*u*(10+u*(-15+6*u));
  }
  function project(x,y,z,yaw,pitch,focal) {
    const X=x*Math.cos(yaw)+z*Math.sin(yaw);
    const Z=z*Math.cos(yaw)-x*Math.sin(yaw);
    const depth=Z*Math.cos(pitch)+y*Math.sin(pitch);
    if (depth>=focal-1) return null;
    const scale=focal/(focal-depth);
    return {x:X*scale,y:(y*Math.cos(pitch)-Z*Math.sin(pitch))*scale,depth,scale};
  }
  // Sample an analytic trajectory back in time, independent of playback order.
  function trail(ctx, at, t, seconds, n, width, color) {
    ctx.save();
    ctx.lineCap="round";
    ctx.strokeStyle=color;
    const alpha=ctx.globalAlpha;
    let prev=at(t-seconds);
    for(let j=1;j<=n;j++) {
      const u=j/n, p=at(t-seconds*(1-u));
      if(prev&&p) {
        ctx.globalAlpha=alpha*u*u;
        ctx.lineWidth=width*u;
        ctx.beginPath();ctx.moveTo(prev.x,prev.y);ctx.lineTo(p.x,p.y);ctx.stroke();
      }
      prev=p;
    }
    ctx.restore();
  }
  return {clamp,mix,ramp,project,trail};
})();
