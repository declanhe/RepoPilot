/* CodeAtlas 前端逻辑 —— 无框架、无构建步骤 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

  const VIEW_META = {
    overview: { label: "项目概览" },
    ask: { label: "智能问答" },
    graph: { label: "架构分析" },
    path: { label: "学习路径" },
    impact: { label: "影响分析" },
  };
  const KIND_LABEL = { module: "模块", class: "类", function: "函数", method: "方法", doc: "文档" };
  const ROLE_LABEL = { background: "背景文档", entry: "入口", path: "调用链", prerequisite: "前置知识", target: "目标实现" };
  const NODE_COLORS = { function: "#2f6bff", method: "#0d9488", class: "#d97706", module: "#64748b" };

  const state = {
    projects: [],
    projectId: null,
    summary: null,
    view: "overview",
    llm: null,
    chat: [],
    activeRes: null,
    asking: false,
    graph: {
      kind: "module", focus: "", depth: 2, data: null, positions: new Map(), screen: [],
      view: { k: 1, x: 0, y: 0 }, selected: null, hover: null,
      dragging: null, panning: null, moved: false, seq: 0, cssW: 0, cssH: 0,
    },
    path: null,
    pathInput: null,
    pathTargetId: null,
    quickAsk: "",
    quickPath: "",
    quickImpact: null,
    impact: null,
    impactCands: [],
    impactSelected: null,
    suggestIndex: -1,
    codeCache: new Map(),
    symbolCache: new Map(),
  };

  let askEmptyHTML = "";
  let nodePlaceholderHTML = "";
  let evidencePlaceholderHTML = "";
  let pathPlaceholderHTML = "";
  let impactPlaceholderHTML = "";

  // ------------------------------------------------------------------ utils
  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function fmtNum(v, digits) {
    const n = Number(v);
    if (!isFinite(n)) return "—";
    return n.toFixed(digits == null ? 2 : digits);
  }

  function shortModel(name) {
    if (!name) return "";
    const s = String(name).replace(/\\/g, "/");
    const base = s.replace(/\/+$/, "").split("/").pop();
    return base || s;
  }

  function kindBadge(kind, label) {
    return `<span class="rp-kind rp-k-${esc(kind)}">${esc(label || KIND_LABEL[kind] || kind)}</span>`;
  }

  function encPath(id) {
    return String(id).split("/").map(encodeURIComponent).join("/");
  }

  function sleep(ms) { return new Promise((r) => setTimeout(r, ms)); }

  async function api(path, opts) {
    opts = opts || {};
    const init = { method: opts.method || "GET", headers: {} };
    if (opts.body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    const res = await fetch(path, init);
    let data = null;
    try { data = await res.json(); } catch (e) { /* ignore */ }
    if (!res.ok) {
      let detail = data && (data.detail || data.message);
      if (Array.isArray(detail)) detail = detail.map((d) => d.msg || JSON.stringify(d)).join("; ");
      if (detail && typeof detail === "object") detail = JSON.stringify(detail);
      throw new Error(detail || `请求失败（HTTP ${res.status}）`);
    }
    return data;
  }

  function toast(message, type) {
    type = type || "";
    const wrap = $("#toast-wrap");
    const el = document.createElement("div");
    el.className = "rp-toast " + type;
    const icon = type === "err" ? "alert-triangle" : type === "ok" ? "circle-check" : "info-circle";
    el.innerHTML = `<i class="ti ti-${icon}"></i><span>${esc(message)}</span>`;
    wrap.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      el.style.transition = "opacity .25s ease";
      setTimeout(() => el.remove(), 280);
    }, 4200);
  }

  function debounce(fn, ms) {
    let timer = null;
    return function () {
      const args = arguments;
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(null, args), ms);
    };
  }

  // ------------------------------------------------------------------ modals
  function openModal(id) {
    const m = $("#" + id);
    if (!m) return;
    m.hidden = false;
    document.body.style.overflow = "hidden";
  }
  function closeModal(id) {
    const m = $("#" + id);
    if (!m) return;
    m.hidden = true;
    if (!$$(".rp-modal").some((x) => !x.hidden)) document.body.style.overflow = "";
  }

  // ------------------------------------------------------------------ syntax highlight
  const PY_KEYWORDS = new Set(("def class return if elif else for while in not and or is None True False " +
    "import from as with try except finally raise yield lambda pass break continue async await " +
    "global nonlocal assert del self cls").split(" "));

  function highlightPyLines(source) {
    const lines = String(source == null ? "" : source).split("\n");
    let triple = null;
    return lines.map((line) => {
      let out = "";
      let i = 0;
      const push = (cls, text) => {
        out += cls ? `<span class="${cls}">${esc(text)}</span>` : esc(text);
      };
      if (triple) {
        const end = line.indexOf(triple);
        if (end === -1) return `<span class="tok-str">${esc(line)}</span>`;
        push("tok-str", line.slice(0, end + 3));
        i = end + 3;
        triple = null;
      }
      while (i < line.length) {
        const ch = line[i];
        const rest = line.slice(i);
        if (ch === "#") { push("tok-com", rest); break; }
        if (ch === '"' || ch === "'") {
          const td = ch + ch + ch;
          if (rest.startsWith(td)) {
            const end = rest.indexOf(td, 3);
            if (end === -1) { push("tok-str", rest); triple = td; i = line.length; break; }
            push("tok-str", rest.slice(0, end + 3));
            i += end + 3;
            continue;
          }
          let j = 1, closed = false;
          while (j < rest.length) {
            if (rest[j] === "\\") { j += 2; continue; }
            if (rest[j] === ch) { closed = true; break; }
            j++;
          }
          const endIdx = closed ? j + 1 : rest.length;
          push("tok-str", rest.slice(0, endIdx));
          i += endIdx;
          continue;
        }
        if (ch === "@" && /^\s*$/.test(line.slice(0, i))) {
          const m = rest.match(/^@[A-Za-z_][\w.]*/);
          if (m) { push("tok-dec", m[0]); i += m[0].length; continue; }
        }
        if (/[A-Za-z_]/.test(ch)) {
          const m = rest.match(/^[A-Za-z_][\w]*/);
          const w = m[0];
          if (PY_KEYWORDS.has(w)) push("tok-kw", w); else out += esc(w);
          i += w.length;
          continue;
        }
        if (/\d/.test(ch)) {
          const m = rest.match(/^\d[\d_]*(?:\.\d+)?/);
          push("tok-num", m[0]);
          i += m[0].length;
          continue;
        }
        out += esc(ch);
        i++;
      }
      return out;
    });
  }

  function highlightCode(source, lang) {
    if (lang === "python") return highlightPyLines(source).join("\n");
    return esc(source);
  }

  // ------------------------------------------------------------------ init
  async function init() {
    askEmptyHTML = $("#ask-empty") ? $("#ask-empty").outerHTML : "";
    nodePlaceholderHTML = $("#node-panel") ? $("#node-panel").innerHTML : "";
    evidencePlaceholderHTML = $("#evidence-panel") ? $("#evidence-panel").innerHTML : "";
    const pr = $("#path-result");
    pathPlaceholderHTML = pr ? pr.innerHTML : "";
    const ir = $("#impact-result");
    impactPlaceholderHTML = ir ? ir.innerHTML : "";

    bindEvents();
    initGraphCanvas();

    try {
      const health = await api("/api/health");
      state.llm = health.llm || { available: false };
      const chip = $("#llm-chip");
      chip.classList.add(state.llm.available ? "is-on" : "is-off");
      chip.title = state.llm.available ? `LLM 已连接：${state.llm.model}` : "LLM 未连接，将使用纯检索模式";
      const span = chip.querySelector("span:last-child");
      if (span) span.textContent = state.llm.available ? "LLM 已连接" : "纯检索模式";
    } catch (e) { /* ignore */ }

    try {
      await refreshProjects();
    } catch (e) {
      toast("无法加载项目列表：" + e.message, "err");
    }

    const hash = (location.hash || "#overview").replace("#", "");
    if (VIEW_META[hash] && state.projectId) setView(hash, false);
  }

  // ------------------------------------------------------------------ projects
  async function refreshProjects() {
    const data = await api("/api/projects");
    state.projects = data.projects || [];
    const sel = $("#project-select");
    sel.innerHTML = "";
    if (!state.projects.length) {
      sel.innerHTML = '<option value="">暂无项目</option>';
      sel.disabled = true;
      state.projectId = null;
      state.summary = null;
      document.body.classList.add("rp-no-project");
      const onb = $("#rp-onboarding");
      if (onb) onb.hidden = false;
      updateTopbar();
      return;
    }
    sel.disabled = false;
    document.body.classList.remove("rp-no-project");
    const onb = $("#rp-onboarding");
    if (onb) onb.hidden = true;
    state.projects.forEach((p) => {
      const o = document.createElement("option");
      o.value = p.id;
      o.textContent = p.name;
      sel.appendChild(o);
    });
    let saved = null;
    try { saved = localStorage.getItem("codeatlas.project"); } catch (e) { /* ignore */ }
    let pick = state.projectId;
    if (!pick || !state.projects.some((p) => p.id === pick)) {
      pick = (saved && state.projects.some((p) => p.id === saved)) ? saved : state.projects[0].id;
    }
    state.projectId = pick;
    sel.value = pick;
    await selectProject(pick);
  }

  async function selectProject(id) {
    state.projectId = id;
    try { localStorage.setItem("codeatlas.project", id); } catch (e) { /* ignore */ }
    const sel = $("#project-select");
    if (sel) sel.value = id;
    resetProjectState();
    try {
      const summary = await api(`/api/projects/${encodeURIComponent(id)}/summary`);
      state.summary = summary;
      renderOverview();
      renderArchitecture();
      renderAskSamples();
      renderPathSamples();
      renderImpactSamples();
      updateTopbar();
      if (state.view === "graph") loadGraph();
      maybeShowHelp();
    } catch (e) {
      toast("加载项目失败：" + e.message, "err");
    }
  }

  function maybeShowHelp() {
    try {
      if (localStorage.getItem("codeatlas.helpSeen") === "1") return;
      localStorage.setItem("codeatlas.helpSeen", "1");
    } catch (e) {
      return;
    }
    setTimeout(() => openModal("help-modal"), 500);
  }

  function resetProjectState() {
    state.chat = [];
    state.activeRes = null;
    state.asking = false;
    state.path = null;
    state.pathTargetId = null;
    state.impact = null;
    state.impactCands = [];
    state.impactSelected = null;
    state.codeCache = new Map();
    state.symbolCache = new Map();

    const thread = $("#ask-thread");
    if (thread) thread.innerHTML = askEmptyHTML;
    const ev = $("#evidence-panel");
    if (ev) ev.innerHTML = evidencePlaceholderHTML;
    const pr = $("#path-result");
    if (pr) pr.innerHTML = pathPlaceholderHTML;
    const ir = $("#impact-result");
    if (ir) ir.innerHTML = impactPlaceholderHTML;
    const arch = $("#arch-overview");
    if (arch) arch.innerHTML = "";
    const impIn = $("#impact-symbol");
    if (impIn) impIn.value = "";
    hideSuggest();
    const impSamples = $("#impact-samples");
    if (impSamples) impSamples.innerHTML = "";
    const pt = $("#path-target");
    if (pt) pt.value = "";
    const pg = $("#path-goal");
    if (pg) pg.value = "";

    const g = state.graph;
    g.data = null; g.positions = new Map(); g.screen = []; g.selected = null; g.hover = null;
    g.dragging = null; g.panning = null;
    g.focus = "";
    const gf = $("#graph-focus");
    if (gf) gf.value = "";
    const np = $("#node-panel");
    if (np) np.innerHTML = nodePlaceholderHTML;
    const ge = $("#graph-empty");
    if (ge) ge.hidden = true;
    const gm = $("#graph-meta");
    if (gm) gm.textContent = "—";
    const legend = $("#graph-legend");
    if (legend) legend.innerHTML = "";
  }

  function updateTopbar() {
    const meta = VIEW_META[state.view] || VIEW_META.overview;
    const p = state.summary && state.summary.project;
    $("#top-crumb").textContent = p ? `工作台 / ${meta.label}` : "工作台 / 开始使用";
    $("#top-title").textContent = p ? p.name : "CodeAtlas";
    const st = state.summary && state.summary.stats;
    $("#top-project-chip").innerHTML = st
      ? `<i class="ti ti-database"></i><span>${st.chunks} 分块 · ${st.symbols} 符号</span>`
      : '<i class="ti ti-database"></i><span>—</span>';
    document.title = p ? `${p.name} · ${meta.label} · CodeAtlas` : "CodeAtlas · 开源项目智能导览";
  }

  // ------------------------------------------------------------------ events
  function bindEvents() {
    // navigation
    $$(".rp-nav-item").forEach((a) => {
      a.addEventListener("click", (e) => {
        e.preventDefault();
        setView(a.dataset.view);
        closeSidebar();
      });
    });
    document.addEventListener("click", (e) => {
      const go = e.target.closest("[data-goto]");
      if (go) {
        e.preventDefault();
        setView(go.dataset.goto);
        return;
      }
    });
    window.addEventListener("hashchange", () => {
      const h = (location.hash || "#overview").replace("#", "");
      if (VIEW_META[h] && h !== state.view) setView(h, false);
    });

    // sidebar on mobile
    $("#menu-btn").addEventListener("click", () => {
      $("#rp-sidebar").classList.toggle("open");
      $("#sidebar-backdrop").classList.toggle("show");
    });
    $("#sidebar-backdrop").addEventListener("click", closeSidebar);

    // project selector
    $("#project-select").addEventListener("change", (e) => {
      if (e.target.value) selectProject(e.target.value);
    });

    // modal close
    document.addEventListener("click", (e) => {
      const c = e.target.closest("[data-close]");
      if (c) closeModal(c.dataset.close);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        $$(".rp-modal").forEach((m) => { if (!m.hidden) closeModal(m.id); });
        hideSuggest();
      }
    });

    // global delegated clicks
    document.addEventListener("click", handleDelegatedClick);

    // ingest modal
    $("#open-ingest").addEventListener("click", () => openModal("ingest-modal"));
    $("#ingest-submit").addEventListener("click", submitIngest);
    $("#onboarding-import").addEventListener("click", () => openModal("ingest-modal"));
    $("#onboarding-demo").addEventListener("click", loadDemoProject);
    $("#open-help").addEventListener("click", () => openModal("help-modal"));
    $("#quick-ask").addEventListener("click", () => runQuick("ask"));
    $("#quick-path").addEventListener("click", () => runQuick("path"));
    $("#quick-impact").addEventListener("click", () => runQuick("impact"));

    // ask
    $("#ask-send").addEventListener("click", () => sendAsk());
    $("#ask-clear").addEventListener("click", clearChat);
    const input = $("#ask-input");
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendAsk();
      }
    });
    input.addEventListener("input", () => autoGrow(input));

    // path
    $("#path-go").addEventListener("click", runPath);
    $("#path-goal").addEventListener("keydown", (e) => { if (e.key === "Enter") runPath(); });
    $("#path-target").addEventListener("keydown", (e) => { if (e.key === "Enter") runPath(); });
    state.pathInput = setupSymbolInput($("#path-target"), $("#symbol-datalist"), {
      includeModules: true,
      onSelect: (cand) => { state.pathTargetId = cand ? cand.symbol_id : null; },
    });
    setupSymbolInput($("#graph-focus"), $("#graph-focus-list"), { includeModules: true });

    // impact
    const impactInput = $("#impact-symbol");
    const doSearch = debounce(async () => {
      const q = impactInput.value.trim();
      if (!q) { hideSuggest(); return; }
      if (!state.projectId) return;
      try {
        const cands = await searchSymbols(q, 8, true);
        state.impactCands = cands;
        state.suggestIndex = -1;
        renderSuggest(cands);
      } catch (e) { /* ignore */ }
    }, 180);
    impactInput.addEventListener("input", () => {
      state.impactSelected = null;
      state.suggestIndex = -1;
      doSearch();
    });
    impactInput.addEventListener("focus", () => {
      if (impactInput.value.trim() && state.impactCands.length) renderSuggest(state.impactCands);
    });
    impactInput.addEventListener("keydown", (e) => {
      const box = $("#impact-suggest");
      const visible = !box.hidden;
      if (e.key === "ArrowDown" && visible) {
        e.preventDefault();
        state.suggestIndex = Math.min(state.impactCands.length - 1, state.suggestIndex + 1);
        highlightSuggest();
      } else if (e.key === "ArrowUp" && visible) {
        e.preventDefault();
        state.suggestIndex = Math.max(0, state.suggestIndex - 1);
        highlightSuggest();
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (visible && state.suggestIndex >= 0 && state.impactCands[state.suggestIndex]) {
          chooseImpactCandidate(state.impactCands[state.suggestIndex]);
        } else {
          submitImpact();
        }
      }
    });
    document.addEventListener("click", (e) => {
      if (!e.target.closest(".rp-search-wrap")) hideSuggest();
    });
    $("#impact-go").addEventListener("click", submitImpact);
  }

  function closeSidebar() {
    $("#rp-sidebar").classList.remove("open");
    $("#sidebar-backdrop").classList.remove("show");
  }

  function setView(view, updateHash) {
    if (!VIEW_META[view]) return;
    if (!state.projectId || !state.summary) {
      toast("请先加载示例项目或导入一个仓库", "err");
      return;
    }
    state.view = view;
    $$(".rp-view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
    $$(".rp-nav-item").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
    if (updateHash !== false) {
      try { history.replaceState(null, "", "#" + view); } catch (e) { /* ignore */ }
    }
    updateTopbar();
    if (view === "graph" && state.summary) {
      if (!state.graph.data) loadGraph();
      else { resizeCanvas(); drawGraph(); }
    }
    if (view === "ask") setTimeout(() => { const el = $("#ask-input"); if (el) el.focus(); }, 60);
  }

  // ------------------------------------------------------------------ delegated clicks
  function handleDelegatedClick(e) {
    const q = e.target.closest("[data-question]");
    if (q) {
      setView("ask");
      $("#ask-input").value = q.dataset.question;
      autoGrow($("#ask-input"));
      sendAsk();
      return;
    }
    const pg = e.target.closest("[data-path-goal]");
    if (pg) {
      setView("path");
      $("#path-goal").value = pg.dataset.pathGoal;
      runPath();
      return;
    }
    const answerPath = e.target.closest("[data-answer-path]");
    if (answerPath) {
      setView("path");
      $("#path-goal").value = answerPath.dataset.answerPath;
      $("#path-target").value = "";
      state.pathTargetId = null;
      runPath();
      return;
    }
    const impactSample = e.target.closest("[data-impact-sample]");
    if (impactSample) {
      const title = impactSample.dataset.impactTitle;
      $("#impact-symbol").value = title;
      state.impactSelected = { symbol_id: impactSample.dataset.impactSample, title: title };
      hideSuggest();
      runImpact(impactSample.dataset.impactSample);
      return;
    }
    const sug = e.target.closest(".rp-suggest-item");
    if (sug) {
      const cand = state.impactCands[Number(sug.dataset.index)];
      if (cand) chooseImpactCandidate(cand);
      return;
    }
    const cite = e.target.closest(".rp-cite-btn");
    if (cite) {
      const res = state.activeRes;
      if (!res) return;
      const cit = (res.citations || []).find((c) => c.number === Number(cite.dataset.cite));
      if (cit) openChunk(cit.chunk_id, cit.start_line, cit.end_line);
      return;
    }
    const focusMod = e.target.closest("[data-focus-module]");
    if (focusMod) {
      state.graph.kind = "module";
      state.graph.focus = focusMod.dataset.focusModule;
      state.graph.depth = 2;
      $("#graph-focus").value = focusMod.dataset.focusModule;
      $$("#graph-kind button").forEach((b) => b.classList.toggle("active", b.dataset.kind === "module"));
      setView("graph");
      loadGraph();
      return;
    }
    const chunkEl = e.target.closest("[data-open-chunk]");
    if (chunkEl) {
      openChunk(
        chunkEl.dataset.openChunk,
        Number(chunkEl.dataset.hlStart) || null,
        Number(chunkEl.dataset.hlEnd) || null
      );
      return;
    }
  }

  // ------------------------------------------------------------------ overview
  function renderOverview() {
    const s = state.summary;
    if (!s) return;
    const p = s.project;
    const st = s.stats || {};
    $("#ov-name").textContent = p.name;
    $("#ov-sub").textContent =
      `来源 ${p.source || "—"} · 索引于 ${p.created_at || "—"} · 嵌入模型 ${shortModel(p.embed_model) || "未计算"}`;

    const stats = [
      { icon: "file-code", tint: "blue", value: st.files_py, label: "Python 文件", hint: `另有 ${st.files_doc || 0} 个文档文件` },
      { icon: "binary-tree", tint: "teal", value: st.symbols, label: "代码符号", hint: `${st.functions} 函数 · ${st.methods} 方法 · ${st.classes} 类` },
      { icon: "git-fork", tint: "violet", value: st.call_edges, label: "调用边", hint: "已解析的内部调用关系" },
      { icon: "topology-star-3", tint: "amber", value: st.module_edges, label: "模块依赖边", hint: `${st.modules} 个模块` },
      { icon: "target", tint: "slate", value: st.entry_points, label: "程序入口", hint: "主函数 / CLI / 公共 API" },
    ];
    $("#ov-stats").innerHTML = stats.map((x) => (
      `<div class="rp-stat">
        <div class="rp-stat-icon rp-tint-${x.tint}"><i class="ti ti-${x.icon}"></i></div>
        <div>
          <div class="rp-stat-value">${x.value == null ? 0 : x.value}</div>
          <div class="rp-stat-label">${x.label}</div>
          <div class="rp-stat-hint">${esc(x.hint)}</div>
        </div>
      </div>`
    )).join("");

    const entries = s.entry_points || [];
    $("#ov-entry-count").textContent = `共 ${entries.length} 个`;
    $("#ov-entry-body").innerHTML = entries.length
      ? entries.map((e) => (
        `<tr class="rp-row-click" data-open-chunk="${esc(e.symbol_id)}" data-hl-start="${e.start_line}" data-hl-end="${e.end_line}">
          <td><span class="rp-sym">${esc(e.title)}</span></td>
          <td><span class="rp-muted-txt">${esc(e.reason)}</span></td>
          <td><span class="rp-path">${esc(e.file)}:${e.start_line}</span></td>
        </tr>`
      )).join("")
      : '<tr><td colspan="3" class="rp-empty-row">未识别到显式入口</td></tr>';

    const mods = s.core_modules || [];
    $("#ov-modules-body").innerHTML = mods.length
      ? mods.map((m) => (
        `<tr class="rp-row-click" data-focus-module="${esc(m.module)}">
          <td><span class="rp-sym" title="${esc(m.module)}">${esc(m.module)}</span></td>
          <td class="num">${m.fan_in}</td>
          <td class="num">${m.fan_out}</td>
          <td class="num">${m.symbol_count}</td>
        </tr>`
      )).join("")
      : '<tr><td colspan="4" class="rp-empty-row">暂无模块数据</td></tr>';

    const tops = s.top_symbols || [];
    $("#ov-symbols-body").innerHTML = tops.length
      ? tops.map((x) => (
        `<tr class="rp-row-click" data-open-chunk="${esc(x.symbol_id)}" data-hl-start="${x.start_line}" data-hl-end="${x.end_line}">
          <td><span class="rp-sym">${esc(x.title)}</span></td>
          <td>${kindBadge(x.kind)}</td>
          <td class="num">${x.fan_in}</td>
          <td class="num">${x.fan_out}</td>
          <td><span class="rp-path">${esc(x.file)}:${x.start_line}</span></td>
        </tr>`
      )).join("")
      : '<tr><td colspan="5" class="rp-empty-row">暂无调用数据</td></tr>';

    const cyc = (s.cycles && s.cycles.modules) || [];
    const callCyc = (s.cycles && s.cycles.calls) || [];
    const parseErrors = s.parse_errors || [];
    $("#ov-health").innerHTML = `
      <div class="rp-health-row"><span>向量模型</span><span class="rp-health-val">${esc(shortModel(s.embed_model) || "未计算")}</span></div>
      <div class="rp-health-row"><span>解析错误</span><span>${parseErrors.length ? `<span class="rp-pill rp-pill-warn">${parseErrors.length} 个文件</span>` : "无"}</span></div>
      <div class="rp-health-row"><span>循环依赖模块组</span><span>${cyc.length ? `${cyc.length} 组` : "无"}</span></div>
      ${cyc.length ? `<div class="rp-cycle-list">${cyc.slice(0, 3).map((c) => (
        `<span class="rp-pill rp-pill-warn" title="${esc(c.join(", "))}">${esc(c.map((x) => x.split(".").slice(-2).join(".")).join(" ↔ "))}</span>`
      )).join("")}</div>` : ""}
      <div class="rp-health-row"><span>调用环</span><span>${callCyc.length ? `${callCyc.length} 组` : "无"}</span></div>
      ${callCyc.length ? `<div class="rp-cycle-list">${callCyc.slice(0, 2).map((c) => (
        `<span class="rp-pill" title="${esc((c.symbols || []).join(", "))}">${c.size} 个符号</span>`
      )).join("")}</div>` : ""}
      ${s.embed_error
        ? `<div class="rp-health-note rp-warn">向量索引不可用：${esc(s.embed_error)}</div>`
        : `<div class="rp-health-note">检索链路：BM25 关键词 + 向量语义 → RRF 融合 → GraphRerank 图感知重排。未计算向量时自动退化为关键词检索。</div>`}
    `;

    // 快捷开始：为小白自动准备好三个可一键运行的示例
    const sq = (s.sample_questions && s.sample_questions[0])
      || (entries[0] ? `${entries[0].title} 的作用是什么？` : "这个项目的整体结构是怎样的？");
    state.quickAsk = sq;
    const pathSample = pathSamplesFor(s)[0];
    state.quickPath = pathSample;
    const impactTarget = (tops.find((x) => x.kind === "method") || tops[0] || entries[0] || null);
    state.quickImpact = impactTarget || null;
    const qa = $("#quick-ask-desc"), qp = $("#quick-path-desc"), qi = $("#quick-impact-desc");
    if (qa) qa.textContent = `“${sq}”`;
    if (qp) qp.textContent = `“${pathSample}”`;
    if (qi) qi.textContent = impactTarget
      ? `${impactTarget.title} · ${impactTarget.file.split("/").slice(-1)[0]}:${impactTarget.start_line}`
      : "先导入一个项目";
  }

  function runQuick(kind) {
    if (!state.projectId || !state.summary) return;
    if (kind === "ask") {
      setView("ask");
      const q = state.quickAsk || "这个项目的入口在哪里？";
      const input = $("#ask-input");
      input.value = q;
      autoGrow(input);
      sendAsk();
    } else if (kind === "path") {
      setView("path");
      $("#path-goal").value = state.quickPath || "这个项目的核心流程是怎样的？";
      runPath();
    } else if (kind === "impact") {
      const t = state.quickImpact;
      if (!t) { toast("当前项目暂无可分析的函数", "err"); return; }
      setView("impact");
      $("#impact-symbol").value = t.title;
      state.impactSelected = { symbol_id: t.symbol_id, title: t.title };
      hideSuggest();
      runImpact(t.symbol_id);
    }
  }

  function renderImpactSamples() {
    const s = state.summary;
    const box = $("#impact-samples");
    if (!s || !box) return;
    const seen = new Set();
    const cands = [];
    const push = (x) => {
      if (!x || !x.symbol_id || seen.has(x.symbol_id)) return;
      seen.add(x.symbol_id);
      cands.push(x);
    };
    (s.top_symbols || []).slice(0, 3).forEach(push);
    const mod = (s.core_modules || [])[0];
    if (mod) push({ symbol_id: `module:${mod.module}`, title: mod.module, kind: "module" });
    if (!cands.length) { box.innerHTML = ""; return; }
    box.innerHTML = '<span class="rp-chips-label">试试：</span>' + cands.map((x) => (
      `<button class="rp-chip-btn" data-impact-sample="${esc(x.symbol_id)}" data-impact-title="${esc(x.title)}">` +
      `<i class="ti ti-target"></i>${esc(x.title)} <span class="rp-chip-kind">${esc(KIND_LABEL[x.kind] || x.kind)}</span></button>`
    )).join("");
  }

  // ------------------------------------------------------------------ architecture
  function renderArchitecture() {
    const s = state.summary;
    const box = $("#arch-overview");
    if (!s || !box) return;
    const arch = s.architecture || {};
    const tech = s.tech_stack || [];
    const techHtml = tech.length
      ? tech.map((t) => (
        `<div class="rp-tech-item" title="${esc(t.description || "")}">
          <div class="rp-tech-main">
            <span class="rp-tech-name">${esc(t.name)}</span>
            <span class="rp-tech-cat">${esc(t.category)}</span>
          </div>
          <div class="rp-tech-meta">${esc(t.description || "第三方库")} · ${t.modules} 个模块引用</div>
        </div>`
      )).join("")
      : '<div class="rp-arch-empty">没有识别到第三方依赖（项目可能只用了 Python 标准库）</div>';
    const groups = (arch.groups || []).map((g) => (
      `<span class="rp-group-chip"><strong>${esc(g.name)}</strong>${g.modules} 个模块 · ${g.symbols} 个符号</span>`
    )).join("");
    box.innerHTML = `<div class="rp-arch-grid">
      <div class="rp-card rp-arch-card rp-arch-tech">
        <div class="rp-card-head">
          <div><h3 class="rp-card-title">技术栈</h3><div class="rp-card-sub">根据代码 import 自动识别（已排除 Python 标准库）</div></div>
          <span class="rp-count">${tech.length} 项</span>
        </div>
        <div class="rp-arch-body"><div class="rp-tech-list">${techHtml}</div></div>
      </div>
      <div class="rp-card rp-arch-card">
        <div class="rp-card-head">
          <div><h3 class="rp-card-title">项目结构</h3><div class="rp-card-sub">先看全局，再在下方图中查看模块依赖与调用关系</div></div>
        </div>
        <div class="rp-arch-body">
          <div class="rp-arch-facts">
            <div><span>主要语言</span><strong>${esc(arch.language || "Python")}</strong></div>
            <div><span>目录布局</span><strong>${esc(arch.layout || "—")}</strong></div>
            <div><span>源码模块</span><strong>${arch.source_modules != null ? arch.source_modules : "—"}</strong></div>
            <div><span>测试模块</span><strong>${arch.test_modules != null ? arch.test_modules : 0}</strong></div>
            <div><span>文档文件</span><strong>${arch.docs_files != null ? arch.docs_files : 0}</strong></div>
            <div><span>入口点</span><strong>${(s.entry_points || []).length}</strong></div>
          </div>
          ${groups ? `<div class="rp-arch-group-title">顶层目录</div><div class="rp-group-row">${groups}</div>` : ""}
        </div>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------------ ask
  function renderAskSamples() {
    const s = state.summary;
    if (!s) return;
    let qs = (s.sample_questions || []).slice(0, 4);
    if (!qs.length) {
      qs = (s.entry_points || []).slice(0, 3).map((e) => `${e.title} 的作用是什么？`);
    }
    if (!qs.length) qs = ["这个项目的整体结构是怎样的？"];
    const box = $("#ask-samples");
    if (box) {
      box.innerHTML = qs.map((q) => (
        `<button class="rp-chip-btn" data-question="${esc(q)}"><i class="ti ti-sparkles"></i>${esc(q)}</button>`
      )).join("");
    }
  }

  function autoGrow(el) {
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 140) + "px";
  }

  function scrollChat() {
    const t = $("#ask-thread");
    if (t) t.scrollTop = t.scrollHeight;
  }

  function hideAskEmpty() {
    const e = $("#ask-empty");
    if (e) e.remove();
  }

  function appendUserMsg(text) {
    hideAskEmpty();
    const el = document.createElement("div");
    el.className = "rp-msg rp-msg-user";
    el.innerHTML = `<div class="rp-bubble">${esc(text).replace(/\n/g, "<br>")}</div>`;
    $("#ask-thread").appendChild(el);
    scrollChat();
  }

  function provenanceBlock(res) {
    const p = res.provenance;
    if (!p || !p.primary) return "";
    const prim = p.primary;
    const hasSymbol = !!prim.symbol_id;
    const loc = `${prim.path}:${prim.start_line}-${prim.end_line}`;
    const openAttrs = `data-open-chunk="${esc(hasSymbol ? prim.symbol_id : prim.chunk_id)}" data-hl-start="${prim.start_line}" data-hl-end="${prim.end_line}"`;
    const chain = p.chain || [];
    let chainHtml = "";
    if (chain.length) {
      chainHtml = `<div class="rp-prov-row"><span class="rp-prov-label">调用链</span><div class="rp-prov-chips rp-prov-chain">${chain.map((c, i) => (
        `${i ? '<i class="ti ti-arrow-right rp-chain-arrow"></i>' : ""}` +
        `<button class="rp-chain-node ${esc(c.role || "path")}" data-open-chunk="${esc(c.symbol_id)}" data-hl-start="${c.start_line}" data-hl-end="${c.end_line}" title="${esc(c.path)}:${c.start_line}">${esc(c.title)}</button>`
      )).join("")}</div></div>`;
    }
    const chips = (label, arr) => {
      if (!arr || !arr.length) return "";
      return `<div class="rp-prov-row"><span class="rp-prov-label">${esc(label)}</span><div class="rp-prov-chips">${arr.map((c) => (
        `<button class="rp-prov-chip" data-open-chunk="${esc(c.symbol_id)}" data-hl-start="${c.start_line}" data-hl-end="${c.end_line}" title="${esc(c.path)}:${c.start_line}">${esc(c.title)}</button>`
      )).join("")}</div></div>`;
    };
    const why = (p.why || []).map((w) => `<span class="rp-why-tag"><i class="ti ti-check"></i>${esc(w)}</span>`).join("");
    let codeHtml = "";
    const src = (prim.source || "").trim();
    if (src && prim.kind !== "doc") {
      const all = src.split("\n");
      const shown = all.slice(0, 14);
      const hl = highlightPyLines(shown.join("\n"));
      const codeLines = hl.map((line, idx) => (
        `<span class="rp-prov-line"><span class="rp-prov-ln">${prim.start_line + idx}</span><span class="rp-prov-lc">${line || " "}</span></span>`
      )).join("\n");
      codeHtml = `<div class="rp-prov-code">
        <div class="rp-prov-code-head"><span><i class="ti ti-code"></i> 代码片段</span><span>${esc(prim.path)}:${prim.start_line}–${prim.start_line + shown.length - 1}${all.length > shown.length ? "（节选）" : ""}</span></div>
        <pre><code>${codeLines}</code></pre>
      </div>`;
    }
    return `<div class="rp-prov">
      <div class="rp-prov-head">
        <div class="rp-prov-title"><i class="ti ti-git-branch"></i>代码溯源</div>
        <button class="rp-prov-loc" ${openAttrs} title="点击查看完整源码"><i class="ti ti-file-code"></i>${esc(loc)}</button>
      </div>
      <div class="rp-prov-symbol">${kindBadge(prim.kind)}<span class="rp-prov-name">${esc(prim.title)}</span></div>
      ${prim.signature ? `<div class="rp-prov-sig">${esc(prim.signature)}</div>` : ""}
      ${prim.docstring ? `<div class="rp-prov-doc">${esc(prim.docstring.split("\n")[0].slice(0, 160))}</div>` : ""}
      ${chainHtml}
      ${chips("内部调用", p.callees)}
      ${chips("被谁调用", p.callers)}
      ${why ? `<div class="rp-prov-row"><span class="rp-prov-label">为什么相关</span><div class="rp-prov-why">${why}</div></div>` : ""}
      ${codeHtml}
    </div>`;
  }

  function appendAssistantMsg(res) {
    const el = document.createElement("div");
    el.className = "rp-msg rp-msg-assistant";
    el.innerHTML = `<div class="rp-avatar">CA</div><div class="rp-bubble"><div class="rp-md"></div><div class="rp-msg-meta"></div></div>`;
    const bubble = el.querySelector(".rp-bubble");
    const md = el.querySelector(".rp-md");
    if (res.mode !== "llm") {
      const notice = document.createElement("div");
      notice.className = "rp-md-notice";
      notice.innerHTML = `<i class="ti ti-info-circle"></i><div><strong>当前为检索模式：</strong>已找到相关代码位置，但未生成自然语言总结。想获得完整回答，可在项目根目录把 <code>.env.example</code> 复制为 <code>.env</code>，填入任意 OpenAI 兼容 Key（可选，不配置也能用）。</div>`;
      bubble.insertBefore(notice, md);
    }
    if (window.DOMPurify && window.marked) {
      const raw = window.marked.parse(res.answer || "", { gfm: true, breaks: true });
      md.innerHTML = window.DOMPurify.sanitize(raw, { USE_PROFILES: { html: true } });
    } else {
      md.innerHTML = `<pre>${esc(res.answer || "")}</pre>`;
    }
    linkifyCitations(md, (res.citations || []).length);

    const meta = el.querySelector(".rp-msg-meta");
    if (res.provenance) {
      const provHtml = provenanceBlock(res);
      if (provHtml) meta.insertAdjacentHTML("beforebegin", provHtml);
    }
    const modeLabel = res.mode === "llm" ? "LLM 生成" : "检索摘要";
    const kw = (res.query && res.query.keywords || []).slice(0, 4);
    const parts = [];
    parts.push(`<span class="rp-mode-badge ${res.mode === "llm" ? "is-llm" : ""}"><i class="ti ti-${res.mode === "llm" ? "sparkles" : "list-search"}"></i>${modeLabel}</span>`);
    if (res.used_citations && res.used_citations.length) {
      parts.push(`<span><i class="ti ti-book-2"></i>引用 ${res.used_citations.length} 处</span>`);
    }
    parts.push(`<span><i class="ti ti-clock"></i>${res.latency_ms == null ? "—" : res.latency_ms} ms</span>`);
    if (kw.length) parts.push(`<span class="rp-kw" title="${esc(kw.join(" · "))}">检索词：${esc(kw.join(" · "))}</span>`);
    if (res.mode !== "llm" && res.llm_error) {
      parts.push(`<span title="${esc(res.llm_error)}"><i class="ti ti-alert-triangle"></i>LLM 不可用</span>`);
    }
    meta.innerHTML = parts.join("");
    const actions = document.createElement("div");
    actions.className = "rp-answer-actions";
    actions.innerHTML = `<button class="rp-link-btn" data-answer-path="${esc(res.question || "")}"><i class="ti ti-route"></i>用这个问题生成学习路径</button>`;
    bubble.appendChild(actions);
    $("#ask-thread").appendChild(el);
    scrollChat();
  }

  function appendErrorMessage(message) {
    hideAskEmpty();
    const el = document.createElement("div");
    el.className = "rp-msg rp-msg-assistant is-error";
    el.innerHTML = `<div class="rp-avatar">CA</div><div class="rp-bubble"><strong>请求失败</strong><div style="margin-top:4px">${esc(message)}</div></div>`;
    $("#ask-thread").appendChild(el);
    scrollChat();
  }

  function linkifyCitations(container, maxNum) {
    if (!maxNum) return;
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (!node.nodeValue || !/\[\d+\]/.test(node.nodeValue)) return NodeFilter.FILTER_REJECT;
        const pe = node.parentElement;
        if (pe && pe.closest("pre, code")) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      },
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((node) => {
      const parts = node.nodeValue.split(/(\[\d+\])/);
      if (parts.length === 1) return;
      const frag = document.createDocumentFragment();
      parts.forEach((part) => {
        const m = part.match(/^\[(\d+)\]$/);
        if (m && Number(m[1]) >= 1 && Number(m[1]) <= maxNum) {
          const btn = document.createElement("button");
          btn.className = "rp-cite-btn";
          btn.dataset.cite = m[1];
          btn.textContent = m[1];
          btn.title = `查看证据 ${m[1]}`;
          frag.appendChild(btn);
        } else if (part) {
          frag.appendChild(document.createTextNode(part));
        }
      });
      node.parentNode.replaceChild(frag, node);
    });
  }

  function setAskLoading(loading) {
    const btn = $("#ask-send");
    btn.disabled = loading;
    btn.innerHTML = loading
      ? '<span class="rp-spinner"></span><span>分析中…</span>'
      : '<i class="ti ti-send"></i><span>提问</span>';
  }

  async function sendAsk(text) {
    const input = $("#ask-input");
    const question = String(text == null ? input.value : text).trim();
    if (!question || state.asking || !state.projectId) return;
    input.value = "";
    autoGrow(input);

    const history = state.chat.slice(-6).map((m) => ({ role: m.role, content: m.content }));
    appendUserMsg(question);
    state.chat.push({ role: "user", content: question });
    state.asking = true;
    setAskLoading(true);

    const thinking = document.createElement("div");
    thinking.className = "rp-msg rp-msg-assistant";
    thinking.innerHTML = `<div class="rp-avatar">CA</div><div class="rp-bubble"><div class="rp-thinking"><span class="rp-spinner"></span><span>正在检索代码与图上下文，并生成回答…</span></div></div>`;
    $("#ask-thread").appendChild(thinking);
    scrollChat();

    try {
      const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/ask`, {
        method: "POST",
        body: { question: question, history: history, use_llm: true, top_k: 6 },
      });
      thinking.remove();
      state.chat.push({ role: "assistant", content: res.answer });
      state.activeRes = res;
      appendAssistantMsg(res);
      renderEvidence(res);
    } catch (e) {
      thinking.remove();
      appendErrorMessage(e.message);
      if (state.chat.length && state.chat[state.chat.length - 1].role === "user") state.chat.pop();
      toast(e.message, "err");
    } finally {
      state.asking = false;
      setAskLoading(false);
      input.focus();
    }
  }

  function clearChat() {
    state.chat = [];
    state.activeRes = null;
    const thread = $("#ask-thread");
    thread.innerHTML = askEmptyHTML;
    renderAskSamples();
    $("#evidence-panel").innerHTML = evidencePlaceholderHTML;
    $("#ask-input").value = "";
    autoGrow($("#ask-input"));
    $("#ask-input").focus();
  }

  function renderEvidence(res) {
    const panel = $("#evidence-panel");
    const citations = res.citations || [];
    const used = new Set(res.used_citations || []);
    const head = `<div class="rp-evidence-head">
      <div class="rp-evidence-title"><i class="ti ti-list-search"></i>检索证据 <span class="rp-count">${citations.length}</span></div>
      <span class="rp-evidence-sub">${used.size ? `回答引用了 ${used.size} 条` : "按相关度排序"}</span>
    </div>`;
    const list = `<div class="rp-evidence-list">${citations.map((c) => evidenceCard(c, used.has(c.number))).join("")}</div>`;
    panel.innerHTML = head + list;
  }

  function evidenceCard(c, used) {
    const scores = c.scores || {};
    const parts = [];
    if (scores.bm25) parts.push(`bm25 ${fmtNum(scores.bm25, 1)}`);
    if (scores.dense) parts.push(`cos ${fmtNum(scores.dense, 3)}`);
    if (scores.rerank != null) parts.push(`rank ${fmtNum(scores.rerank, 3)}`);
    const reasons = (c.reasons || []).map((r) => `<span class="rp-reason">${esc(r)}</span>`).join("");
    return `<div class="rp-ev ${used ? "is-used" : ""}" data-open-chunk="${esc(c.chunk_id)}" data-hl-start="${c.start_line}" data-hl-end="${c.end_line}">
      <div class="rp-ev-top">
        <span class="rp-ev-num">${c.number}</span>
        <span class="rp-ev-title" title="${esc(c.title)}">${esc(c.title)}</span>
        ${kindBadge(c.kind)}
      </div>
      <div class="rp-ev-loc">
        <i class="ti ti-file-code"></i><span class="rp-ev-loc-txt">${esc(c.path)}:${c.start_line}-${c.end_line}</span>
        ${used ? '<span class="rp-used-tag">已引用</span>' : ""}
      </div>
      <div class="rp-ev-snippet">${esc(c.snippet || "")}</div>
      ${reasons ? `<div class="rp-ev-reasons">${reasons}</div>` : ""}
      ${parts.length ? `<div class="rp-ev-scores">${esc(parts.join(" · "))}</div>` : ""}
    </div>`;
  }

  // ------------------------------------------------------------------ chunk / symbol modal
  async function openChunk(chunkId, hlStart, hlEnd) {
    if (!state.projectId || !chunkId) return;
    openModal("code-modal");
    $("#code-modal-title").textContent = "加载中…";
    $("#code-modal-sub").textContent = chunkId;
    $("#code-modal-badges").innerHTML = "";
    $("#code-modal-note").textContent = "";
    $("#code-modal-code").innerHTML = '<div class="rp-line"><span class="rp-ln"></span><span class="rp-lc">正在加载源码…</span></div>';
    try {
      let data = state.codeCache.get(chunkId);
      if (!data) {
        data = await api(`/api/projects/${encodeURIComponent(state.projectId)}/chunk/${encPath(chunkId)}`);
        state.codeCache.set(chunkId, data);
      }
      const ch = data.chunk;
      const sym = data.symbol;
      const isDoc = ch.kind === "doc";
      const title = sym ? (sym.kind === "module" ? sym.module : sym.qualname) : ch.title;
      const source = sym && sym.kind !== "module" ? (sym.source || ch.text) : (ch.text || (sym && sym.source) || "");
      const startLine = isDoc ? ch.start_line : (sym && sym.start_line ? sym.start_line : ch.start_line);
      const lines = String(source).split("\n");
      const endLine = startLine + lines.length - 1;
      const sig = sym && sym.signature ? sym.signature.split("\n")[0] : "";
      $("#code-modal-badges").innerHTML = kindBadge(ch.kind) +
        (sig ? `<span class="rp-sig-pill" title="${esc(sig)}">${esc(sig.length > 90 ? sig.slice(0, 90) + "…" : sig)}</span>` : "");
      $("#code-modal-title").textContent = title;
      $("#code-modal-sub").textContent = `${ch.path} : 第 ${startLine}–${endLine} 行`;

      const from = hlStart || startLine;
      const to = hlEnd || endLine;
      const span = to - from;
      const markAll = span >= 0 && span <= 14;
      const lang = (!isDoc && ch.path.endsWith(".py")) ? "python" : "text";
      const hl = lang === "python" ? highlightPyLines(source) : lines.map((x) => esc(x));
      const codeHtml = lines.map((ln, i) => {
        const no = startLine + i;
        const inRange = markAll ? (no >= from && no <= to) : (no === from);
        return `<div class="rp-line${inRange ? " rp-line-hl" : ""}"><span class="rp-ln">${no}</span><span class="rp-lc">${hl[i] || ""}</span></div>`;
      }).join("");
      $("#code-modal-code").innerHTML = codeHtml;
      $("#code-modal-note").textContent = `${lines.length} 行 · ${ch.kind === "doc" ? "文档片段" : "已高亮定位范围"}`;
      const hlEl = $("#code-modal-code").querySelector(".rp-line-hl");
      if (hlEl) setTimeout(() => hlEl.scrollIntoView({ block: "center" }), 30);
    } catch (e) {
      $("#code-modal-title").textContent = "加载失败";
      $("#code-modal-sub").textContent = "";
      $("#code-modal-code").innerHTML = `<div class="rp-line"><span class="rp-lc">${esc(e.message)}</span></div>`;
    }
  }

  async function openSymbol(symbolId) {
    const panel = $("#node-panel");
    if (!panel || !state.projectId) return;
    panel.scrollTop = 0;
    panel.innerHTML = `<div class="rp-node-placeholder"><span class="rp-spinner"></span><p>加载节点详情…</p></div>`;
    try {
      let data = state.symbolCache.get(symbolId);
      if (!data) {
        data = await api(`/api/projects/${encodeURIComponent(state.projectId)}/symbol/${encPath(symbolId)}`);
        state.symbolCache.set(symbolId, data);
      }
      const s = data.symbol;
      const isModule = s.kind === "module";
      const callers = data.callers || [];
      const callees = data.callees || [];
      const imports = Array.from(new Set((data.module_imports || []).map((x) => x.module).filter(Boolean)));
      const importedBy = data.module_imported_by || [];

      const callRow = (it) => (
        `<div class="rp-np-call" data-open-chunk="${esc(it.symbol_id)}" data-hl-start="${it.start_line}" data-hl-end="${it.end_line}">
          ${kindBadge(it.kind)}<span class="rp-np-call-title" title="${esc(it.title)}">${esc(it.title)}</span>
        </div>`
      );
      const modRow = (m) => (
        `<div class="rp-np-call" data-open-chunk="module:${esc(m)}"><span class="rp-np-call-title">${esc(m)}</span></div>`
      );
      const listCallers = callers.slice(0, 6).map(callRow).join("") || '<div class="rp-np-empty">无</div>';
      const listCallees = callees.slice(0, 6).map(callRow).join("") || '<div class="rp-np-empty">无</div>';
      const listImports = imports.slice(0, 8).map(modRow).join("") || '<div class="rp-np-empty">无</div>';
      const listImportedBy = importedBy.slice(0, 8).map(modRow).join("") || '<div class="rp-np-empty">无</div>';

      panel.innerHTML = `
        <div class="rp-np-head">
          <div class="rp-np-badges">${kindBadge(s.kind)}<span class="rp-np-loc">${esc(s.file)}:${s.start_line}</span></div>
          <div class="rp-np-title">${esc(s.title)}</div>
          ${s.docstring ? `<div class="rp-np-doc">${esc(s.docstring.slice(0, 220))}</div>` : ""}
        </div>
        <div class="rp-np-stats">
          <div><strong>${isModule ? importedBy.length : callers.length}</strong><span>${isModule ? "被依赖模块" : "直接调用方"}</span></div>
          <div><strong>${isModule ? imports.length : callees.length}</strong><span>${isModule ? "依赖模块" : "直接调用"}</span></div>
          <div><strong>${isModule ? s.loc : (s.loc || (s.end_line - s.start_line + 1))}</strong><span>代码行</span></div>
        </div>
        ${s.signature ? `<pre class="rp-np-sig">${esc(s.signature)}</pre>` : ""}
        <div class="rp-np-actions">
          <button class="rp-btn rp-btn-primary rp-btn-sm" data-open-chunk="${esc(s.symbol_id)}" data-hl-start="${s.start_line}" data-hl-end="${s.end_line}"><i class="ti ti-code"></i>源码</button>
          <button class="rp-btn rp-btn-ghost rp-btn-sm" id="np-impact"><i class="ti ti-shield-check"></i>影响分析</button>
          ${isModule ? "" : '<button class="rp-btn rp-btn-ghost rp-btn-sm" id="np-path"><i class="ti ti-route"></i>学习路径</button>'}
          ${state.graph.kind === "call" ? '<button class="rp-btn rp-btn-ghost rp-btn-sm" id="np-focus"><i class="ti ti-target"></i>设为中心</button>' : ""}
        </div>
        ${isModule ? `
          <div class="rp-np-section"><div class="rp-np-section-title"><i class="ti ti-arrow-up-right"></i>依赖模块 (${imports.length})</div>${listImports}</div>
          <div class="rp-np-section"><div class="rp-np-section-title"><i class="ti ti-arrow-down-left"></i>被这些模块依赖 (${importedBy.length})</div>${listImportedBy}</div>
        ` : `
          <div class="rp-np-section"><div class="rp-np-section-title"><i class="ti ti-arrow-down-left"></i>调用方 (${callers.length})</div>${listCallers}</div>
          <div class="rp-np-section"><div class="rp-np-section-title"><i class="ti ti-arrow-up-right"></i>调用了 (${callees.length})</div>${listCallees}</div>
        `}
      `;

      const npImpact = $("#np-impact", panel);
      if (npImpact) npImpact.addEventListener("click", () => {
        $("#impact-symbol").value = s.title;
        state.impactSelected = { symbol_id: s.symbol_id, title: s.title };
        hideSuggest();
        setView("impact");
        runImpact(s.symbol_id);
      });
      const npPath = $("#np-path", panel);
      if (npPath) npPath.addEventListener("click", () => {
        $("#path-target").value = s.title;
        state.pathTargetId = s.symbol_id;
        setView("path");
        const goalInput = $("#path-goal");
        if (!goalInput.value.trim()) goalInput.value = `理解 ${s.title} 的实现`;
        goalInput.focus();
      });
      const npFocus = $("#np-focus", panel);
      if (npFocus) npFocus.addEventListener("click", () => {
        state.graph.focus = s.symbol_id;
        $("#graph-focus").value = s.title;
        loadGraph();
      });
    } catch (e) {
      panel.innerHTML = `<div class="rp-node-placeholder"><i class="ti ti-alert-triangle"></i><p>加载失败</p><span>${esc(e.message)}</span></div>`;
    }
  }

  // ------------------------------------------------------------------ symbol search input
  async function searchSymbols(q, limit, includeModules) {
    if (!state.projectId || !q) return [];
    const params = new URLSearchParams({
      q: q, limit: String(limit || 10), include_modules: includeModules ? "true" : "false",
    });
    const data = await api(`/api/projects/${encodeURIComponent(state.projectId)}/symbols/search?${params.toString()}`);
    return data.symbols || [];
  }

  function setupSymbolInput(inputEl, datalistEl, opts) {
    opts = opts || {};
    let timer = null;
    let cands = [];
    inputEl.addEventListener("input", () => {
      if (opts.onSelect) opts.onSelect(null);
      cands = [];
      clearTimeout(timer);
      const q = inputEl.value.trim();
      if (!q) { datalistEl.innerHTML = ""; return; }
      timer = setTimeout(async () => {
        try {
          cands = await searchSymbols(q, 10, !!opts.includeModules);
          datalistEl.innerHTML = cands.map((c) => (
            `<option value="${esc(c.title)}">${esc(KIND_LABEL[c.kind] || c.kind)} · ${esc(c.file)}:${c.start_line}</option>`
          )).join("");
        } catch (e) { cands = []; }
      }, 180);
    });
    const choose = () => {
      const v = inputEl.value.trim();
      if (!v) return null;
      const hit = cands.find((c) => c.title === v || c.symbol_id === v);
      if (hit && opts.onSelect) opts.onSelect(hit);
      return hit || null;
    };
    inputEl.addEventListener("change", choose);
    return { choose: choose, getCands: () => cands };
  }

  // ------------------------------------------------------------------ graph
  function initGraphCanvas() {
    const canvas = $("#graph-canvas");
    if (!canvas) return;
    canvas.addEventListener("mousedown", onCanvasDown);
    window.addEventListener("mousemove", onCanvasMove);
    window.addEventListener("mouseup", onCanvasUp);
    canvas.addEventListener("wheel", onCanvasWheel, { passive: false });
    canvas.addEventListener("dblclick", onCanvasDblClick);
    canvas.addEventListener("mousemove", () => { if (!state.graph.dragging && !state.graph.panning) $("#graph-canvas").style.cursor = state.graph.hover ? "pointer" : "grab"; });
    window.addEventListener("resize", () => {
      if (state.view === "graph" && state.graph.data) {
        resizeCanvas();
        drawGraph();
      }
    });

    $$("#graph-kind button").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#graph-kind button").forEach((b) => b.classList.toggle("active", b === btn));
        const g = state.graph;
        g.kind = btn.dataset.kind;
        g.focus = "";
        g.depth = g.kind === "call" ? 1 : 2;
        $("#graph-depth").value = String(g.depth);
        $("#graph-focus").value = "";
        $("#graph-focus").placeholder = g.kind === "module" ? "聚焦模块（留空查看全局）" : "聚焦符号（留空查看核心节点）";
        loadGraph();
      });
    });
    $("#graph-apply").addEventListener("click", () => {
      state.graph.focus = $("#graph-focus").value.trim();
      state.graph.depth = Number($("#graph-depth").value) || 2;
      loadGraph();
    });
    $("#graph-focus").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        $("#graph-apply").click();
      }
    });
    $("#graph-depth").addEventListener("change", () => {
      if (state.graph.data) {
        state.graph.depth = Number($("#graph-depth").value) || 2;
        state.graph.focus = $("#graph-focus").value.trim();
        loadGraph();
      }
    });
    $("#graph-reset").addEventListener("click", () => {
      const g = state.graph;
      g.focus = "";
      g.depth = 2;
      $("#graph-focus").value = "";
      $("#graph-depth").value = "2";
      loadGraph();
    });
  }

  async function loadGraph() {
    if (!state.projectId) return;
    const g = state.graph;
    const nodeData = g.data;
    const shouldKeepNodePanel = !!nodeData;
    if (!shouldKeepNodePanel) {
      $("#graph-empty").hidden = true;
      $("#node-panel").innerHTML = nodePlaceholderHTML;
    }
    const seq = ++g.seq;
    const params = new URLSearchParams({
      kind: g.kind,
      depth: String(g.depth),
      limit: g.kind === "call" ? "80" : "300",
    });
    if (g.focus) params.set("focus", g.focus);
    const meta = $("#graph-meta");
    if (meta) meta.textContent = "加载中…";
    try {
      const data = await api(`/api/projects/${encodeURIComponent(state.projectId)}/graph?${params.toString()}`);
      if (seq !== g.seq) return;
      g.data = data;
      g.selected = null;
      g.hover = null;
      g.dragging = null;
      g.panning = null;
      $("#graph-empty").hidden = data.nodes.length > 0;
      layoutGraph(data);
      resizeCanvas();
      drawGraph();
      updateGraphMeta();
      if (g.kind === "module" && g.focus && data.focus) {
        $("#graph-focus").value = data.focus;
      }
      if (!nodeData) $("#node-panel").innerHTML = nodePlaceholderHTML;
    } catch (e) {
      if (seq !== g.seq) return;
      if (meta) meta.textContent = "加载失败";
      toast("加载图谱失败：" + e.message, "err");
    }
  }

  function updateGraphMeta() {
    const d = state.graph.data;
    if (!d) return;
    const meta = $("#graph-meta");
    if (meta) {
    meta.textContent = `${d.kind === "module" ? "模块依赖图 · 箭头 A → B 表示 A 依赖 B" : "调用关系图 · 箭头 A → B 表示 A 调用 B"} · ${d.nodes.length} 个节点 · ${d.edges.length} 条边` +
      (d.truncated ? "（已达展示上限）" : "") +
      (d.focus ? ` · 聚焦 ${d.kind === "module" ? d.focus : d.focus.replace(/^symbol:/, "")}` : "");
    }
    const legend = $("#graph-legend");
    if (legend) {
      legend.innerHTML = d.kind === "module"
        ? '<span><i class="rp-lg rp-lg-module"></i>模块</span>'
        : '<span><i class="rp-lg rp-lg-fn"></i>函数</span><span><i class="rp-lg rp-lg-method"></i>方法</span><span><i class="rp-lg rp-lg-class"></i>类</span>';
    }
  }

  function hashStr(s) {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return h >>> 0;
  }
  function mulberry32(a) {
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function nodeRadius(node) {
    if (node.kind === "module") {
      return 9 + Math.min(9, (node.fan_in || 0) * 1.5 + (node.fan_out || 0) * 0.75);
    }
    const deg = node.degree != null ? node.degree : ((node.fan_in || 0) + (node.fan_out || 0));
    return 6.5 + Math.min(11, deg * 1.15);
  }

  function layoutGraph(data) {
    const g = state.graph;
    const nodes = data.nodes;
    const n = nodes.length;
    const rnd = mulberry32(42 + hashStr((data.focus || "") + "|" + data.kind));
    g.positions = new Map();
    nodes.forEach((node, i) => {
      const angle = i * 2.399963229728653;
      const radius = 24 + 22 * Math.sqrt(i + 1);
      g.positions.set(node.id, {
        x: Math.cos(angle) * radius + (rnd() - 0.5) * 10,
        y: Math.sin(angle) * radius + (rnd() - 0.5) * 10,
        node: node,
        r: nodeRadius(node) * (n > 60 ? 0.82 : 1),
      });
    });
    if (n <= 1) return;

    const idSet = new Set(nodes.map((nd) => nd.id));
    const edges = data.edges.filter((e) => idSet.has(e.source) && idSet.has(e.target));
    const k = Math.sqrt((1000 * 700 * (n > 60 ? 1.9 : 1)) / Math.max(1, n)) * 0.55;
    let temp = 42;
    const iterations = n > 110 ? 120 : 190;
    const arr = nodes.map((nd) => g.positions.get(nd.id));

    for (let it = 0; it < iterations; it++) {
      for (let i = 0; i < arr.length; i++) {
        arr[i].vx = (arr[i].vx || 0) * 0.86;
        arr[i].vy = (arr[i].vy || 0) * 0.86;
      }
      // 斥力
      for (let i = 0; i < arr.length; i++) {
        const a = arr[i];
        for (let j = i + 1; j < arr.length; j++) {
          const b = arr[j];
          let dx = a.x - b.x;
          let dy = a.y - b.y;
          let d2 = dx * dx + dy * dy;
          if (d2 > 70000) continue;
          if (d2 < 1) { dx = (rnd() - 0.5) * 2; dy = (rnd() - 0.5) * 2; d2 = 1; }
          const d = Math.sqrt(d2);
          const force = ((k * k) / d) * 0.06;
          const fx = (dx / d) * force;
          const fy = (dy / d) * force;
          a.vx += fx; a.vy += fy;
          b.vx -= fx; b.vy -= fy;
        }
      }
      // 弹簧
      for (let e = 0; e < edges.length; e++) {
        const a = g.positions.get(edges[e].source);
        const b = g.positions.get(edges[e].target);
        if (!a || !b) continue;
        const dx = b.x - a.x, dy = b.y - a.y;
        const d = Math.sqrt(dx * dx + dy * dy) || 0.01;
        const force = (d - k * 1.15) * 0.02;
        const fx = (dx / d) * force, fy = (dy / d) * force;
        a.vx += fx; a.vy += fy;
        b.vx -= fx; b.vy -= fy;
      }
      // 向心力 + 积分
      for (let i = 0; i < arr.length; i++) {
        const p = arr[i];
        p.vx += -p.x * 0.012;
        p.vy += -p.y * 0.012;
        const sp = Math.sqrt(p.vx * p.vx + p.vy * p.vy);
        if (sp > 0.001) {
          const step = Math.min(sp, temp);
          p.x += (p.vx / sp) * step;
          p.y += (p.vy / sp) * step;
        }
      }
      temp *= 0.965;
    }

    // 自适应视图
    const n0 = g.positions.get(nodes[0].id);
    let minX = n0.x, maxX = n0.x, minY = n0.y, maxY = n0.y;
    nodes.forEach((nd) => {
      const p = g.positions.get(nd.id);
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
    });
    const cw = $("#graph-canvas").clientWidth || 900;
    const chh = $("#graph-canvas").clientHeight || 600;
    const spanX = Math.max(100, maxX - minX) + 160;
    const spanY = Math.max(100, maxY - minY) + 160;
    let fit = Math.min(cw / spanX, chh / spanY, 1.5);
    fit = Math.max(0.25, fit);
    g.view.k = fit;
    g.view.x = cw / 2 - ((minX + maxX) / 2) * fit;
    g.view.y = chh / 2 - ((minY + maxY) / 2) * fit;
  }

  function resizeCanvas() {
    const canvas = $("#graph-canvas");
    if (!canvas) return;
    const wrap = canvas.parentElement;
    const dpr = window.devicePixelRatio || 1;
    const w = Math.max(1, wrap.clientWidth);
    const h = Math.max(1, wrap.clientHeight);
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
    canvas.style.width = w + "px";
    canvas.style.height = h + "px";
    state.graph.cssW = w;
    state.graph.cssH = h;
  }

  function drawGraph() {
    const g = state.graph;
    const canvas = $("#graph-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const dpr = window.devicePixelRatio || 1;
    const W = g.cssW || canvas.clientWidth;
    const H = g.cssH || canvas.clientHeight;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, W, H);
    const data = g.data;
    if (!data) return;
    const v = g.view;
    const pos = g.positions;

    const edges = data.edges.filter((e) => pos.has(e.source) && pos.has(e.target));
    const focusId = g.hover || g.selected;
    const related = new Set();
    if (focusId) {
      related.add(focusId);
      edges.forEach((e) => {
        if (e.source === focusId) related.add(e.target);
        if (e.target === focusId) related.add(e.source);
      });
    }

    // ---- edges ----
    ctx.save();
    ctx.translate(v.x, v.y);
    ctx.scale(v.k, v.k);
    const zoomNorm = Math.max(0.55, Math.min(1.3, v.k));
    edges.forEach((e) => {
      const a = pos.get(e.source);
      const b = pos.get(e.target);
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const ux = dx / d, uy = dy / d;
      const sx = a.x + ux * a.r, sy = a.y + uy * a.r;
      const ex = b.x - ux * (b.r + 2.5), ey = b.y - uy * (b.r + 2.5);
      const active = g.selected && (e.source === g.selected || e.target === g.selected);
      const dim = focusId && !related.has(e.source) && !related.has(e.target);
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.lineTo(ex, ey);
      ctx.strokeStyle = active ? "rgba(37,87,214,.6)" : (dim ? "rgba(148,163,184,.16)" : "rgba(100,116,139,.32)");
      ctx.lineWidth = (active ? 1.8 : 1.05) / zoomNorm;
      ctx.stroke();
      const ah = 6.5;
      ctx.beginPath();
      ctx.moveTo(ex, ey);
      ctx.lineTo(ex - ux * ah - uy * ah * 0.45, ey - uy * ah + ux * ah * 0.45);
      ctx.lineTo(ex - ux * ah + uy * ah * 0.45, ey - uy * ah - ux * ah * 0.45);
      ctx.closePath();
      ctx.fillStyle = active ? "rgba(37,87,214,.68)" : (dim ? "rgba(148,163,184,.25)" : "rgba(100,116,139,.55)");
      ctx.fill();
    });

    // ---- nodes ----
    data.nodes.forEach((n) => {
      const p = pos.get(n.id);
      if (!p) return;
      const color = NODE_COLORS[n.kind] || "#64748b";
      const sel = g.selected === n.id;
      const hov = g.hover === n.id;
      const dim = focusId && !related.has(n.id);
      ctx.globalAlpha = dim ? 0.24 : 1;
      ctx.beginPath();
      ctx.arc(p.x, p.y, p.r, 0, Math.PI * 2);
      ctx.fillStyle = color;
      ctx.fill();
      ctx.lineWidth = 2 / zoomNorm;
      ctx.strokeStyle = "#ffffff";
      ctx.stroke();
      if (sel || hov) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.r + (sel ? 4.5 : 3.5) / zoomNorm, 0, Math.PI * 2);
        ctx.strokeStyle = sel ? "#2557d6" : "rgba(37,87,214,.42)";
        ctx.lineWidth = (sel ? 3 : 2) / zoomNorm;
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
    });
    ctx.restore();

    // ---- labels + hit targets (screen space) ----
    g.screen = [];
    const dense = data.nodes.length > 42;
    const topLabelIds = new Set();
    if (dense) {
      data.nodes.slice().sort((a, b) => {
        const da = a.degree != null ? a.degree : ((a.fan_in || 0) + (a.fan_out || 0));
        const db = b.degree != null ? b.degree : ((b.fan_in || 0) + (b.fan_out || 0));
        return db - da;
      }).slice(0, 18).forEach((nd) => topLabelIds.add(nd.id));
    }
    data.nodes.forEach((n) => {
      const p = pos.get(n.id);
      if (!p) return;
      const sx = p.x * v.k + v.x;
      const sy = p.y * v.k + v.y;
      const sr = Math.max(5, p.r * v.k);
      g.screen.push({ id: n.id, x: sx, y: sy, r: sr + 5 });
      if (sx < -80 || sy < -40 || sx > W + 80 || sy > H + 40) return;
      const isFocus = g.selected === n.id || g.hover === n.id;
      if (dense && !isFocus && !topLabelIds.has(n.id)) return;
      let label = n.label || n.id;
      const maxLen = n.kind === "module" ? 24 : 22;
      if (label.length > maxLen) label = "…" + label.slice(label.length - (maxLen - 1));
      ctx.font = (isFocus ? "600 " : "") + '11px Inter, "Segoe UI", sans-serif';
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      const ty = sy + Math.max(8, p.r * v.k) + 5;
      ctx.lineWidth = 3.5;
      ctx.strokeStyle = "rgba(251,252,254,.95)";
      ctx.strokeText(label, sx, ty);
      ctx.fillStyle = isFocus ? "#0f172a" : "#52627a";
      ctx.fillText(label, sx, ty);
    });
  }

  function canvasPos(e) {
    const rect = $("#graph-canvas").getBoundingClientRect();
    return { x: e.clientX - rect.left, y: e.clientY - rect.top };
  }

  function graphHit(x, y) {
    const g = state.graph;
    for (let i = g.screen.length - 1; i >= 0; i--) {
      const s = g.screen[i];
      const dx = x - s.x, dy = y - s.y;
      if (dx * dx + dy * dy <= s.r * s.r) return s.id;
    }
    return null;
  }

  function onCanvasDown(e) {
    if (e.button !== 0 || !state.graph.data) return;
    const g = state.graph;
    const p = canvasPos(e);
    const hitId = graphHit(p.x, p.y);
    if (hitId) {
      const pp = g.positions.get(hitId);
      if (pp) g.dragging = { id: hitId, startX: p.x, startY: p.y, ox: pp.x, oy: pp.y };
    } else {
      g.panning = { startX: p.x, startY: p.y, ox: g.view.x, oy: g.view.y };
    }
    g.moved = false;
    $("#graph-canvas").classList.add("grabbing");
    e.preventDefault();
  }

  function onCanvasMove(e) {
    const g = state.graph;
    if (!g.data) return;
    const canvas = $("#graph-canvas");
    const rect = canvas.getBoundingClientRect();
    const inside = e.clientX >= rect.left && e.clientX <= rect.right && e.clientY >= rect.top && e.clientY <= rect.bottom;
    const p = { x: e.clientX - rect.left, y: e.clientY - rect.top };

    if (g.dragging) {
      const dx = p.x - g.dragging.startX;
      const dy = p.y - g.dragging.startY;
      if (Math.abs(dx) + Math.abs(dy) > 3) g.moved = true;
      const pp = g.positions.get(g.dragging.id);
      if (pp) {
        pp.x = g.dragging.ox + dx / g.view.k;
        pp.y = g.dragging.oy + dy / g.view.k;
      }
      drawGraph();
      return;
    }
    if (g.panning) {
      const dx = p.x - g.panning.startX;
      const dy = p.y - g.panning.startY;
      if (Math.abs(dx) + Math.abs(dy) > 3) g.moved = true;
      g.view.x = g.panning.ox + dx;
      g.view.y = g.panning.oy + dy;
      drawGraph();
      return;
    }
    if (!inside || state.view !== "graph") {
      if (g.hover) { g.hover = null; canvas.style.cursor = "grab"; drawGraph(); }
      return;
    }
    const hit = graphHit(p.x, p.y);
    if (hit !== g.hover) {
      g.hover = hit;
      canvas.style.cursor = hit ? "pointer" : "grab";
      drawGraph();
    }
  }

  function onCanvasUp() {
    const g = state.graph;
    const canvas = $("#graph-canvas");
    if (canvas) canvas.classList.remove("grabbing");
    if (g.dragging) {
      const id = g.dragging.id;
      const moved = g.moved;
      g.dragging = null;
      if (!moved) selectGraphNode(id);
    }
    if (g.panning) g.panning = null;
  }

  function onCanvasWheel(e) {
    e.preventDefault();
    const g = state.graph;
    if (!g.data) return;
    const p = canvasPos(e);
    const factor = Math.exp(-e.deltaY * 0.0012);
    const k = Math.max(0.28, Math.min(4, g.view.k * factor));
    const actual = k / g.view.k;
    g.view.x = p.x - (p.x - g.view.x) * actual;
    g.view.y = p.y - (p.y - g.view.y) * actual;
    g.view.k = k;
    drawGraph();
  }

  function onCanvasDblClick(e) {
    const g = state.graph;
    if (!g.data) return;
    const p = canvasPos(e);
    const hit = graphHit(p.x, p.y);
    if (!hit) return;
    const node = g.data.nodes.find((n) => n.id === hit);
    if (!node) return;
    const focusVal = g.kind === "module" ? (node.full || node.id) : (node.symbol_id || node.id);
    $("#graph-focus").value = focusVal;
    g.focus = focusVal;
    g.depth = Number($("#graph-depth").value) || 2;
    loadGraph();
  }

  function selectGraphNode(id) {
    const g = state.graph;
    g.selected = id;
    drawGraph();
    const node = (g.data && g.data.nodes || []).find((n) => n.id === id);
    if (node) openSymbol(node.symbol_id || node.id);
  }

  // ------------------------------------------------------------------ learning path
  function pathSamplesFor(s) {
    if (!s) return ["这个项目的核心流程是怎样的？"];
    const entries = s.entry_points || [];
    if (entries.some((e) => e.title === "get")) {
      return [
        "requests.get 是如何发出请求并拿到响应的？",
        "Session 如何处理重定向？",
        "HTTPAdapter 如何发送请求？",
      ];
    }
    if (entries.length) {
      return [`理解 ${entries[0].title} 的实现流程`, "这个项目的核心调用链是怎样的？"];
    }
    return ["这个项目的核心流程是怎样的？"];
  }

  function renderPathSamples() {
    const s = state.summary;
    if (!s) return;
    const samples = pathSamplesFor(s);
    const box = $("#path-samples");
    if (box) {
      box.innerHTML = '<span class="rp-chips-label">试试：</span>' + samples.map((q) => (
        `<button class="rp-chip-btn" data-path-goal="${esc(q)}">${esc(q)}</button>`
      )).join("");
    }
  }

  async function runPath() {
    if (!state.projectId) return;
    const goal = $("#path-goal").value.trim();
    if (!goal) { toast("请先输入学习目标", "err"); return; }
    const btn = $("#path-go");
    btn.disabled = true;
    btn.innerHTML = '<span class="rp-spinner"></span><span>生成中…</span>';
    const container = $("#path-result");
    container.innerHTML = `<div class="rp-placeholder-card"><span class="rp-spinner" style="margin:0 auto 10px"></span><p>正在分析调用链并生成阅读路线…</p><span>LLM 解读可能需要几秒钟</span></div>`;
    try {
      let targetId = state.pathTargetId;
      const targetText = $("#path-target").value.trim();
      if (!targetId && targetText) {
        const chosen = state.pathInput && state.pathInput.choose();
        if (chosen) targetId = chosen.symbol_id;
        else {
          const cands = await searchSymbols(targetText, 1, true);
          if (cands[0]) { targetId = cands[0].symbol_id; $("#path-target").value = cands[0].title; state.pathTargetId = targetId; }
        }
      }
      const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/learning-path`, {
        method: "POST",
        body: { goal: goal, target_symbol_id: targetId || null, use_llm: true },
      });
      state.path = res;
      renderPath(res);
    } catch (e) {
      container.innerHTML = `<div class="rp-placeholder-card rp-placeholder-error"><i class="ti ti-alert-triangle"></i><p>生成失败</p><span>${esc(e.message)}</span><div style="margin-top:8px;font-size:11.5px;color:#94a3b8">小提示：可以换一种说法，或在「目标符号」里直接填写函数 / 类名。</div></div>`;
      toast(e.message, "err");
    } finally {
      btn.disabled = false;
      btn.innerHTML = '<i class="ti ti-route"></i><span>生成路径</span>';
    }
  }

  function renderPath(res) {
    const steps = res.steps || [];
    const methodLabel = res.method === "call_graph" ? "调用图最短路径" : "依赖推导（未找到入口到目标的调用路径）";
    const summary = `<div class="rp-path-summary">
      <div class="rp-path-summary-left">
        <div class="rp-path-summary-icon"><i class="ti ti-route"></i></div>
        <div style="min-width:0">
          <div class="rp-path-summary-goal">${esc(res.goal)}</div>
          <div class="rp-path-summary-meta">
            <span>目标 <code style="font-family:var(--rp-mono)">${esc(res.target.title)}</code></span>
            <span class="rp-dot-sep">·</span>
            <span>${methodLabel}</span>
            <span class="rp-dot-sep">·</span>
            <span>${steps.length} 步</span>
            <span class="rp-dot-sep">·</span>
            <span class="rp-ai-tag ${res.enriched ? "is-on" : ""}"><i class="ti ti-sparkles"></i>${res.enriched ? "LLM 解读" : "模板解读"}</span>
            ${res.llm_error ? `<span title="${esc(res.llm_error)}" style="color:#b45309">LLM 未生效</span>` : ""}
          </div>
        </div>
      </div>
      <button class="rp-btn rp-btn-ghost rp-btn-sm" data-open-chunk="${esc(res.target.symbol_id)}" data-hl-start="${res.target.start_line}" data-hl-end="${res.target.end_line}">
        <i class="ti ti-code"></i>查看目标源码
      </button>
    </div>`;
    const timeline = `<div class="rp-timeline">${steps.map(pathStep).join("")}</div>`;
    $("#path-result").innerHTML = summary + timeline;
  }

  function pathStep(st) {
    const roleLabel = ROLE_LABEL[st.role] || st.role;
    const kind = st.kind || (st.role === "background" ? "doc" : "function");
    const lang = kind === "doc" ? "text" : "python";
    const snippet = st.source_excerpt || "";
    const loc = `${esc(st.path)} : 第 ${st.start_line}–${st.end_line} 行` + (st.loc ? `<span>· ${st.loc} 行</span>` : "");
    return `<div class="rp-step rp-step-${esc(st.role)}">
      <div class="rp-step-num">${st.order}</div>
      <div class="rp-card rp-step-card">
        <div class="rp-step-head">
          ${kindBadge(kind)}
          <span class="rp-step-title">${esc(st.title)}</span>
          <span class="rp-role rp-role-${esc(st.role)}">${esc(roleLabel)}</span>
        </div>
        <div class="rp-step-loc"><i class="ti ti-file-code"></i>${loc}</div>
        <div class="rp-step-reason">${esc(st.reason)}</div>
        <div class="rp-step-check"><i class="ti ti-help-circle"></i><div><strong>读后自检：</strong>${esc(st.key_question)}</div></div>
        <div class="rp-step-foot">
          ${snippet ? `<details class="rp-step-details"><summary>查看代码片段</summary><pre>${highlightCode(snippet, lang)}</pre></details>` : "<span></span>"}
          <button class="rp-btn rp-btn-ghost rp-btn-sm" data-open-chunk="${esc(st.chunk_id)}" data-hl-start="${st.start_line}" data-hl-end="${st.end_line}">
            打开完整源码 <i class="ti ti-arrow-up-right"></i>
          </button>
        </div>
      </div>
    </div>`;
  }

  // ------------------------------------------------------------------ impact
  function renderSuggest(cands) {
    const box = $("#impact-suggest");
    if (!cands || !cands.length) {
      box.innerHTML = '<div class="rp-suggest-empty">没有匹配的符号，试试更短的关键词</div>';
      box.hidden = false;
      return;
    }
    box.innerHTML = cands.map((c, i) => (
      `<div class="rp-suggest-item${i === state.suggestIndex ? " active" : ""}" data-index="${i}">
        ${kindBadge(c.kind)}
        <span class="rp-suggest-title" title="${esc(c.title)}">${esc(c.title)}</span>
        <span class="rp-suggest-loc">${esc(c.file)}:${c.start_line}</span>
      </div>`
    )).join("");
    box.hidden = false;
  }

  function highlightSuggest() {
    $$("#impact-suggest .rp-suggest-item").forEach((el, i) => {
      el.classList.toggle("active", i === state.suggestIndex);
      if (i === state.suggestIndex && el.scrollIntoView) el.scrollIntoView({ block: "nearest" });
    });
  }

  function hideSuggest() {
    const box = $("#impact-suggest");
    if (box) box.hidden = true;
    state.suggestIndex = -1;
  }

  function chooseImpactCandidate(cand) {
    state.impactSelected = cand;
    $("#impact-symbol").value = cand.title;
    hideSuggest();
    runImpact(cand.symbol_id);
  }

  async function submitImpact() {
    if (!state.projectId) return;
    const input = $("#impact-symbol");
    const q = input.value.trim();
    if (!q && !state.impactSelected) { toast("请输入或选择一个符号", "err"); return; }
    let cand = state.impactSelected;
    if (!cand || (q && cand.title.toLowerCase() !== q.toLowerCase())) {
      const cands = await searchSymbols(q, 1, true);
      if (!cands.length) { toast("没有找到匹配的符号", "err"); return; }
      cand = cands[0];
    }
    input.value = cand.title;
    hideSuggest();
    runImpact(cand.symbol_id);
  }

  async function runImpact(symbolId) {
    if (!state.projectId) return;
    const container = $("#impact-result");
    const btn = $("#impact-go");
    btn.disabled = true;
    btn.innerHTML = '<span class="rp-spinner"></span><span>分析中…</span>';
    container.innerHTML = `<div class="rp-placeholder-card"><span class="rp-spinner" style="margin:0 auto 10px"></span><p>正在计算反向调用闭包与模块依赖…</p></div>`;
    try {
      const res = await api(`/api/projects/${encodeURIComponent(state.projectId)}/impact`, {
        method: "POST",
        body: { symbol_id: symbolId },
      });
      state.impact = res;
      renderImpact(res);
    } catch (e) {
      container.innerHTML = `<div class="rp-placeholder-card rp-placeholder-error"><i class="ti ti-alert-triangle"></i><p>分析失败</p><span>${esc(e.message)}</span></div>`;
      toast(e.message, "err");
    } finally {
      btn.disabled = false;
      btn.innerHTML = '<i class="ti ti-shield-check"></i><span>分析影响</span>';
    }
  }

  function impactItem(it, opts) {
    opts = opts || {};
    const loc = `${esc(it.file)}:${it.start_line}`;
    return `<div class="rp-impact-item" data-open-chunk="${esc(it.symbol_id)}" data-hl-start="${it.start_line}" data-hl-end="${it.end_line}">
      ${kindBadge(it.kind)}
      <span class="rp-impact-item-title" title="${esc(it.title)}">${esc(it.title)}</span>
      ${it.is_test ? '<span class="rp-via">测试</span>' : ""}
      ${opts.depth && it.depth ? `<span class="rp-depth">深度 ${it.depth}</span>` : ""}
      <span class="rp-impact-item-loc" title="${loc}">${loc}</span>
    </div>`;
  }

  function impactSection(title, icon, count, body) {
    return `<div class="rp-card">
      <div class="rp-section-head">
        <div class="rp-section-title"><i class="ti ti-${icon}"></i>${esc(title)}</div>
        <span class="rp-section-count">${count}</span>
      </div>
      ${body}
    </div>`;
  }

  function renderImpact(res) {
    const t = res.target;
    const risk = res.risk;
    const counts = res.counts || {};
    const riskCls = risk.level === "高" ? "rp-risk-high" : risk.level === "中" ? "rp-risk-mid" : "rp-risk-low";
    const seedNote = (res.seed_members && res.seed_members.length)
      ? `<div class="rp-seed-note"><i class="ti ti-info-circle"></i>修改该类会影响其 ${res.seed_members.length} 个方法：${res.seed_members.slice(0, 6).map((m) => `<code>${esc(m.title)}</code>`).join(" ")}${res.seed_members.length > 6 ? " …" : ""}</div>`
      : "";

    const top = `<div class="rp-impact-top">
      <div class="rp-card rp-impact-target">
        <div class="rp-eyebrow" style="margin-bottom:7px">IMPACT TARGET</div>
        <div>${kindBadge(t.kind)}</div>
        <div class="rp-impact-target-title">${esc(t.title)}</div>
        <div class="rp-impact-target-loc"><i class="ti ti-file-code"></i>${esc(t.file)} : 第 ${t.start_line}–${t.end_line} 行</div>
        ${t.signature ? `<div class="rp-impact-target-sig">${esc(t.signature)}</div>` : ""}
        ${seedNote}
        <div class="rp-impact-target-actions">
          <button class="rp-btn rp-btn-ghost rp-btn-sm" data-open-chunk="${esc(t.symbol_id)}" data-hl-start="${t.start_line}" data-hl-end="${t.end_line}">
            <i class="ti ti-code"></i>打开源码
          </button>
        </div>
      </div>
      <div class="rp-card rp-risk-card">
        <div class="rp-risk-head">
          <span class="rp-risk-label">风险评级</span>
          <span class="rp-risk-level ${riskCls}">${esc(risk.level)}风险</span>
        </div>
        <div class="rp-risk-score-row"><span class="rp-risk-score">${risk.score}</span><span class="rp-risk-score-max">/ 100</span></div>
        <div class="rp-risk-bar"><i style="width:${Math.max(4, Math.min(100, risk.score))}%"></i></div>
        <ul class="rp-risk-reasons">${(risk.reasons || []).map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
        <div class="rp-counts-grid">
          <div class="rp-count-item"><div class="rp-count-val">${counts.direct || 0}</div><div class="rp-count-lab">直接调用方</div></div>
          <div class="rp-count-item"><div class="rp-count-val">${counts.transitive || 0}</div><div class="rp-count-lab">间接调用方</div></div>
          <div class="rp-count-item"><div class="rp-count-val">${counts.total || 0}</div><div class="rp-count-lab">受影响符号</div></div>
          <div class="rp-count-item"><div class="rp-count-val">${counts.modules || 0}</div><div class="rp-count-lab">受影响模块</div></div>
          <div class="rp-count-item"><div class="rp-count-val">${counts.tests || 0}</div><div class="rp-count-lab">测试文件</div></div>
          <div class="rp-count-item"><div class="rp-count-val">${counts.entry_points || 0}</div><div class="rp-count-lab">入口点</div></div>
        </div>
      </div>
    </div>`;

    // 直接调用方
    const direct = res.direct_callers || [];
    const directBody = direct.length
      ? `<div class="rp-impact-list">${direct.map((it) => impactItem(it)).join("")}</div>`
      : '<div class="rp-empty-row">没有直接调用方</div>';

    // 间接调用方
    const trans = res.transitive_callers || [];
    const transBody = trans.length
      ? `<div class="rp-impact-list">${trans.map((it) => impactItem(it, { depth: true })).join("")}</div>`
      : '<div class="rp-empty-row">没有间接调用方</div>';

    // 类成员
    const seeds = res.seed_members || [];
    const seedsBody = seeds.length
      ? `<div class="rp-impact-list">${seeds.map((it) => impactItem(it)).join("")}</div>`
      : "";

    // 受影响模块
    const mods = res.impacted_modules || [];
    const maxMod = Math.max(1, ...mods.map((m) => m.count || 1));
    const modsBody = mods.length
      ? `<div class="rp-mod-list">${mods.map((m) => (
        `<div class="rp-mod-item" data-open-chunk="module:${esc(m.module)}">
          <span class="rp-mod-name ${m.is_target_module ? "is-target" : ""}" title="${esc(m.module)}">${esc(m.module)}</span>
          <span class="rp-mod-bar"><i style="width:${Math.round((m.count / maxMod) * 100)}%"></i></span>
          <span class="rp-mod-count">${m.count} 符号</span>
        </div>`
      )).join("")}</div>`
      : '<div class="rp-empty-row">无</div>';

    // 上游依赖模块
    const deps = res.dependent_modules || [];
    const depsBody = deps.length
      ? `<div class="rp-mod-list">${deps.map((m) => (
        `<div class="rp-mod-item" data-open-chunk="module:${esc(m.module)}">
          <span class="rp-mod-name" title="${esc(m.module)}">${esc(m.module)}</span>
          ${m.is_test ? '<span class="rp-via">测试</span>' : ""}
          <span class="rp-depth">深度 ${m.depth}</span>
        </div>`
      )).join("")}</div>`
      : '<div class="rp-empty-row">没有上游模块依赖它</div>';

    // 受影响测试
    const tests = res.affected_tests || [];
    const testsBody = tests.length
      ? tests.slice(0, 16).map((tf) => {
        const firstSym = (tf.tests && tf.tests[0]) ? tf.tests[0] : null;
        const attrs = firstSym
          ? `data-open-chunk="${esc(firstSym.symbol_id)}" data-hl-start="${firstSym.start_line}" data-hl-end="${firstSym.start_line}"`
          : "";
        const tags = (tf.tests || []).slice(0, 4).map((x) => `<span class="rp-test-tag">${esc(x.title.split(".").slice(-1)[0])}</span>`).join("");
        const more = (tf.tests || []).length > 4 ? `<span class="rp-test-tag">+${tf.tests.length - 4}</span>` : "";
        const viaText = tf.via === "call" ? "调用可达" : tf.via === "reference" ? "文本引用" : "调用 + 引用";
        return `<div class="rp-test-item" ${attrs}>
          <div class="rp-test-file">${esc(tf.file)}<span class="rp-via">${viaText}</span></div>
          ${tags || more ? `<div class="rp-test-tests">${tags}${more}</div>` : ""}
        </div>`;
      }).join("")
      : '<div class="rp-empty-row">未发现直接受影响的测试</div>';

    // 受影响入口点
    const entries = res.affected_entry_points || [];
    const entriesBody = entries.length
      ? `<div class="rp-impact-list">${entries.map((e) => (
        `<div class="rp-impact-item" data-open-chunk="${esc(e.symbol_id)}" data-hl-start="${e.start_line}" data-hl-end="${e.start_line}">
          ${kindBadge("function")}
          <span class="rp-impact-item-title" title="${esc(e.title)}">${esc(e.title)}</span>
          <span class="rp-depth">深度 ${e.depth}</span>
          <span class="rp-impact-item-loc" title="${esc(e.reason)}">${esc(e.file)}:${e.start_line}</span>
        </div>`
      )).join("")}</div>`
      : '<div class="rp-empty-row">不影响已知入口点</div>';

    // 建议清单
    const checklist = [];
    if (tests.length) checklist.push(`优先运行受影响的测试文件：${tests.slice(0, 3).map((x) => x.file.split("/").pop()).join("、")}${tests.length > 3 ? " 等" : ""}`);
    if (direct.length) checklist.push(`逐一核对 ${direct.length} 个直接调用方对返回值、异常和参数的假设`);
    if (entries.length) checklist.push(`回归受影响的入口点：${entries.slice(0, 2).map((x) => x.title).join("、")}`);
    if (deps.length) checklist.push(`确认 ${deps.length} 个上游模块的 import 与调用约定未被破坏`);
    if (!checklist.length) checklist.push("没有显式调用方风险，但仍建议补充单测覆盖修改行为");
    checklist.push("修改完成后重新执行 ingest，并用本页重新对比影响面");
    const checklistBody = `<div class="rp-checklist">${checklist.map((c) => `<div class="rp-check-item"><i class="ti ti-circle-check"></i><span>${esc(c)}</span></div>`).join("")}</div>`;

    const left = `<div class="rp-impact-col">
      ${impactSection("直接调用方", "arrow-down-left", direct.length, directBody)}
      ${impactSection("间接调用方（传递闭包）", "git-fork", trans.length, transBody)}
      ${seeds.length ? impactSection("类成员（随类一起受影响）", "box-multiple", seeds.length, seedsBody) : ""}
    </div>`;
    const right = `<div class="rp-impact-col">
      ${impactSection("受影响模块", "layout-grid", mods.length, modsBody)}
      ${impactSection("依赖该模块的上游模块", "arrow-up-right", deps.length, depsBody)}
      ${impactSection("受影响测试", "test-pipe", tests.length, testsBody)}
      ${impactSection("受影响的入口点", "target", entries.length, entriesBody)}
      <div class="rp-card" style="margin-top:16px">
        <div class="rp-section-head"><div class="rp-section-title"><i class="ti ti-list-check"></i>修改前检查清单</div></div>
        ${checklistBody}
      </div>
    </div>`;

    $("#impact-result").innerHTML = top + `<div class="rp-impact-grid">${left}${right}</div>`;
  }

  // ------------------------------------------------------------------ onboarding / ingest
  async function loadDemoProject() {
    const btn = $("#onboarding-demo");
    if (!btn || btn.disabled) return;
    btn.disabled = true;
    btn.innerHTML = '<span class="rp-spinner"></span><span>正在准备示例项目…</span>';
    try {
      const res = await api("/api/projects/demo", { method: "POST" });
      state.projectId = res.project.id;
      await refreshProjects();
      state.projectId = res.project.id;
      setView("overview");
      toast("示例项目 requests 已就绪", "ok");
    } catch (e) {
      toast("加载示例失败：" + e.message, "err");
    } finally {
      btn.disabled = false;
      btn.innerHTML = '<i class="ti ti-player-play"></i><span>加载示例项目 requests</span>';
    }
  }

  async function submitIngest() {
    const path = $("#ingest-path").value.trim();
    const url = $("#ingest-url").value.trim();
    if (!path && !url) { toast("请填写本地路径或 Git URL", "err"); return; }
    const body = {
      path: path || null,
      url: url || null,
      name: $("#ingest-name").value.trim() || null,
      include_tests: $("#ingest-tests").checked,
      embed: $("#ingest-embed").checked,
    };
    const btn = $("#ingest-submit");
    btn.disabled = true;
    const prog = $("#ingest-progress");
    const txt = $("#ingest-progress-text");
    prog.hidden = false;
    txt.textContent = url
      ? "正在克隆仓库并构建索引，首次可能需要几分钟（含模型下载）…"
      : "正在解析仓库并计算向量，首次可能需要几分钟（含模型下载）…";
    try {
      const res = await api("/api/projects/ingest", { method: "POST", body: body });
      toast(`「${res.project.name}」索引完成`, "ok");
      closeModal("ingest-modal");
      state.projectId = res.project.id;
      await refreshProjects();
      setView("overview");
      $("#ingest-path").value = "";
      $("#ingest-url").value = "";
      $("#ingest-name").value = "";
    } catch (e) {
      toast("索引失败：" + e.message, "err");
    } finally {
      btn.disabled = false;
      prog.hidden = true;
    }
  }

  // ------------------------------------------------------------------ go
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
