// Analytic motion in seconds. No state from a previous frame is required.
const MakerMechanics = (() => {
  // Unit step response of a damped spring with zero initial velocity.
  function spring(seconds, hz=3, damping=.65) {
    if (![seconds,hz,damping].every(Number.isFinite) || hz<=0 || damping<0)
      throw new RangeError('Invalid spring');
    const t=Math.max(0,seconds)*2*Math.PI*hz;
    if (Math.abs(damping-1)<1e-6) return 1-(1+t)*Math.exp(-t);
    if (damping<1) {
      const q=Math.sqrt(1-damping*damping);
      return 1-Math.exp(-damping*t)*(Math.cos(q*t)+damping*Math.sin(q*t)/q);
    }
    const q=Math.sqrt(damping*damping-1), a=-1/(damping+q), b=-damping-q;
    return 1+(b*Math.exp(a*t)-a*Math.exp(b*t))/(a-b);
  }
  // Downward positive. Start at rest, collide at ground, no drag.
  function drop(seconds,height,gravity=9.81,restitution=.45) {
    if (![seconds,height,gravity,restitution].every(Number.isFinite) ||
        height<=0 || gravity<=0 || restitution<0 || restitution>=1)
      throw new RangeError('Invalid drop');
    const hit=Math.sqrt(2*height/gravity), t=Math.max(0,seconds);
    if (t<hit) return {y:gravity*t*t/2,velocity:gravity*t,hit,rest:false};
    const span=2*hit*restitution/(1-restitution);
    if (t-hit>=span) return {y:height,velocity:0,hit,rest:true};
    const cycle=Math.floor(Math.log1p(-(t-hit)/span)/Math.log(restitution));
    const factor=restitution**cycle;
    const dt=t-hit-span*(1-factor), v=gravity*hit*restitution*factor;
    return {y:Math.min(height,height-v*dt+gravity*dt*dt/2),velocity:gravity*dt-v,hit,rest:false};
  }
  // Interpolate measured screen coordinates in the original local timebase.
  function path(points,f) {
    if (f<=points[0][0]) return points[0].slice(1);
    for (let i=1;i<points.length;i++) {
      const [a,x,y]=points[i-1], [b,X,Y]=points[i];
      if (f<=b) return [x+(X-x)*(f-a)/(b-a), y+(Y-y)*(f-a)/(b-a)];
    }
    return points.at(-1).slice(1);
  }
  return Object.freeze({spring,drop,path});
})();
