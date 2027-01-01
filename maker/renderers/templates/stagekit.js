// Frame-addressable helpers. The caller owns artwork, event timing and factual states.
const stagekit = (() => {
  const phase = (f,a,b) => {
    if (!(b>a)) throw new RangeError("Expected increasing frame bounds");
    const t=Math.max(0,Math.min(1,(f-a)/(b-a)));
    return t*t*(3-2*t);
  };
  function travel(f,a,b,start,control,end) {
    const t=phase(f,a,b), u=1-t;
    return start.map((x,i)=>u*u*x+2*t*u*control[i]+t*t*end[i]);
  }
  function layer(ctx,camera,depth,draw) {
    ctx.save();
    try {
      const scale=Math.pow(camera.zoom,depth);
      ctx.translate(ctx.canvas.width/2,ctx.canvas.height/2);
      ctx.scale(scale,scale);
      ctx.translate(-depth*camera.x,-depth*camera.y);
      draw(ctx);
    } finally { ctx.restore(); }
  }
  function press(f,approach,contact,release,retract,stroke) {
    return stroke*(phase(f,approach,contact)-phase(f,release,retract));
  }
  function inspect(ctx,image,rect,source,target,f,a,b) {
    // Both crops refer to the same original. No invented text or state.
    const t=phase(f,a,b);
    const crop=source.map((v,i)=>v+(target[i]-v)*t);
    ctx.drawImage(image,...crop,...rect);
    return crop;
  }
  return Object.freeze({phase,travel,layer,press,inspect});
})();
