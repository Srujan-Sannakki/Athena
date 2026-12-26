"use strict";
// Scoped to the signed-in dashboard. No network calls or persisted user data.
function syncMissionFilters(filter){
  const group=$("missionFilters");
  for(const button of group.querySelectorAll("button")){
    const selected=button.dataset.filter===filter;
    button.setAttribute("aria-pressed",String(selected));
    if(selected&&button.offsetWidth){
      group.style.setProperty("--filter-left",button.offsetLeft+"px");
      group.style.setProperty("--filter-width",button.offsetWidth+"px");
    }
  }
}
function initMission(){
  const center=$("commandCenter"),group=$("missionFilters"),select=$("runFilter");
  const indicator=el("span",null,"filter-indicator");indicator.setAttribute("aria-hidden","true");group.append(indicator);
  for(const option of select.options){
    const b=el("button",option.value==="review"?"Review":option.value==="all"?"All":option.textContent);
    b.type="button";b.dataset.filter=option.value;b.setAttribute("aria-label",option.textContent);
    b.onclick=()=>{select.value=option.value;drawCommandRuns()};group.append(b);
  }
  group.hidden=false;syncMissionFilters(select.value);
  if("ResizeObserver" in window)new ResizeObserver(()=>syncMissionFilters(select.value)).observe(group);
  const reduce=matchMedia("(prefers-reduced-motion: reduce)"),fine=matchMedia("(hover: hover) and (pointer: fine)");
  center.addEventListener("pointermove",e=>{
    if(reduce.matches||!fine.matches)return;
    const card=e.target.closest(".command-panel,.metric-card");
    if(card){
      const rect=card.getBoundingClientRect();
      card.style.setProperty("--spot-x",(e.clientX-rect.left)+"px");card.style.setProperty("--spot-y",(e.clientY-rect.top)+"px");
    }
  },{passive:true});
  const cta=$("commandNew");
  cta.addEventListener("pointermove",e=>{
    if(reduce.matches||!fine.matches)return;
    const r=cta.getBoundingClientRect();
    cta.style.setProperty("--mag-x",Math.max(-3,Math.min(3,(e.clientX-r.left-r.width/2)*.035))+"px");
    cta.style.setProperty("--mag-y",Math.max(-3,Math.min(3,(e.clientY-r.top-r.height/2)*.12))+"px");
  },{passive:true});
  const reset=()=>{cta.style.removeProperty("--mag-x");cta.style.removeProperty("--mag-y")};
  cta.addEventListener("pointerleave",reset);cta.addEventListener("blur",reset);
  initMissionField(reduce);
}
function initMissionField(reduce){
  const canvas=$("missionField"),hero=canvas.closest(".mission-hero"),toggle=$("missionMotion");
  let ctx;try{ctx=canvas.getContext("2d")}catch{return}if(!ctx)return;
  let w=0,h=0,raf=0,visible=false,paused=false,elapsed=0,last=0;
  // Deterministic star placements; no flicker on resize.
  let seed=8217;const random=()=>{seed=(seed*16807)%2147483647;return seed/2147483647};
  const stars=Array.from({length:150},()=>[random(),random(),random(),random()]);
  const tau=Math.PI*2;
  function paint(t){
    if(!w||!h)return;
    ctx.clearRect(0,0,w,h);
    const x=w*.78,y=h*.52,r=Math.min(h*.46,w*.24);
    const glow=ctx.createRadialGradient(x,y,0,x,y,r*2.1);
    glow.addColorStop(0,"#d6a7eb37");glow.addColorStop(.35,"#a66bdc20");glow.addColorStop(1,"#a66bdc00");
    ctx.fillStyle=glow;ctx.fillRect(0,0,w,h);
    // A celestial atlas: slow, domain-warped filaments around a luminous core.
    for(let ring=0;ring<31;ring++){
      const phase=ring/31,rad=r*(.46+phase*.86),tilt=-.42+phase*.16;
      ctx.beginPath();
      for(let step=0;step<=128;step++){
        const a=step/128*tau,warp=1+.11*Math.sin(3*a+phase*7+t*.18)+.075*Math.cos(5*a-phase*4-t*.12);
        const px=Math.cos(a)*rad*warp*1.45,py=Math.sin(a)*rad*warp*(.46+phase*.46);
        const X=x+px*Math.cos(tilt)-py*Math.sin(tilt),Y=y+px*Math.sin(tilt)+py*Math.cos(tilt);
        if(step===0)ctx.moveTo(X,Y);else ctx.lineTo(X,Y);
      }
      ctx.strokeStyle=ring%7===0?"rgba(242,200,121,.40)":"rgba(201,162,240,"+(.10+.13*Math.sin(phase*Math.PI))+")";
      ctx.lineWidth=ring%7===0?.8:.55;ctx.stroke();
    }
    for(let n=0;n<3;n++){
      ctx.beginPath();ctx.ellipse(x,y,r*(1.36+n*.29),r*(.86+n*.22),-.4,0,tau);
      ctx.strokeStyle="rgba(222,190,248,.15)";ctx.lineWidth=.6;ctx.setLineDash([2,6]);ctx.stroke();ctx.setLineDash([]);
    }
    for(const [a,b,c,d] of stars){
      const sx=((a*w+t*(3+c*4))%w),sy=(b*h+Math.sin(a*10+t*.25)*4+h)%h;
      ctx.globalAlpha=(.15+c*.73)*(.76+.24*Math.sin(t*.7+d*tau));
      ctx.fillStyle=d>.87?"#f2c879":"#d8c7ff";
      ctx.beginPath();ctx.arc(sx,sy,.35+c*c*1.05,0,tau);ctx.fill();
    }
    ctx.globalAlpha=1;
    const core=ctx.createRadialGradient(x,y,0,x,y,r*.28);
    core.addColorStop(0,"#fff2d9");core.addColorStop(.12,"#f2c879b0");core.addColorStop(.5,"#e58fa62b");core.addColorStop(1,"#e58fa600");
    ctx.fillStyle=core;ctx.fillRect(x-r*.3,y-r*.3,r*.6,r*.6);
    ctx.strokeStyle="#efd6a37a";ctx.lineWidth=.6;ctx.beginPath();ctx.moveTo(x-11,y);ctx.lineTo(x+11,y);ctx.moveTo(x,y-11);ctx.lineTo(x,y+11);ctx.stroke();
  }
  function tick(now){
    raf=0;if(!visible||paused||reduce.matches||document.hidden)return;
    // Keep the captured celestial field stable during the full-viewport theme wipe.
    if(document.documentElement.classList.contains("theme-ink")){last=0;raf=requestAnimationFrame(tick);return}
    if(last)elapsed+=Math.min(50,now-last)/1000;last=now;paint(elapsed);raf=requestAnimationFrame(tick);
  }
  function schedule(){
    if(raf)cancelAnimationFrame(raf);raf=0;last=0;
    if(!visible||document.hidden)return;
    paint(elapsed);
    if(!paused&&!reduce.matches)raf=requestAnimationFrame(tick);
  }
  function resize(){
    const rect=canvas.getBoundingClientRect();if(!rect.width||!rect.height)return;
    const ratio=Math.min(2,window.devicePixelRatio||1);w=rect.width;h=rect.height;
    canvas.width=Math.round(w*ratio);canvas.height=Math.round(h*ratio);ctx.setTransform(ratio,0,0,ratio,0,0);paint(elapsed);
  }
  toggle.hidden=reduce.matches;
  toggle.onclick=()=>{paused=!paused;toggle.setAttribute("aria-pressed",String(paused));toggle.setAttribute("aria-label",paused?"Resume ambient motion":"Pause ambient motion");toggle.title=paused?"Resume ambient motion":"Pause ambient motion";toggle.textContent=paused?"▶":"Ⅱ";schedule()};
  reduce.addEventListener("change",()=>{toggle.hidden=reduce.matches;schedule()});
  document.addEventListener("visibilitychange",schedule);
  if("ResizeObserver" in window)new ResizeObserver(resize).observe(canvas);else window.addEventListener("resize",resize);
  if("IntersectionObserver" in window)new IntersectionObserver(entries=>{visible=entries[0].isIntersecting;resize();schedule()}).observe(hero);
  else {visible=true;resize();schedule()}
}
