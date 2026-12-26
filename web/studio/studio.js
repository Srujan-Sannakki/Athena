"use strict";
const $=id=>document.getElementById(id);
let planningDraft=null, receipt, catalog, home, current, nodes=[], editing=false, source="", sourceName="", busy=false, drag, sidebarFingerprint="", refreshSeq=0;
const api="/studio-api/";
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x};
function error(message=""){$("error").hidden=!message;$("error").textContent=message;if(message)$("error").scrollIntoView({block:"nearest"})}
async function act(fn,trigger){
  if(busy)return;
  busy=true;error();setWorkspacePending(trigger,true);
  try{await fn()}catch(e){error(e.message)}finally{setWorkspacePending(trigger,false);busy=false;syncForm();if(catalog?.signed&&home&&sessionStorage.getItem("athenaLinkedRun"))queueMicrotask(()=>act(consumeLinkedRun))}
}
const on=(id,fn)=>$(id).onclick=e=>act(fn,e.currentTarget);
function button(label,fn,cls){const b=el("button",label,cls);b.onclick=e=>act(fn,e.currentTarget);return b}
async function call(path,data){
  const r=await fetch(api+path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Athena-Request":"1"},body:JSON.stringify(data)});
  if(r.status===401 && catalog?.signed){location.reload();throw Error("Sign in again.")}
  let x;
  try{x=await r.json()}catch{if(r.ok)throw Error("Invalid server response. Refresh and try again.");x={}}
  if(!r.ok){
    const detail=typeof x.detail==="string"?x.detail:r.status===503?"Studio is temporarily unavailable. Try again shortly.":"Request failed.";
    const ref=r.headers.get("X-Request-ID");
    throw Error(detail+(r.status>=500&&ref?" Reference: "+ref:""));
  }
  return x
}
function view(id){
  $("questionCard").hidden=true;
  if(id!=="integrationsPage")clearConnectionSecret();
  sidebar(false);
  $("pageTitle").textContent={commandCenter:"Command center",agentDirectory:"Agent directory",create:"New objective",editor:"Team editor",detail:"Run details",saved:"Library",queue:"Review queue",profilePage:"Profile settings",integrationsPage:"Integrations"}[id];
  for(const [nav,page] of [["command","commandCenter"],["directory","agentDirectory"],["new","create"],["inbox","queue"],["library","saved"],["integrations","integrationsPage"],["profileSettings","profilePage"]]){
    const active=id===page||(nav==="new"&&id==="editor");$(nav).classList.toggle("active",active);
    if(active)$(nav).setAttribute("aria-current","page");else $(nav).removeAttribute("aria-current");
  }
  if(id!=="detail"){$("runs").querySelector(".active")?.classList.remove("active");sidebarFingerprint=""}
  for(const k of ["commandCenter","agentDirectory","create","editor","detail","saved","queue","profilePage","integrationsPage"])$(k).hidden=k!==id;
  animateWorkspaceView(id)
}
function start(){$("questionCard").hidden=true;planningDraft=null;receipt=null;current=null;editing=false;nodes=[];view("create");$("auto").checked=false;$("useMemory").checked=false;$("keepMemory").checked=false;$("bestModel").checked=false;$("guide").hidden=true;window.scrollTo(0,0)}
function money(n){return n<0?"Cost unknown":"₹"+(n/100).toFixed(2)}
function inspect(title,data){$("inspectTitle").textContent=title;$("contents").textContent=typeof data==="string"?data:JSON.stringify(data,null,2);$("inspect").showModal()}
on("print",()=>window.print());
on("dismiss",()=>$("inspect").close());
function setWorkspaceConnection(connected){
  const status=$("refreshStatus"),label=connected?"Connected":"Disconnected";
  if(connected)status.dataset.lastRefresh=new Date().toLocaleString([], {dateStyle:"medium",timeStyle:"medium"});
  status.title=status.dataset.lastRefresh
    ?"Last successful refresh: "+status.dataset.lastRefresh
    :"No successful refresh yet";
  // Do not announce repeated successful polls to screen readers.
  if(status.textContent!==label)status.textContent=label;
  status.classList.toggle("connected",connected);
  status.classList.toggle("disconnected",!connected);
}
async function refresh(){
  const seq=++refreshSeq;
  let updated;
  try{updated=await call("home")}catch(e){
    if(seq===refreshSeq)setWorkspaceConnection(false);
    throw e
  }
  if(seq!==refreshSeq)return;
  setWorkspaceConnection(true);
  if($("error").textContent==="Workspace unavailable. Check the server connection.")error();
  if(home && "Notification" in window && Notification.permission==="granted" && localStorage.getItem("athenaNotify")==="yes"){
    const previous=new Map(home.runs.map(r=>[r.id,r.state]));
    for(const r of updated.runs)if(previous.get(r.id)!==r.state && ["pending","blocked","finished"].includes(r.state)){
      try{new Notification("Athena · "+r.state,{tag:r.id})}catch{}
    }
  }
  home=updated;
  drawQueue();drawCommand();drawDirectory();
  $("stop").hidden=home.role!=="admin";
  $("role").textContent=home.role+(home.stopped?" · Execution disabled":"");
  $("stop").textContent=home.stopped?"Enable execution":"Emergency stop";
  $("stop").dataset.stopped=String(home.stopped);
  $("stop").title=home.stopped?"Allow new runs again":"Cancel active runs and disable workspace execution";
  const fingerprint=JSON.stringify([home.runs,current?.id||null]);
  if(fingerprint!==sidebarFingerprint){
    sidebarFingerprint=fingerprint;
    $("runs").replaceChildren(...home.runs.map(r=>{
    const b=button(r.goal.length>62?r.goal.slice(0,61).trimEnd()+"…":r.goal,()=>openRun(r.id),current?.id===r.id?"active":"");
    b.dataset.state=r.state;b.append(el("small",stateLabel(r.state)+" · v"+r.version));return b
    }));
  }
  $("stop").prepend(icon(home.stopped?"play":"stop"))
}
async function openRun(id){planningDraft=null;current=await call("jobs/"+id);view("detail");await refresh();render();window.scrollTo(0,0)}
function columns(){
  const first=source.split(/\r?\n/)[0];
  const cols=first.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(s=>s.replace(/^"|"$/g,"").replaceAll('""','"'));
  $("columns").hidden=!source||cols.length<2||["notes","document"].includes($("flow").value);
  for(const id of ["group","amount"]){
    $(id).replaceChildren(new Option("Choose…",""),...cols.map(s=>new Option(s,s)));
    const match=cols.find(s=>(id==="group"?/^(region|city|state|category)$/i:/^(amt|amount|revenue|sales)$/i).test(s));
    if(match)$(id).value=match
  }
}
function base64(buffer){
  const bytes=new Uint8Array(buffer);let out="";
  for(let i=0;i<bytes.length;i+=32768)out+=String.fromCharCode(...bytes.subarray(i,i+32768));
  return btoa(out)
}
// Clearing the file input empties its list, so keep the chosen file for sheet changes.
let upload=null;
async function loadFile(f,sheet){
  upload=f;
  const limit="Choose a CSV, TXT, MD, PDF, XLSX or DOCX file up to 8 MiB.";
  if(f.size>8388608||!/[.](csv|txt|md|pdf|xlsx|docx)$/i.test(f.name))throw Error(limit);
  const result=await call("extract",{name:f.name,content:base64(await f.arrayBuffer()),sheet});
  if(upload!==f)return;
  source=result.text;sourceName=f.name;columns();
  $("extraction").hidden=false;
  $("sheetRow").hidden=!(result.sheets?.length>1);
  $("sheet").replaceChildren(...(result.sheets||[]).map(s=>new Option(s,s,false,s===result.sheet)));
  $("extractNotes").textContent=result.notes.join(" ");
  $("extractPreview").textContent=source.slice(0,4000)+(source.length>4000?"\n…":"")
}
$("file").onchange=()=>act(async()=>{
  const f=$("file").files[0];clearSource();if(!f)return columns();
  await loadFile(f)
});
$("sheet").onchange=()=>act(async()=>{
  if(!upload)return;
  source="";columns();await loadFile(upload,$("sheet").value)
});
$("flow").onchange=columns;
on("sample",()=>{
  start();clearSource();$("file").value="";sourceName="sales.csv";source="Region,Amount\nWest,10\nEast,5\nWest,7\nEast,\n";
  $("goal").value="Total revenue by region, flag unusual values and prepare an investor summary.";
  $("flow").value="data";$("unit").value="INR";$("name").value="sales";columns();$("guide").hidden=false
});
function fields(){
  const cfg={economy:$("economy").checked,checks:$("checks").value.split("\n").filter(Boolean),ticket:receipt,source,allowed:Array.from($("tools").querySelectorAll("input:checked"),x=>x.value),thorough:$("depth").value==="full"};
  for(const k of ["goal","name","flow","provider","unit","amount","group"])cfg[k]=$(k).value.trim();
  for(const k of ["calls","seconds","agents","money"])cfg[k]=Math.round(Number($(k).value)*(k==="money"?100:1));
  cfg.sources=$("sourceLines").value.split("\n").map(line=>line.trim()).filter(Boolean);
  cfg.evidenceOnly=$("evidenceOnly").checked;
  cfg.memory=$("useMemory").checked?"auto":null;cfg.remember=$("keepMemory").checked;cfg.selection=$("bestModel").checked?"auto":"";
  cfg.verify=$("verify").checked;cfg.replan=$("replan").checked;cfg.corrections=Number($("corrections").value);
  if(cfg.evidenceOnly){
    if(source)throw Error("Evidence-only web research does not use uploaded files.");
    cfg.flow="research"
  }
  if(!cfg.goal)throw Error("Describe your objective first.");
  cfg.modelProviders=$("multiProvider").checked?catalog.providers.filter(p=>p!=="Local"||catalog.localReady||p===cfg.provider):[$("provider").value];
  return cfg
}
function loadFields(cfg){
  for(const k of ["goal","name","provider","unit","calls","seconds","agents"])if(cfg[k]!=null)$(k).value=cfg[k];
  providerInfo();$("multiProvider").checked=(cfg.modelProviders||[]).length>1;$("economy").checked=!!cfg.economy;$("useMemory").checked=false;$("keepMemory").checked=!!cfg.remember;$("bestModel").checked=cfg.selection==="auto";$("verify").checked=!!cfg.verify;$("replan").checked=!!cfg.replan;$("corrections").value=String(cfg.corrections||0);$("checks").value=(cfg.checks||[]).join("\n");$("money").value=cfg.money/100;
  for(const x of $("tools").querySelectorAll("input"))x.checked=cfg.allowed.includes(x.value)
}
function showSelection(target,reasons){
  const found=Object.entries(reasons||{});if(!found.length)return;
  const box=el("div",null,"card");box.append(el("b","Models chosen from measured results"),...found.map(([i,why])=>el("small","Task "+(Number(i)+1)+": "+why)));target.append(box)
}
function showRecalled(x){
  const box=$("recalled"),items=x.config.memories||[];box.hidden=!items.length;box.replaceChildren();if(!items.length)return;
  box.append(el("b","Workspace memory used by this team"),el("small","Shared with every model in this run. Check that it is still correct."));
  for(const m of items){
    const line=el("div",null,"memory-item");
    line.append(el("b",m.title),el("small",m.origin+(m.private?" · Private, local models only":"")),el("p",m.text));
    if(x.state==="pending")line.append(button("Leave out",()=>change("revise",{changes:{plan:x.plan,memory:items.filter(o=>o.id!==m.id).map(o=>o.id)}})));
    box.append(line)
  }
}
function drawMemory(items,empty){
  $("memoryList").replaceChildren(...items.map(m=>{
    const line=el("div",null,"memory-item");
    const facts=[m.kind==="note"?"Note":"From a run",m.confidence,m.private?"Private":"",m.expires?"Kept until "+new Date(m.expires*1000).toLocaleDateString():"",m.similarity?"Similarity "+Math.round(m.similarity*100)+"%":""];
    line.append(el("b",m.title),el("small",facts.filter(Boolean).join(" · ")),el("p",m.text));
    const actions=el("div",null,"row");
    if(m.job&&home.runs.some(r=>r.id===m.job))actions.append(button("Open run",()=>openRun(m.job)));
    actions.append(button("Forget",async()=>{if(!confirm("Forget this memory? Runs that already used it keep their copy."))return;await call("memory_forget",{id:m.id});await showMemory()},"danger"));
    line.append(actions);return line
  }));
  if(!items.length)$("memoryList").append(el("p",empty))
}
async function showMemory(){
  const x=await call("memory_list",{});
  $("memoryStatus").textContent=x.total?x.total+" memories · "+(x.indexed===x.total?"Semantic search ready":x.indexed+" indexed for semantic search. The rest are found by keyword. For full semantic search, run: ollama pull "+x.model)+" · "+x.engine:"Results you choose to remember and notes you add appear here. Run results are kept for "+x.days+" days.";
  drawMemory(x.items,"No memories yet.")
}
on("memoryAll",showMemory);
on("memorySearch",async()=>{
  if(!$("memoryQuery").value.trim())return showMemory();
  const x=await call("memory_search",{query:$("memoryQuery").value});
  drawMemory(x.results,"Nothing relevant found"+(x.mode==="keyword only"?" by keyword. Semantic search needs the local embedding model.":"."))
});
on("memorySave",async()=>{
  await call("memory_save",{title:$("memoryTitle").value,text:$("memoryText").value,private:$("memoryPrivate").checked});
  $("memoryTitle").value=$("memoryText").value="";$("memoryPrivate").checked=false;await showMemory();workspaceToast("Memory saved")
});
function drawUsage(){
  const u=home.usage,box=$("usage");box.replaceChildren();
  if(!u?.calls)return box.append(el("p","Model calls made this month appear here."));
  box.append(el("p",u.calls+" calls · "+u.tokens.toLocaleString()+" tokens · "+money(u.cost)+(home.policy.month_money!==null?" of "+money(home.policy.month_money):"")+" · Month starts on the 1st, UTC"));
  for(const m of u.models)box.append(el("p",m.provider+" ("+m.model+") · "+m.calls+" calls · "+m.input.toLocaleString()+" in / "+m.output.toLocaleString()+" out · "+money(m.cost)+(m.unpriced?" · "+m.unpriced+" counted at their reservation":"")+(m.failed?" · "+m.failed+" failed":"")))
}
function drawRules(){
  $("rules").hidden=home.role!=="admin";if($("rules").hidden)return;
  const p=home.policy;
  $("ruleTools").replaceChildren(...Object.entries(catalog.tools).map(([id,info])=>{
    const label=el("label",info[0]+" · "+id),s=el("select");s.dataset.tool=id;
    for(const [v,t] of [["allow","Allow"],["ask","Ask"],["block","Block"]])s.add(new Option(t,v));
    s.value=p.tools[id]||"allow";label.append(s);return label
  }));
  $("ruleAllow").value=p.allow.join("\n");$("ruleDeny").value=p.deny.join("\n");
  $("ruleMoney").value=p.month_money===null?"":p.month_money/100;$("ruleTokens").value=p.month_tokens??""
}
on("ruleSave",async()=>{
  const lines=id=>$(id).value.split("\n").map(s=>s.trim()).filter(Boolean),whole=(id,by)=>$(id).value===""?null:Math.round(Number($(id).value)*by);
  await call("policy_save",{tools:{...home.policy.tools,...Object.fromEntries([...$("ruleTools").querySelectorAll("select")].map(s=>[s.dataset.tool,s.value]))},
    allow:lines("ruleAllow"),deny:lines("ruleDeny"),month_money:whole("ruleMoney",100),month_tokens:whole("ruleTokens",1)});
  await refresh();drawRules();workspaceToast("Workspace rules saved")
});
function drawPerformance(){
  const rows=home.performance||[];
  $("performance").replaceChildren(...rows.map(p=>el("p",(catalog.tools[p.tool]?.[0]||p.tool)+" · "+p.provider+" ("+p.model+") · score "+Math.round(p.score*100)+" · "+p.done+"/"+p.runs+" accepted"+(p.rejected?" · "+p.rejected+" failed checks":"")+" · "+p.seconds+"s · rating "+(p.rating??"—")+(p.enough?"":" · too few runs to guide selection"))));
  if(!rows.length)$("performance").append(el("p","Results appear after model tasks run. Use Compare models to test several on one task, then rate each draft."))
}
function showEstimate(target,estimate){
  const box=el("div",null,"card");
  box.append(el("b",estimate.summary),el("p","Planned reservation "+money(estimate.cost)+" · Estimates assume no retries."));
  if(estimate.corrections)box.append(el("p","Up to "+estimate.corrections+" automatic correction"+(estimate.corrections===1?"":"s")+" may use more calls, within your limit."));
  const found=Object.entries(estimate.sensitive||{});
  if(found.length)box.append(el("p","Masked before any cloud model sees the objective or instructions: "+found.map(([k,n])=>n+" × "+k).join(", ")+". Other sensitive text may not be recognised.","danger"));
  estimate.tasks.forEach((task,i)=>box.append(el("small", (i+1)+". "+task.output+" · "+task.exposure+" · "+task.tokens+" tokens · "+task.seconds+" s")));
  if(!catalog.localReady&&estimate.tasks.some(t=>t.exposure.startsWith("Local ("))){
    box.append(el("p","Ollama model "+catalog.models.Local+" was unavailable at sign-in. Start the model before approval or use evidence-only research.","danger"))
  }
  for(const issue of estimate.issues)box.append(el("p",issue,"danger"));
  for(const warning of estimate.warnings||[])box.append(el("p",warning,"danger"));
  target.replaceChildren(box)
}
function editPlan(plan,mode=false){
  $("editorTitle").textContent="Edit the plan";editing=mode;nodes=structuredClone(plan);
  view("editor");$("create").hidden=!!mode;$("editorTitle").setAttribute("aria-level",mode?"1":"2");$("auto").parentElement.hidden=!!mode;
  $("submit").textContent=mode==="revise"?"Save new version":mode==="branch"?"Create branch":"Create run";
  $("estimate").replaceChildren();drawNodes();$("editor").scrollIntoView({block:"start"})
}
function move(i,to){
  if(to<0||to>=nodes.length)return;
  const before=[...nodes];nodes.splice(to,0,nodes.splice(i,1)[0]);
  for(const n of nodes)n.inputs=n.inputs.map(k=>nodes.indexOf(before[k]));
  drawNodes()
}
function input(label,value,fn,area=false){
  const wrap=el("label",label),x=el(area?"textarea":"input");x.value=value;
  x.oninput=()=>{fn(x.value);$("estimate").replaceChildren()};wrap.append(x);return wrap
}
function drawNodes(){
  $("estimate").replaceChildren();$("nodes").replaceChildren();
  nodes.forEach((n,i)=>{
    const box=el("div",null,"card");box.draggable=true;
    box.ondragstart=()=>{drag=i;box.classList.add("drag-lift")};box.ondragend=()=>{drag=null;box.classList.remove("drag-lift")};box.ondragover=e=>e.preventDefault();box.ondrop=e=>{e.preventDefault();if(Number.isInteger(drag))move(drag,i);drag=null};
    const top=el("div",null,"head"),info=catalog.tools[n.tool];
    top.append(el("b",(i+1)+" · "+n.tool+" → "+(info?.[2]||"disabled")),button("Move up",()=>move(i,i-1)),button("Move down",()=>move(i,i+1)),button("Remove",()=>{
      nodes.splice(i,1);for(const other of nodes)other.inputs=other.inputs.filter(d=>d!==i).map(d=>d>i?d-1:d);drawNodes()
    }));
    const grid=el("div",null,"grid");
    grid.append(input("Agent role",n.role,v=>n.role=v),input("Inputs · "+(info?.[1].join(", ")||"none"),n.inputs.map(d=>d+1).join(", "),v=>n.inputs=v.trim()?v.split(",").map(d=>Number(d)-1):[]));
    if(catalog.modelTools?.includes(n.tool)){
      const label=el("label","Model provider"),select=el("select");
      const cfg=planningDraft?.config||(editing?current.config:{provider:$("provider").value,modelProviders:$("multiProvider").checked?catalog.providers:[$("provider").value]});
      select.add(new Option("Default routing",""));
      for(const p of cfg.modelProviders||[cfg.provider])select.add(new Option(p,p));
      select.value=n.provider||"";select.onchange=()=>{if(select.value)n.provider=select.value;else delete n.provider;$("estimate").replaceChildren()};label.append(select);grid.append(label)
    }
    const instruction=input("Instructions or tool argument",n.instruction,v=>n.instruction=v,true);
    if(["validate","sum","inspect","summary","verify","extract","citations","package"].includes(n.tool))instruction.lastChild.readOnly=true;
    box.append(top,grid,instruction);$("nodes").append(box)
  })
}
on("manual",()=>editPlan([]));
on("add",()=>{
  const tool=$("addTool").value, info=catalog.tools[tool];
  nodes.push({tool,role:info[0],instruction:info[3],inputs:info[1].map(type=>nodes.findLastIndex(n=>catalog.tools[n.tool]?.[2]===type)).filter(x=>x>=0)});drawNodes()
});
const planningKey="athena-planning-session";
async function showPlanning(x){
  planningDraft=x;
  if(["abandoned","consumed"].includes(x.status)){sessionStorage.removeItem(planningKey);planningDraft=null;return start()}
  sessionStorage.setItem(planningKey,x.session);
  if(x.status==="ready"){
    if(x.parent)current=await call("jobs/"+x.parent);
    editPlan(x.plan,x.parent?"recovery":false);
    $("create").hidden=true;$("editorTitle").setAttribute("aria-level","1");$("auto").parentElement.hidden=true;
    $("editorTitle").textContent=x.parent?"Review recovery proposal":"Review AI-selected team";
    $("submit").textContent=x.parent?"Create recovery branch":"Create run";
    showEstimate($("estimate"),x.estimate);showSelection($("estimate"),x.selection);if(x.warning)$("estimate").append(el("p",x.warning,"danger"));return
  }
  if(x.status==="needs_input"){
    if(x.parent){current=await call("jobs/"+x.parent);view("detail");render()}else view("create");
    $("question").textContent=x.question;$("reply").value="";
    for(const [k,id] of [["group","replyGroup"],["amount","replyAmount"],["unit","replyUnit"]])$(id).value=x.config[k]||"";
    $("planningUsage").textContent=x.calls+" / "+x.config.calls+" model calls used · "+money(x.spent)+" reserved. Continuing uses another call within your total limit.";
    $("questionCard").hidden=false;$("reply").focus();return
  }
  error(x.message||"Planning is "+x.status+". Resume or start a new proposal.");
}
async function requestAI(){
  const cfg=fields();
  if(cfg.evidenceOnly)throw Error("Use the guided evidence-only preview without AI.");
  if(cfg.provider==="Local"&&!catalog.localReady){
    catalog=await call("session");
    if(!catalog.localReady)throw Error("Local planning requires Ollama with "+catalog.models.Local+". Start it or restart Studio with --gemini.")
  }
  if(!confirm("Allow the selected model to plan this objective? It receives your goal, source links, file column settings, tool descriptions and matching workspace memory, not file contents or private memory. Up to two planning calls may be reserved within your limit. Execution needs separate approval."))return;
  if(sessionStorage.getItem(planningKey)&&!confirm("Replace the saved planning session? Its earlier model reservations are not refunded."))return;
  if(sessionStorage.getItem(planningKey)){try{await call("plan_abandon",{session:sessionStorage.getItem(planningKey)})}catch{}sessionStorage.removeItem(planningKey)}
  await showPlanning(await call("plan",cfg))
}
on("preview",async()=>{receipt=null;planningDraft=null;if($("flow").value==="manual")return editPlan([]);const cfg=fields();if(cfg.flow==="auto")return requestAI();const x=await call("preview",cfg);editPlan(x.plan);showEstimate($("estimate"),x.estimate);showSelection($("estimate"),x.selection)});
on("planner",requestAI);
async function resumePlanning(parent=null){
  const available=(await call("plan_list",{})).filter(x=>!parent||x.parent===parent);
  if(!available.length)throw Error("No resumable planning session.");
  const selected=sessionStorage.getItem(planningKey);
  const proposal=available.length===1?available[0]:available[Number(prompt(available.map((x,i)=>(i+1)+". "+x.goal+" · "+x.status+(x.session===selected?" (last opened)":"")).join("\n")))-1];
  if(proposal)await showPlanning(await call("plan_status",{session:proposal.session}))
}
on("resumePlanning",()=>resumePlanning());
on("simulate",async()=>{
  const x=planningDraft?.status==="ready"?await call("plan_preview",{session:planningDraft.session,plan:nodes}):await call("preview",editing?{...current.config,plan:nodes,from:current.id}:{...fields(),plan:nodes});showEstimate($("estimate"),x.estimate)
});
on("closeEdit",()=>{if(editing&&current){planningDraft=null;view("detail");render()}else start()});
on("submit",async()=>{
  if(planningDraft?.status==="ready"){
    const x=await call("plan_commit",{session:planningDraft.session,plan:nodes});sessionStorage.removeItem(planningKey);await openRun(x.id);return
  }
  if(editing)return change(editing,{changes:{plan:nodes}});
  const x=await call("create",{...fields(),plan:nodes,auto:$("auto").checked});
  await openRun(x.id)
});
async function change(op,extra={}){
  const x=await call(op,{id:current.id,version:current.version,...extra});
  if(x)await openRun(x.id);else{start();await refresh()}
  if(["approve","pause","resume","cancel","delete","schedule","unschedule"].includes(op))workspaceToast(({approve:"Version approved",pause:"Run paused",resume:"Run resumed",cancel:"Run cancelled",delete:"Run deleted",schedule:"Run scheduled",unschedule:"Schedule removed"})[op]);
}
function drawGraph(x){
  const box=$("diagram");box.replaceChildren();
  const levels=[],positions=[],counts=[];
  for(const [i,n] of x.plan.entries()){
    const depth=Math.max(-1,...n.inputs.map(k=>levels[k]))+1;
    levels.push(depth);const lane=counts[depth]||0;counts[depth]=lane+1;
    positions.push([12+depth*186,12+lane*78])
  }
  const ns="http://www.w3.org/2000/svg",svg=document.createElementNS(ns,"svg");
  svg.setAttribute("width",String(counts.length*186+10));
  svg.setAttribute("height",String(Math.max(...counts)*78+12));
  svg.setAttribute("aria-hidden","true");box.append(svg);
  positions.forEach(([left,top],i)=>{
    for(const d of x.plan[i].inputs){
      const [a,b]=positions[d],path=document.createElementNS(ns,"path");
      path.setAttribute("d","M"+(a+148)+" "+(b+27)+" C"+(a+177)+" "+(b+27)+" "+(left-29)+" "+(top+27)+" "+left+" "+(top+27)+" l-6 -4 m6 4 l-6 4");
      path.setAttribute("fill","none");path.setAttribute("stroke","#7b92c1");path.setAttribute("stroke-width","2");svg.append(path)
    }
    const node=button((i+1)+" · "+x.plan[i].role,()=>{
      const card=$("graph").children[i];card.scrollIntoView({block:"center"});card.querySelector("button").focus()
    },"vertex "+x.tasks[i].state);
    node.style.left=left+"px";node.style.top=top+"px";node.title=x.plan[i].role+" — "+stateLabel(x.tasks[i].state);node.append(el("small",stateLabel(x.tasks[i].state)));box.append(node)
  })
}
function render(){
  const x=current,c=x.config;
  $("title").textContent=c.goal;
  $("version").textContent=x.state.toUpperCase()+" · V"+x.version+" · "+c.model;
  const finished=x.state==="finished", pending=x.state==="pending";
  const done=x.tasks.filter(t=>t.state==="done").length;
  const active=x.tasks.filter(t=>t.state==="running").length;
  const tokenReports=x.tasks.filter(t=>t.usage?.total!=null);
  const tokens=tokenReports.reduce((total,t)=>total+Number(t.usage.total||0),0);
  const stats=el("div",null,"detail-metrics");
  for(const [label,value,sub] of [
    ["Tasks",done+" / "+x.tasks.length,active+" running"],
    ["Model calls",x.calls+" / "+c.calls,"Call limit"],
    ["Reserved budget",money(x.spent),"Limit "+money(c.money)],
    x.ledger?.calls?["Tokens in / out",x.ledger.input.toLocaleString()+" / "+x.ledger.output.toLocaleString(),(x.ledger.actual===null?"Cost unknown: set token prices":"Known cost "+money(x.ledger.actual))+(x.ledger.actual!==null&&x.ledger.unpriced?" · "+x.ledger.unpriced+" calls unpriced":"")]:
      ["Reported tokens",tokenReports.length?tokens.toLocaleString():"—",tokenReports.length+" tasks reported"]
  ]){
    const box=el("div",null,"detail-metric");box.append(el("small",label),el("strong",value),el("small",sub));stats.append(box)
  }
  const bar=el("progress");bar.max=x.tasks.length;bar.value=done;bar.setAttribute("aria-label","Completed tasks");
  $("status").replaceChildren(stats,bar,el("small",stateLabel(x.state)+" · "+c.seconds+"s time limit"));
  $("graphSummary").textContent=x.plan.length+" agents · "+done+" complete · "+active+" running";
  const buttons=$("controls");buttons.replaceChildren();
  if(pending){
    const consent=[];
    const approve=button("Approve version "+x.version,()=>change("approve",{external:consent.map(item=>item.index)}),"primary");
    const permissions=el("div",null,"card consent");
    permissions.append(el("b","Review external requests"));
    x.estimate.tasks.forEach((item,index)=>{
      if(!item.external)return;
      const label=el("label",null,"tick"),check=el("input");
      check.type="checkbox";check.onchange=()=>{approve.disabled=consent.some(c=>!c.check.checked)};
      label.append(check,el("span","Task "+(index+1)+" · "+item.exposure));
      permissions.append(label,el("small",x.plan[index].instruction));consent.push({check,index})
    });
    if(consent.length){approve.disabled=true;buttons.append(permissions)}
    buttons.append(approve,button("Edit plan",()=>editPlan(x.plan,"revise")))
  }
  if(["ready","running"].includes(x.state))buttons.append(button("Pause",()=>change("pause")));
  if(x.state==="paused")buttons.append(button("Resume",()=>change("resume")));
  if(["pending","running","ready","paused"].includes(x.state))buttons.append(button("Cancel",()=>change("cancel"),"danger"));
  buttons.append(button("Branch",()=>editPlan(x.plan,"branch")),button("Rerun",()=>change("branch",{changes:{plan:x.plan},fresh:true})),button("Delete",()=>{if(confirm("Permanently remove this run and its files?"))return change("delete")},"danger"));
  showEstimate($("overview"),x.estimate);showRecalled(x);
  $("overview").prepend(el("p",[c.name,c.group,c.amount,c.unit].filter(Boolean).join(" · ")));
  drawGraph(x);
  $("graph").replaceChildren();
  x.tasks.forEach((t,i)=>{
    const n=x.plan[i],box=el("div",null,"task "+t.state);
    const head=el("div",null,"head");head.append(el("b",(i+1)+". "+n.role),el("span",stateLabel(t.state),"pill"));
    box.append(head,el("small",n.tool+(x.estimate.tasks[i].provider?" · "+x.estimate.tasks[i].provider:"")+(t.state==="done"&&t.attempt===0?" · Reused checkpoint":"")+" · "+(n.inputs.length?"After "+n.inputs.map(k=>k+1).join(" + "):"Independent")+" → "+x.estimate.tasks[i].output),el("p",n.instruction));
    if(t.error||t.check)box.append(el("p",t.error||t.check,t.error?"danger":"quiet"));
    box.append(el("small","Attempts "+t.attempt+" · Reserved "+money(t.reserved)+" · Tokens "+(t.usage.total??"—")+(t.confidence?" · "+t.confidence:"")));
    const actions=el("div",null,"row");
    actions.append(button("Why this task?",()=>inspect(n.role,x.estimate.tasks[i].reason+"\n"+x.estimate.tasks[i].exposure)),button("Inspect",async()=>inspect(n.role,{task:n,record:t,output:t.state==="done"?await call("jobs/"+x.id+"/tasks/"+i):null})));
    if(finished&&x.estimate.tasks[i].provider)actions.append(button("Rate this output",()=>{const rating=Number(prompt("Rating from 1 to 5. Used to compare models."));if(rating)return change("rate",{rating,task:i})}));
    if(t.state==="done")actions.append(button("Rerun from here",()=>change("branch",{changes:{plan:x.plan},rerun:i})));
    box.append(actions);$("graph").append(box)
  });
  if(x.parent)buttons.append(button("Compare with parent",async()=>{
    const parent=await call("jobs/"+x.parent);
    const data=await Promise.all([parent,x].map(async run=>{
      const side=el("div");side.append(el("h2",run.id.slice(0,8)+" · "+run.state));
      for(const task of run.tasks.filter(t=>t.files.length)){
        const r=await call("jobs/"+run.id+"/tasks/"+task.idx);
        for(const [file,content] of Object.entries(r.files))side.append(el("b",file),el("pre",content.slice(0,6000)))
      }
      return side
    }));
    inspect("Compare · first 6,000 characters per file","");
    const pair=el("div",null,"grid");pair.append(...data);$("contents").append(pair)
  }));
  const resolution=$("resolution");resolution.hidden=x.state!=="blocked";
  if(!resolution.hidden){
    const failed=x.tasks.find(t=>t.state==="failed");
    const reason=failed?.error||x.events.at(-1)?.info||"Review this run.";
    const limits=el("div",null,"grid"),callLimit=input("Total call limit",c.calls,()=>{}),budget=input("Total budget (₹)",c.money/100,()=>{}),duration=input("New execution time (seconds)",c.seconds,()=>{}),answer=input("Clarification or recovery instruction","",()=>{},true);
    limits.append(callLimit,budget,duration);
    const reviewed=failed&&x.plan[failed.idx].tool==="review"&&failed.error?.startsWith("Review found:")&&["admin","approver"].includes(home.role);
    resolution.replaceChildren(el("b","Your input is needed"),el("p",reason),el("small","Propose a revised team with the remaining budget. Completed compatible checkpoints are reused; the new branch needs approval."),limits,answer,
      button("Propose AI recovery",async()=>{
        if(!confirm("Send the goal, original plan and task status to the planning model? File contents stay local. Previous reservations count toward the new total."))return;
        await showPlanning(await call("recover_plan",{id:x.id,version:x.version,calls:Number(callLimit.lastChild.value),money:Math.round(Number(budget.lastChild.value)*100),seconds:Number(duration.lastChild.value),answer:answer.lastChild.value}))
      },"primary"),button("Resolve in editor",()=>{planningDraft=null;editPlan(x.plan,"branch")}),button("Resume saved proposal",()=>resumePlanning(x.id)));
    if(reviewed)resolution.append(button("Read the draft",async()=>{const i=x.plan[failed.idx].inputs[0];inspect("Rejected draft",(await call("jobs/"+x.id+"/tasks/"+i)).content)}),button("Accept draft anyway",()=>{if(confirm("Accept this draft although the reviewer found problems?"))return change("accept")},"danger"));
  }
  const delivery=$("delivery");delivery.replaceChildren();
  if(finished){
    delivery.append(el("h2","Deliverables"));
    for(const t of x.tasks)if(t.files.length){
      const row=el("div",null,"row");row.append(el("b",t.confidence));
      for(const filename of t.files)row.append(button(filename,async()=>{
        const checkpoint=await call("jobs/"+x.id+"/tasks/"+t.idx);
        inspect(filename+" · "+t.confidence,checkpoint.files[filename])
      }));
      delivery.append(row)
    }
    const a=el("a",x.tasks.some(t=>t.files.includes("totals.csv"))?"Download ZIP with Excel, CSV and checks":"Download ZIP and checks","button primary");a.href=api+"jobs/"+x.id+"/download";delivery.append(a)
  }
  drawEvents(x);
  $("comments").replaceChildren(...x.comments.map(t=>el("p",t.author+(t.assignee?" → "+t.assignee:"")+" · "+t.body)));
  $("comments").append(button("Comment",()=>{const body=prompt("Workspace comment");if(body)return change("comment",{body})}),button("Hand off",()=>{const assignee=prompt("Colleague name");if(assignee)return change("assign",{assignee,body:prompt("Question or blocker")||"Please review"})}));
  const scheduled=home.schedules.find(s=>s.name===x.id);
  if(scheduled)buttons.append(button("Unschedule "+new Date(scheduled.due*1000).toLocaleString(),()=>change("unschedule")));
  else buttons.append(button("Schedule",()=>{
    const date=prompt("Local start date and time, for example 2027-01-04T09:00. Uses this input snapshot until the run expires.");
    if(!date)return;
    const due=Date.parse(date)/1000;
    if(!Number.isFinite(due))throw Error("Enter a valid date and time.");
    return change("schedule",{due,weekly:confirm("Repeat every 7 days? Cancel for once."),auto:confirm("Pre-authorize this local file plan? Cancel to require approval each time. External plans always require approval.")})
  }));
  $("feedback").replaceChildren(button("Replay events",()=>{
    inspect("Run history","");
    const slider=el("input");slider.type="range";slider.min="1";slider.max=x.events.length;slider.value="1";slider.setAttribute("aria-label","Replay through event");
    const record=el("pre");
    const redraw=()=>record.textContent=x.events.slice(0,Number(slider.value)).map(v=>v.seq+" · "+(v.idx===null?"Run":"Task "+(v.idx+1))+" · "+v.kind+" "+v.info).join("\n");
    slider.oninput=redraw;redraw();$("contents").append(slider,record)
  }));
  if(finished)$("feedback").append(button("Rate result",()=>{
    const rating=Number(prompt("Rating from 1 to 5",x.rating||5));if(rating)return change("rate",{rating,note:prompt("Feedback",x.note||"")||""})
  }))
}
function newObjective(){start();clearSource();$("checks").value="";$("goal").value="";$("name").value="deliverable";$("goal").focus()}
on("new",newObjective);
on("join",async()=>{const token=prompt("Workspace token");if(token){await call("join",{token});changeAccount()}});
function notifyLabel(){
  $("notify").replaceChildren(icon("bell"),localStorage.getItem("athenaNotify")==="yes"?"Mute notifications":"Enable notifications")
}
on("notify",async()=>{
  if(!("Notification" in window))throw Error("Notifications unavailable in this browser.");
  const enable=localStorage.getItem("athenaNotify")!=="yes";
  if(enable && await Notification.requestPermission()!=="granted")throw Error("Allow notifications in your browser settings.");
  localStorage.setItem("athenaNotify",enable?"yes":"no");notifyLabel()
});
let queueFingerprint="";
function drawQueue(){
  const runs=home.runs.filter(r=>["pending","blocked","paused"].includes(r.state));
  const waiting=$("waiting"),previous=waiting.textContent;
  waiting.textContent=runs.length;
  if(previous!==waiting.textContent&&!workspaceReduced.matches&&waiting.animate)waiting.animate([{transform:"scale(.7)"},{transform:"scale(1.15)"},{transform:"scale(1)"}],{duration:250});
  if($("queue").hidden)return;
  $("queueCount").textContent=runs.length+" "+(runs.length===1?"run needs":"runs need")+" attention";
  const fingerprint=JSON.stringify([runs,home.schedules,home.runs.map(r=>[r.id,r.goal])]);
  if(fingerprint===queueFingerprint)return;queueFingerprint=fingerprint;
  const list=$("reviewList"),upcoming=$("upcoming"),focused=document.activeElement?.dataset.queueId;
  list.replaceChildren(...runs.map(r=>{
    const row=button("",()=>openRun(r.id),"queue-item");row.dataset.queueId=r.id;
    const copy=el("div",null,"queue-copy");copy.append(el("b",r.goal),el("small","Version "+r.version+" · "+new Date(r.created*1000).toLocaleDateString()));
    row.append(copy,statusPill(r.state),icon("arrow"));return row;
  }));
  if(!runs.length)list.append(emptyPanel("You're caught up","Pending approvals, paused and blocked runs appear here.",null,"check"));
  upcoming.replaceChildren(...home.schedules.map(s=>{
    const row=button("",()=>openRun(s.name),"queue-item");row.dataset.queueId="scheduled-"+s.name;
    const copy=el("div",null,"queue-copy");copy.append(el("b",home.runs.find(r=>r.id===s.name)?.goal||"Source run"),el("small",new Date(s.due*1000).toLocaleString()+" · "+(s.interval?"Weekly":"Once")));
    row.append(copy,icon("arrow"));return row;
  }));
  if(!home.schedules.length)upcoming.append(emptyPanel("No scheduled runs","Schedule work from a run's details.",null,"clock"));
  if(focused)[...list.querySelectorAll("button"),...upcoming.querySelectorAll("button")].find(b=>b.dataset.queueId===focused)?.focus({preventScroll:true});
}
async function openQueue(){current=null;view("queue");window.scrollTo(0,0);await refresh()}
on("inbox",openQueue);
on("appendReply",async()=>{
  if(!planningDraft||!$("reply").value.trim())throw Error("Enter an answer first.");
  const settings={group:$("replyGroup").value,amount:$("replyAmount").value,unit:$("replyUnit").value};
  await showPlanning(await call("plan_answer",{session:planningDraft.session,answer:$("reply").value.trim(),settings}))
});
on("skipReply",async()=>{if(planningDraft)await call("plan_abandon",{session:planningDraft.session});sessionStorage.removeItem(planningKey);planningDraft=null;$("questionCard").hidden=true});
on("stop",async()=>{if(home?.stopped){await call("enable",{});return refresh()}if(confirm("Cancel all running, queued and paused runs in this workspace and disable new execution? Cancelled runs will not resume automatically when execution is re-enabled.")){await call("stop",{});if(current)await openRun(current.id);else await refresh()}});
on("save",async()=>{const name=prompt("Template name");if(name){const value=planningDraft?{...planningDraft.config,plan:nodes}:editing?{...current.config,plan:nodes}:{...fields(),plan:nodes};delete value.source;delete value.ticket;await call("save",{kind:"template",name,value});await refresh();$("editorTitle").textContent="Saved · "+name}});
on("remember",()=>{const prefs=home.stored.filter(s=>s.kind==="memory");if(!prefs.length)return inspect("Preferences","Add a preference in Library first.");const k=prompt(prefs.map((x,i)=>(i+1)+". "+x.name).join("\n"));if(prefs[k-1])$("goal").value+="\n"+JSON.parse(prefs[k-1].data)});
async function library(){
  current=null;await refresh();view("saved");window.scrollTo(0,0);
  $("shelf").replaceChildren();$("gallery").replaceChildren();
  $("marketplace").replaceChildren(...(home.marketplace||[]).map(kit=>{
    const card=el("div",null,"card");
    card.append(el("small",kit.kind==="tool"?"Standalone tool":"Agent team"),el("b",kit.name),el("p",kit.description),el("small",kit.tools.join(" · ")),button("Install template",async()=>{
      await call("marketplace_install",{kit:kit.id});await library();workspaceToast("Template installed")
    }));
    const install=card.querySelector("button");install.disabled=home.role!=="admin"||home.stored.some(x=>x.kind==="template"&&x.name===kit.name);
    if(home.stored.some(x=>x.kind==="template"&&x.name===kit.name))install.textContent="Installed";
    return card
  }));
  $("gallery").append(...starters.map(starter));
  for(const item of home.stored){
    const value=JSON.parse(item.data),line=el("div",null,"row");line.append(el("b",item.name),el("small",item.kind));
    if(item.kind==="template"&&home.role==="admin"){
      line.append(button("Create webhook",async()=>{
        if(!confirm("Replace any webhook token for this template?"))return;
        const r=await call("trigger",{name:item.name});
        inspect("Webhook · copy the token once","POST "+location.origin+api+"hook\nX-Athena-Request: 1\nAuthorization: Bearer "+r.token+"\nIdempotency-Key: unique-event-id (optional; reuse for retries)\nBody: UTF-8 source text. Approval required.")
      }),button("Revoke webhook",()=>call("trigger",{name:item.name,revoke:true})))
    }
    line.append(button("Open",()=>{if(item.kind==="memory"){$("prefName").value=item.name;$("pref").value=value;selectLibraryTab("tabSaved");$("prefName").focus()}else{start();clearSource();loadFields(value);if(value.flow)$("flow").value=value.flow;editPlan(value.plan)}}),
      button("Delete",async()=>{await call("save",{kind:item.kind,name:item.name});await library();workspaceToast("Saved item removed")}));$("shelf").append(line)
  }
  drawPerformance();drawUsage();drawRules();await showMemory();
  $("trends").replaceChildren(...home.trends.map(t=>el("p",t.name+" · "+t.finished+"/"+t.runs+" finished · average "+money(t.cost)+" reserved · "+t.calls+" calls · rating "+(t.rating??"—"))));
  $("scores").replaceChildren(...home.scores.map(s=>el("p",s.tool+" · "+s.successes+"/"+s.attempts+" completed · "+s.retries+" retried · "+(s.seconds??"—")+"s · rating "+(s.rating??"—"))))
}
function renderProfileSettings(session){
  const identity=session.identity||{};
  $("profileAvatar").textContent=session.email?.[0].toUpperCase()||"A";
  $("profileEmail").textContent=session.email||"Team workspace";
  $("profileRole").textContent=session.team?"Managed workspace":"Personal account";
  $("profileManaged").hidden=!session.team;
  $("profilePersonal").hidden=!!session.team;
  $("profileStatus").hidden=!!session.team;
  $("profileStatus").textContent=identity.verified?"Verified":"Not verified";
  $("profileStatus").dataset.verified=String(!!identity.verified);
  $("profileEmailState").textContent=identity.verified?"Your email address is verified.":identity.mail?"Verify your email to enable password recovery and email notifications.":"Email delivery is not configured.";
  $("profileEmailVerify").hidden=!identity.mail||!!identity.verified;
  $("profileGoogleState").textContent=identity.googleLinked?"Your Google account is linked.":identity.google?"Link Google to sign in to this account.":"Google sign-in is not configured.";
  $("profileGoogleLink").hidden=!identity.google||!!identity.googleLinked;
  $("profileNotificationToggle").disabled=!identity.mail||!identity.verified;
  $("profileNotificationToggle").setAttribute("aria-checked",String(!!identity.notifications));
  $("profileNotificationLabel").textContent=identity.notifications?"On":"Off";
  $("profileNotificationState").textContent=!identity.mail?"Email delivery is not configured.":!identity.verified?"Verify your email first.":"Receive an email when a run finishes or needs attention.";
  $("profileDelete").onclick=()=>openDeleteAccount(identity);
  $("profileNotificationToggle").onclick=()=>act(async()=>{
    $("profileNotificationToggle").disabled=true;
    try{await call("notification_settings",{enabled:!identity.notifications});renderProfileSettings(await call("session"));workspaceToast("Notification preference saved")}
    catch(err){$("profileNotificationToggle").disabled=!identity.mail||!identity.verified;throw err}
  });
}
async function openProfileSettings(){
  const session=await call("session");
  if(!session.signed||session.identity?.verificationRequired){location.reload();return}
  current=null;renderProfileSettings(session);view("profilePage");window.scrollTo(0,0);$("profilePageTitle").focus({preventScroll:true})
}
on("profileSettings",openProfileSettings);
$("profileEmailVerify").onclick=()=>{$("verifyEmailCode").value="";$("verifyEmailMessage").textContent="";$("verifyEmailDialog").showModal()};
$("profileGoogleLink").onclick=()=>$("googleLinkDialog").showModal();
$("googleLinkForm").onsubmit=async event=>{
  event.preventDefault();
  const password=$("googleLinkPassword").value;$("googleLinkPassword").value="";
  $("googleLinkDialog").close();
  await act(async()=>{const result=await call("auth/google",{link:true,password});location.assign(result.url)})
};
$("googleLinkCancel").onclick=()=>{$("googleLinkPassword").value="";$("googleLinkDialog").close()};
bindVerification($("verifyEmailForm"),$("verifyEmailCode"),$("verifyEmailSubmit"),$("verifyEmailSend"),$("verifyEmailMessage"),changeAccount);
$("verifyEmailCancel").onclick=()=>{$("verifyEmailCode").value="";$("verifyEmailDialog").close()};
function deleteAccountBusy(active){
  for(const id of ["deleteAccountSubmit","deleteAccountGoogle","deleteAccountCancel"])$(id).disabled=active;
}
$("deleteAccountForm").onsubmit=async event=>{
  event.preventDefault();deleteAccountBusy(true);
  $("deleteAccountMessage").textContent="";
  try{
    await call("auth/delete",{confirmation:$("deleteAccountConfirmation").value,password:$("deleteAccountPassword").value});
    $("deleteAccountPassword").value="";changeAccount();
  }catch(err){$("deleteAccountPassword").value="";$("deleteAccountMessage").textContent=err.message;deleteAccountBusy(false)}
};
$("deleteAccountGoogle").onclick=async()=>{
  if(!$("deleteAccountConfirmation").reportValidity())return;
  deleteAccountBusy(true);$("deleteAccountMessage").textContent="";
  try{const result=await call("auth/google",{delete:true,confirmation:$("deleteAccountConfirmation").value});location.assign(result.url)}
  catch(err){$("deleteAccountMessage").textContent=err.message;deleteAccountBusy(false)}
};
$("deleteAccountCancel").onclick=()=>{$("deleteAccountPassword").value="";$("deleteAccountDialog").close()};
$("deleteAccountDialog").oncancel=event=>{if($("deleteAccountSubmit").disabled)event.preventDefault()};
$("deleteAccountDialog").onclose=()=>{$("deleteAccountPassword").value="";$("deleteAccountConfirmation").value=""};
on("store",async()=>{await call("save",{kind:"memory",name:$("prefName").value,value:$("pref").value});await library();workspaceToast("Preference saved")});
on("library",library);
function providerInfo(){
  const p=$("provider").value, rate=catalog.rates?.[p]??-1, prefix="ATHENA_"+p.toUpperCase();
  $("providerInfo").textContent=catalog.models[p]+" · "+(p==="Local"?"Local model requires Ollama.":rate<0?
    "Cost unknown. Set "+prefix+"_RESERVE_PAISE or explicitly confirm free tier with "+prefix+"_FREE_TIER=1, then restart Studio.":
    rate===0?"Free tier explicitly confirmed.":"Reservation "+money(rate)+" per call.")+" Reservations are estimates, not invoices.";
}
initInterface();initWorkspaceUI();initStudioGuide();initCommand();initIntegrations();
rememberLinkedRun();
act(async()=>{
  if(redeemScreen())return;
  try{catalog=await call("session")}catch{
    loginScreen({},true);return
  }
  if(!catalog.signed){
    $("recover").hidden=catalog.team;
    return welcomeScreen(catalog)
  }
  clearWelcomeRoute();
  if(catalog.identity?.verificationRequired)return verificationScreen(catalog);
  document.querySelector(".online").textContent=catalog.database||"Local workspace";
  $("workspace").hidden=false;notifyLabel();
  $("accountName").textContent=catalog.email||"Team workspace";
  document.querySelector(".profile b").textContent=catalog.email?.[0].toUpperCase()||"A";
  on("logout",async()=>{await call("auth/logout",{});changeAccount()});
  $("join").hidden=!catalog.team;
  for(const p of catalog.providers)$("provider").add(new Option(p,p));
  $("provider").onchange=providerInfo;providerInfo();
  for(const [id,info] of Object.entries(catalog.tools)){
    const label=el("label",id),x=el("input");x.type="checkbox";x.value=id;x.checked=true;label.prepend(x);$("tools").append(label);
    $("addTool").add(new Option(info[0]+" · "+id,id))
  }
  const Voice=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(Voice){$("voice").hidden=false;on("voice",()=>{if(!confirm("Your browser may send speech to its recognition provider. Continue?"))return;const v=new Voice();v.lang=prompt("Language code, e.g. en-IN or hi-IN","en-IN")||"en-IN";v.onresult=e=>{$("goal").value+=e.results[0][0].transcript;syncForm()};v.start()})}
  view("commandCenter");await refresh();
  await consumeLinkedRun();
});
setInterval(async()=>{
  if(busy||!current||$("detail").hidden||!["running","ready","paused"].includes(current.state))return;
  const before=current;
  try{const fresh=await call("jobs/"+before.id);if(current===before&&!busy&&!$("detail").hidden){if(JSON.stringify(fresh)!==JSON.stringify(before)){current=fresh;render()}if(!["running","paused","ready"].includes(current.state)){

      await refresh()
    }}}catch{error("Connection interrupted. Reconnecting…")}
},1000)

setInterval(async()=>{
  if(!catalog?.signed||busy||!home)return;
  if($("commandCenter").hidden&&$("agentDirectory").hidden)return;
  try{await refresh()}catch{
    error("Workspace unavailable. Check the server connection.")
  }
},5000);
setInterval(async()=>{
  if(!catalog?.signed||busy||!home||!$("commandCenter").hidden||!$("agentDirectory").hidden)return;
  try{await refresh()}catch{error("Workspace unavailable. Check the server connection.")}
},15000);
