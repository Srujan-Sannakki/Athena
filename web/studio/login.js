"use strict";
const sessionChannel = typeof BroadcastChannel==="function" ? new BroadcastChannel("athena-account") : null;
if(sessionChannel)sessionChannel.onmessage=()=>location.reload();
function changeAccount(){
  sessionChannel?.postMessage("changed");
  location.reload()
}
function loginScreen(catalog, unavailable=false){
  const team=catalog.team;
  const gate=$("gate"), form=$("loginForm"), email=$("loginEmail"), password=$("loginPassword");
  const submit=$("authSubmit"), toggle=$("togglePassword"), alternate=$("authSwitch");
  let registering=false, pending=false;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  const depth=matchMedia("(min-width: 800px) and (pointer: fine)");
  gate.onpointermove=event=>{
    if(reduced.matches||!depth.matches)return;
    const bounds=gate.getBoundingClientRect();
    const x=(event.clientX-bounds.left)/bounds.width*16-8;
    const y=(event.clientY-bounds.top)/bounds.height*16-8;
    const scale=Math.min(1,8/(Math.hypot(x,y)||1));
    gate.style.setProperty("--scene-x",(x*scale).toFixed(2)+"px");
    gate.style.setProperty("--scene-y",(y*scale).toFixed(2)+"px");
  };
  gate.onpointerleave=()=>{
    gate.style.setProperty("--scene-x","0px");gate.style.setProperty("--scene-y","0px")
  };
  function hidePassword(){
    password.type="password";
    toggle.setAttribute("aria-pressed","false");
    toggle.setAttribute("aria-label","Show password");
    toggle.title="Show password";
  }
  toggle.onclick=()=>{
    const showing=password.type==="password";
    password.type=showing?"text":"password";
    toggle.setAttribute("aria-pressed",String(showing));
    toggle.setAttribute("aria-label",showing?"Hide password":"Show password");
    toggle.title=showing?"Hide password":"Show password";
  };
  function clearError(){
    $("authError").hidden=true;
    for(const field of [email,password]){
      field.removeAttribute("aria-invalid");
      field.removeAttribute("aria-errormessage");
    }
  }
  function showError(message, fields=[]){
    $("authError").textContent=message;$("authError").hidden=false;
    for(const field of fields){
      field.setAttribute("aria-invalid","true");field.setAttribute("aria-errormessage","authError");
    }
  }
  function submitLabel(){return team?"Join workspace":registering?"Create account":"Sign in"}
  function setPending(active){
    pending=active;
    submit.disabled=alternate.disabled=toggle.disabled=$("recover").disabled=active;
    email.readOnly=password.readOnly=active;$("importRuns").disabled=active;
    submit.setAttribute("aria-busy",String(active));
    submit.textContent=active?(team?"Joining…":registering?"Creating account…":"Signing in…"):submitLabel();
  }
  function mode(create){
    registering=create;
    hidePassword();
    $("recover").hidden=team||create;
    $("loginTitle").textContent=team?"Join your team":create?"Create your account":"Welcome back";
    submit.textContent=submitLabel();
    $("authPrompt").textContent=create?"Already registered?":"New to Athena?";
    alternate.textContent=create?"Sign in":"Create account";
    alternate.parentElement.hidden=team;
    email.parentElement.hidden=team;
    email.disabled=team;
    $("passwordLabel").textContent=team?"Workspace token":"Password";
    password.autocomplete=team?"off":create?"new-password":"current-password";
    password.placeholder=team?"Your private team token":"";
    // Keep the existing minimum length; only show the rules on registration.
    $("passwordRules").textContent="Use "+password.minLength+" to "+password.maxLength+" characters.";
    $("passwordRules").hidden=team||!create;
    if(create&&!team)password.setAttribute("aria-describedby","passwordRules");else password.removeAttribute("aria-describedby");
    password.value="";
    $("importRow").hidden=!create||!catalog.previous;
    clearError();
    $("loginNote").textContent=team?"Use the access token from your workspace administrator.":create?
      "Create a local account for your runs and teams. No verification email will be sent.":
      "Sign in to continue to your runs and teams.";
  }
  alternate.onclick=()=>{mode(!registering);$("loginTitle").setAttribute("tabindex","-1");$("loginTitle").focus()};
  $("recover").onclick=()=>{
    form.hidden=true;$("recoveryView").hidden=false;hidePassword();password.value="";clearError();$("recoveryTitle").focus();
  };
  $("recoveryBack").onclick=()=>{
    $("recoveryView").hidden=true;form.hidden=false;$("recover").focus();
  };
  for(const field of [email,password])field.addEventListener("input",clearError);
  form.onsubmit=async event=>{
    event.preventDefault();
    if(pending)return;
    if(unavailable){location.reload();return}
    const secret=password.value;
    clearError();setPending(true);
    try{
      await call(team?"join":registering?"auth/register":"auth/login",team?{token:secret}:{
        email:email.value,password:secret,importPrevious:registering&&$("importRuns").checked});
      form.reset();
      // The session is already established; animate only the visual handoff.
      if(reduced.matches){changeAccount();return}
      gate.classList.add("auth-leaving");
      const leave=()=>changeAccount();
      setTimeout(leave,450);
    }catch(err){
      const message=err instanceof TypeError||err instanceof SyntaxError||/^(Request failed|Service unavailable|Internal Server Error|Bad Gateway|Gateway Timeout)$/i.test(err.message)?
        "Studio is unavailable. Check that the server is running and try again.":err.message;
      const fields=/incorrect email or password/i.test(message)?[email,password]:
        /valid email/i.test(message)?[email]:/use a password/i.test(message)?[password]:[];
      showError(message,fields);setPending(false);
    }
  };
  mode(false);gate.classList.remove("auth-leaving");gate.hidden=false;
  if(unavailable){
    showError("Studio is unavailable. Start the server, then try again.");
    email.disabled=password.disabled=toggle.disabled=alternate.disabled=$("recover").disabled=true;
    submit.textContent="Retry connection";form.noValidate=true;
  }
}
