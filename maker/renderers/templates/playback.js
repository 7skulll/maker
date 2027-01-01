let last=-1;
function tick(){
  const f=Math.floor(audio.currentTime*config.fps);
  if(last!==f){show(f);last=f}
  requestAnimationFrame(tick)
}
ready.then(()=>requestAnimationFrame(tick));
canvas.onclick=()=>audio.paused?audio.play():audio.pause();
