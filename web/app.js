"use strict";

const element = (id) => document.getElementById(id);
const statuses = {
  awaiting_approval: "Awaiting approval",
  approved: "Queued",
  running: "Running",
  ready_to_retry: "Waiting for retry",
  verified: "Verified",
  needs_review: "Needs review",
};

let currentRun = null;
let busy = false;

async function request(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "The request failed.");
    error.status = response.status;
    throw error;
  }
  return data;
}

function post(path, body, headers = {}) {
  return request(path, {
    method: "POST",
    body,
    headers: { "X-Athena-Request": "1", ...headers },
  });
}

function setError(message = "") {
  element("error").textContent = message;
  element("error").hidden = !message;
}

function updateButtons() {
  const hasSelection = currentRun?.state === "awaiting_approval";
  for (const button of document.querySelectorAll("form button, #sample")) {
    button.disabled = busy;
  }
  element("revise").disabled = busy || !hasSelection
    || element("policy").value === currentRun.plans.at(-1).blank_policy;
  element("approve").disabled = busy || !hasSelection
    || element("policy").value !== currentRun.plans.at(-1).blank_policy;
}

async function doAction(action) {
  if (busy) return;
  busy = true;
  updateButtons();
  setError();
  try {
    await action();
  } catch (error) {
    setError(error.message);
  } finally {
    busy = false;
    updateButtons();
  }
}

