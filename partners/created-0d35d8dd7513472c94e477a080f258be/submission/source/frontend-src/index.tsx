import "./styles.css";

const React = window.React;
const { useState, useEffect, useCallback, useRef } = React;

const STATUSES = ["待派发", "已派发", "处理中", "已完成"];
const PRIORITIES = ["P0", "P1", "P2", "P3"];
const CATEGORIES = ["功能", "缺陷", "优化", "数据", "其他"];
const PRIORITY_LABEL = { P0: "P0 紧急", P1: "P1 高", P2: "P2 中", P3: "P3 低" };
const PRIORITY_SEG = { P0: "p0", P1: "p1", P2: "p2", P3: "p3" };
const CATEGORY_SEG = { 功能: "c0", 缺陷: "c1", 优化: "c2", 数据: "c3", 其他: "c4" };
const STATUS_KEY = { 待派发: "pending", 已派发: "dispatched", 处理中: "progress", 已完成: "done" };
const EMPTY_STATS = {
  total: 0,
  pending: 0,
  inProgress: 0,
  completed: 0,
  completionRate: 0,
  totalEstimatedHours: 0,
  byStatus: { 待派发: 0, 已派发: 0, 处理中: 0, 已完成: 0 },
  byPriority: { P0: 0, P1: 0, P2: 0, P3: 0 },
  byCategory: { 功能: 0, 缺陷: 0, 优化: 0, 数据: 0, 其他: 0 },
  members: [],
  trend: [],
};

function pad2(n) { return (n < 10 ? "0" : "") + n; }

function fmtTime(value) {
  if (!value) return "";
  const d = new Date(value);
  if (isNaN(d.getTime())) return String(value).slice(0, 16).replace("T", " ");
  return pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + " " + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
}

function fmtHours(h) {
  const n = Number(h || 0);
  return Math.round(n * 10) / 10 === Math.round(n) ? String(Math.round(n)) : n.toFixed(1);
}

