"use strict";
// Local, contextual guidance. Guide actions reveal controls; they never submit forms,
// start runs, alter preferences or request the backend.
const studioGuides={
  commandCenter:{
    title:"Command center",intro:"Find active objectives, recent results and decisions that need you.",
    topics:[
      ["Find a run","Select a status card or search by objective, identifier or status. Open a run to inspect the team, progress and outputs.","runSearch","Find run search"],
      ["Review decisions","The review queue brings together approval requests, blocked runs and paused work. Nothing here is approved by opening the guide.","openQueue","Find the review queue"],
      ["Start an objective","Describe the result you want, review the suggested plan and explicitly approve execution.","commandNew","Find New objective"],
      ["Understand workspace status","Connected means the workspace data was refreshed successfully. Provider and tool counts describe configured resources, not a live provider health test.","workspaceHealth","Find workspace configuration"]
    ]
  },
  create:{
    title:"New objective",intro:"Tell Athena what outcome you need, then choose how the work should be planned.",
    topics:[
      ["Describe the outcome","Include the deliverable, constraints and acceptance criteria. You can attach CSV, TXT, MD, PDF, XLSX or DOCX files up to 8 MiB.","goal","Find objective composer"],
      ["Choose a planning approach","AI-selected planning uses the selected provider to propose a team. Choose a guided starting point or build a manual team instead.","flow","Find starting point"],
      ["Set limits and permissions","Check permitted tools, model provider, call limit, reserved budget and deadline before planning. Planning itself may use model calls.","calls","Find model limits"],
      ["Review before execution","Plan objective previews a team and its requirements. Check the estimate, create the run, then approve it. A guided local-file example can help you get started.","preview","Find Plan objective"]
    ]
  },
  editor:{
    title:"Team editor",intro:"Review the tasks and dependencies before creating the run.",
    topics:[
      ["Build a team","Add a tool, choose its role and give it the instructions it needs. A task may receive results only from earlier compatible tasks.","addTool","Find task selector"],
      ["Check dependencies and estimates","Use the move controls or drag tasks into order. Check plan validates dependencies and shows requirements, permissions and reservations.","simulate","Find Check plan"],
      ["Reuse a plan","Save template keeps the plan and instructions for reuse, not uploaded file contents.","save","Find Save template"],
      ["Create and approve","Creating a run saves the plan. Review it and approve the version before it can execute. The explicit pre-authorization option is restricted to eligible local-file runs.","submit","Find run creation"]
    ]
  },
  detail:{
    title:"Run details",intro:"Inspect the actual plan, decisions, work in progress and available results.",
    topics:[
      ["Review the current version","Read the plan and controls. Approve only after checking the task instructions, exposed data and reservations. A changed plan needs fresh approval.","controls","Find run controls"],
      ["Follow agent orchestration","The dependency diagram links to task cards. Inspect task states, intermediate drafts and check results. A completed task is not proof that every claim is correct.","diagram","Find dependency graph"],
      ["Inspect results","Available deliverables appear after completion; download the files you want to retain. Verify their contents before using them.","delivery","Find deliverables"],
      ["Trace a problem","Filter the execution log to run or task events. Blocked work may need clarification or a revised plan. Read the reason before taking action.","eventFilter","Find execution log"]
    ]
  },
  queue:{
    title:"Review queue",intro:"Work that needs your decision appears here, separate from ongoing execution.",
    topics:[
      ["Review pending work","Open a run to inspect the version, estimate and external-step consent before approving it. Opening the queue does not start anything.","reviewList","Find pending decisions"],
      ["Resolve blockers","Open a blocked run to see its reason. Provide missing information or review a recovery proposal. Paused work can be resumed from its run details.","reviewList","Find work needing attention"],
      ["Check schedules","Upcoming scheduled runs reuse their source run's input snapshot. The server must be running for scheduled work to execute.","upcoming","Find scheduled runs"]
    ]
  },
  agentDirectory:{
    title:"Agent directory",intro:"Explore the tools Athena can assign to a team.",
    topics:[
      ["Find a tool","Search roles, tool names or supported output types. Each card describes a registered tool, its inputs and output.","toolSearch","Find tool search"],
      ["Inspect a tool","Open Inspect tool to review its capabilities and recorded performance, where records are available. This is not a guarantee of quality.","directoryGrid","Find available tools"],
      ["Design a team","Use Build a team to open the manual editor. Select tools and dependencies appropriate for your goal.","buildCustom","Find Build a team"]
    ]
  },
  tabDiscover:{
    title:"Library · Discover",intro:"Browse reusable teams and tools that are available in Athena.",
    topics:[
      ["Install a template","Install a marketplace template to save its team or tool configuration for reuse. Installation does not execute it.","marketplace","Find marketplace"],
      ["Start from a team","Choose a starter team to prefill a new objective. Edit the goal, inputs and run settings before reviewing the plan.","gallery","Find starter teams"],
      ["Find installed templates","Open the Saved items tab to view saved templates and preferences.","tabSaved","Find Saved items tab"]
    ]
  },
  tabSaved:{
    title:"Library · Saved items",intro:"Reuse previously saved plans and preferences without rebuilding them.",
    topics:[
      ["Reuse a template","Saved templates retain configuration and instructions, not the uploaded file data. Review settings and attach any needed files for the new run.","shelf","Find saved templates"],
      ["Save a preference","Enter a name and a reusable instruction. Preferences are inserted only when you choose to use them in an objective.","prefName","Find preference form"]
    ]
  },
  tabMemory:{
    title:"Library · Memory",intro:"Find and manage information you choose to retain across runs.",
    topics:[
      ["Search workspace memory","Search by meaning or keyword, or list all memories. Use relevant workspace memory in a new objective only when you choose to include it.","memoryQuery","Find memory search"],
      ["Add a note","Save information that future agents may need. Mark a note private to restrict use to runs where every model is local.","memoryTitle","Find Add a note"],
      ["Manage retained information","Review remembered results and remove notes that are no longer useful. Memory is separate from the original run and its files.","memoryList","Find stored memories"]
    ]
  },
  tabUsage:{
    title:"Library · Usage & rules",intro:"Understand model usage, recorded performance and workspace limits.",
    topics:[
      ["Review usage","Monthly usage shows recorded reservations and tokens. Reserved amounts are estimates, not provider invoices.","usage","Find monthly usage"],
      ["Understand performance","Model performance and tool scorecards reflect recorded results; a small sample is not enough to establish model quality.","performance","Find model performance"],
      ["Configure workspace rules","Where administrator access permits, constrain websites, tools, the monthly spending reservation and tokens. These rules are checked at planning, approval and execution.","rules","Find workspace rules"]
    ]
  },
  integrationsPage:{
    title:"Integrations",intro:"Connect external coding clients with revocable, scoped keys.",
    topics:[
      ["Create a scoped key","Choose only the permissions the client needs. A direct review or AI-selected plan uses the explicitly selected provider.","connectionName","Find connection form"],
      ["Connect a client","Copy the key once and follow the setup command from the repository. Do not paste the key into a model conversation.","connectionCreate","Find Create key"],
      ["Manage access","Revoke a key at any time. Previously approved runs are not cancelled automatically.","connectionList","Find active connections"]
    ]
  },
  profilePage:{
    title:"Profile settings",intro:"Manage your identity and the notifications associated with your account.",
    topics:[
      ["Account and security","Your profile shows verification and linked sign-in methods. Available actions depend on the account and deployment configuration.","profileEmail","Find account information"],
      ["Notifications","Email notifications, where enabled, cover completed runs and work needing attention. Browser notifications are separately controlled in the sidebar.","profileNotificationToggle","Find email notifications"],
      ["Account deletion","Deleting your account is permanent and requires explicit confirmation. Previously downloaded files and backups are not erased."]
    ]
  }
};