function renderRun(run) {
  currentRun = run;
  element("empty").hidden = true;
  element("run").hidden = false;
  element("run-title").textContent = run.request?.kind === "goal" ? run.request.goal : run.input_name;
  const status = element("status");
  const research = run.request?.mode === "research";
  const dynamic = run.request?.kind === "goal";
  const market = run.outcome?.notes && run.outcome?.symbol;
  element("retry-goal").hidden = !dynamic || run.state !== "needs_review" || !element("mode").querySelector('option[value="goal"]');
  const plain = market || run.outcome?.text || run.outcome?.links;
  const stateLabel = plain ? "Completed" : research && run.state === "verified" ? (run.outcome?.omitted ? "Partial answer" : "Sources linked") : statuses[run.state] || run.state;
  if (status.textContent !== stateLabel) status.textContent = stateLabel;
  status.dataset.state = run.state;

  const notes = research || run.request?.mode === "document";
  const roles = dynamic ? run.request.nodes.map(n => n.tool) : research ? ["Collector", "Analyst", "Reviewer", "Citations"] : notes ? ["Reader", "Extractor", "Verifier"]
    : [...new Set((run.request?.graph || [{role: "Analyst"}]).map(task => task.role))];
  element("assignments").textContent = dynamic
    ? "1 planning call used · " + roles.filter(t => ["write","answer","review"].includes(t)).length + " Gemini calls on approval"
    : notes ? roles.join(" → ")
    : roles.length > 1 ? "Analyst → " + roles.slice(1).join(" + ") : roles[0];
  element("note-plan").hidden = !notes;
  element("csv-plan").hidden = notes;
  element("policy").parentElement.hidden = notes;
  element("revise").hidden = notes;
  element("note-plan").replaceChildren(...(dynamic ? run.request.tasks : research ? [run.request.goal, run.request.url, ...run.request.tasks].filter(Boolean) : run.request?.tasks || []).map((task) => {
    const step = document.createElement("li");
    step.textContent = task;
    return step;
  }));
  document.querySelectorAll("#csv-plan .extra-task").forEach((step) => step.remove());
  for (const task of (run.request?.graph || []).slice(1)) {
    const step = document.createElement("li");
    step.className = "extra-task";
    step.textContent = `${task.role} · ${task.description} (after totals)`;
    element("csv-plan").append(step);
  }
  const exchange = run.request?.review;
  element("exchange").hidden = !exchange;
  if (exchange) {
    const { draft, changed, assessment } = exchange;
    const tools = draft.tasks.map(t => t.tool.replaceAll("_", " ")).join(", ");
    element("draft").textContent = `Planner → Reviewer · Sum ${draft.amount} by ${draft.group_by} · ${tools}`;
    element("assessment").textContent = `Reviewer · ${changed ? "Revised" : "Agreed"} · ${assessment}`;
  }
  const plan = run.plans.at(-1);
  const group = run.request?.group_by ?? "region";
  const measure = run.request?.amount ?? "amount";
  element("calculation-step").textContent = `Sum “${measure}” by “${group}” and sort by “${group}”.`;
  element("group-heading").textContent = run.request?.group_by ?? "Region";
  element("version").textContent = `${dynamic ? "Goal" : research ? "Research" : notes ? "Document" : "Data Analysis"} · Version ${plan.version}`;
  element("policy-step").textContent = plan.blank_policy === "reject"
    ? "Send the run to review if any amount is blank."
    : "Exclude rows with blank amounts and report how many were excluded.";
  element("review-form").hidden = run.state !== "awaiting_approval";
  element("policy").value = plan.blank_policy;
  element("digest").textContent = run.input_sha256;
  element("attempts").textContent = run.attempts;
  const activity = run.outcome?.agent_log || [];
  element("agent-section").hidden = !activity.length;
  element("agent-log").replaceChildren(...activity.map(entry => {
    const item = document.createElement("li");
    const time = document.createElement("small");
    time.textContent = entry.started + " → " + entry.finished;
    time.style.overflowWrap = "anywhere";
    const route = entry.sources?.length ? entry.sources.join(" + ") + " → " : "";
    const attempt = entry.attempt ? " · Attempt " + entry.attempt : "";
    item.textContent = route + entry.role + attempt + " · " + entry.status + " · " + entry.message;
    item.append(document.createElement("br"), time);
    return item;
  }));

  const versions = run.plans.map((entry) => {
    const item = document.createElement("li");
    const policy = dynamic ? "Goal" : research ? "Research" : notes ? "Extract actions" : entry.blank_policy === "reject" ? "Send blanks to review" : "Exclude blanks";
    const approval = entry.approved_at ? ` · Approved ${entry.approved_at} UTC` : "";
    item.textContent = `Version ${entry.version} · ${policy}${approval}`;
    return item;
  });
  element("versions").replaceChildren(...versions);

  element("result-section").hidden = !run.outcome;
  element("totals").hidden = notes || run.state !== "verified";
  const body = element("totals").tBodies[0];
  body.replaceChildren();
  element("actions").hidden = !notes || !Array.isArray(run.outcome?.actions);
  element("actions").replaceChildren();
  const report = element("report");
  report.replaceChildren();
  if (market) {
    element("result-summary").textContent = market + " · " + run.outcome.warning;
    for (const note of run.outcome.notes) {
      const line = document.createElement("p");
      line.textContent = note;
      report.append(line);
    }
    const link = document.createElement("a");
    link.href = run.outcome.sources[0];
    link.textContent = "Yahoo Finance · Historical prices ↗";
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    report.append(link);
  } else if (plain) {
    element("result-summary").textContent = run.outcome.text ? "Generated text · No external sources used." : "Sources found";
    if (run.outcome.text) {
      const output = document.createElement("div");
      output.style.whiteSpace = "pre-wrap";
      output.textContent = run.outcome.text;
      report.append(output);
    }
    for (const url of run.outcome.links || []) {
      const link = document.createElement("a");
      link.href = link.textContent = url;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      report.append(link, document.createElement("br"));
    }
  } else if (research && run.state === "verified") {
    const {revision, language, truncated, sections} = run.outcome;
    if (run.outcome.sources) {
      const {sources, warning, omitted} = run.outcome;
      element("result-summary").textContent = [
        "Based on selected excerpts. Check the linked evidence.",
        warning, omitted ? omitted + " finding(s) omitted for invalid citations." : ""
      ].filter(Boolean).join(" ");
      const list = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "Sources read (" + sources.length + ")";
      list.append(summary);
      for (const url of sources) {
        const link = document.createElement("a");
        link.href = url;
        link.textContent = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        list.append(document.createElement("br"), link);
      }
      report.append(list);
    } else element("result-summary").textContent = `README analysis · ${language || "Language unspecified"} · ${revision.slice(0, 10)}. ${truncated ? "First 40,000 characters only. " : ""}Quotes matched. AI interpretations may be wrong. Source code was not audited.`;
    for (const section of sections) {
      const heading = document.createElement("h4");
      const text = document.createElement("p");
      const citation = document.createElement("a");
      heading.textContent = section.title;
      text.textContent = section.finding;
      citation.textContent = "“" + section.quote + "” ↗";
      citation.href = section.link;
      citation.target = "_blank";
      citation.rel = "noopener noreferrer";
      report.append(heading, text, citation);
    }
  } else if (notes && Array.isArray(run.outcome?.actions)) {
    element("result-summary").textContent = run.outcome.review_required ? "Source quotes matched. Inferred actions need review." : "Source quotations and line numbers checked for marked actions.";
    for (const item of run.outcome.actions) {
      const line = document.createElement("li");
      line.textContent = `Line ${item.line} · ${item.quote}${item.review ? " · Needs review (inferred)" : ""}`;
      element("actions").append(line);
    }
  } else if (run.state === "verified") {
    element("result-summary").textContent =
      `Totals and row counts verified. ${run.outcome.included} included · ${run.outcome.excluded} excluded.`;
    const labels = { highest: "Highest", lowest: "Lowest", grand_total: "Grand total" };
    for (const insight of run.outcome.insights || []) {
      const line = document.createElement("p");
      line.textContent = `${labels[insight.tool]} · ${insight.value}`;
      element("result-summary").append(line);
    }
    for (const { region, total } of run.outcome.totals) {
      const row = body.insertRow();
      row.insertCell().textContent = region;
      row.insertCell().textContent = total;
    }
  } else if (run.outcome) {
    element("result-summary").textContent = run.outcome.failures.join(" ");
  }
  updateButtons();
}

