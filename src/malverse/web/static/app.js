"use strict";
// Interface do MalVerse 2.0 (MVP). JavaScript puro, sem dependências. Textos em i18n.js.
// Tudo que vem do binário (nomes, stdout, argumentos) entra na página como TEXTO (textContent),
// nunca como HTML.

const TOKEN = document.querySelector('meta[name="malverse-token"]').content;
const STATUS_LABEL = (st) => t("status." + st);
const STATUS_HELP = (st) => t("statusHelp." + st);
const PROV_LABEL = (p) => t("prov." + p);
const PROV_HELP = (p) => t("provHelp." + p);
const PROVENANCES = ["observado", "sugerido_simbolico", "assumido", "desconhecido"];
const ORIGIN_LABEL = (o) => t("origin." + o);
const PID_COLORS = ["#3b5bdb", "#e8590c", "#2b8a3e", "#ae3ec9", "#1098ad", "#c2255c"];
const MAX_ROWS = 2000;

const ui = {
  state: null,
  sampleId: null,
  sample: null,
  runLabel: null,
  run: null,
  tab: "trace",
  view: "runs", // "runs" | "model"
  model: null,
  modelOpts: { version: null, noise: false, real: false },
  filter: { text: "", errorsOnly: false, pid: "all" },
};

// ---------------- utilidades ----------------
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "style") node.setAttribute("style", v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

async function api(method, path, body, extraHeaders = {}) {
  const headers = { "X-Malverse-Token": TOKEN, "X-Malverse-Lang": LANG, ...extraHeaders };
  let payload = body;
  if (body && !(body instanceof Blob) && typeof body === "object") {
    payload = JSON.stringify(body);
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, { method, headers, body: payload });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

let toastTimer;
function toast(msg, bad = false) {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6000 : 3500);
}

const fail = (e) => toast(e.message || String(e), true);
const badge = (status) =>
  el("span", { class: `badge s-${status}`, title: STATUS_HELP(status) }, STATUS_LABEL(status));
const short = (h, n = 12) => (h || "").slice(0, n);
const fmtSize = (n) => (n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`);
const fmtDur = (s) => (s === null || s === undefined ? "—" : s < 1 ? `${Math.round(s * 1000)} ms` : `${s.toFixed(2)} s`);
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString(LANG === "pt" ? "pt-BR" : "en-US") : "—");

async function busy(button, label, fn) {
  const old = button.textContent;
  button.disabled = true;
  button.replaceChildren(el("span", { class: "spinner" }), " ", label);
  try {
    return await fn();
  } finally {
    button.disabled = false;
    button.textContent = old;
  }
}

// ---------------- navegação (sobrevive ao recarregar a página) ----------------
function setHash() {
  if (!ui.sampleId) return void (location.hash = "");
  const tail = ui.view === "model" ? "/model" : ui.runLabel ? "/" + ui.runLabel : "";
  location.hash = `#/s/${ui.sampleId}${tail}`;
}
function readHash() {
  const m = location.hash.match(/^#\/s\/([0-9a-f]{12}|sim-[a-z0-9_-]+)(?:\/(RUN-\d+|model|modelo))?$/);
  ui.sampleId = m ? m[1] : null;
  const isModel = m && (m[2] === "model" || m[2] === "modelo");
  ui.view = isModel ? "model" : "runs";
  ui.runLabel = m && m[2] && !isModel ? m[2] : ui.view === "model" ? ui.runLabel : null;
}

// ---------------- carregamento ----------------
async function refresh() {
  ui.state = await api("GET", "/api/state");
  document.getElementById("workspace").textContent = ui.state.workspace;
  document.getElementById("workspace").title = "workspace: " + ui.state.workspace;
  renderSidebar();
  if (ui.sampleId) {
    try {
      ui.sample = await api("GET", `/api/samples/${ui.sampleId}`);
    } catch {
      ui.sampleId = ui.runLabel = null;
      ui.sample = null;
    }
  }
  if (ui.sampleId && ui.runLabel) {
    try {
      ui.run = await api("GET", `/api/samples/${ui.sampleId}/runs/${ui.runLabel}`);
    } catch {
      ui.runLabel = null;
      ui.run = null;
    }
  } else {
    ui.run = null;
  }
  ui.model = null;
  if (ui.sampleId && ui.view === "model") {
    const o = ui.modelOpts;
    const q = new URLSearchParams();
    if (o.version !== null) q.set("version", o.version);
    if (o.noise) q.set("noise", "1");
    if (o.real) q.set("real", "1");
    ui.model = await api("GET", `/api/samples/${ui.sampleId}/model?${q}`);
  }
  renderMain();
}

async function showView(view) {
  ui.view = view;
  if (view === "model") ui.modelOpts.version = null;
  setHash();
  await refresh().catch(fail);
}

async function selectSample(id) {
  if (id !== ui.sampleId) ui.view = "runs";
  ui.sampleId = id;
  ui.runLabel = null;
  ui.modelOpts = { version: null, noise: false, real: false };
  ui.filter = { text: "", errorsOnly: false, pid: "all" };
  setHash();
  await refresh().catch(fail);
}

async function selectRun(label) {
  ui.view = "runs";
  ui.runLabel = label;
  ui.filter = { text: "", errorsOnly: false, pid: "all" };
  setHash();
  await refresh().catch(fail);
}

// ---------------- barra lateral ----------------
function renderSidebar() {
  const st = ui.state;

  const corpus = document.getElementById("corpus-list");
  corpus.replaceChildren(
    ...(st.corpus.length
      ? st.corpus.map((c) =>
          el(
            "li",
            {},
            el("div", { class: "grow" }, el("span", { class: "name" }, c.name), el("span", { class: "sub" }, short(c.sha256))),
            c.sample_id
              ? el("button", { class: "btn small ghost", onclick: () => selectSample(c.sample_id) }, t("side.open"))
              : el(
                  "button",
                  {
                    class: "btn small",
                    onclick: async (ev) => {
                      try {
                        const s = await busy(ev.currentTarget, "…", () =>
                          api("POST", `/api/corpus/${encodeURIComponent(c.name)}/submit`)
                        );
                        toast(t("toast.registered", c.name, s.id));
                        await selectSample(s.id);
                      } catch (e) {
                        fail(e);
                      }
                    },
                  },
                  t("side.register")
                )
          )
        )
      : [el("li", { class: "empty" }, t("side.notBuilt"))])
  );

  const list = document.getElementById("sample-list");
  list.replaceChildren(
    ...(st.samples.length
      ? st.samples.map((s) =>
          el(
            "li",
            { class: "clickable" + (s.id === ui.sampleId ? " active" : ""), onclick: () => selectSample(s.id) },
            el(
              "div",
              { class: "grow" },
              el("span", { class: "name" }, s.original_name),
              el("span", { class: "sub" }, `${s.id} · ${fmtSize(s.size)} · ${t("side.runs", s.runs)}`)
            ),
            s.last ? badge(s.last.status) : el("span", { class: s.allowed ? "pill ok" : "pill" }, s.allowed ? t("side.inCorpus") : t("side.outCorpus"))
          )
        )
      : [el("li", { class: "empty" }, t("side.noSamples"))])
  );

  const env = document.getElementById("env-list");
  env.replaceChildren(
    ...(st.env.length
      ? st.env.map((f) =>
          el(
            "li",
            {},
            el("div", { class: "grow" }, el("span", { class: "name mono" }, f.name), el("span", { class: "sub" }, fmtSize(f.size))),
            el("button", { class: "icon-btn", title: t("side.edit"), onclick: () => editEnv(f.name) }, "✎"),
            el("button", { class: "icon-btn", title: t("side.delete"), onclick: () => deleteEnv(f.name) }, "✕")
          )
        )
      : [el("li", { class: "empty" }, t("side.envEmpty"))])
  );

  const changes = document.getElementById("env-changes");
  changes.replaceChildren(
    ...st.env_changes.slice(0, 6).map((c) =>
      el(
        "li",
        { title: c.at },
        el("span", { class: "mono" }, c.name),
        el("span", { class: "sub" }, `${t("action." + c.action)} · ${ORIGIN_LABEL(c.origin)}${c.run_label ? " (" + c.run_label + ")" : ""}`)
      )
    )
  );
  changes.parentElement.hidden = !st.env_changes.length;
}

// ---------------- painel principal ----------------
function renderMain() {
  const main = document.getElementById("main");
  if (!ui.sample) {
    main.replaceChildren(renderWelcome());
    return;
  }
  if (ui.view === "model" && ui.model) {
    main.replaceChildren(renderSample(), renderModel());
    return;
  }
  main.replaceChildren(renderSample(), ui.run ? renderRun() : el("div", { class: "panel empty" }, t("main.pickRun")));
}

function renderWelcome() {
  const steps = [
    [t("welcome.s1"), t("welcome.d1")],
    [t("welcome.s2"), t("welcome.d2")],
    [t("welcome.s3"), t("welcome.d3")],
    [t("welcome.s4"), t("welcome.d4")],
  ];
  return el(
    "div",
    { class: "panel welcome" },
    el("h1", {}, t("welcome.title")),
    el("p", { class: "hint" }, t("welcome.intro")),
    el("div", { class: "flow" }, steps.map(([t, d]) => el("div", { class: "flow-step" }, el("b", {}, t), el("span", {}, d)))),
    el(
      "div",
      { class: "callout info" },
      t("welcome.try")
    )
  );
}

function renderSample() {
  const s = ui.sample;
  const timeout = el("input", { type: "number", min: "0.1", max: "600", step: "0.5", value: String(ui.state.timeout_s), title: t("sample.timeoutTitle") });
  const runBtn = el("button", { class: "btn" }, t("sample.run"));
  runBtn.addEventListener("click", async () => {
    try {
      const r = await busy(runBtn, t("sample.running"), () => api("POST", `/api/samples/${s.id}/runs`, { timeout: Number(timeout.value) }));
      toast(`${r.label}: ${STATUS_LABEL(r.status)}${r.exit_code !== null ? ` (exit ${r.exit_code})` : ""}`, r.status === "executor_error");
      await selectRun(r.label);
    } catch (e) {
      fail(e);
    }
  });

  const rows = s.runs.map((r) =>
    el(
      "tr",
      { class: "clickable" + (r.label === ui.runLabel ? " active" : ""), onclick: () => selectRun(r.label) },
      el("td", { class: "mono" }, r.label),
      el("td", {}, badge(r.status)),
      el("td", { class: "mono" }, r.exit_code ?? (r.term_signal || "—")),
      el("td", {}, fmtDur(r.duration_s)),
      el("td", {}, fmtDate(r.started_at)),
      el("td", {}, modelCell(r)),
      el("td", { class: "hint", style: "margin:0" }, r.diagnosis || r.error || "")
    )
  );

  return el(
    "section",
    { class: "panel" },
    el(
      "div",
      { class: "panel-head" },
      el(
        "div",
        {},
        el("div", { class: "panel-title" }, s.original_name, el("span", { class: s.allowed ? "pill ok" : "pill" }, s.simulated ? t("sample.simulated") : s.allowed ? t("sample.inCorpus") : t("side.outCorpus"))),
        el(
          "div",
          { class: "meta" },
          el("span", {}, "ID ", el("span", { class: "mono" }, s.id)),
          s.simulated ? null : el("span", { title: s.sha256 }, "SHA256 ", el("span", { class: "mono" }, short(s.sha256, 24) + "…")),
          el("span", {}, fmtSize(s.size)),
          el("span", {}, t("sample.registeredAt", fmtDate(s.created_at)))
        )
      ),
      s.simulated ? null : el("div", { class: "run-controls" }, el("label", { class: "hint", style: "margin:0" }, "timeout (s)"), timeout, runBtn)
    ),
    viewSwitch(),
    s.allowed || s.simulated
      ? null
      : el("div", { class: "callout info" }, t("sample.outCorpusNote")),
    s.runs.length
      ? el(
          "table",
          { style: "margin-top:12px" },
          el("thead", {}, el("tr", {}, t("sample.cols").split("|").map((h) => el("th", {}, h)))),
          el("tbody", {}, rows)
        )
      : el("p", { class: "empty" }, t("sample.noRuns"))
  );
}

function modelCell(r) {
  if (r.model_version === null || r.model_version === undefined) return "—";
  if (r.produced_version !== null && r.produced_version !== undefined)
    return el("span", { class: "mono", title: t("model.cellProduced") }, `v${r.model_version} → `, el("b", {}, `v${r.produced_version}`));
  if (r.status === "completed" && r.collected_at)
    return el("span", { class: "mono muted" }, `v${r.model_version} · ${t("model.noNewVersion")}`);
  return el("span", { class: "mono muted" }, `v${r.model_version}`);
}

function viewSwitch() {
  const v = ui.sample.model_version;
  return el(
    "div",
    { class: "seg" },
    el("button", { class: ui.view === "runs" ? "active" : "", onclick: () => showView("runs") }, t("view.runs")),
    el("button", { class: ui.view === "model" ? "active" : "", onclick: () => showView("model") }, t("view.model", v))
  );
}

const coverageLabel = (c) => t("coverage." + c);
const transitionLabel = (tr) => t("transition." + tr);

function renderLearning(stats) {
  const c = stats.counts;
  if (!c) return null;
  const counters = [
    [t("learn.new"), c.new], [t("learn.confirmed"), c.confirmed], [t("learn.changed"), c.changed],
    [t("learn.contradicted"), c.contradicted], [t("learn.unknown"), c.unknown],
    [t("learn.evidence"), `${c.evidence} / ${c.evidence_total}`],
  ];
  return el("div", {},
    el("h2", {}, t("learn.title", coverageLabel(stats.coverage))),
    el("div", { class: "tiles" }, counters.map(([k, v]) =>
      el("div", { class: "tile" }, el("div", { class: "k" }, k), el("div", { class: "v" }, v)))),
    stats.contradictions.map((x) => el("div", { class: "callout warn" },
      t("learn.contradiction", x.subject, x.attribute, x.before, x.after, x.before_id, x.after_id))),
  );
}

function renderCompare(run) {
  const candidates = ui.sample.runs.filter((r) =>
    r.label !== run.label && r.collected_at && ["completed", "timeout"].includes(r.status));
  if (!candidates.length || !ui.run.metrics.counts) return null;
  const select = el("select", { "aria-label": t("cmp.aria") },
    candidates.map((r) => el("option", { value: r.label }, r.label)));
  select.value = (candidates.find((r) => r.seq < run.seq) || candidates[0]).label;
  const result = el("div", { class: "comparison" });
  const button = el("button", { class: "btn small ghost" }, t("cmp.button"));
  select.addEventListener("change", () => result.replaceChildren());
  button.addEventListener("click", async () => {
    select.disabled = true;
    try {
      const path = `/api/samples/${run.sample_id}/compare/${select.value}/${run.label}`;
      const diff = await busy(button, t("cmp.busy"), () => api("GET", path));
      const env = diff.environment_changed === null ? t("cmp.undetermined") : diff.environment_changed ? t("cmp.different") : t("cmp.same");
      result.replaceChildren(
        el("p", { class: "callout info" }, t("cmp.summary", env, diff.common)),
        ...(diff.different_rules ? [el("p", { class: "callout warn" }, t("cmp.rules"))] : []),
        ...diff.runs.map((r) => el("div", {},
          el("b", {}, t("cmp.side", r.label, r.only.length, coverageLabel(r.coverage))),
          el("ul", {}, r.only.map((e) => el("li", {},
            el("code", {}, e.subject), " · ", e.kind,
            Object.keys(e.detail).length ? " · " + JSON.stringify(e.detail) : "",
            el("div", { class: "hint" }, e.lines.join(", "))))))),
      );
    } catch (e) { fail(e); }
    finally { select.disabled = false; }
  });
  return el("div", {}, el("div", { class: "filters" }, el("label", {}, t("cmp.with"), select), button), result);
}

function factHistory(f) {
  const body = el("div", { class: "history" });
  const details = el("details", {}, el("summary", {}, t("hist.summary")), body);
  details.addEventListener("toggle", async () => {
    if (!details.open || body.childElementCount) return;
    const version = ui.model.version;
    const raw = f._raw || {}; // em PT, subject/attribute chegam traduzidos; a consulta usa os originais
    const q = new URLSearchParams({ subject: raw.subject ?? f.subject, domain: f.domain, attribute: raw.attribute ?? f.attribute });
    try {
      const entries = await api("GET", `/api/samples/${f.sample_id}/history?${q}`);
      body.replaceChildren(...entries.filter((row) => row.version <= version).map((row) => el("div", {},
        el("b", {}, `v${row.version} · ${row.run_label || (row.env_origin ? ORIGIN_LABEL(row.env_origin) : t("model.chip.simulated"))} · #${row.id}`),
        el("div", {}, `${row.value ?? "?"} · ${PROV_LABEL(row.provenance)} · ${transitionLabel(row.transition)}`),
        row.lines.map((l) => el("pre", {}, `${l.trace_file}:${l.line_no}  ${l.raw_line}`)),
      )));
    } catch (e) { fail(e); }
  });
  return details;
}

function renderRun() {
  const { run, summary, lines, truncated } = ui.run;
  const errors = summary.errors;
  const tiles = [
    [t("run.exit"), run.exit_code ?? "—"],
    [t("run.signal"), run.term_signal || "—"],
    [t("run.duration"), fmtDur(run.duration_s)],
    [t("run.processes"), summary.pids.length],
    [t("run.syscalls"), summary.syscalls],
    [t("run.errors"), errors],
  ];

  const envPrefix = ui.state.env_dir + "/";
  const enoent = summary.enoent.length
    ? el(
        "ul",
        { class: "enoent" },
        summary.enoent.map((p) => {
          const inEnv = !ui.sample.simulated && p.startsWith(envPrefix) && !p.slice(envPrefix.length).includes("/");
          return el(
            "li",
            { class: inEnv ? "env" : "" },
            el("span", { class: "mono" }, p),
            !inEnv
              ? el("span", { class: "pill" }, ui.sample.simulated ? t("run.importedTrace") : t("run.outsideEnv"))
              : ui.state.env.some((f) => f.name === p.slice(envPrefix.length))
                ? el("span", { class: "pill ok", title: t("run.existsNowTitle") }, t("run.existsNow"))
                : el("button", { class: "btn small", onclick: () => openEnvDialog(p.slice(envPrefix.length), "") }, t("run.createInEnv"))
          );
        })
      )
    : el("p", { class: "empty" }, t("run.noEnoent"));

  const tabs = [
    ["trace", t("run.tabTrace"), lines.length],
    ["stdout", "stdout", null],
    ["stderr", "stderr", null],
    ["details", t("run.tabDetails"), null],
  ];
  const tabBar = el(
    "div",
    { class: "tabs" },
    tabs.map(([key, label, count]) =>
      el(
        "button",
        {
          class: "tab" + (ui.tab === key ? " active" : ""),
          onclick: () => {
            ui.tab = key;
            renderMain();
          },
        },
        label,
        count !== null ? el("span", { class: "count" }, String(count)) : null
      )
    )
  );

  let body;
  if (ui.tab === "trace") body = renderTrace(lines, summary.pids, truncated);
  else if (ui.tab === "stdout") body = el("pre", { class: "out" }, ui.run.stdout || t("run.empty"));
  else if (ui.tab === "stderr") body = el("pre", { class: "out" }, ui.run.stderr || t("run.empty"));
  else body = renderDetails(run);

  return el(
    "section",
    { class: "panel" },
    el("div", { class: "panel-title" }, run.label, badge(run.status)),
    el("p", { class: "hint", style: "margin:0" }, ui.sample.simulated ? t("run.importedHelp") : STATUS_HELP(run.status)),
    run.diagnosis ? el("div", { class: "callout diag" }, el("b", {}, t("run.diagnosis")), run.diagnosis) : null,
    run.model_version !== null && run.model_version !== undefined
      ? el(
          "div",
          { class: "model-line" },
          t("run.ranWith", run.model_version),
          ui.run.produced_version !== null
            ? el("span", {}, t("run.produced"), el("b", {}, `v${ui.run.produced_version}`), ". ")
            : ui.run.metrics.coverage === "complete"
              ? el("span", {}, t("run.noNews"))
              : el("span", {}, t("run.noConclusion")),
          el("button", { class: "btn small ghost", onclick: () => showView("model") }, t("run.openModel"))
        )
      : null,
    run.error ? el("div", { class: "callout " + (run.status === "refused" ? "warn" : "bad") }, run.error) : null,
    renderLearning(ui.run.metrics),
    renderCompare(run),
    el("div", { class: "tiles" }, tiles.map(([k, v]) => el("div", { class: "tile" }, el("div", { class: "k" }, k), el("div", { class: "v" }, String(v))))),
    el("h2", {}, t("run.enoentTitle")),
    el("p", { class: "hint" }, ui.sample.simulated ? t("run.enoentImported") : t("run.enoentHint")),
    enoent,
    tabBar,
    body
  );
}

function renderTrace(lines, pids, truncated) {
  const pidColor = Object.fromEntries(pids.map((p, i) => [p, PID_COLORS[i % PID_COLORS.length]]));
  const t0 = lines.length ? lines.find((l) => l.ts !== null)?.ts ?? 0 : 0;

  const search = el("input", { type: "search", placeholder: t("trace.search"), value: ui.filter.text });
  search.addEventListener("input", () => {
    ui.filter.text = search.value;
    draw();
  });
  const errOnly = el("input", { type: "checkbox", checked: ui.filter.errorsOnly });
  errOnly.addEventListener("change", () => {
    ui.filter.errorsOnly = errOnly.checked;
    draw();
  });
  const pidSel = el("select", {}, el("option", { value: "all" }, t("trace.allPids")), pids.map((p) => el("option", { value: String(p) }, `PID ${p}`)));
  pidSel.value = ui.filter.pid;
  pidSel.addEventListener("change", () => {
    ui.filter.pid = pidSel.value;
    draw();
  });

  const tbody = el("tbody");
  const info = el("span", { class: "hint", style: "margin:0" });

  function draw() {
    const q = ui.filter.text.trim().toLowerCase();
    const shown = lines.filter((l) => {
      if (ui.filter.errorsOnly && !l.errno) return false;
      if (ui.filter.pid !== "all" && String(l.pid) !== ui.filter.pid) return false;
      if (q && !`${l.name || ""} ${l.args_raw || ""} ${l.errno || ""} ${l.raw_line}`.toLowerCase().includes(q)) return false;
      return true;
    });
    tbody.replaceChildren(
      ...shown.slice(0, MAX_ROWS).map((l) => {
        const event = l.kind === "syscall" ? l.name : l.kind === "exit" ? t("trace.exited") : l.kind === "killed" ? t("trace.killed") : l.kind === "signal" ? l.name : t("trace.unparsed");
        return el(
          "tr",
          { class: `k-${l.kind}` + (l.errno ? " err" : ""), title: l.raw_line },
          el("td", {}, l.ts !== null ? `+${((l.ts - t0) * 1000).toFixed(2)} ms` : ""),
          el("td", {}, el("span", { class: "pid-chip", style: `color:${pidColor[l.pid] || "#333"};background:${(pidColor[l.pid] || "#333")}1a` }, String(l.pid))),
          el("td", {}, event),
          el("td", { class: "args" }, l.kind === "syscall" ? l.args_raw || "" : l.kind === "unparsed" ? l.raw_line : l.kind === "exit" ? t("trace.code", l.retval) : ""),
          el("td", {}, l.kind === "syscall" ? l.retval ?? "…" : ""),
          el("td", {}, l.errno ? el("span", { class: "errno", title: l.errno_desc || "" }, l.errno) : "")
        );
      })
    );
    info.textContent =
      t("trace.count", shown.length, lines.length) +
      (shown.length > MAX_ROWS ? t("trace.showing", MAX_ROWS) : "") +
      (truncated ? t("trace.truncated") : "");
  }
  draw();

  return el(
    "div",
    {},
    el("div", { class: "filters" }, search, el("label", {}, errOnly, t("trace.errorsOnly")), pidSel, info),
    el(
      "div",
      { class: "trace-wrap" },
      el(
        "table",
        { class: "trace" },
        el("thead", {}, el("tr", {}, t("trace.cols").split("|").map((h) => el("th", {}, h)))),
        tbody
      )
    )
  );
}

function renderDetails(run) {
  let argv = run.argv_json;
  try {
    argv = JSON.parse(run.argv_json).join(" ");
  } catch {}
  const rows = [
    [t("details.cmd"), argv],
    [t("details.cwd"), run.cwd],
    [t("details.env"), run.env_json],
    ["timeout", run.timeout_s !== null ? `${run.timeout_s} s` : "—"],
    [t("details.hash"), run.executed_sha256],
    [t("details.executor"), run.executor],
    [t("details.tool"), run.tool_version],
    ["strace", run.strace_version],
    ["kernel", run.kernel],
    [t("details.root"), run.root_pid],
    [t("details.start"), run.started_at],
    [t("details.end"), run.ended_at],
    [t("details.dir"), run.run_dir],
  ];
  return el(
    "div",
    {},
    el("p", { class: "hint" }, t("details.hint")),
    el("div", { class: "kv" }, rows.flatMap(([k, v]) => [el("div", { class: "k" }, k), el("div", { class: "v" }, v === null || v === undefined ? "—" : String(v))]))
  );
}

// ---------------- ambiente simulado ----------------
function openEnvDialog(name, content) {
  const dlg = document.getElementById("env-dialog");
  document.getElementById("env-name").value = name;
  document.getElementById("env-content").value = content;
  dlg.showModal();
}

async function editEnv(name) {
  try {
    const f = await api("GET", `/api/env/${encodeURIComponent(name)}`);
    openEnvDialog(f.name, f.content);
  } catch (e) {
    fail(e);
  }
}

async function deleteEnv(name) {
  try {
    await api("DELETE", `/api/env/${encodeURIComponent(name)}`);
    toast(t("toast.envDeleted", name));
    await refresh();
  } catch (e) {
    fail(e);
  }
}

document.getElementById("env-dialog").addEventListener("close", async (ev) => {
  if (ev.target.returnValue !== "save") return;
  const name = document.getElementById("env-name").value.trim();
  const content = document.getElementById("env-content").value;
  try {
    await api("PUT", `/api/env/${encodeURIComponent(name)}`, new Blob([content], { type: "text/plain" }));
    toast(t("toast.envSaved", name));
    await refresh();
  } catch (e) {
    fail(e);
  }
});
document.getElementById("btn-env-new").addEventListener("click", () => openEnvDialog("", ""));

// ---------------- corpus e upload ----------------
document.getElementById("btn-build").addEventListener("click", async (ev) => {
  try {
    const r = await busy(ev.currentTarget, t("toast.building"), () => api("POST", "/api/corpus/build"));
    toast(t("toast.built", Object.keys(r.built).length));
    await refresh();
  } catch (e) {
    fail(e);
  }
});

async function uploadFile(file) {
  if (!file) return;
  try {
    const s = await api("POST", "/api/samples", file, {
      "X-Filename": encodeURIComponent(file.name),
      "Content-Type": "application/octet-stream",
    });
    toast(t("toast.uploaded", file.name, s.id));
    await selectSample(s.id);
  } catch (e) {
    fail(e);
  }
}

const drop = document.getElementById("drop");
const fileInput = document.getElementById("file");
fileInput.addEventListener("change", () => {
  uploadFile(fileInput.files[0]);
  fileInput.value = "";
});
drop.addEventListener("dragover", (e) => {
  e.preventDefault();
  drop.classList.add("over");
});
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault();
  drop.classList.remove("over");
  uploadFile(e.dataTransfer.files[0]);
});

