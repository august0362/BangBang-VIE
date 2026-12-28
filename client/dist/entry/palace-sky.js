// Positions in the palace painting are in its native 1672 x 941 coordinates.
const {sin, cos, PI} = Math;
const TAU = PI * 2;
const unit = x => x - Math.floor(x);

function haze(c, x, y, w, h, color) {
  c.save();
  c.translate(x, y);
  c.scale(w, h);
  const g = c.createRadialGradient(0,0,0,0,0,1);
  g.addColorStop(0, color);
  g.addColorStop(1, color.slice(0,7) + '00');
  c.fillStyle = g;
  c.fillRect(-1,-1,2,2);
  c.restore();
}

// Cache the distant cloud bank and a soft cloud sprite at scene creation.
// Its opaque center hides the small fixed dragon painted into the sky.
export function makeClouds() {
  const bank = document.createElement('canvas');
  bank.width = 330;
  bank.height = 208;
  const c = bank.getContext('2d');
  const sky = c.createLinearGradient(0,0,0,208);
  sky.addColorStop(0,'#8cbcf5');
  sky.addColorStop(.58,'#a2cafa');
  sky.addColorStop(1,'#dae1fa');
  c.fillStyle = sky;
  c.fillRect(0,0,330,208);
  c.globalCompositeOperation = 'destination-in';
  c.save();
  c.translate(165,104);
  c.scale(165,104);
  const mask = c.createRadialGradient(0,0,0,0,0,1);
  mask.addColorStop(.77,'white');
  mask.addColorStop(1,'#ffffff00');
  c.fillStyle = mask;
  c.fillRect(-1,-1,2,2);

  c.restore();
  c.globalCompositeOperation='destination-out';
  c.beginPath();
  c.arc(-64,38,127,0,TAU);
  c.fillStyle='white';
  c.fill();

  const mist = document.createElement('canvas');
  mist.width = 440;
  mist.height = 132;
  const m = mist.getContext('2d');
  haze(m,220,78,218,50,'#e5eaffbc');
  for (let i=0; i<34; i++) {
    const x=62+i*9.5, y=82-35*sin(i/34*PI)**2+11*sin(1.7*i);
    const r=16+19*cos(i*3.4)**2;
    haze(m,x,y,r*1.7,r,'#fff7f3b8');
    haze(m,x-3,y+14,r*1.8,r,'#e4e6fe91');
  }
  return {bank, mist};
}

function waterfalls(c,t) {
  for (const [x,y,width,height] of [[548,387,67,201],[412,430,30,120],[727,471,20,85]]) {
    for (let i=0; i<32; i++) {
      const p=unit(i*.618+t*(.52+.14*sin(i*7.6)));
      const u=unit(i*.371), px=x+u*width+Math.min(1,p*5)*10;
      const py=y+u*4+height*p*p;
      c.globalAlpha=.53*sin(PI*p);
      c.lineWidth=.7+(i%4)*.65;
      c.strokeStyle='#ffffff';
      c.beginPath();
      c.moveTo(px,py);
      c.quadraticCurveTo(px+sin(i+t*4), py+height*.09*p,px+2,py+height*.19*p);
      c.stroke();
    }
    c.globalAlpha=1;
    haze(c,x+width*.6,y+height*.95,width*1.3,26+7*sin(t*3+x),'#f6fcffce');
  }
}

