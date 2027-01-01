// Original 2D host. Origin at the bridge of the glasses. No wall-clock state.
function drawMakerPresenter(ctx, {x,y,scale=1,voice=0,look=0,blink=0,tilt=0,
    point=0,angle=-0.45,palm=false,brow=0,accent='#d7683d'}) {
  const c=ctx, ink='#151d31', skin='#ffdbb5', shade='#df8e71', hi='#fff4d5'
  const shape=(d,fill,stroke=ink,w=3)=>{
    const p=new Path2D(d)
    if(fill){c.fillStyle=fill;c.fill(p)}
    if(stroke){c.lineWidth=w;c.strokeStyle=stroke;c.stroke(p)}
    return p
  }
  const patch=(d,color)=>shape(d,color,null)
  const line=(d,color=ink,w=2)=>shape(d,null,color,w)
  const oval=(x,y,rx,ry,color,stroke=null,w=2)=>{
    c.beginPath();c.ellipse(x,y,rx,ry,0,0,Math.PI*2)
    if(color){c.fillStyle=color;c.fill()}
    if(stroke){c.strokeStyle=stroke;c.lineWidth=w;c.stroke()}
  }
  const place=(x,y,a,fn)=>{c.save();c.translate(x,y);c.rotate(a);fn();c.restore()}
  c.save();c.translate(x,y);c.scale(scale,scale);c.lineJoin=c.lineCap='round'
  // Back arm and shaped work jacket
  shape('M-74 141 Q-123 127 -148 185 L-180 293 Q-187 342 -110 387 L-33 359 L-97 299 L-53 193Z',accent)
  patch('M-110 183 L-154 290 L-137 275 L-161 307 L-100 368 L-68 337 L-110 284Z','#973b32')
  line('M-178 299 Q-146 282 -125 301 M-158 319 L-125 308','#542834')
  shape('M-42 88 L-42 57 L35 67 L38 112 L82 152 L-55 177Z',skin)
  patch('M-42 74 L34 76 L36 103 L-29 131Z',shade)
  shape('M-85 148 L-49 103 Q-27 135 43 107 L86 164 L109 432 L-104 432Z',ink)
  patch('M-47 150 Q8 181 66 133 L27 324Z','#25344a')
  line('M-45 118 Q1 149 49 118 M-44 124 Q0 155 48 124','#576276',2)
  shape('M-112 168 Q-95 125 -47 111 L-1 227 L9 414 L-125 420 L-109 311 L-112 229 Q-125 190 -112 168Z',accent)
  shape('M45 110 L117 150 L119 218 L123 412 L41 407 L32 228Z',accent)
  patch('M-114 184 L-106 278 L-121 375 L-70 378 L-83 315 L-98 318 L-95 250Z','#aa4333')
  patch('M96 161 L112 197 L115 330 L87 289 L104 287 L87 215Z','#ad4637')
  shape('M-50 95 L-92 139 L-63 144 L-78 164 L-5 244 L-19 172Z','#eb8950')
  shape('M45 102 L76 134 L64 151 L80 160 L35 236 L36 178Z','#ed9054')
  line('M-50 98 L-88 137 L-60 142 M-107 154 Q-131 163 -140 196 M-6 241 L3 401 M42 239 L53 401','#ffbc6c',3)
  shape('M-91 224 L-30 222 L-27 280 L-54 295 L-86 283Z','#c95936',ink,2)
  line('M-89 234 L-31 232','#f29762')
  oval(-57,240,4,4,hi)
  shape('M49 197 L74 178 L68 201 L60 193Z',hi,ink,1.6)
  for(let i=0;i<4;i++)oval(56+i*2,251+i*43,4,4,'#563133','#ffaf6a',1)
  // Arm in two articulated segments; the wrist points along the forearm.
  const bend=1.16+(angle+.32-1.16)*point
  place(98,166,bend,()=>{
    shape('M-20 -22 Q-5 -44 34 -38 L123 -34 L153 -11 L143 37 L42 36 Q7 37 -12 23',accent)
    patch('M4 20 L62 22 L96 13 L87 24 L138 19 L132 36 L27 35Z','#ac4434')
    line('M-9 -30 Q9 -42 47 -34 L107 -31','#ffb366',3)
    place(121,1,-1.98*(1-point)-.46*point,()=>{
      shape('M-15 25 Q-25 -8 8 -32 L111 -29 L125 24 L24 42 Q-3 44 -15 25',accent)
      patch('M-14 22 Q-16 36 22 25 L49 12 L43 24 L111 10 L110 26 L17 40 Q-7 41 -14 22','#a63f32')
      shape('M95 -30 L129 -31 L133 25 L100 30Z','#ec864c')
      line('M106 -27 L111 26 M19 -25 L80 -26','#ffb577',2)
      oval(118,13,4,4,ink)
      place(131,0,0,()=>{
        if(palm){
          shape('M0 -19 Q20 -24 32 -41 Q48 -53 45 -35 L39 -23 L85 -33 Q95 -34 91 -25 L82 -19 Q96 -21 93 -12 Q93 -7 71 2 L44 20 Q23 24 14 16 L0 18Z',skin)
          line('M42 -9 L82 -19 M51 1 L82 -10 M26 -16 Q39 -11 36 7','#ad604b')
        } else {
          shape('M0 -19 Q13 -20 26 -27 Q41 -31 49 -25 L99 -26 Q110 -26 109 -19 Q109 -13 99 -12 L61 -8 Q70 -4 64 6 Q68 11 58 17 Q58 29 39 29 L17 19 L0 18Z',skin)
          patch('M3 9 Q29 18 53 16 L49 27 L37 26 L16 17 L3 16Z',shade)
          line('M22 -13 Q47 -21 59 -9 Q59 -2 43 -5 L31 -2 M43 -4 Q31 8 47 9 L62 6 M43 10 Q37 20 57 17','#a8584a')
        }
      })
    })
  })
  place(0,voice*1.8,tilt,()=>{
    // Undercut, face plane and ear
    shape('M-88 62 Q-126 25 -112 -73 Q-117 -114 -68 -139 Q-6 -176 76 -131 Q133 -112 111 -46 L103 19 L74 67 L-49 96Z',ink)
    shape('M-76 -78 Q-12 -135 81 -80 Q96 -58 92 -13 L97 29 Q90 63 43 91 Q28 104 11 99 Q-30 89 -63 55 L-88 19Z',skin)
    patch('M-70 -72 L-24 -85 L-58 -28 L-51 28 Q-40 73 14 97 Q-29 85 -65 51Z',shade)
    patch('M-55 -70 Q-41 -26 27 -46 L19 -61 Q53 -35 76 -46 L67 -54 L92 -28 L85 -82Z','#eb9f77')
    shape('M-70 10 Q-103 -21 -109 10 Q-109 43 -77 47 L-62 40',skin)
    line('M-99 11 Q-89 -2 -78 21 Q-98 13 -85 32','#b56656',3)
    oval(-92,44,5,5,hi,ink)
    // Swept dark hair with a warm rim
    shape('M-79 18 L-93 -21 L-115 -7 L-108 -37 L-135 -54 Q-111 -60 -102 -86 L-125 -91 Q-92 -98 -64 -138 L-80 -145 Q-35 -145 -11 -162 Q21 -182 56 -153 Q89 -142 116 -151 L104 -135 Q150 -109 127 -58 L108 -74 Q119 -43 99 -19 Q87 -51 55 -72 Q60 -55 76 -48 Q23 -45 6 -85 Q0 -57 -40 -43 Q-19 -67 -26 -84 Q-41 -60 -66 -50 L-68 19Z','#19283d')
    patch('M-114 -87 Q-70 -96 -55 -131 Q-3 -131 21 -155 Q-4 -125 -46 -116 Q-50 -94 -86 -79 L-69 -96Z','#394b61')
    patch('M-48 -83 Q-14 -127 10 -128 Q45 -150 93 -129 L58 -128 Q100 -116 108 -91 Q49 -127 25 -112 Q1 -111 -48 -83','#304258')
    line('M-109 -94 Q-84 -106 -64 -138 L-77 -144 Q-46 -141 -12 -161 Q19 -178 46 -157 M-114 -57 L-128 -54 M88 -138 L113 -148','#ffbd75',4)
    line('M-35 -122 Q-17 -126 -5 -137 M38 -124 Q70 -121 83 -107 M21 -83 Q26 -66 46 -61','#61728b')
    // Eye arcs follow the object before the pointing hand settles.
    for(const [cx,sy] of [[-24,1],[63,.88]]){
      place(cx,-1,0,()=>{
        c.scale(sy,1)
        const wide=Math.max(.02,1-blink)
        if(wide>.15){
          oval(0,0,20,14*wide,'#fffaf0')
          oval(2+look*8,0,10.7,14*wide,ink)
          oval(2+look*8,5*wide,7.5,6*wide,'#935a38')
          oval(1+look*8,-1,6,10*wide,ink)
          oval(5+look*8,-5*wide,3.1,3.1*wide,'white')
        }
        line('M-22 1 Q-5 '+(9-38*wide)+' 22 -1',ink,4)
        line('M-22 -26 Q-5 '+(-35-brow*10)+' 21 -27',ink,5)
      })
    }
    line('M24 5 L31 23 L24 26','#a85843',2.6)
    for(let [cx,r] of [[-24,34],[64,31]]){
      oval(cx,2,r,30,'#c2edff0d',ink,3.5)
      line('M'+(cx-24)+' -12 q12 -17 32 -12','#ffedc8',2.4)
    }
    line('M10 -4 Q21 -12 32 -4 M-58 -5 L-84 0',ink,4)
    const v=Math.max(0,Math.min(1,voice))
    place(21,52,-.045,()=>{
      c.scale(1-.27*v,1)
      if(v<.1)line('M-18 -1 Q1 6 18 -3',ink,2.8)
      else{
        shape('M-20 -3 Q0 '+(-3-10*v)+' 20 -3 Q1 '+(7+43*v)+' -20 -3Z','#622c32',ink,2)
        patch('M-15 -3 Q0 '+(-3-7*v)+' 15 -3 Q1 3 -15 -3',hi)
        if(v>.43)patch('M-10 '+(12*v)+' Q0 3 10 '+(12*v)+' Q0 '+(27*v)+' -10 '+(12*v),'#f58b7b')
      }
    })
  })
  c.restore()
}
