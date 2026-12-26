"use strict";
const paths={
 link:"M10 13a5 5 0 0 0 7 .5l4-4a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7-.5l-4 4a5 5 0 0 0 7 7l2-2",
 dashboard:"M3 3h8v8H3zM14 3h7v5h-7zM14 11h7v10h-7zM3 14h8v7H3z",
 network:"M9 3h6v6H9zM3 15h6v6H3zM15 15h6v6h-6zM12 9v3M6 15v-3h12v3",
 search:"M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14M16 16l5 5",
 pulse:"M2 12h5l3-8 4 16 3-8h5",
 check:"m5 12 4 4L19 6",
 clock:"M12 2a10 10 0 1 1 0 20 10 10 0 0 1 0-20M12 6v6l4 2",
 database:"M4 6c0-2 3.6-3 8-3s8 1 8 3-3.6 3-8 3-8-1-8-3zM4 6v12c0 2 3.6 3 8 3s8-1 8-3V6M4 12c0 2 3.6 3 8 3s8-1 8-3",
 sun:"M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v3m0 14v3M2 12h3m14 0h3M5 5l2 2m10 10 2 2m0-14-2 2M7 17l-2 2",
 moon:"M20 15A9 9 0 0 1 9 4a9 9 0 1 0 11 11z",
 box:"M3 7l9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10",

 inbox:"M3 14l4-10h10l4 10v6H3zM3 14h5l2 3h4l2-3h5",
 exit:"M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5",
 plus:"M5 12h14M12 5v14",x:"m6 6 12 12M18 6 6 18",menu:"M3 6h18M3 12h18M3 18h18",
 library:"M4 4v16M9 4v16M14 5l5 15",panels:"M3 4h18v16H3zM9 4v16",
 users:"M3 20v-2q0-4 6-4t6 4v2M9 4a4 4 0 1 0 .01 8A4 4 0 0 0 9 4M16 5q6 3 0 6M18 15q4 1 3 5",
 bell:"M4 17h16l-2-4V9a6 6 0 0 0-12 0v4zM10 20q2 3 4 0",
 stop:"M5 5h14v14H5z",help:"M12 2a10 10 0 1 1-.01 0M9 9a3 3 0 1 1 5 2.3Q12 12 12 14M12 17v.1",
 mic:"M9 6a3 3 0 1 1 6 0v5a3 3 0 0 1-6 0zM5 11a7 7 0 0 0 14 0M12 18v4",
 clip:"m20 11-8 8a6 6 0 0 1-8-9l7-7a4 4 0 0 1 6 6l-7 7a2 2 0 0 1-3-3l7-7",
 bookmark:"M5 3h14v18l-7-5-7 5z",arrow:"M4 12h16m-7-7 7 7-7 7",play:"M6 4v16l13-8z",
 sliders:"M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zM13 15h4v4h-4z",
 settings:"M8.69 5.40Q8.87 5.29 9.03 4.87L9.69 3.07Q9.84 2.65 10.53 2.65L13.47 2.65Q14.16 2.65 14.31 3.07L14.97 4.87Q15.13 5.29 15.31 5.40L16.07 5.84Q16.24 5.94 16.69 5.86L18.58 5.53Q19.02 5.45 19.37 6.05L20.84 8.59Q21.18 9.19 20.89 9.54L19.66 11.01Q19.37 11.36 19.37 11.56L19.37 12.44Q19.37 12.64 19.66 12.99L20.89 14.46Q21.18 14.81 20.84 15.41L19.37 17.95Q19.02 18.55 18.58 18.47L16.69 18.14Q16.24 18.06 16.07 18.16L15.31 18.60Q15.13 18.71 14.97 19.13L14.31 20.93Q14.16 21.35 13.47 21.35L10.53 21.35Q9.84 21.35 9.69 20.93L9.03 19.13Q8.87 18.71 8.69 18.60L7.93 18.16Q7.76 18.06 7.31 18.14L5.42 18.47Q4.98 18.55 4.63 17.95L3.16 15.41Q2.82 14.81 3.11 14.46L4.34 12.99Q4.63 12.64 4.63 12.44L4.63 11.56Q4.63 11.36 4.34 11.01L3.11 9.54Q2.82 9.19 3.16 8.59L4.63 6.05Q4.98 5.45 5.42 5.53L7.31 5.86Q7.76 5.94 7.93 5.84zM12 8.7a3.3 3.3 0 1 0 0 6.6 3.3 3.3 0 0 0 0-6.6z",
 magic:"M10 5q1 7 8 8-7 1-8 8-1-7-8-8 7-1 8-8M18 2v6m-3-3h6",
 file:"M5 3h9l5 5v13H5zM14 3v6h5M9 13h6M9 17h5",up:"M5 19 19 5M7 5h12v12",
 research:"M3 17l6-7 4 4 8-9M14 5h7v7",data:"M4 20V9h4v11zm6 0V4h4v16zm6 0v-7h4v7z",
 notes:"M5 4h14v16H5zM9 2v4m6-4v4m-6 5h6m-6 4h4",python:"m7 6-6 6 6 6m10-12 6 6-6 6M14 4l-4 16"
};
function icon(name){
 const ns="http://www.w3.org/2000/svg",s=document.createElementNS(ns,"svg"),p=document.createElementNS(ns,"path");
 for(const [key,value] of Object.entries({class:"glyph",viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":1.8,"stroke-linecap":"round","stroke-linejoin":"round","aria-hidden":true}))s.setAttribute(key,value);
 p.setAttribute("d",paths[name]);s.append(p);return s
}
const starters=[
 ["research","Market research","Compare the latest public evidence about "],
 ["data","Sales report","Summarize sales by region"],
 ["notes","Meeting notes","List actions from these notes"],
 ["python","Python + tests","Implement a Python function to "],
 ["writing","Travel plan","Draft a travel itinerary for "]
];
function starter([flow,label,goal]){
 const b=button(label,()=>{
   start();clearSource();$("flow").value=flow;$("goal").value=goal;$("goal").focus()
 });
 const tile=el("span",null,"tile");tile.append(icon(flow==="writing"?"file":flow));b.prepend(tile);b.append(icon("up"));return b
}
function clearSource(){
 $("sourceLines").value="";$("evidenceOnly").checked=false;$("sourceOptions").open=false;
 source="";sourceName="";$("file").value="";$("extraction").hidden=true;upload=null;$("extractPreview").textContent="";$("flow").value="auto";$("unit").value="";$("guide").hidden=true;columns()
}
function syncForm(){
 $("count").textContent=$("goal").value.length.toLocaleString("en-US")+" / 4,000";
 $("attachment").hidden=!source;
 if(source)$("filename").replaceChildren(icon("file"),sourceName||"sales.csv");
 $("modelBadge").textContent=[$("provider").value,$("calls").value+" calls",$("seconds").value+"s"].join(" · ")
}
function sidebar(open){
 document.body.classList.toggle("nav-open",open);$("scrim").hidden=!open;
 $("menu").setAttribute("aria-expanded",String(open));document.querySelector("#workspace > main").inert=open;
 if(open)$("closeMenu").focus()
}
function initInterface(){
 document.querySelectorAll("[data-icon]").forEach(x=>x.prepend(icon(x.dataset.icon)));
 $("quick").replaceChildren(...starters.slice(0,4).map(starter));
 on("seeAll",library);on("removeFile",clearSource);
 $("menu").onclick=()=>sidebar(true);
 $("closeMenu").onclick=$("scrim").onclick=()=>{sidebar(false);$("menu").focus()};
 document.addEventListener("keydown",e=>{if(e.key==="Escape"&&document.body.classList.contains("nav-open"))$("closeMenu").click()});
 matchMedia("(max-width:970px)").onchange=()=>sidebar(false);
 $("goal").onkeydown=e=>{if(e.key==="Enter"&&(e.ctrlKey||e.metaKey)){e.preventDefault();$("preview").click()}};
 for(const id of ["goal","provider","calls","seconds"])$(id).addEventListener("input",syncForm);
 syncForm()
}
