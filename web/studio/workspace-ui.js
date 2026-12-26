"use strict";
// Shared, progressive interaction enhancements. Existing API actions remain authoritative.
const workspaceReduced=matchMedia("(prefers-reduced-motion: reduce)");
let activeWorkspaceView="",themeTransition=null;
function animateWorkspaceView(id){
  if(activeWorkspaceView===id)return;
  activeWorkspaceView=id;
  const page=$(id);
  if(!workspaceReduced.matches&&page.animate)page.animate([{opacity:.65,transform:"translateY(7px)"},{opacity:1,transform:"none"}],{duration:260,easing:"cubic-bezier(.2,.8,.2,1)"});
}
function setWorkspacePending(trigger,active){
  if(!trigger||!trigger.closest("#workspace"))return;
  if(active){trigger.dataset.pending="true";trigger.setAttribute("aria-busy","true")}
  else{delete trigger.dataset.pending;trigger.removeAttribute("aria-busy")}
}
function workspaceToast(message){
  const stack=$("workspaceToasts");
  if(!stack||$("workspace").hidden)return;
  const toast=el("div",null,"workspace-toast"),symbol=icon("check"),copy=el("span",message);
  toast.append(symbol,copy);stack.append(toast);
  while(stack.children.length>3)stack.firstElementChild.remove();
  setTimeout(()=>toast.remove(),4500);
}
function selectLibraryTab(id,focus=false){
  const tabs=[...$("libraryTabs").querySelectorAll('[role="tab"]')];
  for(const tab of tabs){
    const selected=tab.id===id;
    tab.setAttribute("aria-selected",String(selected));tab.tabIndex=selected?0:-1;
    $(tab.getAttribute("aria-controls")).hidden=!selected;
    if(selected&&focus)tab.focus();
  }
}
// One fixed, rounded silhouette scales continuously. No intermediate easing stop.
function inkFront(x,y,width,height){
  const count=96,tau=Math.PI*2,points=Array.from({length:count},(_,i)=>{
    const a=i/count*tau,warp=1+.075*Math.sin(5*a+.6)+.035*Math.cos(3*a-.9)+.018*Math.sin(8*a+1.7);
    return {x:Math.cos(a)*warp,y:Math.sin(a)*warp,warp};
  });
  // The minimum radial extent (including the polygon chords) covers every corner.
  const farthest=Math.hypot(Math.max(x,width-x),Math.max(y,height-y));
  const radius=(farthest+4)/(Math.min(...points.map(p=>p.warp))*Math.cos(Math.PI/count));
  const polygon=r=>"polygon("+points.map(p=>(x+p.x*r).toFixed(2)+"px "+(y+p.y*r).toFixed(2)+"px").join(",")+")";
  return {start:polygon(0),end:polygon(radius)};
}
function transitionWorkspaceTheme(){
  if(themeTransition)return;
  const next=document.documentElement.dataset.theme==="light"?"dark":"light";
  if(workspaceReduced.matches||!document.startViewTransition){applyTheme(next);return}
  const root=document.documentElement,rect=$("theme").getBoundingClientRect(),x=rect.left+rect.width/2,y=rect.top+rect.height/2;
  const front=inkFront(x,y,innerWidth,innerHeight);
  root.style.setProperty("--ink-start",front.start);
  root.style.setProperty("--ink-end",front.end);
  root.classList.add("theme-ink");
  try{
    const transition=document.startViewTransition(()=>applyTheme(next));
    themeTransition=transition;
    transition.finished.catch(()=>{}).finally(()=>{
      root.classList.remove("theme-ink");
      for(const key of ["--ink-start","--ink-end"])root.style.removeProperty(key);
      themeTransition=null;
    });
  }catch{
    root.classList.remove("theme-ink");for(const key of ["--ink-start","--ink-end"])root.style.removeProperty(key);applyTheme(next);
  }
}
function initWorkspaceUI(){
  const workspace=$("workspace"),tabs=$("libraryTabs");
  tabs.addEventListener("click",e=>{const tab=e.target.closest('[role="tab"]');if(tab)selectLibraryTab(tab.id)});
  tabs.addEventListener("keydown",e=>{
    const buttons=[...tabs.querySelectorAll('[role="tab"]')],i=buttons.indexOf(document.activeElement);
    if(i<0||!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;
    e.preventDefault();const next=e.key==="Home"?0:e.key==="End"?buttons.length-1:(i+(e.key==="ArrowRight"?1:-1)+buttons.length)%buttons.length;
    selectLibraryTab(buttons[next].id,true);
  });
  const pointer=matchMedia("(hover: hover) and (pointer: fine)");
  let prior=null;
  workspace.addEventListener("pointermove",e=>{
    if(workspaceReduced.matches||!pointer.matches)return;
    const card=e.target.closest(".directory-card,.workspace-panel,.profile-panel,#marketplace .card,#quick button,#gallery button,.task,#nodes .card");
    if(prior&&prior!==card){prior.style.removeProperty("--glint-x");prior.style.removeProperty("--glint-y");prior.style.removeProperty("--tilt")}
    prior=card;
    if(!card)return;
    const r=card.getBoundingClientRect(),px=(e.clientX-r.left)/r.width,py=(e.clientY-r.top)/r.height;
    card.style.setProperty("--glint-x",px*100+"%");card.style.setProperty("--glint-y",py*100+"%");
    card.style.setProperty("--tilt",((px-.5)*5).toFixed(2)+"deg");
  },{passive:true});
  workspace.addEventListener("pointerleave",()=>{if(prior){prior.style.removeProperty("--glint-x");prior.style.removeProperty("--glint-y");prior.style.removeProperty("--tilt")}prior=null});
  // Native single OTP field supports paste/autofill and explicit verification.
  for(const id of ["verificationCode","verifyEmailCode"]){
    const field=$(id);field.classList.add("otp-field");
    function completeCode(){
      const cleaned=field.value.replace(/[^0-9]/g,"").slice(0,6);
      if(field.value!==cleaned)field.value=cleaned;
      // Advance to the explicit submit control; never send a code automatically.
      if(cleaned.length===6&&document.activeElement===field)field.form?.querySelector('button[type="submit"]:not(:disabled)')?.focus({preventScroll:true});
    }
    field.addEventListener("input",completeCode);
    field.addEventListener("paste",event=>{
      const text=event.clipboardData?.getData("text")||"";
      if(/^\s*\d(?:[\s-]*\d){5}\s*$/.test(text)){
        event.preventDefault();field.value=text.replace(/\D/g,"");completeCode();
      }
    });
  }
  // Native details remain accessible; CSS animates only the opening content.
  workspace.addEventListener("toggle",e=>{
    if(e.target.tagName!=="DETAILS"||!e.target.open||workspaceReduced.matches)return;
    for(const child of e.target.children)if(child.tagName!=="SUMMARY"&&child.animate)child.animate([{opacity:.55,transform:"translateY(-4px)"},{opacity:1,transform:"none"}],{duration:180,easing:"ease-out"});
  },true);
}
