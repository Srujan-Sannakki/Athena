"use strict";
const sessionChannel = typeof BroadcastChannel==="function" ? new BroadcastChannel("athena-account") : null;
if(sessionChannel)sessionChannel.onmessage=()=>location.reload();
function changeAccount(){
  sessionChannel?.postMessage("changed");
  location.reload()
}
function loginScreen(catalog, unavailable=false, initialCreate=false, onModeChange=null){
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
    alternate.parentElement.hidden=team||catalog.identity?.registrationAvailable===false;
    email.parentElement.hidden=team;
    email.disabled=team;
    $("passwordLabel").textContent=team?"Workspace token":"Password";
    password.autocomplete=team?"off":create?"new-password":"current-password";
    password.minLength=team?6:create?(catalog.identity?.registrationPasswordMin||6):1;
    password.placeholder=team?"Your private team token":"";
    // Existing passwords remain usable; show creation policy only on registration.
    $("passwordRules").textContent="Use "+password.minLength+" to "+password.maxLength+" characters.";
    $("passwordRules").hidden=team||!create;
    if(create&&!team)password.setAttribute("aria-describedby","passwordRules");else password.removeAttribute("aria-describedby");
    password.value="";
    $("importRow").hidden=!create||!catalog.previous;
    clearError();
    $("googleSignIn").hidden=team||!catalog.identity?.google;
    $("loginNote").textContent=team?"Use the access token from your workspace administrator.":create?
      (catalog.identity?.mail?"Create an account, then enter the verification code we send.":"Create a local account for your runs and teams."):
      "Sign in to continue to your runs and teams.";
  }
  alternate.onclick=()=>{if(onModeChange)onModeChange(!registering);else mode(!registering);$("loginTitle").setAttribute("tabindex","-1");$("loginTitle").focus()};
  $("googleSignIn").onclick=async()=>{
    try{const result=await call("auth/google",{});location.assign(result.url)}catch(err){showError(err.message)}
  };
  $("recover").onclick=()=>{
    $("emailRecovery").hidden=!catalog.identity?.mail;$("localRecovery").hidden=!!catalog.identity?.mail;
    $("recoveryEmail").value=email.value;$("recoveryMessage").textContent="";
    form.hidden=true;$("recoveryView").hidden=false;hidePassword();password.value="";clearError();$("recoveryTitle").focus();
  };
  $("emailRecovery").onsubmit=async event=>{
    event.preventDefault();const submit=event.currentTarget.querySelector("button");submit.disabled=true;
    try{await call("auth/reset_request",{email:$("recoveryEmail").value});$("recoveryMessage").textContent="If a verified account exists, a recovery link will be sent."}catch(err){$("recoveryMessage").textContent=err.message}finally{submit.disabled=false}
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
  mode(initialCreate);gate.classList.remove("auth-leaving");gate.hidden=false;
  if(unavailable){
    showError("Studio is unavailable. Start the server, then try again.");
    email.disabled=password.disabled=toggle.disabled=alternate.disabled=$("recover").disabled=true;
    submit.textContent="Retry connection";form.noValidate=true;
  }
  return mode;
}

function bindVerification(form, code, submit, resend, message, onVerified){
  let pending=false;
  function busy(value){pending=value;submit.disabled=resend.disabled=value}
  form.onsubmit=async event=>{
    event.preventDefault();if(pending)return;
    busy(true);message.textContent="";
    try{await call("auth/verify",{code:code.value.trim()});code.value="";onVerified()}
    catch(err){message.textContent=err.message;busy(false)}
  };
  resend.onclick=async()=>{
    if(pending)return;busy(true);
    try{await call("auth/verify_request",{});code.value="";message.textContent="Code sent. Enter the newest six-digit code.";code.focus()}
    catch(err){message.textContent=err.message}
    finally{busy(false)}
  };
}

function verificationScreen(catalog){
  $("gate").hidden=false;$("loginForm").hidden=true;$("verificationView").hidden=false;
  $("verificationEmail").textContent=catalog.email;
  bindVerification($("verificationForm"),$("verificationCode"),$("verificationSubmit"),$("verificationResend"),$("verificationMessage"),changeAccount);
  $("verificationResend").disabled=!catalog.identity.mail;
  $("verificationLogout").onclick=async()=>{
    try{await call("auth/logout",{});changeAccount()}catch(err){$("verificationMessage").textContent=err.message}
  };
  $("verificationDeleteAccount").onclick=()=>openDeleteAccount(catalog.identity);
  if(!catalog.identity.mail)$("verificationMessage").textContent="Email delivery is unavailable. Ask the administrator to restore it.";
}

function openDeleteAccount(identity){
  $("deleteAccountConfirmation").value="";
  $("deleteAccountPassword").value="";
  $("deleteAccountMessage").textContent="";
  $("deleteAccountGoogle").hidden=!(identity.google&&identity.googleLinked);
  $("deleteAccountDialog").showModal();
}

function redeemScreen(){
  // Legacy verification links no longer redeem. Existing pending accounts
  // can sign in and request the new six-digit code.
  if(location.hash.startsWith("#verify=")){
    history.replaceState(null,"",location.pathname+location.search);
    return false;
  }
  const match=location.hash.match(/^#(reset)=([A-Za-z0-9_-]{43})$/);
  if(!match)return false;
  const [,purpose,token]=match;
  history.replaceState(null,"",location.pathname+location.search);
  $("gate").hidden=false;$("loginForm").hidden=true;$("recoveryView").hidden=true;$("redeemView").hidden=false;
  $("resetFields").hidden=purpose!=="reset";
  $("resetPassword").required=$("resetConfirm").required=purpose==="reset";
  call("session").then(session=>{
    const min=session.identity?.registrationPasswordMin||6;
    $("resetPassword").minLength=$("resetConfirm").minLength=min;
  }).catch(()=>{});
  $("redeemTitle").textContent=purpose==="reset"?"Choose a new password":"Confirm your email";
  $("redeemSubmit").textContent=purpose==="reset"?"Reset password":"Verify email";
  $("redeemBack").onclick=()=>location.reload();
  $("redeemForm").onsubmit=async event=>{
    event.preventDefault();
    const password=$("resetPassword").value;
    if(purpose==="reset"&&password!==$("resetConfirm").value){$("redeemMessage").textContent="Passwords do not match.";return}
    $("redeemSubmit").disabled=true;
    try{
      await call("auth/"+purpose,{token,password});
      $("redeemMessage").textContent=purpose==="reset"?"Password reset. Sign in again.":"Email verified. Return to Studio.";
      $("resetFields").hidden=true;
    }catch(err){$("redeemMessage").textContent=err.message;$("redeemSubmit").disabled=false}
  };
  return true
}