async function refreshHistory() {
  const runs = await request("/api/runs");
  element("history-empty").hidden = runs.length > 0;
  element("history").replaceChildren(...runs.map((run) => {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = run.input_name;
    button.setAttribute("aria-current", String(run.id === currentRun?.id));
    button.addEventListener("click", () => doAction(async () => {
      renderRun(await request(`/api/runs/${run.id}`));
      for (const link of element("history").querySelectorAll("button")) {
        link.setAttribute("aria-current", String(link === button));
      }
    }));
    item.append(button);
    return item;
  }));
  return runs;
}

async function createRun(path, body, headers) {
  renderRun(await post(path, body, headers));
  await refreshHistory();
  element("status").focus();
}

async function review(action) {
  const runId = currentRun.id;
  const data = { version: currentRun.current_version };
  if (action === "revise") data.blank_policy = element("policy").value;
  try {
    renderRun(await post(`/api/runs/${runId}/${action}`, JSON.stringify(data), { "Content-Type": "application/json" }));
    if (action === "approve") element("status").focus();
  } catch (error) {
    if (error.status === 409) {
      renderRun(await request(`/api/runs/${runId}`));
    }
    throw error;
  }
}

element("status").tabIndex = -1;
element("sample").addEventListener("click", () => doAction(() => createRun("/api/runs/sample")));
let uploadKey = crypto.randomUUID();
element("retry-goal").addEventListener("click", () => {
  element("mode").value = "goal";
  element("mode").dispatchEvent(new Event("change"));
  element("goal").value = currentRun.request.goal;
  element("repo").value = currentRun.request.url;
  element("allow-research").checked = false;
  uploadKey = crypto.randomUUID();
  element("goal").focus();
});
element("upload-form").addEventListener("input", () => {
  uploadKey = crypto.randomUUID();
});
element("upload-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const file = element("source").files[0];
  const goal = element("goal").value.trim();
  if (element("mode").value === "goal") {
    const body = JSON.stringify({goal, dynamic: true, url: element("repo").value, consent: element("allow-research").checked});
    doAction(async () => {
      await createRun("/api/research", body, {"Content-Type": "application/json", "Idempotency-Key": uploadKey});
      element("allow-research").checked = false;
      uploadKey = crypto.randomUUID();
    });
    return;
  }
  const headers = { "X-Athena-File": encodeURIComponent(file.name) };
  headers["X-Athena-Mode"] = element("mode").value;
  if (element("use-model").checked) {
    if (!goal) {
      setError("Enter a request for Gemini to plan.");
      return;
    }
    headers["X-Athena-Review"] = "consent";
    headers["X-Athena-Gemini"] = "consent";
  }
  if (goal) {
    headers["X-Athena-Goal"] = encodeURIComponent(goal);
    headers["Idempotency-Key"] = uploadKey;
  }
  doAction(async () => {
    await createRun("/api/runs", file, headers);
    element("use-model").checked = false;
    uploadKey = crypto.randomUUID();
  });
});
element("policy").addEventListener("change", updateButtons);
element("review-form").addEventListener("submit", (event) => {
  event.preventDefault();
  doAction(() => review("revise"));
});
element("approve").addEventListener("click", () => doAction(() => review("approve")));

