"use strict";
const sessionChannel = typeof BroadcastChannel==="function" ? new BroadcastChannel("athena-account") : null;
if(sessionChannel)sessionChannel.onmessage=()=>location.reload();
function changeAccount(){
  sessionChannel?.postMessage("changed");
  location.reload()
}
function loginScreen(catalog){
  const team=catalog.team;
  let registering=false;
  function mode(create){
    registering=create;
    $("recover").hidden=team||create;
    $("loginTitle").textContent=team?"Join your team":create?"Create your account":"Welcome back";
    $("authSubmit").textContent=team?"Join workspace":create?"Create account":"Sign in";
    $("authSwitch").textContent=create?"Already registered? Sign in":"New to Athena? Create account";
    $("authSwitch").hidden=team;
    $("loginEmail").parentElement.hidden=team;
    $("loginEmail").disabled=team;
    $("passwordLabel").textContent=team?"Workspace token":"Password";
    $("loginPassword").autocomplete=create?"new-password":"current-password";
    $("loginPassword").placeholder=team?"Your private team token":"At least 12 characters";
    $("loginPassword").value="";
    $("importRow").hidden=!create||!catalog.previous;
    $("authError").hidden=true;
    $("loginNote").textContent=team?"Use the access token from your workspace administrator.":create?
      "Your account stays on this computer. Email is your username. No verification email will be sent.":
      "Sign in to your local workspace to access your runs and saved teams.";
  }
  $("authSwitch").onclick=()=>mode(!registering);
  $("loginForm").onsubmit=async event=>{
    event.preventDefault();
    const secret=$("loginPassword").value;
    $("authError").hidden=true;
    $("authSubmit").disabled=$("authSwitch").disabled=true;
    try{
      await call(team?"join":registering?"auth/register":"auth/login",team?{token:secret}:{
        email:$("loginEmail").value,password:secret,importPrevious:registering&&$("importRuns").checked});
      $("loginForm").reset();changeAccount()
    }catch(err){
      $("authError").textContent=err.message;$("authError").hidden=false;
      $("authSubmit").disabled=$("authSwitch").disabled=false;
    }
  };
  mode(false);$("gate").hidden=false
}