window.addEventListener("hashchange", () => {
  readHash();
  refresh().catch(fail);
});

document.getElementById("btn-lang").addEventListener("click", () => {
  setLang(LANG === "pt" ? "en" : "pt");
  refresh().catch(fail);
});

applyStatic();
readHash();
refresh().catch(fail);

// ---------------- modelo do ambiente ----------------
const factKey = (f) => JSON.stringify([f.domain, f.subject, f.attribute]);

function provBadge(f) {
  return el("span", { class: `prov p-${f.provenance}`, title: PROV_HELP(f.provenance) }, PROV_LABEL(f.provenance));
}

function factSource(f) {
  if (f.simulated && !f.run_label) return el("span", { class: "pill sim", title: t("model.simulatedTitle") }, t("model.simulated"));
  if (f.source_kind === "run" && f.run_label)
    return el(
      "button",
      {
        class: "link",
        title: t("model.linesTitle", f.trace_line_ids.length),
        onclick: () => selectRun(f.run_label),
      },
      `${f.run_label} · ${t("model.lines", f.trace_line_ids.length)}`
    );
  if (f.source_kind === "env_change")
    return el("span", { class: "sub" }, f.env_origin === "run" ? t("model.envDuringRun", f.run_label) : t("model.env", ORIGIN_LABEL(f.env_origin)));
  return "—";
}