// One wing has a shoulder, wrist and four rays. The outer wing follows
// the wrist with a delay so the membrane folds on the return stroke.
function wing(c, phase, far) {
  const lift = sin(phase), tip = sin(phase-.59);
  const reach = far ? .72 : 1;
  const wristX = far ? 18 : -15;
  const wristY = (-31 - lift*33)*reach;
  const tipX = wristX - (far ? 65 : 100) + 15*cos(phase);
  const tipY = wristY - reach*(26 + 53*tip);
  const bone = far ? '#91abd0' : '#7486a8';
  const g=c.createLinearGradient(tipX,tipY,0,8);
  g.addColorStop(0,far?'#d8e4ff':'#fdf8ed');
  g.addColorStop(.25,far?'#cedcfa':'#fff1df');
  g.addColorStop(.45,far?'#bacdea':'#e2eaff');
  g.addColorStop(.72,far?'#94acd2':'#c2d9fb');
  g.addColorStop(1,'#7897c4');
  const rays = [[tipX,tipY], [tipX*.75,tipY*.66+5],
    [tipX*.53,tipY*.35+10],[-29,9],[-7,3]];
  c.lineJoin='round';
  c.strokeStyle=bone;
  c.lineWidth=1.25;
  c.fillStyle=g;
  c.beginPath();
  c.moveTo(4,2);
  c.quadraticCurveTo(wristX-15,wristY*.56,wristX,wristY);
  c.quadraticCurveTo((tipX+wristX)*.5+6,(tipY+wristY)*.5-17,tipX,tipY);
  for (let i=1;i<rays.length;i++) {
    const [x,y]=rays[i], [a,b]=rays[i-1];
    c.quadraticCurveTo((a+x)*.5+10,(b+y)*.5-10,x,y);
  }
  c.closePath();
  c.fill();
  c.stroke();
  // Reflected light between the ribs stays within the moving membrane.
  c.save();
  c.clip();
  for (let i=0;i<rays.length-1;i++) {
    const [a,b]=rays[i], [x,y]=rays[i+1];
    const shine = c.createLinearGradient(a,b,x,y);
    shine.addColorStop(0,'#7083ad79');
    shine.addColorStop(.2,'#fbf6ff3d');
    shine.addColorStop(.4,'#ffffffad');
    shine.addColorStop(1,'#d6b4ca4f');
    c.fillStyle=shine;
    c.beginPath(); c.moveTo(wristX,wristY);
    c.lineTo(a,b); c.lineTo(x,y); c.fill();
    c.strokeStyle='#fffaf1b3';
    c.lineWidth=.8;
    for(let j=1;j<=3;j++) {
      c.beginPath(); c.moveTo(wristX,wristY);
      c.lineTo(a+(x-a)*j/5,b+(y-b)*j/5); c.stroke();
    }
  }
  c.restore();
  for (const [x,y] of rays.slice(1,4)) {
    c.beginPath();
    c.moveTo(wristX,wristY);
    c.quadraticCurveTo((wristX+x)*.5+6,(wristY+y)*.5-5,x,y);
    c.stroke();
  }
  c.strokeStyle='#fff7df';
  c.lineWidth=2.3;
  c.beginPath();
  c.moveTo(0,0);
  c.quadraticCurveTo(wristX-11,wristY*.6,wristX,wristY);
  c.quadraticCurveTo((tipX+wristX)*.5+6,(tipY+wristY)*.5-17,tipX,tipY);
  c.stroke();
}

const body = new Path2D('M-41 5 Q-32 -6 -15 -8 L-24 -14 L-8 -10 L-13 -18 L2 -11 Q16 -6 33 -19 L32 -26 L43 -22 Q53 -22 56 -17 L64 -14 L64 -11 L48 -11 Q37 -14 24 -2 Q11 10 -12 9 L-24 16 L-32 23 L-41 22 L-34 20 L-31 12 L-21 6 Q-33 8 -41 5Z');
const crown = new Path2D('M48 -19 Q33 -24 24 -36 L30 -25 L17 -29 L36 -16 L50 -15 M35 -12 Q28 -11 15 -15 L28 -7Z');
const claws = new Path2D('M9 1 L16 8 L11 15 L16 16 M-27 1 L-43 12 L-45 20 L-52 21');
const fins = new Path2D('M-6 0 L-20 -6 L-12 1 L-24 5 L-8 6 L-15 12 L2 4Z');
function dragon(c,x,y,scale,heading,t) {
  const phase = t*3.65 + .95*sin(t*1.7) + .6;
  c.save();
  c.translate(x,y+scale*5*cos(phase));
  c.globalAlpha *= heading===1 ? .94 : .74;
  c.scale(scale*heading,scale);
  c.rotate(-.065+.11*sin(t*1.5));
  wing(c,phase+.16,true);
  const steel=c.createLinearGradient(0,-13,0,12);
  steel.addColorStop(0,'#f9fcff');
  steel.addColorStop(.48,'#9dbadf');
  steel.addColorStop(.83,'#496993');
  steel.addColorStop(1,'#fff5d6');
  c.lineCap='round';
  c.strokeStyle='#51688e';
  c.lineWidth=3;
  c.stroke(claws);
  // Traveling wave from the hips to the tail fin.
  const tail = new Path2D();
  const ridge = new Path2D();
  const edge = [];
  let a=-29, b=2;
  tail.moveTo(a,b-5);
  ridge.moveTo(a,b-4);
  for (let i=1;i<=24;i++) {
    const u=i/24, dx=-29-126*u;
    const dy=2+14*sin(u*PI)+u*15*sin(3*t-u*6);
    const radius=5-4.3*u;
    tail.lineTo(dx,dy-radius);
    ridge.lineTo(dx,dy-radius*.65);
    edge.push([dx,dy+radius]);
    a=dx; b=dy;
  }
  c.save();
  for(const [x,y] of edge.reverse()) tail.lineTo(x,y);
  tail.lineTo(-29,7);
  c.fillStyle='#9fbade'; c.fill(tail);
  c.strokeStyle='#5776a2'; c.lineWidth=.9; c.stroke(tail);
  c.strokeStyle='#fafaff'; c.lineWidth=1.7; c.stroke(ridge);
  c.lineWidth=.8;
  for (let i=8;i<edge.length;i+=2) {
    const [x,y]=edge[i];
    const h=i*.35;
    c.fillStyle='#eff4ff';
    c.strokeStyle='#778eb3';
    c.beginPath();
    c.moveTo(x+4,y-h);
    c.quadraticCurveTo(x-2,y-h,x-6,y-h-5);
    c.lineTo(x-1,y-h+1); c.fill(); c.stroke();
  }
  c.translate(a,b); c.rotate(.25*cos(t*3));
  c.fillStyle='#d5eaff'; c.strokeStyle='#7187ae'; c.lineWidth=1;
  c.fill(fins); c.stroke(fins);
  c.restore();
  c.fillStyle=steel;
  c.strokeStyle='#536b90';
  c.lineWidth=1.1;
  c.fill(body); c.stroke(body);
  c.fillStyle='#fff6d9'; c.fill(crown);
  c.lineWidth=1; c.strokeStyle='#b28649'; c.stroke(crown);
  c.fillStyle='#1c467b'; c.fillRect(48,-17,4,2);
  c.strokeStyle='#fff2d2'; c.lineWidth=1.2;
  c.beginPath(); c.moveTo(-21,4);
  c.bezierCurveTo(16,11,22,-5,43,-13); c.stroke();
  c.fillStyle='#eff7ff';
  for(let i=0;i<10;i++) {
    c.beginPath();
    c.arc(i*4-24,1+2*sin(i*1.55),1.4,0,TAU); c.fill();
  }
  wing(c,phase,false);
  c.restore();
}

