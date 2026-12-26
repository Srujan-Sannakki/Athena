"use strict";
let commandFingerprint="",directoryFingerprint="",commandRunsFingerprint="",commandReviewFingerprint="";
const runGroups = {
  active: {label:"In progress", states:["ready","running"], icon:"pulse", color:"active"},
  review: {label:"Needs review", states:["pending","blocked","paused"], icon:"clock", color:"review"},
  finished: {label:"Completed", states:["finished"], icon:"check", color:"finished"},
  cancelled: {label:"Cancelled", states:["cancelled"], icon:"stop", color:"cancelled"}
};
const stateLabel = state => ({ready:"Queued",running:"Running",pending:"Awaiting approval",blocked:"Needs input",paused:"Paused",finished:"Completed",cancelled:"Cancelled",done:"Complete",failed:"Failed",waiting:"Waiting"})[state] || state;
function runGroup(state){return Object.keys(runGroups).find(key=>runGroups[key].states.includes(state))||"other"}
function statusPill(state){
  const pill=el("span",stateLabel(state),"status-pill");
  pill.dataset.group=runGroup(state);return pill;
}
function emptyPanel(title,description,action,symbolName="box"){
  const box=el("div",null,"empty-panel");const symbol=el("span",null,"empty-symbol");symbol.append(icon(symbolName));
  box.append(symbol,el("b",title),el("small",description));
  if(action)box.append(button("Create an objective",action,"primary"));
  return box;
}
function metric(value,label,kind,filter){
  const btn=button("",()=>{$("runFilter").value=filter;drawCommandRuns();$("commandRuns").scrollIntoView({block:"nearest"})},"metric-card");
  const top=el("div",null,"metric-top"),symbol=el("span",null,"metric-icon");symbol.append(icon(kind));top.append(symbol,el("span",label));
  btn.dataset.kind=filter;btn.append(top,el("strong",String(value)),el("small",filter==="all"?"Retained workspace runs":"View "+label.toLowerCase()+" runs"));return btn;
}
function drawCommandRuns(){
  if(!home)return;
  const query=$("runSearch").value.trim().toLocaleLowerCase(),filter=$("runFilter").value;
  const runs=home.runs.filter(r=>(filter==="all"||runGroup(r.state)===filter)&&(!query||(r.goal+" "+r.id+" "+stateLabel(r.state)).toLocaleLowerCase().includes(query)));
  for(const card of $("commandMetrics").querySelectorAll(".metric-card"))card.setAttribute("aria-pressed",String(card.dataset.kind===filter));
  syncMissionFilters(filter);
  $("missionRunCount").textContent=runs.length+" of "+home.runs.length+" retained "+(home.runs.length===1?"run":"runs");
  const list=$("commandRuns"), fingerprint=JSON.stringify([query,filter,runs,home.runs.length]);
  if(fingerprint===commandRunsFingerprint)return;
  commandRunsFingerprint=fingerprint;
  const focused=list.contains(document.activeElement)?document.activeElement.dataset.runId:null;
  const scroll=list.scrollTop;
  list.replaceChildren();
  if(!runs.length){
    list.append(emptyPanel(home.runs.length?"No matching runs":"No runs yet",home.runs.length?"Try another search or status filter.":"Create an objective to assemble your first team.",home.runs.length?null:newObjective,home.runs.length?"search":"network"));
    if(focused)$("runSearch").focus({preventScroll:true});
    return;
  }
  const head=el("div",null,"run-table-head");head.append(el("span","Objective"),el("span","Status"),el("span","Created"));list.append(head);
  for(const r of runs){
    const row=button("",()=>openRun(r.id),"run-table-row");row.dataset.runId=r.id;
    const name=el("div",null,"run-name"),symbol=el("span",null,"run-symbol");symbol.append(icon("network"));
    const desc=el("div");desc.append(el("b",r.goal),el("small","v"+r.version+" · "+r.id.slice(0,8)));name.append(symbol,desc);
    const date=new Date(r.created*1000);
    const end=el("span",null,"run-date");end.append(el("span",date.toLocaleDateString(undefined,{month:"short",day:"numeric"})),icon("arrow"));
    end.title=date.toLocaleString();row.append(name,statusPill(r.state),end);list.append(row)
  }
  list.scrollTop=scroll;
  if(focused)(Array.from(list.querySelectorAll("[data-run-id]")).find(row=>row.dataset.runId===focused)||$("runSearch")).focus({preventScroll:true});
}
function healthRow(iconName,label,value,detail){
  const row=el("div",null,"health-row"),sym=el("span",null,"health-icon"),desc=el("div");sym.append(icon(iconName));
  desc.append(el("b",label),el("small",detail));row.append(sym,desc,el("span",value,"health-value"));return row
}
function drawCommand(){
  if(!home||!catalog||$("commandCenter").hidden)return;
  const fingerprint=JSON.stringify([home.runs,home.scores,home.stopped,catalog.database,catalog.providers,catalog.tools]);
  if(fingerprint===commandFingerprint)return;
  commandFingerprint=fingerprint;
  const counts=Object.fromEntries(Object.keys(runGroups).map(k=>[k,home.runs.filter(r=>runGroup(r.state)===k).length]));
  const metrics=$("commandMetrics"),definitions=[[counts.active,"In progress","pulse","active"],[counts.review,"Needs review","clock","review"],[counts.finished,"Completed","check","finished"],[home.runs.length,"Total runs","box","all"]];
  if(!metrics.querySelector(".metric-card"))metrics.replaceChildren(...definitions.map(d=>metric(...d)));
  else for(const [value,,,kind] of definitions){
    const number=metrics.querySelector('[data-kind="'+kind+'"] strong');
    if(number.textContent!==String(value)){
      number.textContent=String(value);
      if(!matchMedia("(prefers-reduced-motion: reduce)").matches&&number.animate)number.animate([{opacity:.45,transform:"translateY(5px)"},{opacity:1,transform:"none"}],{duration:240,easing:"ease-out"});
    }
  }
  metrics.setAttribute("aria-busy","false");
  drawCommandRuns();
  const providers=catalog.providers||[];
  $("workspaceHealth").replaceChildren(
    healthRow("database","Persistence",catalog.database||"Local","Active store"),
    healthRow("pulse","Execution",home.stopped?"Stopped":"Enabled",home.stopped?"Workspace stop is active":"Workspace permits execution"),
    healthRow("magic","Model providers",String(providers.length),providers.join(", ")||"None configured"),
    healthRow("network","Agent tools",String(Object.keys(catalog.tools).length),"Enabled tool definitions")
  );
  const distribution=$("runDistribution");distribution.replaceChildren();
  const all=home.runs.length,track=el("div",null,"distribution-track");
  const unknown=all-Object.values(counts).reduce((a,b)=>a+b,0);
  for(const [id,g] of Object.entries(runGroups)){
    const count=counts[id],piece=el("span");piece.dataset.group=id;piece.style.flexGrow=String(count);piece.hidden=!count;track.append(piece)
  }
  if(unknown){const piece=el("span");piece.dataset.group="other";piece.style.flexGrow=String(unknown);track.append(piece)}
  track.setAttribute("aria-label",all+" runs by state");distribution.append(track);
  const legend=el("div",null,"distribution-legend");
  for(const [id,g] of Object.entries(runGroups)){
    const line=el("div"),dot=el("span",null,"distribution-dot");dot.dataset.group=id;line.append(dot,el("span",g.label),el("b",String(counts[id])));legend.append(line)
  }
  if(unknown){const line=el("div"),dot=el("span",null,"distribution-dot");dot.dataset.group="other";line.append(dot,el("span","Other"),el("b",String(unknown)));legend.append(line)}
  distribution.append(legend);
  const tools=$("commandTools");tools.replaceChildren();
  const scores=[...home.scores].sort((a,b)=>b.attempts-a.attempts).slice(0,5);
  if(!scores.length)tools.append(emptyPanel("No performance history","Recorded task outcomes will appear after execution."));
  for(const s of scores){
    const row=el("div",null,"performance-row"),label=el("div",null,"performance-label");
    label.append(el("b",catalog.tools[s.tool]?.[0]||s.tool),el("small",s.successes+" / "+s.attempts+" task records complete"));
    const bar=el("progress");bar.max=Math.max(1,Number(s.attempts));bar.value=Number(s.successes);bar.setAttribute("aria-label","Completed task records");
    row.append(label,bar,el("small",Math.round(s.successes/Math.max(1,s.attempts)*100)+"%"));tools.append(row)
  }
  const review=$("commandReview"),needs=home.runs.filter(r=>runGroup(r.state)==="review");
  $("missionReviewCount").hidden=!needs.length;$("missionReviewCount").textContent=String(needs.length);
  const reviewFingerprint=JSON.stringify(needs.slice(0,4));
  if(reviewFingerprint!==commandReviewFingerprint){
    commandReviewFingerprint=reviewFingerprint;
    const focused=review.contains(document.activeElement)?document.activeElement.dataset.runId:null;
    review.replaceChildren();
    if(!needs.length)review.append(emptyPanel("You're caught up","Approvals, paused and blocked runs will appear here.",null,"check"));
    for(const r of needs.slice(0,4)){
      const row=button("",()=>openRun(r.id),"review-run");row.dataset.runId=r.id;row.append(el("b",r.goal),statusPill(r.state),icon("arrow"));review.append(row)
    }
    if(focused)(Array.from(review.querySelectorAll("[data-run-id]")).find(row=>row.dataset.runId===focused)||$("openQueue")).focus({preventScroll:true});
  }
}
function drawDirectory(){
  if(!catalog||!home||$("agentDirectory").hidden)return;
  const query=$("toolSearch").value.trim().toLocaleLowerCase(),grid=$("directoryGrid");
  const fingerprint=JSON.stringify([query,catalog.tools,home.scores]);
  if(fingerprint===directoryFingerprint)return;directoryFingerprint=fingerprint;
  const tools=Object.entries(catalog.tools).filter(([key,info])=>[key,...info.flat()].join(" ").toLocaleLowerCase().includes(query));
  $("toolCount").textContent=tools.length+" of "+Object.keys(catalog.tools).length+" tools";
  grid.replaceChildren();
  for(const [id,info] of tools){
    const [role,inputs,output,instruction]=info,score=home.scores.find(s=>s.tool===id);
    const card=el("div",null,"directory-card"),top=el("div",null,"directory-top"),sym=el("span",null,"metric-icon");sym.append(icon("network"));
    top.append(sym,el("code",id));card.append(top,el("h2",role),el("p",instruction));
    const ports=el("div",null,"tool-ports");ports.append(el("small","Input · "+(inputs.length?inputs.join(", "):"Objective / source")),el("small","Output · "+output));card.append(ports);
    const end=el("div",null,"directory-bottom");end.append(el("small",score?score.successes+" / "+score.attempts+" records complete":"No execution history"),button("Inspect tool",()=>inspect(role,{tool:id,inputs,output,instruction,performance:score||null}),"text-action"));card.append(end);
    grid.append(card)
  }
  if(!tools.length)grid.append(emptyPanel("No matching tools","Try a different role or output type."));
}
function drawEvents(x){
  const mode=$("eventFilter").value,events=x.events.filter(v=>mode==="all"||(mode==="run"?v.idx==null:v.idx!=null));
  $("eventCount").textContent=events.length+" of "+x.events.length+" events";
  $("feed").replaceChildren(...events.map(v=>{
    const li=el("li"),stamp=el("time",new Date(v.at*1000).toLocaleTimeString());
    li.append(stamp,el("span",v.idx==null?"Run":"Task "+(v.idx+1),"log-source"),el("span",v.kind,"event-kind"),el("span",v.info));return li
  }));
  if(!events.length)$("feed").append(el("li","No matching events."))
}
function applyTheme(theme){
  document.documentElement.dataset.theme=theme;
  const target=$("theme");target.setAttribute("aria-checked",String(theme==="dark"));
  target.title=theme==="light"?"Switch to dark mode":"Switch to light mode";
  try{localStorage.setItem("athenaTheme",theme)}catch{}
}
function initCommand(){
  let theme="dark";try{if(localStorage.getItem("athenaTheme")==="light")theme="light"}catch{}
  applyTheme(theme);
  $("theme").onclick=transitionWorkspaceTheme;
  on("command",async()=>{current=null;view("commandCenter");window.scrollTo(0,0);await refresh()});
  on("commandNew",newObjective);
  on("openQueue",openQueue);
  on("openDirectory",openDirectory);
  on("directory",openDirectory);
  on("buildCustom",()=>{newObjective();editPlan([])});
  initMission();
  $("runSearch").oninput=drawCommandRuns;
  $("runFilter").onchange=drawCommandRuns;
  $("toolSearch").oninput=drawDirectory;
  $("eventFilter").onchange=()=>{if(current)drawEvents(current)};
}
async function openDirectory(){current=null;view("agentDirectory");window.scrollTo(0,0);await refresh()}
