"use strict";
const connectionScopeLabels={propose:"Propose objectives",read_runs:"Read proposed runs",recall:"Recall memory",remember:"Save memory",review:"Direct review"};
function clearConnectionSecret(){
  $("newConnectionKey").value="";$("connectionSecret").hidden=true;$("connectionCopyStatus").textContent="";
}
async function loadConnections(){
  const admin=home?.role==="admin";
  $("integrationAdmin").hidden=!admin;$("integrationManaged").hidden=admin;
  if(!admin){clearConnectionSecret();$("connectionList").replaceChildren();return}
  const {items}=await call("connection_list",{});
  const list=$("connectionList");list.replaceChildren();
  if(!items.length){list.append(el("p","No connections yet. Create a key to get started.","muted"));return}
  for(const item of items){
    const row=el("div",null,"integration-row"),info=el("div",null,"integration-row-info"),chips=el("div",null,"integration-scopes");
    info.append(el("h3",item.name),el("p",(item.provider||"No direct model")+" · Expires "+new Date(item.expires*1000).toLocaleDateString(),"muted"));
    info.append(el("p",item.used?"Last used "+new Date(item.used*1000).toLocaleString():"Not used yet","muted"));
    for(const scope of item.scopes||[])chips.append(el("span",connectionScopeLabels[scope]||scope,"integration-chip"));
    info.append(chips);
    row.append(info,button("Revoke",async()=>{
      if(!confirm("Revoke this connection? Its key will stop working. Previously approved runs will not be cancelled."))return;
      await call("connection_revoke",{id:item.id});clearConnectionSecret();await loadConnections();
    },"danger"));
    list.append(row);
  }
}
async function openIntegrations(){
  current=null;view("integrationsPage");window.scrollTo(0,0);
  const provider=$("connectionProvider"),previous=provider.value;
  provider.replaceChildren(new Option("No direct model use",""));
  for(const p of catalog.providers||[])provider.add(new Option(p,p));
  if([...provider.options].some(x=>x.value===previous))provider.value=previous;
  provider.onchange();await loadConnections();
}
function initIntegrations(){
  on("integrations",openIntegrations);on("reloadConnections",loadConnections);
  $("connectionProvider").onchange=()=>{
    const review=$("connectionReview");review.disabled=!$("connectionProvider").value;
    if(review.disabled)review.checked=false;
  };
  $("connectionForm").onsubmit=e=>{
    e.preventDefault();
    act(async()=>{
      const scopes=[...document.querySelectorAll('input[name="connectionScope"]:checked')].map(x=>x.value);
      if(!scopes.length)throw Error("Select at least one permission.");
      clearConnectionSecret();
      const result=await call("connection_create",{name:$("connectionName").value,provider:$("connectionProvider").value||null,scopes});
      $("newConnectionKey").value=result.key;$("connectionSecret").hidden=false;
      $("newConnectionKey").focus();$("newConnectionKey").select();$("connectionName").value="";
      await loadConnections();
    },$("connectionCreate"));
  };
  on("copyConnectionKey",async()=>{
    const input=$("newConnectionKey");if(!input.value)return;
    try{await navigator.clipboard.writeText(input.value);$("connectionCopyStatus").textContent="Copied."}
    catch{input.focus();input.select();$("connectionCopyStatus").textContent="Copy the selected key manually."}
  });
  on("dismissConnectionKey",()=>{clearConnectionSecret();$("connectionName").focus()});
}
function rememberLinkedRun(){
  const match=location.hash.match(/^#run=([a-f0-9]{32})$/);
  if(match)sessionStorage.setItem("athenaLinkedRun",match[1]);
}
async function consumeLinkedRun(){
  const id=sessionStorage.getItem("athenaLinkedRun");
  if(!id||!catalog?.signed||catalog.identity?.verificationRequired||!home)return;
  sessionStorage.removeItem("athenaLinkedRun");
  if(location.hash==="#run="+id)history.replaceState(history.state,"",location.pathname+location.search);
  await openRun(id);
}
window.addEventListener("hashchange",()=>{
  if(!/^#run=[a-f0-9]{32}$/.test(location.hash))return;
  rememberLinkedRun();if(catalog?.signed&&home)act(consumeLinkedRun);
});