function studioGuideContext(view,tab){
  return studioGuides[view==="saved"?tab:view]||(view==="saved"?studioGuides.tabDiscover:studioGuides.commandCenter)
}

function studioGuideTarget(id){
  const target=id&&$(id);
  if(!target||target.closest("[hidden]")||target.disabled)return null;
  if(target.matches("div,section")&&!target.children.length&&!target.textContent.trim())return null;
  return target
}

function revealGuideTarget(id){
  const target=studioGuideTarget(id);
  if(!target)return;
  // Expand enclosing native disclosures without invoking any actual workspace action.
  for(let node=target.parentElement;node;node=node.parentElement)if(node.tagName==="DETAILS")node.open=true;
  $("studioGuide").close();
  // Native dialog focus restoration happens on close; move focus after it.
  requestAnimationFrame(()=>{
    if(!target.isConnected||target.closest("[hidden]"))return;
    const temporary=!target.matches("button,input,select,textarea,a[href],summary,[tabindex]");
    if(temporary){target.tabIndex=-1;target.addEventListener("blur",()=>target.removeAttribute("tabindex"),{once:true})}
    target.focus({preventScroll:true});
    target.scrollIntoView({block:"center",behavior:workspaceReduced.matches?"auto":"smooth"});
    target.classList.add("guide-target");
    setTimeout(()=>target.classList.remove("guide-target"),1600)
  })
}

function openStudioGuide(){
  const tab=$("libraryTabs").querySelector('[aria-selected="true"]')?.id;
  const guide=studioGuideContext(activeWorkspaceView,tab),dialog=$("studioGuide");
  $("studioGuideContext").textContent=guide.title;
  $("studioGuideIntro").textContent=guide.intro;
  const topics=guide.topics.map(([label,copy,id,action],i)=>{
    const item=el("details",null,"guide-topic"),summary=el("summary",label),body=el("div",null,"guide-topic-body");
    item.open=i===0;
    body.append(el("p",copy));
    if(studioGuideTarget(id)){
      const jump=el("button",action,"guide-jump");jump.type="button";jump.append(icon("arrow"));
      jump.onclick=()=>revealGuideTarget(id);body.append(jump)
    }
    item.append(summary,body);return item
  });
  $("studioGuideTopics").replaceChildren(...topics);
  $("studioGuideScroll").scrollTop=0;
  if(!dialog.open){dialog.showModal();$("help").setAttribute("aria-expanded","true")}
}

function initStudioGuide(){
  const dialog=$("studioGuide");
  $("help").onclick=openStudioGuide;
  $("studioGuideClose").onclick=()=>dialog.close();
  dialog.addEventListener("close",()=>$("help").setAttribute("aria-expanded","false"));
  // Clicking the shaded backdrop dismisses the guide; clicks inside never do.
  dialog.addEventListener("click",e=>{
    if(e.target!==dialog)return;
    const r=dialog.getBoundingClientRect();
    if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close()
  })
}