doAction(async () => {
  const capabilities = await fetch("/api/capabilities");
  if (capabilities.ok) {
    const config = await capabilities.json();
    element("model-option").hidden = !config.gemini;
    if (config.modes) {
      element("monitor").hidden = false;
      refreshMonitor();
      const mode = element("mode");
      const options = Object.entries(config.modes).map(([value, label]) => new Option(label, value));
      mode.replaceChildren(...options);
      element("mode-picker").hidden = false;
      document.querySelector(".intake h2").textContent = "New run";
      document.querySelector("#empty h2").textContent = "Choose a file to start";
      function configureMode() {
        const research = mode.value === "goal";
        element("goal").required = research;
        document.querySelector('label[for="goal"]').textContent = research ? "What do you want to accomplish?" : "Request (optional)";
        element("research-fields").hidden = !research;
        element("file-fields").hidden = research;
        element("source").required = !research;
        element("repo").disabled = element("allow-research").disabled = !research;
        element("allow-research").required = research;
        element("sample").hidden = research;
        if (research) {
          element("goal").placeholder = "Describe your goal and preferred output";
          document.querySelector("#empty h2").textContent = "Start with a goal";
          document.querySelector("#empty p").textContent = "Review the tools, inputs and Gemini calls before approval. Select Auto for local file tasks.";
          return;
        }
        document.querySelector("#empty h2").textContent = "Choose a file to start";
        document.querySelector("#empty p").textContent = "Upload a file or use the sample to review a plan.";
        const notes = mode.value === "document" ||
          (mode.value === "auto" && element("source").files[0]?.name.toLowerCase().endsWith(".txt"));
        element("source").accept = { auto: ".csv,.txt", data: ".csv", document: ".txt" }[mode.value];
        element("goal").placeholder = notes ? "Extract action items" : "Sum revenue by city";
        element("model-option").hidden = notes || !config.gemini;
        if (notes) element("use-model").checked = false;
        document.querySelector(".intake .hint").textContent = notes
          ? "Use UTF-8 TXT notes. Mark tasks with Action: or TODO:; likely unmarked actions need review."
          : "CSV for totals or TXT for action candidates. Up to 5 MiB.";
        element("sample").hidden = notes;
      }
      mode.addEventListener("change", configureMode);
      element("source").addEventListener("change", configureMode);
      configureMode();
    }
  }
  const runs = await refreshHistory();
  if (runs.length) {
    renderRun(await request(`/api/runs/${runs[0].id}`));
    element("history").querySelector("button").setAttribute("aria-current", "true");
  }
});

let polling = false;
window.setInterval(async () => {
  if (busy || polling || !["approved", "running", "ready_to_retry"].includes(currentRun?.state)) {
    return;
  }
  polling = true;
  const selected = currentRun;
  try {
    const run = await request(`/api/runs/${selected.id}`);
    if (currentRun === selected && !busy) {
      renderRun(run);
      setError();
    }
  } catch (error) {
    if (currentRun === selected && !busy) setError(error.message);
  } finally {
    polling = false;
  }
}, 1000);

function showCalls(calls) {
  const counts = new Map();
  const agents = new Map();
  let cost = 0, measured = 0;
  const rows = calls.map(call => {
    counts.set(call.status, (counts.get(call.status) || 0) + 1);
    agents.set(call.agent, (agents.get(call.agent) || 0) + 1);
    if (call.input_tokens != null && call.output_tokens != null) {
      cost += (call.input_tokens * .25 + (call.output_tokens + (call.thinking_tokens ?? 0)) * 1.5) / 1e6;
      measured++;
    }
    const row = document.createElement("tr");
    if (call.run_id === currentRun?.id) row.className = "selected-call";
    const seconds = call.duration_ms == null ? null : (call.duration_ms / 1000).toFixed(2);
    const values = [new Date(call.started).toLocaleString(), call.run_id.slice(0, 8), call.agent,
      call.provider + " / " + call.model, call.status, call.http_status, seconds,
      call.input_tokens, call.output_tokens, call.thinking_tokens];
    for (const value of values) row.insertCell().textContent = value ?? "—";
    row.cells[4].dataset.result = call.status;
    return row;
  });
  element("calls").replaceChildren(...rows);
  element("pulse").textContent = calls.length
    ? ["running", "success", "failed", "unknown"].map(k => (counts.get(k) || 0) + " " + k).join(" · ")
    : "No calls recorded yet";
  element("metrics").replaceChildren(...Array.from(agents, ([agent, count]) => {
    const badge = document.createElement("span");
    badge.textContent = agent + " · " + count;
    return badge;
  }));
  element("usage-note").textContent = calls.length
    ? "Free-tier estimate $0.00 (assumed). " + (measured
      ? "Standard paid equivalent ≈ $" + cost.toFixed(6) + " for " + measured + " of " + calls.length + " calls with usage. Includes reported thinking tokens. No cache discounts."
      : "Waiting for token counts.") + " Highlighted rows belong to the selected run."
    : "Start a new Gemini workflow to see calls here. Earlier runs have no recorded metrics.";
}

async function refreshMonitor() {
  if (!document.hidden) {
    try {
      showCalls(await request("/api/monitor"));
    } catch {
      element("pulse").textContent = "Update unavailable · Data may be stale";
    }
  }
  window.setTimeout(refreshMonitor, element("monitor").open || busy || currentRun?.state === "running" ? 1200 : 6000);
}
