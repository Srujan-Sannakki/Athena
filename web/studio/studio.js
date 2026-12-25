"use strict";
const $=id=>document.getElementById(id);
let planningDraft=null, receipt, catalog, home, current, nodes=[], editing=false, source="", sourceName="", busy=false, drag, sidebarFingerprint="", refreshSeq=0;
const api="/studio-api/";
const el=(tag,text,cls)=>{const x=document.createElement(tag);if(text!=null)x.textContent=text;if(cls)x.className=cls;return x};
function error(message=""){$("error").hidden=!message;$("error").textContent=message;if(message)$("error").scrollIntoView({block:"nearest"})}
async function act(fn){
  if(busy)return;
  busy=true;error();
  try{await fn()}catch(e){error(e.message)}finally{busy=false;syncForm()}
}
const on=(id,fn)=>$(id).onclick=()=>act(fn);
function button(label,fn,cls){const b=el("button",label,cls);b.onclick=()=>act(fn);return b}
async function call(path,data){
  const r=await fetch(api+path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Athena-Request":"1"},body:JSON.stringify(data)});
  if(r.status===401 && catalog?.signed){location.reload();throw Error("Sign in again.")}
  const x=await r.json();
  if(!r.ok)throw Error(x.detail||"Request failed");
  return x
}
function view(id){
  $("questionCard").hidden=true;
  sidebar(false);
  $("pageTitle").textContent={commandCenter:"Command center",agentDirectory:"Agent directory",create:"New objective",editor:"Team editor",detail:"Run details",saved:"Library",queue:"Review queue"}[id];
  for(const [nav,page] of [["command","commandCenter"],["directory","agentDirectory"],["new","create"],["inbox","queue"],["library","saved"]]){
    const active=id===page||(nav==="new"&&id==="editor");$(nav).classList.toggle("active",active);
    if(active)$(nav).setAttribute("aria-current","page");else $(nav).removeAttribute("aria-current");
  }
  if(id!=="detail"){$("runs").querySelector(".active")?.classList.remove("active");sidebarFingerprint=""}
  for(const k of ["commandCenter","agentDirectory","create","editor","detail","saved","queue"])$(k).hidden=k!==id}
function start(){$("questionCard").hidden=true;planningDraft=null;receipt=null;current=null;editing=false;nodes=[];view("create");$("auto").checked=false;$("guide").hidden=true;window.scrollTo(0,0)}
function money(n){return n<0?"Cost unknown":"₹"+(n/100).toFixed(2)}
function inspect(title,data){$("inspectTitle").textContent=title;$("contents").textContent=typeof data==="string"?data:JSON.stringify(data,null,2);$("inspect").showModal()}
on("print",()=>window.print());
on("dismiss",()=>$("inspect").close());
async function refresh(){
  const seq=++refreshSeq,updated=await call("home");
  if(seq!==refreshSeq)return;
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
  $("stop").textContent=home.stopped?"Enable workspace":"Stop all";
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
  providerInfo();$("multiProvider").checked=(cfg.modelProviders||[]).length>1;$("economy").checked=!!cfg.economy;$("checks").value=(cfg.checks||[]).join("\n");$("money").value=cfg.money/100;
  for(const x of $("tools").querySelectorAll("input"))x.checked=cfg.allowed.includes(x.value)
}
function showEstimate(target,estimate){
  const box=el("div",null,"card");
  box.append(el("b",estimate.summary),el("p","Planned reservation "+money(estimate.cost)+" · Estimates assume no retries."));
  estimate.tasks.forEach((task,i)=>box.append(el("small", (i+1)+". "+task.output+" · "+task.exposure+" · "+task.tokens+" tokens · "+task.seconds+" s")));
  if(!catalog.localReady&&estimate.tasks.some(t=>t.exposure.startsWith("Local ("))){
    box.append(el("p","Ollama model "+catalog.models.Local+" was unavailable at sign-in. Start the model before approval or use evidence-only research.","danger"))
  }
  for(const issue of estimate.issues)box.append(el("p",issue,"danger"));
  target.replaceChildren(box)
}
function editPlan(plan,mode=false){
  $("editorTitle").textContent="Edit the plan";editing=mode;nodes=structuredClone(plan);
  view("editor");$("create").hidden=!!mode;$("auto").parentElement.hidden=!!mode;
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
    box.ondragstart=()=>{drag=i};box.ondragover=e=>e.preventDefault();box.ondrop=e=>{e.preventDefault();if(Number.isInteger(drag))move(drag,i);drag=null};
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
    $("create").hidden=true;$("auto").parentElement.hidden=true;
    $("editorTitle").textContent=x.parent?"Review recovery proposal":"Review AI-selected team";
    $("submit").textContent=x.parent?"Create recovery branch":"Create run";
    showEstimate($("estimate"),x.estimate);return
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
  if(!confirm("Allow the selected model to plan this objective? It receives your goal, source links, file column settings and tool descriptions, not file contents. Up to two planning calls may be reserved within your limit. Execution needs separate approval."))return;
  if(sessionStorage.getItem(planningKey)&&!confirm("Replace the saved planning session? Its earlier model reservations are not refunded."))return;
  if(sessionStorage.getItem(planningKey)){try{await call("plan_abandon",{session:sessionStorage.getItem(planningKey)})}catch{}sessionStorage.removeItem(planningKey)}
  await showPlanning(await call("plan",cfg))
}
on("preview",async()=>{receipt=null;planningDraft=null;if($("flow").value==="manual")return editPlan([]);const cfg=fields();if(cfg.flow==="auto")return requestAI();const x=await call("preview",cfg);editPlan(x.plan);showEstimate($("estimate"),x.estimate)});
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
  showEstimate($("overview"),x.estimate);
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
    resolution.replaceChildren(el("b","Your input is needed"),el("p",reason),el("small","Propose a revised team with the remaining budget. Completed compatible checkpoints are reused; the new branch needs approval."),limits,answer,
      button("Propose AI recovery",async()=>{
        if(!confirm("Send the goal, original plan and task status to the planning model? File contents stay local. Previous reservations count toward the new total."))return;
        await showPlanning(await call("recover_plan",{id:x.id,version:x.version,calls:Number(callLimit.lastChild.value),money:Math.round(Number(budget.lastChild.value)*100),seconds:Number(duration.lastChild.value),answer:answer.lastChild.value}))
      },"primary"),button("Resolve in editor",()=>{planningDraft=null;editPlan(x.plan,"branch")}),button("Resume saved proposal",()=>resumePlanning(x.id)))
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
function drawQueue(){
  const runs=home.runs.filter(r=>["pending","blocked","paused"].includes(r.state));
  $("waiting").textContent=runs.length;
  if($("queue").hidden)return;
  const list=$("reviewList");
  list.replaceChildren(...runs.map(r=>button((r.state==="pending"?"Awaiting approval":r.state==="blocked"?"Needs input":"Paused")+" · v"+r.version+" — "+r.goal,()=>openRun(r.id))));
  if(!runs.length)list.append(el("p","You’re all caught up."));
  $("upcoming").replaceChildren(...home.schedules.map(s=>button(new Date(s.due*1000).toLocaleString()+(s.interval?" · Weekly":" · Once")+" — "+(home.runs.find(r=>r.id===s.name)?.goal||"Source run"),()=>openRun(s.name))));
  if(!home.schedules.length)$("upcoming").append(el("p","No scheduled runs."));
}
async function openQueue(){current=null;view("queue");window.scrollTo(0,0);await refresh()}
on("inbox",openQueue);
on("appendReply",async()=>{
  if(!planningDraft||!$("reply").value.trim())throw Error("Enter an answer first.");
  const settings={group:$("replyGroup").value,amount:$("replyAmount").value,unit:$("replyUnit").value};
  await showPlanning(await call("plan_answer",{session:planningDraft.session,answer:$("reply").value.trim(),settings}))
});
on("skipReply",async()=>{if(planningDraft)await call("plan_abandon",{session:planningDraft.session});sessionStorage.removeItem(planningKey);planningDraft=null;$("questionCard").hidden=true});
on("stop",async()=>{if(home?.stopped){await call("enable",{});return refresh()}if(confirm("Stop all active Studio runs in this browser workspace?")){await call("stop",{});if(current)await openRun(current.id);else await refresh()}});
on("save",async()=>{const name=prompt("Template name");if(name){const value=planningDraft?{...planningDraft.config,plan:nodes}:editing?{...current.config,plan:nodes}:{...fields(),plan:nodes};delete value.source;delete value.ticket;await call("save",{kind:"template",name,value});await refresh();$("editorTitle").textContent="Saved · "+name}});
on("remember",()=>{const prefs=home.stored.filter(s=>s.kind==="memory");if(!prefs.length)return inspect("Preferences","Add a preference in Library first.");const k=prompt(prefs.map((x,i)=>(i+1)+". "+x.name).join("\n"));if(prefs[k-1])$("goal").value+="\n"+JSON.parse(prefs[k-1].data)});
async function library(){
  current=null;await refresh();view("saved");window.scrollTo(0,0);
  $("shelf").replaceChildren();$("gallery").replaceChildren();
  $("gallery").append(...starters.map(starter));
  for(const item of home.stored){
    const value=JSON.parse(item.data),line=el("div",null,"row");line.append(el("b",item.name),el("small",item.kind));
    if(item.kind==="template"&&home.role==="admin"){
      line.append(button("Create webhook",async()=>{
        if(!confirm("Replace any webhook token for this template?"))return;
        const r=await call("trigger",{name:item.name});
        inspect("Webhook · copy the token once","POST "+location.origin+api+"hook\nX-Athena-Request: 1\nAuthorization: Bearer "+r.token+"\nBody: UTF-8 source text. Approval required.")
      }),button("Revoke webhook",()=>call("trigger",{name:item.name,revoke:true})))
    }
    line.append(button("Open",()=>{if(item.kind==="memory"){$("prefName").value=item.name;$("pref").value=value}else{start();clearSource();loadFields(value);editPlan(value.plan)}}),
      button("Delete",async()=>{await call("save",{kind:item.kind,name:item.name});await library()}));$("shelf").append(line)
  }
  $("trends").replaceChildren(...home.trends.map(t=>el("p",t.name+" · "+t.finished+"/"+t.runs+" finished · average "+money(t.cost)+" reserved · "+t.calls+" calls · rating "+(t.rating??"—"))));
  $("scores").replaceChildren(...home.scores.map(s=>el("p",s.tool+" · "+s.successes+"/"+s.attempts+" completed · "+s.retries+" retried · "+(s.seconds??"—")+"s · rating "+(s.rating??"—"))))
}
on("store",async()=>{await call("save",{kind:"memory",name:$("prefName").value,value:$("pref").value});await library()});
on("library",library);
function providerInfo(){
  const p=$("provider").value, rate=catalog.rates?.[p]??-1, prefix="ATHENA_"+p.toUpperCase();
  $("providerInfo").textContent=catalog.models[p]+" · "+(p==="Local"?"Local model requires Ollama.":rate<0?
    "Cost unknown. Set "+prefix+"_RESERVE_PAISE or explicitly confirm free tier with "+prefix+"_FREE_TIER=1, then restart Studio.":
    rate===0?"Free tier explicitly confirmed.":"Reservation "+money(rate)+" per call.")+" Reservations are estimates, not invoices.";
}
initInterface();initCommand();
act(async()=>{
  try{catalog=await call("session")}catch{
    loginScreen({},true);return
  }
  if(!catalog.signed){
    $("recover").hidden=catalog.team;
    return loginScreen(catalog)
  }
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
  view("commandCenter");await refresh()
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
    $("refreshStatus").textContent="Connection interrupted";$("refreshStatus").classList.add("disconnected");
    error("Workspace unavailable. Check the server connection.")
  }
},5000);
setInterval(async()=>{
  if(!catalog?.signed||busy||!home||!$("commandCenter").hidden||!$("agentDirectory").hidden)return;
  try{await refresh()}catch{error("Workspace unavailable. Check the server connection.")}
},15000);