function jsonInit(method, body) {
  return { method: method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function readFileText(file) {
  return new Promise(function (resolve, reject) {
    if (file && typeof file.text === "function") {
      file.text().then(resolve, reject);
      return;
    }
    try {
      const reader = new FileReader();
      reader.onload = function () { resolve(String(reader.result || "")); };
      reader.onerror = function () { reject(new Error("读取文件失败，请重试")); };
      reader.readAsText(file);
    } catch (err) {
      reject(new Error("读取文件失败，请重试"));
    }
  });
}

function Modal(props) {
  const title = props.title;
  const onClose = props.onClose;
  const children = props.children;
  useEffect(function () {
    const onKey = function (e) { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", onKey);
    return function () { document.removeEventListener("keydown", onKey); };
  }, [onClose]);
  return (
    <div className="rq-overlay">
      <div className="rq-modal" role="dialog" aria-modal="true" aria-label={title}>
        <div className="rq-modal-head">
          <h2 title={title}>{title}</h2>
          <button type="button" className="rq-icon-btn" aria-label="关闭弹层" onClick={onClose}>×</button>
        </div>
        <div className="rq-modal-body">{children}</div>
      </div>
    </div>
  );
}

function Conveyor(props) {
  const stats = props.stats;
  const counts = STATUSES.map(function (s) { return stats && stats.byStatus ? stats.byStatus[s] || 0 : 0; });
  const total = counts.reduce(function (a, b) { return a + b; }, 0);
  const colors = ["var(--rq-slot-pending)", "var(--rq-slot-dispatched)", "var(--rq-slot-progress)", "var(--rq-slot-done)"];
  const W = 640;
  const pad = 10;
  const gap = 10;
  const inner = W - pad * 2 - gap * (STATUSES.length - 1);
  const raw = counts.map(function (c) { return total > 0 ? Math.max(78, (inner * c) / total) : inner / STATUSES.length; });
  const rawSum = raw.reduce(function (a, b) { return a + b; }, 0);
  const widths = raw.map(function (w) { return (w * inner) / rawSum; });
  const xs = [];
  let cursor = pad;
  widths.forEach(function (w) { xs.push(cursor); cursor += w + gap; });
  const label = total > 0
    ? "分拣槽：待派发 " + counts[0] + "，已派发 " + counts[1] + "，处理中 " + counts[2] + "，已完成 " + counts[3]
    : "分拣槽还没有需求";
  return (
    <svg className="rq-conveyor" data-signature="需求分拣台传送带" viewBox="0 0 640 96" role="img" aria-label={label}>
      <defs>
        <pattern id="rq-belt" width="18" height="18" patternUnits="userSpaceOnUse">
          <path d="M0 18 L18 0" stroke="var(--rq-line-strong)" strokeWidth="2" opacity="0.55" />
        </pattern>
      </defs>
      <rect x="6" y="66" width="628" height="18" rx="9" fill="url(#rq-belt)" stroke="var(--rq-line-strong)" strokeWidth="1" />
      {STATUSES.map(function (s, i) {
        const w = Math.max(widths[i] - 2, 24);
        return (
          <g key={s}>
            <rect x={xs[i]} y="14" width={w} height="44" rx="9" fill={colors[i]} fillOpacity="0.1" stroke={colors[i]} strokeWidth="1.2" />
            <rect x={xs[i] + 6} y="21" width={Math.max(w - 12, 12)} height="30" rx="4" fill="var(--rq-surface)" stroke={colors[i]} strokeWidth="1" />
            <circle cx={xs[i] + 15} cy="36" r="3.5" fill={colors[i]} />
            <text x={xs[i] + 23} y="40" fontSize="11" fontWeight="600" fill="var(--rq-ink)">{s}</text>
            <text x={xs[i] + w - 9} y="41" fontSize="14" fontWeight="700" textAnchor="end" fill="var(--rq-ink)">{counts[i]}</text>
            <line x1={xs[i] + w / 2} y1="58" x2={xs[i] + w / 2} y2="66" stroke={colors[i]} strokeWidth="1.4" />
            <circle cx={xs[i] + w / 2} cy="66" r="3" fill={colors[i]} />
          </g>
        );
      })}
    </svg>
  );
}

function Metric(props) {
  const ring = props.ring;
  const pct = ring != null
    ? Math.max(0, Math.min(100, ring))
    : Math.max(0, Math.min(100, Math.round((props.ratio || 0) * 100)));
  const R = 15;
  const C = 2 * Math.PI * R;
  return (
    <div className={"rq-metric rq-metric-" + props.tone}>
      <span className="rq-metric-label">{props.label}</span>
      <div className="rq-metric-row">
        <span className="rq-metric-value">{props.value}</span>
        {ring != null ? (
          <svg className="rq-ring" width="38" height="38" viewBox="0 0 38 38" role="img" aria-label={props.label + " " + pct + "%"}>
            <circle cx="19" cy="19" r={R} fill="none" stroke="var(--rq-surface-2)" strokeWidth="4" />
            <circle cx="19" cy="19" r={R} fill="none" stroke="var(--rq-primary)" strokeWidth="4" strokeLinecap="round" strokeDasharray={(C * pct) / 100 + " " + C} transform="rotate(-90 19 19)" />
          </svg>
        ) : null}
      </div>
      {ring == null ? <span className="rq-metric-bar" aria-hidden="true"><span style={{ width: pct + "%" }} /></span> : null}
      <span className="rq-metric-sub">{props.sub}</span>
    </div>
  );
}

function Distribution(props) {
  const safe = props.data || {};
  const keys = props.keys;
  const segMap = props.segMap;
  const labelMap = props.labelMap;
  const total = keys.reduce(function (a, k) { return a + (safe[k] || 0); }, 0);
  const parts = keys.map(function (k) {
    const n = safe[k] || 0;
    return { k: k, n: n, pct: total ? Math.round((n / total) * 100) : 0 };
  });
  const nameOf = function (k) { return labelMap && labelMap[k] ? labelMap[k] : k; };
  return (
    <div className="rq-chart">
      <div className="rq-chart-head">
        <h3>{props.title}</h3>
        <span className="rq-chart-total">共 {total} 条</span>
      </div>
      {total === 0 ? (
        <p className="rq-empty-note rq-empty-note-sm">暂无数据，登记需求后显示分布。</p>
      ) : (
        <React.Fragment>
          <div className="rq-stackbar" role="img" aria-label={props.title + "：" + parts.map(function (p) { return nameOf(p.k) + " " + p.n + " 条"; }).join("，")}>
            {parts.filter(function (p) { return p.n > 0; }).map(function (p) {
              return <span key={p.k} className={"rq-seg rq-seg-" + segMap[p.k]} style={{ width: (p.n / total) * 100 + "%" }} title={nameOf(p.k) + " " + p.n + " 条"} />;
            })}
          </div>
          <ul className="rq-legend">
            {parts.map(function (p) {
              return (
                <li key={p.k}>
                  <span className={"rq-dot rq-seg-" + segMap[p.k]} aria-hidden="true" />
                  {nameOf(p.k)}<strong>{p.n}</strong><span className="rq-legend-pct">{p.pct}%</span>
                </li>
              );
            })}
          </ul>
        </React.Fragment>
      )}
    </div>
  );
}

function Trend(props) {
  const list = props.trend || [];
  const max = Math.max(1, list.reduce(function (m, d) { return Math.max(m, d.created || 0, d.completed || 0); }, 0));
  const hasData = list.some(function (d) { return (d.created || 0) + (d.completed || 0) > 0; });
  return (
    <div className="rq-chart">
      <div className="rq-chart-head">
        <h3>近 7 天趋势</h3>
        <span className="rq-chart-total">登记 / 完成</span>
      </div>
      {!hasData ? (
        <p className="rq-empty-note rq-empty-note-sm">近 7 天还没有登记或完成记录。</p>
      ) : (
        <React.Fragment>
          <div className="rq-trend-bars">
            {list.map(function (d) {
              return (
                <div className="rq-trend-col" key={d.date}>
                  <div className="rq-trend-pair">
                    <span className="rq-trend-bar rq-trend-created" style={{ height: Math.round(((d.created || 0) / max) * 100) + "%" }} title={d.date + " 登记 " + (d.created || 0) + " 条"} />
                    <span className="rq-trend-bar rq-trend-done" style={{ height: Math.round(((d.completed || 0) / max) * 100) + "%" }} title={d.date + " 完成 " + (d.completed || 0) + " 条"} />
                  </div>
                  <span className="rq-trend-day">{String(d.date || "").slice(5)}</span>
                </div>
              );
            })}
          </div>
          <ul className="rq-legend">
            <li><span className="rq-dot rq-dot-created" aria-hidden="true" />登记</li>
            <li><span className="rq-dot rq-dot-done" aria-hidden="true" />完成</li>
          </ul>
        </React.Fragment>
      )}
    </div>
  );
}

function TicketArt() {
  return (
    <svg width="120" height="84" viewBox="0 0 120 84" role="img" aria-label="空的分拣台">
      <rect x="8" y="58" width="104" height="12" rx="6" fill="var(--rq-surface-2)" stroke="var(--rq-line-strong)" strokeWidth="1.2" />
      <rect x="30" y="12" width="60" height="38" rx="7" fill="var(--rq-surface)" stroke="var(--rq-primary)" strokeWidth="1.6" />
      <circle cx="42" cy="31" r="4" fill="var(--rq-primary)" />
      <line x1="52" y1="25" x2="80" y2="25" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
      <line x1="52" y1="33" x2="74" y2="33" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
      <line x1="52" y1="41" x2="66" y2="41" stroke="var(--rq-line)" strokeWidth="2" strokeLinecap="round" />
      <line x1="18" y1="70" x2="28" y2="70" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
      <line x1="44" y1="70" x2="54" y2="70" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
      <line x1="70" y1="70" x2="80" y2="70" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
      <line x1="94" y1="70" x2="104" y2="70" stroke="var(--rq-line-strong)" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

function Panel(props) {
  const partner = props.partner;
  const moduleId = props.moduleId;
  const isPreview = !!props.isPreview;
  const isActive = props.isActive;
  const dataRevision = props.dataRevision;

  const partnerFetch = useCallback(async function (path, init) {
    const errors = [];
    if (partner && partner.runtime && typeof partner.runtime.fetch === "function") {
      try { return await partner.runtime.fetch(path, init); } catch (err) { errors.push(err); }
    }
    const legacy = window.AlayaBoxPartnerRuntime;
    if (legacy && typeof legacy.partnerFetch === "function") {
      try { return await legacy.partnerFetch(moduleId, path, init); } catch (err) { errors.push(err); }
    }
    // 宿主桥在当前环境不可用时，退到同源接口路径；正式安装不会走到这里。
    if (typeof window.fetch === "function") {
      try { return await window.fetch(path, init); } catch (err) { errors.push(err); }
    }
    throw (errors.length ? errors[errors.length - 1] : new Error("当前环境无法连接需求派发台服务"));
  }, [partner, moduleId]);

  const request = useCallback(async function (path, init) {
    const response = await partnerFetch(path, init);
    let payload = null;
    let parsed = false;
    try { payload = await response.json(); parsed = true; } catch (err) { parsed = false; }
    if (!response.ok) {
      const message = (payload && (payload.detail || payload.error)) || ("请求失败（" + response.status + "）");
      const error = new Error(message);
      error.status = response.status;
      error.payload = payload;
      throw error;
    }
    if (!parsed || payload === null || typeof payload !== "object") {
      throw new Error("需求派发台服务返回了非预期内容，请重试");
    }
    return payload;
  }, [partnerFetch]);

  const [loading, setLoading] = useState(!isPreview);
  const [loadError, setLoadError] = useState("");
  const [stats, setStats] = useState(null);
  const [reqs, setReqs] = useState({ items: [], total: 0 });
  const [members, setMembers] = useState({ items: [], total: 0 });
  const [events, setEvents] = useState({ items: [], total: 0 });
  const [plan, setPlan] = useState(null);
  const [filters, setFilters] = useState({ status: "", priority: "", category: "", q: "" });
  const [kw, setKw] = useState("");
  const [tick, setTick] = useState(0);
  const [notice, setNotice] = useState(null);

  const reload = useCallback(async function () {
    if (isPreview) { setLoading(false); setLoadError(""); return; }
    try {
      const qs = new URLSearchParams();
      if (filters.status) qs.set("status", filters.status);
      if (filters.priority) qs.set("priority", filters.priority);
      if (filters.category) qs.set("category", filters.category);
      if (filters.q) qs.set("q", filters.q);
      const query = qs.toString();
      const results = await Promise.all([
        request("/stats"),
        request("/requirements" + (query ? "?" + query : "")),
        request("/members"),
        request("/events?limit=30"),
        request("/dispatch-plans/latest"),
      ]);
      setStats(results[0]);
      setReqs(results[1] || { items: [], total: 0 });
      setMembers(results[2] || { items: [], total: 0 });
      setEvents(results[3] || { items: [], total: 0 });
      setPlan(results[4] && results[4].plan ? results[4].plan : null);
      setLoadError("");
    } catch (err) {
      setLoadError((err && err.message) || "读取数据失败，请重试");
    } finally {
      setLoading(false);
    }
  }, [request, filters, isPreview]);

  useEffect(function () {
    reload();
  }, [reload, isActive, dataRevision, tick]);

  useEffect(function () {
    if (!notice) return undefined;
    const timer = setTimeout(function () { setNotice(null); }, 7000);
    return function () { clearTimeout(timer); };
  }, [notice]);

  const bump = function () { setTick(function (v) { return v + 1; }); };

  // ---------- 智能分析派发 ----------
  const [ai, setAi] = useState({ running: false, phase: "" });
  const aiController = useRef(null);
  useEffect(function () {
    return function () { if (aiController.current) aiController.current.abort(); };
  }, []);

  const runAnalysis = async function () {
    if (ai.running) return;
    if (isPreview) {
      setNotice({ tone: "info", text: "预览中不启动智能分析；安装后点击会由助手读取需求与成员生成方案。" });
      return;
    }
    if (!partner || !partner.agent || typeof partner.agent.runConversation !== "function") {
      setNotice({ tone: "bad", text: "当前环境暂不支持智能分析，请使用「问助手」或稍后重试。" });
      return;
    }
    const s0 = stats || EMPTY_STATS;
    if (!members.items || members.items.length === 0) {
      setNotice({ tone: "bad", text: "还没有团队成员，请先在「团队成员」里添加成员，再让助手分析派发。" });
      return;
    }
    if (!s0.pending) {
      setNotice({ tone: "info", text: "当前没有待派发的需求，无需生成派发方案。" });
      return;
    }
    const controller = new AbortController();
    aiController.current = controller;
    setAi({ running: true, phase: "running" });
    try {
      const outcome = await partner.agent.runConversation({
        agentBinding: { agentId: moduleId + ":assistant" },
        text: "请读取本伙伴当前所有待派发需求、团队成员（含专长、每周可承接量、在办数）与需求统计，逐条判断每条待派发需求的负责人、建议优先级和可核对理由（引用成员专长或在办负载），并调用 save_dispatch_plan 保存为待确认方案。不要直接派发，也不要改变需求状态。",
        presentation: "background",
      }, {
        signal: controller.signal,
        report: function (snapshot) {
          if (snapshot && snapshot.phase) setAi({ running: true, phase: snapshot.phase });
        },
      }, moduleId);
      if (outcome && outcome.phase === "completed") {
        await reload();
        setAi({ running: false, phase: "completed" });
        setNotice({ tone: "ok", text: "助手已完成分析，派发方案已更新，请在「派发方案」中查看并采纳。" });
      } else {
        setAi({ running: false, phase: "failed" });
        setNotice({ tone: "bad", text: "这次分析没有完成，需求数据未被改动，可以再试一次。" });
      }
    } catch (err) {
      const aborted = (err && err.name === "AbortError") || controller.signal.aborted;
      setAi({ running: false, phase: aborted ? "aborted" : "failed" });
      setNotice({ tone: "bad", text: aborted ? "已停止分析，数据未被改动。" : "分析未能完成：" + ((err && err.message) || "请稍后重试") });
    } finally {
      aiController.current = null;
    }
  };

  // ---------- 采纳派发方案 ----------
  const [planBusy, setPlanBusy] = useState("");
  const applyPlan = async function (requirementIds) {
    if (!plan || planBusy) return;
    setPlanBusy(requirementIds ? requirementIds.join(",") : "all");
    try {
      const body = requirementIds ? { planId: plan.id, requirementIds: requirementIds } : { planId: plan.id };
      const res = await request("/dispatch-plans/" + encodeURIComponent(plan.id) + "/apply", jsonInit("POST", body));
      await reload();
      if (res.alreadyApplied) {
        setNotice({ tone: "info", text: "方案 " + res.planId + " 此前已采纳，未重复派发。" });
      } else {
        const skipped = res.skipped || [];
        let text = "方案 " + res.planId + "：已派发 " + res.applied + " 条";
        if (skipped.length) {
          text += "，跳过 " + skipped.length + " 条（" + skipped.map(function (x) { return x.requirementId + " " + x.reason; }).join("；") + "）";
        }
        setNotice({ tone: skipped.length ? "info" : "ok", text: text + "。" });
      }
    } catch (err) {
      setNotice({ tone: "bad", text: (err && err.message) || "采纳失败，请重试" });
    } finally {
      setPlanBusy("");
    }
  };

  // ---------- 登记需求 ----------
  const [reqOpen, setReqOpen] = useState(false);
  const [reqForm, setReqForm] = useState({ title: "", detail: "", source: "", category: "功能", priority: "P2", estimatedHours: "" });
  const [reqErrors, setReqErrors] = useState({});
  const [reqBusy, setReqBusy] = useState(false);

  const closeReq = function () {
    if (reqBusy) return;
    setReqOpen(false);
    setReqErrors({});
  };

  const submitReq = async function (e) {
    if (e && e.preventDefault) e.preventDefault();
    if (reqBusy) return;
    const errors = {};
    const title = (reqForm.title || "").trim();
    if (!title) errors.title = "请填写需求标题：一句话说清要解决什么";
    let hours = null;
    const rawHours = String(reqForm.estimatedHours || "").trim();
    if (rawHours !== "") {
      const n = Number(rawHours);
      if (!isFinite(n) || n < 0 || n > 200) errors.estimatedHours = "预估工时需为 0 到 200 之间的数字";
      else hours = n;
    }
    if (Object.keys(errors).length) {
      setReqErrors(errors);
      return;
    }
    setReqErrors({});
    setReqBusy(true);
    try {
      const body = {
        title: title,
        detail: (reqForm.detail || "").trim(),
        source: (reqForm.source || "").trim(),
        category: reqForm.category,
        priority: reqForm.priority,
        estimatedHours: hours,
      };
      const res = await request("/requirements", jsonInit("POST", body));
      const created = res && res.requirement;
      setReqOpen(false);
      setReqForm({ title: "", detail: "", source: "", category: "功能", priority: "P2", estimatedHours: "" });
      await reload();
      setNotice({ tone: "ok", text: created ? "已登记需求 " + created.id + "「" + created.title + "」，状态：待派发" : "需求已登记。" });
    } catch (err) {
      setReqErrors({ form: (err && err.message) || "保存失败，请重试" });
    } finally {
      setReqBusy(false);
    }
  };

  // ---------- 导入清单 ----------
  const [importOpen, setImportOpen] = useState(false);
  const [importContent, setImportContent] = useState("");
  const [importFilename, setImportFilename] = useState("");
  const [importResult, setImportResult] = useState(null);
  const [importError, setImportError] = useState("");
  const [importBusy, setImportBusy] = useState(false);

  const closeImport = function () {
    if (importBusy) return;
    setImportOpen(false);
    setImportError("");
    setImportResult(null);
  };

  const onFileChange = async function (e) {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    setImportError("");
    setImportResult(null);
    if (file.size > 512 * 1024) {
      setImportError("文件过大，请控制在 512KB 以内的文本清单。");
      return;
    }
    try {
      const text = await readFileText(file);
      setImportFilename(file.name || "清单文件");
      setImportContent(text);
    } catch (err) {
      setImportError("读取文件失败，请确认它是文本清单后重试。");
    }
  };

  const submitImport = async function () {
    if (importBusy) return;
    if (!importContent || !importContent.trim()) {
      setImportError("请选择清单文件或粘贴需求文本后再开始导入。");
      return;
    }
    setImportBusy(true);
    setImportError("");
    setImportResult(null);
    try {
      const res = await request("/requirements/import", jsonInit("POST", { filename: importFilename || "粘贴文本", content: importContent }));
      setImportResult({ createdCount: res.createdCount || 0, failed: res.failed || [], total: res.total || 0, created: res.created || [] });
      await reload();
    } catch (err) {
      const payload = err && err.payload;
      if (payload && Array.isArray(payload.failed)) {
        setImportResult({ createdCount: 0, failed: payload.failed, total: payload.total || 0, created: [] });
      }
      setImportError((err && err.message) || "导入失败，请检查内容");
    } finally {
      setImportBusy(false);
    }
  };

  // ---------- 需求详情 ----------
  const [detailId, setDetailId] = useState(null);
  const [detailData, setDetailData] = useState(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [detailAction, setDetailAction] = useState("");
  const [detailFormError, setDetailFormError] = useState("");
  const [dispatchForm, setDispatchForm] = useState({ assigneeId: "", note: "" });

  const loadDetail = async function (id) {
    setDetailLoading(true);
    setDetailError("");
    try {
      const d = await request("/requirements/" + encodeURIComponent(id));
      setDetailData(d);
      const r = d && d.requirement;
      const fallback = members.items && members.items[0] ? members.items[0].id : "";
      setDispatchForm({ assigneeId: (r && r.assigneeId) || fallback, note: "" });
      setDetailFormError("");
    } catch (err) {
      setDetailError((err && err.message) || "读取需求详情失败，请重试");
    } finally {
      setDetailLoading(false);
    }
  };

  const openDetail = function (id) {
    setDetailId(id);
    setDetailData(null);
    setDetailError("");
    setDetailFormError("");
    setDetailAction("");
    loadDetail(id);
  };

  const closeDetail = function () {
    if (detailAction) return;
    setDetailId(null);
    setDetailData(null);
    setDetailError("");
    setDetailFormError("");
  };

  const detailReq = detailData && detailData.requirement ? detailData.requirement : null;

  const changeStatus = async function (status) {
    if (!detailId || detailAction) return;
    setDetailAction("status");
    setDetailFormError("");
    try {
      await request("/requirements/" + encodeURIComponent(detailId) + "/status", jsonInit("PATCH", { status: status }));
      await loadDetail(detailId);
      await reload();
      setNotice({ tone: "ok", text: detailId + " 已标记为「" + status + "」。" });
    } catch (err) {
      setDetailFormError((err && err.message) || "状态更新失败，请重试");
    } finally {
      setDetailAction("");
    }
  };

  const submitDispatch = async function (e) {
    if (e && e.preventDefault) e.preventDefault();
    if (!detailId || detailAction) return;
    if (!dispatchForm.assigneeId) {
      setDetailFormError("请选择负责人后再提交。");
      return;
    }
    setDetailAction("dispatch");
    setDetailFormError("");
    try {
      const res = await request("/requirements/" + encodeURIComponent(detailId) + "/dispatch", jsonInit("POST", { assigneeId: dispatchForm.assigneeId, note: (dispatchForm.note || "").trim() }));
      await loadDetail(detailId);
      await reload();
      const actionText = res && res.action === "reassigned" ? "已改派给 " : "已派发给 ";
      const name = res && res.requirement ? res.requirement.assigneeName : "";
      setNotice({ tone: "ok", text: detailId + " " + actionText + (name || "负责人") + "。" });
    } catch (err) {
      setDetailFormError((err && err.message) || "派发失败，请重试");
    } finally {
      setDetailAction("");
    }
  };

  // ---------- 添加成员 ----------
  const [memberForm, setMemberForm] = useState({ name: "", role: "", capacity: "5" });
  const [memberError, setMemberError] = useState("");
  const [memberFieldError, setMemberFieldError] = useState("");
  const [memberBusy, setMemberBusy] = useState(false);

  const submitMember = async function (e) {
    if (e && e.preventDefault) e.preventDefault();
    if (memberBusy) return;
    const name = (memberForm.name || "").trim();
    setMemberFieldError("");
    if (!name) {
      setMemberError("请填写成员姓名。");
      setMemberFieldError("name");
      return;
    }
    const capRaw = String(memberForm.capacity || "").trim();
    const cap = capRaw === "" ? 5 : Number(capRaw);
    if (!isFinite(cap) || Math.round(cap) !== cap || cap < 1 || cap > 20) {
      setMemberError("每周可承接量需为 1 到 20 的整数。");
      setMemberFieldError("capacity");
      return;
    }
    setMemberError("");
    setMemberBusy(true);
    try {
      const res = await request("/members", jsonInit("POST", { name: name, role: (memberForm.role || "").trim(), capacity: cap }));
      const m = res && res.member;
      setMemberForm({ name: "", role: "", capacity: "5" });
      await reload();
      setNotice({ tone: "ok", text: "已添加成员 " + (m ? m.name : name) + "，每周可承接 " + cap + " 条。" });
    } catch (err) {
      setMemberError((err && err.message) || "添加成员失败，请重试");
    } finally {
      setMemberBusy(false);
    }
  };

  const askAssistant = function () {
    if (isPreview || !partner || typeof partner.openDock !== "function") {
      setNotice({ tone: "info", text: "预览中不打开对话；安装后点「问助手」会在 Dock 打开派发助手，与页面共用同一份数据。" });
      return;
    }
    try {
      partner.openDock(moduleId, { agentBinding: { agentId: moduleId + ":assistant" } });
    } catch (err) {
      setNotice({ tone: "bad", text: "没能打开派发助手，请稍后再试。" });
    }
  };

  const submitSearch = function (e) {
    if (e && e.preventDefault) e.preventDefault();
    setFilters(function (f) {
      return { status: f.status, priority: f.priority, category: f.category, q: (kw || "").trim() };
    });
  };

  const clearFilters = function () {
    setKw("");
    setFilters({ status: "", priority: "", category: "", q: "" });
  };

  // ---------- 计算展示值 ----------
  const s = stats || EMPTY_STATS;
  const reqItems = (reqs && reqs.items) || [];
  const memberItems = (members && members.items) || [];
  const eventItems = (events && events.items) || [];
  const filtersActive = !!(filters.status || filters.priority || filters.category || filters.q);
  const heroStatus = stats
    ? "共 " + s.total + " 条需求 · 待派发 " + s.pending + " 条 · 进行中 " + s.inProgress + " 条 · 完成率 " + s.completionRate + "%"
    : "登记需求、看清分布，把每条需求派给合适的人";
  const planStatusKey = plan ? (plan.status === "已采纳" ? "applied" : plan.status === "待确认" ? "wait" : "superseded") : "wait";
  const aiText = ai.phase && ai.phase !== "running" ? "助手正在处理（" + ai.phase + "）…" : "正在读取需求与成员负载，生成派发方案…";

  return (
    <div className="rq-root" data-density="compact">
      <header className="rq-hero">
        <div className="rq-hero-top">
          <div className="rq-hero-title">
            <span className="rq-eyebrow">需求分拣台</span>
            <h1>需求派发台</h1>
            <p className="rq-hero-status">{heroStatus}</p>
          </div>
          <div className="rq-hero-actions">
            <button type="button" className="rq-btn rq-btn-primary" onClick={runAnalysis} disabled={ai.running} aria-busy={ai.running ? "true" : undefined}>
              {ai.running ? "正在分析…" : "智能分析派发"}
            </button>
            <button type="button" className="rq-btn" onClick={function () { setReqOpen(true); }}>登记需求</button>
            <button type="button" className="rq-btn" onClick={function () { setImportOpen(true); }}>导入清单</button>
            <button type="button" className="rq-btn rq-btn-quiet" onClick={askAssistant}>问助手</button>
          </div>
        </div>
        <Conveyor stats={stats} />
        {ai.running ? (
          <p className="rq-ai-status" role="status"><span className="rq-spinner" aria-hidden="true" />{aiText}</p>
        ) : null}
        {notice ? (
          <div className={"rq-notice rq-notice-" + (notice.tone || "info")} role="status">
            <span>{notice.text}</span>
            <button type="button" className="rq-notice-x" aria-label="关闭提示" onClick={function () { setNotice(null); }}>×</button>
          </div>
        ) : null}
      </header>

      <section className="rq-band" aria-label="统计汇总">
        <div className="rq-metrics">
          <Metric label="总需求" value={s.total} tone="primary" ratio={1} sub={"预估工时 " + s.totalEstimatedHours + " 小时"} />
          <Metric label="待派发" value={s.pending} tone="pending" ratio={s.total ? s.pending / s.total : 0} sub="等待分派负责人" />
          <Metric label="进行中" value={s.inProgress} tone="progress" ratio={s.total ? s.inProgress / s.total : 0} sub="已派发与处理中" />
          <Metric label="已完成" value={s.completed} tone="done" ratio={s.total ? s.completed / s.total : 0} sub="已交付关闭" />
          <Metric label="完成率" value={s.completionRate + "%"} tone="rate" ring={s.completionRate} sub="已完成 / 总需求" />
        </div>
        <div className="rq-charts">
          <Distribution title="优先级分布" data={s.byPriority} keys={PRIORITIES} segMap={PRIORITY_SEG} labelMap={PRIORITY_LABEL} />
          <Distribution title="类别分布" data={s.byCategory} keys={CATEGORIES} segMap={CATEGORY_SEG} />
          <Trend trend={s.trend} />
        </div>
      </section>

      {loadError ? (
        <div className="rq-state-error" role="alert">
          <p>读取数据失败：{loadError}</p>
          <button type="button" className="rq-btn rq-btn-small" onClick={bump}>重新读取</button>
        </div>
      ) : null}

      <div className="rq-grid">
        <main className="rq-col-main">
          <section className="rq-panel" aria-label="需求清单">
            <div className="rq-panel-head">
              <h2>需求清单</h2>
              <span className="rq-count">共 {reqs ? reqs.total : 0} 条</span>
            </div>
            <form className="rq-filters" onSubmit={submitSearch}>
              <select aria-label="按状态筛选" value={filters.status} onChange={function (e) { const v = e.target.value; setFilters(function (f) { return { status: v, priority: f.priority, category: f.category, q: f.q }; }); }}>
                <option value="">全部状态</option>
                {STATUSES.map(function (x) { return <option key={x} value={x}>{x}</option>; })}
              </select>
              <select aria-label="按优先级筛选" value={filters.priority} onChange={function (e) { const v = e.target.value; setFilters(function (f) { return { status: f.status, priority: v, category: f.category, q: f.q }; }); }}>
                <option value="">全部优先级</option>
                {PRIORITIES.map(function (x) { return <option key={x} value={x}>{x}</option>; })}
              </select>
              <select aria-label="按类别筛选" value={filters.category} onChange={function (e) { const v = e.target.value; setFilters(function (f) { return { status: f.status, priority: f.priority, category: v, q: f.q }; }); }}>
                <option value="">全部类别</option>
                {CATEGORIES.map(function (x) { return <option key={x} value={x}>{x}</option>; })}
              </select>
              <span className="rq-search">
                <input type="search" aria-label="搜索需求" placeholder="搜索标题、编号、来源或负责人" value={kw} onChange={function (e) { setKw(e.target.value); }} />
                <button type="submit" className="rq-btn rq-btn-small">搜索</button>
              </span>
              {filtersActive ? (
                <button type="button" className="rq-btn rq-btn-quiet rq-btn-small" onClick={clearFilters}>清空筛选</button>
              ) : null}
            </form>

            {loading && !stats ? (
              <div className="rq-list" role="status" aria-label="正在读取需求清单">
                <div className="rq-skel rq-skel-line" style={{ width: "42%", marginBottom: 10 }} />
                <div className="rq-skel rq-skel-block" style={{ marginBottom: 10 }} />
                <div className="rq-skel rq-skel-row" style={{ marginBottom: 8 }} />
                <div className="rq-skel rq-skel-row" style={{ marginBottom: 8 }} />
                <div className="rq-skel rq-skel-row" />
                <p className="rq-empty-note">正在读取需求清单…</p>
              </div>
            ) : reqItems.length === 0 ? (
              filtersActive ? (
                <div className="rq-empty">
                  <h3>没有符合筛选条件的需求</h3>
                  <p>当前条件下还没有记录，可以换个筛选条件或清空筛选查看全部需求。</p>
                  <div className="rq-empty-actions">
                    <button type="button" className="rq-btn rq-btn-small" onClick={clearFilters}>清空筛选</button>
                  </div>
                </div>
              ) : (
                <div className="rq-empty">
                  <TicketArt />
                  <h3>还没有需求</h3>
                  <p>登记第一条需求，或导入 TXT、CSV、JSON 清单，分拣台会按状态把每张需求票放进对应槽位。</p>
                  <div className="rq-empty-actions">
                    <button type="button" className="rq-btn rq-btn-primary rq-btn-small" onClick={function () { setReqOpen(true); }}>登记需求</button>
                    <button type="button" className="rq-btn rq-btn-small" onClick={function () { setImportOpen(true); }}>导入清单</button>
                  </div>
                </div>
              )
            ) : (
              <ul className="rq-list">
                {reqItems.map(function (r) {
                  return (
                    <li className="rq-row" key={r.id}>
                      <button type="button" className="rq-row-btn" onClick={function () { openDetail(r.id); }} title={"查看 " + r.id + " 详情"}>
                        <span className="rq-row-id">{r.id}</span>
                        <span className="rq-row-main">
                          <span className="rq-row-title" title={r.title}>{r.title}</span>
                          <span className="rq-row-sub">
                            {(r.source || "未填来源") + " · 预估 " + fmtHours(r.estimatedHours) + " 小时" + (r.assigneeName ? " · 负责人 " + r.assigneeName : "")}
                          </span>
                        </span>
                        <span className="rq-tag">{r.category}</span>
                        <span className={"rq-tag rq-prio-" + r.priority}>{r.priority}</span>
                        <span className={"rq-status rq-st-" + (STATUS_KEY[r.status] || "pending")}>{r.status}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </main>

        <aside className="rq-col-side">
          <section className="rq-panel" aria-label="派发方案">
            <div className="rq-panel-head">
              <h2>派发方案</h2>
              {plan ? <span className="rq-plan-id">{plan.id}</span> : null}
            </div>
            {loading && !stats ? (
              <div role="status" aria-label="正在读取派发方案">
                <div className="rq-skel rq-skel-line" style={{ width: "55%", marginBottom: 8 }} />
                <div className="rq-skel rq-skel-block" />
              </div>
            ) : !plan ? (
              <p className="rq-empty-note">还没有派发方案。点击「智能分析派发」，助手会读取待派发需求与成员专长、在办负载，生成带理由的建议方案。</p>
            ) : (
              <React.Fragment>
                <div className="rq-plan-meta">
                  <span className={"rq-badge rq-badge-" + planStatusKey}>{plan.status}</span>
                  <span>{plan.pendingCount} 条待确认 / 共 {plan.itemCount} 条</span>
                </div>
                <p className="rq-plan-summary">{plan.summary}</p>
                <ul className="rq-plan-items">
                  {(plan.items || []).map(function (it) {
                    const itemStatusClass = it.status === "已采纳" ? "rq-item-ok" : it.status === "已跳过" ? "rq-item-skip" : "rq-item-wait";
                    const busyThis = planBusy === it.requirementId;
                    return (
                      <li className="rq-plan-item" key={it.id}>
                        <div className="rq-plan-item-top">
                          <span className="rq-row-id">{it.requirementId}</span>
                          <span className="rq-plan-title" title={it.requirementTitle}>{it.requirementTitle}</span>
                        </div>
                        <div className="rq-plan-flow">
                          <span className="rq-plan-arrow" aria-hidden="true">→</span>
                          <span><strong>负责人 {it.assigneeName}</strong>{it.assigneeRole ? " · " + it.assigneeRole : ""}</span>
                          <span className="rq-meta-label">建议优先级</span>
                          <span className={"rq-tag rq-prio-" + it.priority}>{PRIORITY_LABEL[it.priority] || it.priority}</span>
                        </div>
                        <p className="rq-plan-reason"><span className="rq-meta-label">派发理由</span>{it.reason}</p>
                        <div className="rq-plan-item-foot">
                          <span className={"rq-item-status " + itemStatusClass}>{it.status}{it.skipReason ? "：" + it.skipReason : ""}</span>
                          {it.status === "待确认" && plan.status === "待确认" ? (
                            <button type="button" className="rq-btn rq-btn-small" onClick={function () { applyPlan([it.requirementId]); }} disabled={planBusy !== ""} aria-busy={busyThis ? "true" : undefined}>
                              {busyThis ? "正在采纳…" : "采纳并派发"}
                            </button>
                          ) : null}
                        </div>
                      </li>
                    );
                  })}
                </ul>
                {plan.status === "待确认" && plan.pendingCount > 0 ? (
                  <button type="button" className="rq-btn rq-btn-primary rq-btn-block" onClick={function () { applyPlan(null); }} disabled={planBusy !== ""} aria-busy={planBusy === "all" ? "true" : undefined}>
                    {planBusy === "all" ? "正在采纳…" : "全部采纳并派发"}
                  </button>
                ) : null}
                <p className="rq-meta-sub">生成于 {fmtTime(plan.createdAt)} · 采纳后需求变为已派发并记录派发理由</p>
              </React.Fragment>
            )}
          </section>

          <section className="rq-panel" aria-label="团队成员">
            <div className="rq-panel-head">
              <h2>团队成员</h2>
              <span className="rq-meta-sub">成员负载</span>
              <span className="rq-count">{members ? members.total : 0} 人</span>
            </div>
            {memberItems.length === 0 ? (
              <p className="rq-empty-note">还没有团队成员。在下面添加姓名、专长与每周可承接量后，助手才能按专长和负载给出派发建议。</p>
            ) : (
              <ul className="rq-member-list">
                {memberItems.map(function (m) {
                  const over = m.overloaded || m.active >= m.capacity;
                  const pct = m.capacity ? Math.min(100, Math.round((m.active / m.capacity) * 100)) : 0;
                  return (
                    <li className="rq-member" key={m.id}>
                      <div className="rq-member-top">
                        <span className="rq-member-name">{m.name}</span>
                        <span className="rq-member-role">{m.role || "未填专长"}</span>
                        {over ? <span className="rq-tag rq-prio-P0">已满载</span> : null}
                      </div>
                      <div className={"rq-loadbar" + (over ? " rq-loadbar-over" : "")} role="img" aria-label={m.name + " 在办 " + m.active + " 条，每周可承接 " + m.capacity + " 条"}>
                        <span style={{ width: pct + "%" }} />
                      </div>
                      <div className="rq-member-meta">
                        <span>在办 {m.active} 条</span>
                        <span>剩余容量 {m.remaining} 条</span>
                        <span>每周可承接 {m.capacity} 条</span>
                        {m.done ? <span>已完成 {m.done} 条</span> : null}
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
            <form className="rq-member-form" onSubmit={submitMember} noValidate>
              <h3>新增成员</h3>
              <div className="rq-form-grid">
                <label className="rq-field" htmlFor="rq-m-name">姓名
                  <input id="rq-m-name" value={memberForm.name} onChange={function (e) { setMemberForm(function (f) { return { name: e.target.value, role: f.role, capacity: f.capacity }; }); }} aria-invalid={memberFieldError === "name" ? "true" : "false"} placeholder="如：林晓" />
                </label>
                <label className="rq-field" htmlFor="rq-m-role">专长
                  <input id="rq-m-role" value={memberForm.role} onChange={function (e) { setMemberForm(function (f) { return { name: f.name, role: e.target.value, capacity: f.capacity }; }); }} placeholder="如：后端开发" />
                </label>
                <label className="rq-field" htmlFor="rq-m-cap">每周可承接
                  <input id="rq-m-cap" type="number" min="1" max="20" step="1" value={memberForm.capacity} onChange={function (e) { setMemberForm(function (f) { return { name: f.name, role: f.role, capacity: e.target.value }; }); }} aria-invalid={memberFieldError === "capacity" ? "true" : "false"} />
                </label>
              </div>
              {memberError ? <p className="rq-error" role="alert">{memberError}</p> : null}
              <button type="submit" className="rq-btn rq-btn-small" disabled={memberBusy} aria-busy={memberBusy ? "true" : undefined}>{memberBusy ? "正在添加…" : "添加成员"}</button>
            </form>
          </section>

          <section className="rq-panel" aria-label="最近动态">
            <div className="rq-panel-head">
              <h2>最近动态</h2>
              <span className="rq-count">{events ? events.total : 0} 条</span>
            </div>
            {eventItems.length === 0 ? (
              <p className="rq-empty-note">登记需求、派发与推进状态后，最近动态会显示在这里。</p>
            ) : (
              <ol className="rq-event-list">
                {eventItems.map(function (ev) {
                  const kindClass = ev.kind === "派发" || ev.kind === "改派" ? "rq-ev-disp" : ev.kind === "状态" ? "rq-ev-status" : ev.kind === "方案" ? "rq-ev-plan" : ev.kind === "跳过" ? "rq-ev-skip" : "rq-ev-tag";
                  return (
                    <li className="rq-event" key={ev.id}>
                      <span className={"rq-tag " + kindClass}>{ev.kind}</span>
                      <span className="rq-event-msg">{ev.message}</span>
                      <time className="rq-event-time">{fmtTime(ev.createdAt)}</time>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </aside>
      </div>

      {reqOpen ? (
        <Modal title="登记需求" onClose={closeReq}>
          <form className="rq-form" onSubmit={submitReq} noValidate>
            <label className="rq-field" htmlFor="rq-f-title">标题<span className="rq-req">*</span>
              <input id="rq-f-title" value={reqForm.title} onChange={function (e) { setReqForm(function (f) { return { title: e.target.value, detail: f.detail, source: f.source, category: f.category, priority: f.priority, estimatedHours: f.estimatedHours }; }); }} aria-invalid={reqErrors.title ? "true" : "false"} aria-describedby={reqErrors.title ? "rq-f-title-err" : undefined} placeholder="一句话说清要解决什么" autoFocus />
              {reqErrors.title ? <span className="rq-error" id="rq-f-title-err" role="alert">{reqErrors.title}</span> : null}
            </label>
            <label className="rq-field" htmlFor="rq-f-detail">描述
              <textarea id="rq-f-detail" rows="3" value={reqForm.detail} onChange={function (e) { setReqForm(function (f) { return { title: f.title, detail: e.target.value, source: f.source, category: f.category, priority: f.priority, estimatedHours: f.estimatedHours }; }); }} placeholder="背景、影响范围或验收期望" />
            </label>
            <div className="rq-form-grid">
              <label className="rq-field" htmlFor="rq-f-source">来源
                <input id="rq-f-source" value={reqForm.source} onChange={function (e) { setReqForm(function (f) { return { title: f.title, detail: f.detail, source: e.target.value, category: f.category, priority: f.priority, estimatedHours: f.estimatedHours }; }); }} placeholder="如：客户反馈" />
              </label>
              <label className="rq-field" htmlFor="rq-f-cat">类别
                <select id="rq-f-cat" value={reqForm.category} onChange={function (e) { setReqForm(function (f) { return { title: f.title, detail: f.detail, source: f.source, category: e.target.value, priority: f.priority, estimatedHours: f.estimatedHours }; }); }}>
                  {CATEGORIES.map(function (c) { return <option key={c} value={c}>{c}</option>; })}
                </select>
              </label>
              <label className="rq-field" htmlFor="rq-f-prio">优先级
                <select id="rq-f-prio" value={reqForm.priority} onChange={function (e) { setReqForm(function (f) { return { title: f.title, detail: f.detail, source: f.source, category: f.category, priority: e.target.value, estimatedHours: f.estimatedHours }; }); }}>
                  {PRIORITIES.map(function (p) { return <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>; })}
                </select>
              </label>
              <label className="rq-field" htmlFor="rq-f-hours">预估工时
                <input id="rq-f-hours" type="number" min="0" max="200" step="0.5" value={reqForm.estimatedHours} onChange={function (e) { setReqForm(function (f) { return { title: f.title, detail: f.detail, source: f.source, category: f.category, priority: f.priority, estimatedHours: e.target.value }; }); }} aria-invalid={reqErrors.estimatedHours ? "true" : "false"} aria-describedby={reqErrors.estimatedHours ? "rq-f-hours-err" : undefined} placeholder="可选，单位小时" />
                {reqErrors.estimatedHours ? <span className="rq-error" id="rq-f-hours-err" role="alert">{reqErrors.estimatedHours}</span> : null}
              </label>
            </div>
            {reqErrors.form ? <p className="rq-error" role="alert">{reqErrors.form}</p> : null}
            <div className="rq-form-actions">
              <button type="button" className="rq-btn rq-btn-quiet" onClick={closeReq}>取消</button>
              <button type="submit" className="rq-btn rq-btn-primary" disabled={reqBusy} aria-busy={reqBusy ? "true" : undefined}>{reqBusy ? "正在保存…" : "保存需求"}</button>
            </div>
          </form>
        </Modal>
      ) : null}

      {importOpen ? (
        <Modal title="导入清单" onClose={closeImport}>
          <p className="rq-hint">支持 TXT、MD、CSV、JSON。TXT 与 MD 每行一条；CSV 表头需包含「标题」列；JSON 为需求数组或包含 items 数组的对象。</p>
          <label className="rq-field" htmlFor="rq-import-file">选择清单文件
            <input id="rq-import-file" type="file" accept=".txt,.md,.csv,.json,text/plain,text/csv,application/json" onChange={onFileChange} />
          </label>
          {importFilename ? <p className="rq-meta-sub">已选择：{importFilename}</p> : null}
          <label className="rq-field" htmlFor="rq-import-text">粘贴需求文本
            <textarea id="rq-import-text" rows="6" value={importContent} onChange={function (e) { setImportContent(e.target.value); setImportFilename(""); setImportResult(null); setImportError(""); }} placeholder="每行一条需求标题，或粘贴 CSV / JSON 文本" />
          </label>
          {importError ? <p className="rq-error" role="alert">{importError}</p> : null}
          {importResult ? (
            <div className="rq-import-result" role="status">
              <h3>导入结果</h3>
              <p>
                <span className="rq-ok-text">成功 {importResult.createdCount} 条</span>
                <span className="rq-sep">·</span>
                <span className={importResult.failed.length ? "rq-bad-text" : ""}>失败 {importResult.failed.length} 条</span>
                <span className="rq-sep">·</span>
                <span>共 {importResult.total} 行</span>
              </p>
              {importResult.created.length ? (
                <p className="rq-meta-sub">已登记：{importResult.created.map(function (c) { return c.id; }).join("、")}</p>
              ) : null}
              {importResult.failed.length ? (
                <ul className="rq-failed-list">
                  {importResult.failed.map(function (f, i) {
                    return <li key={i}>第 {f.row} 行：{f.message}</li>;
                  })}
                </ul>
              ) : null}
              {importResult.createdCount > 0 && importResult.failed.length > 0 ? (
                <p className="rq-meta-sub">成功行已入库，修正失败行后可以再次导入。</p>
              ) : null}
            </div>
          ) : null}
          <div className="rq-form-actions">
            <button type="button" className="rq-btn rq-btn-quiet" onClick={closeImport}>关闭</button>
            <button type="button" className="rq-btn rq-btn-primary" onClick={submitImport} disabled={importBusy} aria-busy={importBusy ? "true" : undefined}>{importBusy ? "正在导入…" : "开始导入"}</button>
          </div>
        </Modal>
      ) : null}

      {detailId ? (
        <Modal title={detailReq ? detailReq.id + " " + detailReq.title : "需求详情"} onClose={closeDetail}>
          {detailLoading && !detailReq ? (
            <div role="status" aria-label="正在读取需求详情">
              <div className="rq-skel rq-skel-line" style={{ width: "50%", marginBottom: 8 }} />
              <div className="rq-skel rq-skel-block" style={{ marginBottom: 8 }} />
              <div className="rq-skel rq-skel-row" />
              <p className="rq-empty-note">正在读取需求详情…</p>
            </div>
          ) : null}
          {detailError ? (
            <div className="rq-state-error" role="alert">
              <p>{detailError}</p>
              <button type="button" className="rq-btn rq-btn-small" onClick={function () { loadDetail(detailId); }}>重试</button>
            </div>
          ) : null}
          {detailReq ? (
            <React.Fragment>
              <dl className="rq-detail-meta">
                <div className="rq-kv"><dt>状态</dt><dd><span className={"rq-status rq-st-" + (STATUS_KEY[detailReq.status] || "pending")}>{detailReq.status}</span></dd></div>
                <div className="rq-kv"><dt>优先级</dt><dd><span className={"rq-tag rq-prio-" + detailReq.priority}>{PRIORITY_LABEL[detailReq.priority] || detailReq.priority}</span></dd></div>
                <div className="rq-kv"><dt>类别</dt><dd>{detailReq.category}</dd></div>
                <div className="rq-kv"><dt>负责人</dt><dd>{detailReq.assigneeName || "未派发"}</dd></div>
                <div className="rq-kv"><dt>来源</dt><dd>{detailReq.source || "未填来源"}</dd></div>
                <div className="rq-kv"><dt>预估工时</dt><dd>{fmtHours(detailReq.estimatedHours)} 小时</dd></div>
                <div className="rq-kv"><dt>登记时间</dt><dd>{fmtTime(detailReq.createdAt)}</dd></div>
                <div className="rq-kv"><dt>最近更新</dt><dd>{fmtTime(detailReq.updatedAt)}</dd></div>
              </dl>
              {detailReq.detail ? (
                <div className="rq-detail-block">
                  <h3>描述</h3>
                  <p className="rq-detail-text">{detailReq.detail}</p>
                </div>
              ) : null}
              {detailReq.dispatchReason ? (
                <div className="rq-detail-block">
                  <h3>派发理由</h3>
                  <p className="rq-detail-reason">{detailReq.dispatchReason}</p>
                </div>
              ) : null}

              <div className="rq-detail-actions">
                {detailReq.status === "已派发" ? (
                  <button type="button" className="rq-btn rq-btn-primary rq-btn-small" onClick={function () { changeStatus("处理中"); }} disabled={detailAction !== ""} aria-busy={detailAction === "status" ? "true" : undefined}>{detailAction === "status" ? "正在更新…" : "标记处理中"}</button>
                ) : null}
                {detailReq.status === "处理中" ? (
                  <button type="button" className="rq-btn rq-btn-primary rq-btn-small" onClick={function () { changeStatus("已完成"); }} disabled={detailAction !== ""} aria-busy={detailAction === "status" ? "true" : undefined}>{detailAction === "status" ? "正在更新…" : "标记完成"}</button>
                ) : null}
                {detailReq.status === "待派发" ? <span className="rq-meta-sub">尚未派发：在下面选择负责人后即可派发。</span> : null}
                {detailReq.status === "已完成" ? <span className="rq-meta-sub">已完成的需求不可改派或变更状态。</span> : null}
              </div>

              {detailReq.status !== "已完成" ? (
                <form className="rq-dispatch-form" onSubmit={submitDispatch} noValidate>
                  <h3 className="rq-meta-label">{detailReq.status === "待派发" ? "派发给负责人" : "改派负责人"}</h3>
                  <label className="rq-field" htmlFor="rq-d-assignee">负责人<span className="rq-req">*</span>
                    <select id="rq-d-assignee" value={dispatchForm.assigneeId} onChange={function (e) { setDispatchForm(function (f) { return { assigneeId: e.target.value, note: f.note }; }); }}>
                      <option value="">选择负责人</option>
                      {memberItems.map(function (m) {
                        return <option key={m.id} value={m.id}>{m.name}{m.role ? "（" + m.role + "）" : ""} · 在办 {m.active}/{m.capacity}</option>;
                      })}
                    </select>
                  </label>
                  <label className="rq-field" htmlFor="rq-d-note">派发说明
                    <input id="rq-d-note" value={dispatchForm.note} onChange={function (e) { setDispatchForm(function (f) { return { assigneeId: f.assigneeId, note: e.target.value }; }); }} placeholder="可选，例如匹配的专长或在办负载" />
                  </label>
                  {detailFormError ? <p className="rq-error" role="alert">{detailFormError}</p> : null}
                  <div className="rq-form-actions">
                    <button type="submit" className="rq-btn rq-btn-primary rq-btn-small" disabled={detailAction !== ""} aria-busy={detailAction === "dispatch" ? "true" : undefined}>{detailAction === "dispatch" ? "正在提交…" : (detailReq.status === "待派发" ? "确认派发" : "改派")}</button>
                  </div>
                </form>
              ) : detailFormError ? <p className="rq-error" role="alert">{detailFormError}</p> : null}

              <div className="rq-detail-block">
                <h3>派发记录</h3>
                {detailData && detailData.events && detailData.events.length ? (
                  <ul className="rq-timeline">
                    {detailData.events.map(function (ev) {
                      return (
                        <li key={ev.id}>
                          <span className="rq-tag rq-ev-tag">{ev.kind}</span>
                          <span className="rq-event-msg">{ev.message}</span>
                          <time className="rq-event-time">{fmtTime(ev.createdAt)}</time>
                        </li>
                      );
                    })}
                  </ul>
                ) : (
                  <p className="rq-meta-sub">暂无登记与派发记录。</p>
                )}
              </div>
            </React.Fragment>
          ) : null}
        </Modal>
      ) : null}
    </div>
  );
}

window.AlayaBoxPartner = { Panel: Panel };