function gusts(c,w,h,t,strength) {
  c.save();
  for (let i=0;i<5;i++) {
    const p=unit(t*.17+i*.398);
    const x=w*(p*1.46-.42);
    const y=h*(.14+unit(i*.39)*.7)-42*sin(p*TAU);
    c.globalAlpha=.67*strength*sin(PI*p);
    const length=Math.min(w*.4,390);
    const g=c.createLinearGradient(x,y,x+length,y);
    g.addColorStop(0,'#ffffff00');
    g.addColorStop(.67,'#fffcf4');
    g.addColorStop(1,'#ffffff00');
    c.strokeStyle=g;
    for(let j=0;j<2;j++) {
      c.lineWidth=j ? .8 : 1.6;
      c.beginPath(); c.moveTo(x,y+j*10);
      c.bezierCurveTo(x+length*.5,y-42+j*7,x+length*.67,y+57,x+length,y-19+j*3);
      c.stroke();
    }
  }
  c.restore();
}

export function paintSky(c,clouds,w,h,t,stage,gust) {
  const small=w<=760;
  const r=Math.max(w/1672,h/941);
  const ox=(w-1672*r)*(small ? (stage.loading ? .28 : .26) : .5);
  const oy=(h-941*r)*.5;
  c.save();
  c.translate(ox,oy);
  c.scale(r,r);
  c.drawImage(clouds.bank,610,102);
  waterfalls(c,t);
  for(let i=0;i<6;i++) {
    const p=unit(t*.026+i*.319);
    c.globalAlpha=.75*sin(p*PI);
    c.drawImage(clouds.mist,416+p*900,127+i*23+10*sin(i+t*.68),330,72);
  }
  for(let i=0;i<8;i++) {
    const p=unit(i*.361+t*.019);
    c.globalAlpha=.58*sin(p*PI);
    c.drawImage(clouds.mist,-240+p*1860,436+(i%3)*41+10*sin(t*.72+i),490,115);
  }
  c.restore();

  // A near pass above the falls, then a more distant return. Turn beyond
  // the frame and vary the glide slope, keeping the login form unobstructed.
  const pass=unit(t/16+.24)*2;
  const outbound=pass<1;
  const u=unit(pass);
  const size=small ? Math.min(w/870,stage.y/420) : Math.min(h/840,w/1360,1.45);
  const span=small ? 1.22 : .87;
  const x=w*(outbound ? -.22+(span+.22)*u : span-(span+.22)*u);
  const y=(small ? stage.y : h)*(outbound ? .26-.058*sin(PI*u) : .11+.05*sin(PI*u))
    + size*19*sin(t*1.1);
  // Fade in the sunlit haze beside the form instead of crossing its lettering.
  if(size>.16) {
    c.save();
    c.globalAlpha=small ? 1 : Math.min(1,Math.max(0,(.76-x/w)*7));
    dragon(c,x,y,size*(outbound ? 1 : .59),outbound ? 1 : -1,t);
    c.restore();
  }
  gusts(c,w,h,t,gust);
}

const petal = new Path2D('M0 0 C-1.1 -1 -.86 -2.36 -.18 -2.31 L0 -2.06 Q.46 -2.7 .74 -1.79 Q1 -.98 0 0');
export function blossom(c) {
  c.save();
  const g=c.createLinearGradient(0,0,0,-2.3);
  g.addColorStop(0,'#db6084');
  g.addColorStop(.6,'#ffbad0');
  g.addColorStop(1,'#fffaf3');
  c.fillStyle=g;
  c.strokeStyle='#ef91aa';
  c.lineWidth=.06;
  for(let i=0;i<5;i++) {
    c.fill(petal);
    c.stroke(petal);
    c.rotate(TAU/5);
  }
  c.fillStyle='#fff2a3';
  c.beginPath(); c.arc(0,0,.35,0,TAU); c.fill();
  c.restore();
}
