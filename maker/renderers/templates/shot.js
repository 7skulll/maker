// Deterministic canvas stage. Coordinates are in the authored design space.
function drawShot(canvas, shot, frame, config, images, render) {
  const c=canvas.getContext('2d'), {width:W,height:H}=canvas;
  c.resetTransform(); c.clearRect(0,0,W,H); c.save();
  const u=(frame-shot.start)/Math.max(1,shot.end-shot.start-1), mix=(a,b,t)=>a+(b-a)*t;
  const ease=(a=0,b=1,t=u)=>stagekit.phase(t,a,b);
  const move=(keys,t=u)=>{
    if(t<=keys[0][0])return keys[0].slice(1);
    for(let i=1;i<keys.length;i++){
      const a=keys[i-1],b=keys[i];
      if(t<=b[0])return a.slice(1).map((v,j)=>mix(v,b[j+1],ease(a[0],b[0],t)));
    }
    return keys.at(-1).slice(1);
  };
  function at(x,y,z,r,paint,alpha=1){
    c.save();c.translate(x,y);c.rotate(r);c.scale(z,z);c.globalAlpha*=Math.min(1,Math.max(0,alpha));
    try{paint()}finally{c.restore()}
  }
  function box(x,y,w,h,color,r=0){
    c.fillStyle=color;c.beginPath();c.roundRect(x,y,w,h,r);c.fill()
  }
  function line(points,color,width=2){
    c.beginPath();for(let i=0;i<points.length;i+=2)c.lineTo(points[i],points[i+1]);
    c.strokeStyle=color;c.lineWidth=width;c.stroke()
  }
  function text(s,x,y,size,color,align='left',weight=700,font='sans-serif'){
    c.font=weight+' '+size+'px '+font;c.textAlign=align;c.fillStyle=color;c.fillText(s,x,y)
  }
  function photo(key,x,y,w,h,contain=false){
    const im=images[key],s=(contain?Math.min:Math.max)(w/im.naturalWidth,h/im.naturalHeight);
    const a=im.naturalWidth*s,b=im.naturalHeight*s;
    c.save();c.beginPath();c.rect(x,y,w,h);c.clip();
    c.drawImage(im,x+(w-a)/2,y+(h-b)/2,a,b);c.restore()
  }
  const [x,y,z,r=0]=move(shot.camera||[[0,W/2,H/2,1]]);
  c.fillStyle=config.background;c.fillRect(0,0,W,H);
  at(W/2,H/2,z,r,()=>{
    c.translate(-x,-y);
    const localFrame=frame-shot.start, seconds=localFrame/config.fps;
    const project=(x,y)=>{
      const p=c.getTransform().transformPoint({x,y});
      return [p.x/W,p.y/H];
    };
    render({c,W,H,frame,localFrame,seconds,project,mechanics:MakerMechanics,
            shot,u,ease,mix,move,at,box,line,text,photo,images,config});
  });
  const sub=config.subtitles.find(s=>s.start_sec<=frame/config.fps&&s.end_sec>frame/config.fps);
  if(sub&&config.captions!==false){
    const size=Math.min(W*.046,W*.89/sub.text.length);
    c.shadowColor='#000';c.shadowBlur=8;
    const grad=c.createLinearGradient(0,H*.82,0,H);
    grad.addColorStop(0,'#0000');grad.addColorStop(1,'#000c');
    box(0,H*.82,W,H*.18,grad);
    text(sub.text,W/2,H*.904,size,'white','center');
  }
  c.restore();
}