function renderModel() {
  const m = ui.model;
  const added = new Set(m.diff.added.map(factKey));
  const changed = Object.fromEntries(m.diff.changed.map((c) => [factKey(c.after), c.before]));
  const vinfo = m.versions.find((v) => v.version === m.version) || m.versions[m.versions.length - 1];

  // linha do tempo das versões
  const timeline = el(
    "div",
    { class: "timeline" },
    m.versions.flatMap((v, i) => [
      i ? el("span", { class: "arrow" }, "→") : null,
      el(
        "button",
        {
          class: "vchip" + (v.version === m.version ? " active" : "") + ` c-${v.cause_kind}`,
          title: v.created_at ? fmtDate(v.created_at) : "",
          onclick: async () => {
            ui.modelOpts.version = v.version === m.latest ? null : v.version;
            await refresh().catch(fail);
          },
        },
        el("b", {}, `v${v.version}`),
        el("span", {}, v.cause_kind === "run" ? v.run_label || v.cause : t("model.chip." + v.cause_kind))
      ),
    ])
  );

  const noise = el("input", { type: "checkbox", checked: ui.modelOpts.noise });
  noise.addEventListener("change", async () => {
    ui.modelOpts.noise = noise.checked;
    await refresh().catch(fail);
  });
  const real = el("input", { type: "checkbox", checked: ui.modelOpts.real });
  real.addEventListener("change", async () => {
    ui.modelOpts.real = real.checked;
    await refresh().catch(fail);
  });
  let simBtn = null;
  if (m.simulated_available) {
    simBtn = el("button", { class: "btn small ghost", title: t("model.loadSimTitle") }, t("model.loadSim"));
    simBtn.addEventListener("click", async () => {
      try {
        const r = await busy(simBtn, t("model.loading"), () => api("POST", `/api/samples/${m.sample_id}/simulate`));
        toast(r.version === null ? t("model.simAlready") : t("model.simLoaded", r.version));
        ui.modelOpts.version = null;
        await refresh();
      } catch (e) {
        fail(e);
      }
    });
  }

  const legend = el(
    "div",
    { class: "legend" },
    PROVENANCES.map((p) => el("span", { title: PROV_HELP(p) }, el("span", { class: `prov p-${p}` }, PROV_LABEL(p)))),
    el("span", { class: "pill sim" }, t("model.simulated"))
  );

  // fatos agrupados por domínio
  const byDomain = {};
  for (const f of m.facts) (byDomain[f.domain] ||= []).push(f);
  const groups = Object.keys(m.domains)
    .filter((d) => byDomain[d])
    .map((d) =>
      el(
        "div",
        { class: "domain" },
        el("h3", {}, t("domain." + d), el("span", { class: "count" }, String(byDomain[d].length))),
        el(
          "table",
          { class: "facts" },
          el("tbody", {},
            byDomain[d].map((f) => {
              const k = factKey(f);
              const before = changed[k];
              return el(
                "tr",
                { class: (added.has(k) ? "is-new" : before ? "is-changed" : "") + (f.noise ? " is-noise" : "") },
                el("td", { class: "mark" }, added.has(k) ? el("span", { class: "new" }, t("model.new")) : before ? el("span", { class: "chg" }, t("model.changed")) : ""),
                el("td", { class: "mono subj" }, f.subject),
                el("td", { class: "attr" }, f.attribute),
                el(
                  "td",
                  { class: "val" },
                  f.value === null ? el("i", { class: "muted" }, t("model.unknown")) : f.value,
                  before ? el("div", { class: "before" }, t("model.before", before.value ?? t("model.unknown"), PROV_LABEL(before.provenance))) : null,
                  f.note ? el("div", { class: "note" }, f.note) : null,
                  f.noise ? el("div", { class: "note" }, t("model.noise")) : null,
                  factHistory(f)
                ),
                el("td", {}, f.simulated && f.source_kind === "run" ? el("span", { class: "pill sim" }, t("model.simTrace")) : provBadge(f)),
                el("td", { class: "src" }, factSource(f))
              );
            })
          )
        )
      )
    );

  const nNew = m.diff.added.length;
  const nChg = m.diff.changed.length;
  return el(
    "section",
    { class: "panel" },
    el(
      "div",
      { class: "panel-head" },
      el("div", {}, el("div", { class: "panel-title" }, t("model.title", m.version), m.version !== m.latest ? el("span", { class: "pill" }, t("model.latestIs", m.latest)) : null),
        el("p", { class: "hint", style: "margin:0" }, t("model.hint"))),
      el("div", { class: "run-controls" }, simBtn)
    ),
    timeline,
    el("div", { class: "callout info" }, el("b", {}, `v${vinfo.version}: `), vinfo.cause, m.version > 0 ? t("model.counts", nNew, nChg, m.version - 1) : ""),
    el("div", { class: "filters" }, el("label", {}, noise, t("model.showNoise")), el("label", {}, real, t("model.hideSim")), legend),
    m.facts.length ? groups : el("p", { class: "empty" }, m.version === 0 ? t("model.v0") : t("model.noMatch"))
  );
}
