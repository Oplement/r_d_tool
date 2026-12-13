// R&D Workbench MVP — Frontend Controller (ES Module + AG Grid Community v32)

const state = {
  appSettings: null,
  studiesList: [],
  currentStudyId: null,
  analytics: null,
  draftColumns: [],
  activeTab: "passport",
  variantQuickFilter: "all",
  gridApi: null,
};

function escapeHtml(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fmtNum(val, decimals = 2) {
  if (val === null || val === undefined || val === "" || Number.isNaN(Number(val))) {
    return "—";
  }
  const n = Number(val);
  if (Number.isInteger(n) && Math.abs(n) < 1e12) {
    return n.toLocaleString("ru-RU");
  }
  return n.toLocaleString("ru-RU", {
    minimumFractionDigits: 0,
    maximumFractionDigits: decimals,
  });
}

function showToast(msg, type = "info") {
  const box = document.getElementById("toast-container");
  const el = document.createElement("div");
  el.className = `toast ${type === "ok" ? "toast-ok" : type === "err" ? "toast-err" : ""}`;
  el.textContent = msg;
  box.appendChild(el);
  setTimeout(() => el.remove(), 3400);
}

async function apiRequest(url, options = {}) {
  const opts = { ...options };
  opts.headers = {
    Accept: "application/json",
    ...(options.body ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };
  const resp = await fetch(url, opts);
  if (!resp.ok) {
    let errText = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (typeof data.detail === "string") {
        errText = data.detail;
      } else if (Array.isArray(data.detail)) {
        errText = data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ");
      }
    } catch (_) {
      // ignore json parse error
    }
    throw new Error(errText);
  }
  if (resp.status === 204) return null;
  return resp.json();
}

// ---------- INITIALIZATION & STUDY LOADING ----------

async function loadAppSettings() {
  state.appSettings = await apiRequest("/api/settings");
}

async function loadStudiesList(preferredId = null) {
  const list = await apiRequest("/api/studies");
  state.studiesList = list;
  const sel = document.getElementById("study-select");
  sel.innerHTML = "";
  for (const s of list) {
    const opt = document.createElement("option");
    opt.value = String(s.id);
    const stdTag = s.methodology === "incose" ? "INCOSE" : "ГОСТ/РК";
    opt.textContent = `[${stdTag}] ${s.title} (${s.currency})`;
    sel.appendChild(opt);
  }

  if (list.length === 0) {
    state.currentStudyId = null;
    state.analytics = null;
    return;
  }

  const targetId =
    preferredId && list.some((s) => s.id === preferredId)
      ? preferredId
      : state.currentStudyId && list.some((s) => s.id === state.currentStudyId)
      ? state.currentStudyId
      : list[0].id;

  sel.value = String(targetId);
  await loadStudyDetail(targetId, true);
}

async function loadStudyDetail(studyId, resetDraftCols = true) {
  const data = await apiRequest(`/api/studies/${studyId}`);
  state.currentStudyId = studyId;
  applyAnalyticsState(data, resetDraftCols);
}

function applyAnalyticsState(data, resetDraftCols = false) {
  state.analytics = data;
  if (resetDraftCols) {
    state.draftColumns = structuredClone(data.columns);
    renderColumnsBuilder();
  }
  renderTopMetrics();
  renderPassportFields();
  renderVariantsGrid();
  renderTradeStudyAndTeo();
  renderRisksTable();
  renderRejectedTable();

  // Keep study selector title fresh
  const sel = document.getElementById("study-select");
  const opt = sel.querySelector(`option[value="${data.study.id}"]`);
  if (opt) {
    const stdTag = data.study.methodology === "incose" ? "INCOSE" : "ГОСТ/РК";
    opt.textContent = `[${stdTag}] ${data.study.title} (${data.study.currency})`;
  }
}

// ---------- TOPBAR & TABS ----------

function renderTopMetrics() {
  if (!state.analytics) return;
  const s = state.analytics.summary;
  const isGost = state.analytics.study.methodology !== "incose";

  const mPill = document.getElementById("metric-methodology");
  mPill.textContent = isGost ? "Стандарт: ГОСТ / РК" : "Стандарт: INCOSE / NASA";

  document.getElementById("tab-lbl-passport").textContent = isGost
    ? "1. Паспорт НИОКР (ТЗ)"
    : "1. Паспорт исследования";
  document.getElementById("tab-lbl-tradestudy").textContent = isGost
    ? "3. Карта тех. уровня и ТЭО"
    : "3. Trade Study и ТЭО";
  document.getElementById("tab-lbl-rejected").textContent = isGost
    ? "4. Протокол отсева по ТЗ"
    : "4. Отсеянные (Deal-breakers)";

  document.getElementById("metric-total").textContent = `Вариантов: ${s.total_variants}`;
  document.getElementById("metric-passed").textContent = `В конкурсе: ${s.passed_count}`;
  document.getElementById("metric-warn").textContent = `В буфере: ${s.warning_count}`;
  document.getElementById("metric-rejected").textContent = `Отсеяно: ${s.rejected_count}`;

  const wEl = document.getElementById("metric-weights");
  wEl.textContent = `Веса: ${fmtNum(s.raw_weight_sum, 1)}%`;
  wEl.className = `metric-pill ${s.weights_valid ? "pill-ok" : "pill-warn"}`;

  document.getElementById("tab-count-variants").textContent = String(s.total_variants);
  document.getElementById("tab-count-passed").textContent = String(s.passed_count);
  document.getElementById("tab-count-rejected").textContent = String(s.rejected_count);
}

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabName);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
  if (tabName === "variants" && state.gridApi) {
    setTimeout(() => {
      state.gridApi.onFilterChanged();
    }, 20);
  }
}

// ---------- TAB 1: PASSPORT & COLUMNS BUILDER ----------

function populateBaselineSelect(selectEl, variants, currentBaselineId) {
  selectEl.innerHTML = `<option value="">Авто-эталон (среднее по прошедшим)</option>`;
  for (const v of variants) {
    const opt = document.createElement("option");
    opt.value = String(v.id);
    opt.textContent = `${v.name}${v.deal_status === "rejected" ? " [отсеян]" : ""}`;
    selectEl.appendChild(opt);
  }
  selectEl.value = currentBaselineId ? String(currentBaselineId) : "";
}

function renderPassportFields() {
  if (!state.analytics) return;
  const st = state.analytics.study;
  const meth = st.methodology || "gost_kz";
  document.getElementById("inp-study-title").value = st.title || "";
  document.getElementById("inp-study-methodology").value = meth;
  document.getElementById("inp-study-author").value = st.author || "";
  document.getElementById("inp-study-currency").value = st.currency || "$";
  document.getElementById("inp-study-fx").value = st.exchange_rate_kzt ?? 500;
  document.getElementById("inp-study-horizon").value = st.horizon_years || 5;
  document.getElementById("inp-study-discount").value = st.discount_rate_pct ?? 14;
  document.getElementById("inp-study-goal").value = st.goal || "";

  document.getElementById("inp-study-org").value = st.org_name || "";
  document.getElementById("inp-study-topic-code").value = st.topic_code || "";
  document.getElementById("inp-study-udk").value = st.udk_code || "";
  document.getElementById("inp-study-approver").value = st.approver_info || "";
  document.getElementById("inp-study-funding").value = st.funding_source || "own";
  document.getElementById("inp-study-cit").value = st.cit_rate_pct ?? 20;
  document.getElementById("inp-study-vat").value = st.vat_rate_pct ?? 16;
  document.getElementById("chk-study-vat-rec").checked = st.vat_recoverable !== false;
  document.getElementById("chk-study-niokr-shield").checked = st.niokr_tax_incentive !== false;

  populateBaselineSelect(
    document.getElementById("inp-study-baseline"),
    state.analytics.variants,
    st.baseline_variant_id
  );
  document
    .getElementById("gost-passport-fields")
    .classList.toggle("hidden", meth !== "gost_kz");

  const created = st.created_at ? new Date(st.created_at).toLocaleString("ru-RU") : "";
  const updated = st.updated_at ? new Date(st.updated_at).toLocaleString("ru-RU") : "";
  document.getElementById("passport-timestamps").textContent = created
    ? `Создано: ${created} · Обновлено: ${updated}`
    : "";
}

async function savePassportFields() {
  if (!state.currentStudyId) return;
  const title = document.getElementById("inp-study-title").value.trim();
  if (!title) {
    showToast("Название исследования не может быть пустым", "err");
    return;
  }
  const discRaw = parseFloat(document.getElementById("inp-study-discount").value || "14");
  const fxRaw = parseFloat(document.getElementById("inp-study-fx").value || "500");
  const citRaw = parseFloat(document.getElementById("inp-study-cit").value || "20");
  const vatRaw = parseFloat(document.getElementById("inp-study-vat").value || "16");
  const baseVal = document.getElementById("inp-study-baseline").value;

  const newCur = document.getElementById("inp-study-currency").value;
  const oldCur = state.analytics?.study?.currency;
  const shouldRescale =
    (oldCur === "$" && newCur === "₸") || (oldCur === "₸" && newCur === "$");

  const payload = {
    title,
    methodology: document.getElementById("inp-study-methodology").value,
    author: document.getElementById("inp-study-author").value.trim(),
    org_name: document.getElementById("inp-study-org").value.trim(),
    topic_code: document.getElementById("inp-study-topic-code").value.trim(),
    udk_code: document.getElementById("inp-study-udk").value.trim(),
    approver_info: document.getElementById("inp-study-approver").value.trim(),
    funding_source: document.getElementById("inp-study-funding").value,
    baseline_variant_id: baseVal ? parseInt(baseVal, 10) : null,
    clear_baseline_variant: !baseVal,
    currency: newCur,
    exchange_rate_kzt: Math.max(1, Number.isFinite(fxRaw) ? fxRaw : 500),
    rescale_teo_on_currency_change: shouldRescale,
    horizon_years: Math.max(1, parseInt(document.getElementById("inp-study-horizon").value || "5", 10)),
    discount_rate_pct: Math.max(0, Math.min(100, Number.isFinite(discRaw) ? discRaw : 14)),
    cit_rate_pct: Math.max(0, Math.min(60, Number.isFinite(citRaw) ? citRaw : 20)),
    vat_rate_pct: Math.max(0, Math.min(50, Number.isFinite(vatRaw) ? vatRaw : 16)),
    vat_recoverable: document.getElementById("chk-study-vat-rec").checked,
    niokr_tax_incentive: document.getElementById("chk-study-niokr-shield").checked,
    goal: document.getElementById("inp-study-goal").value,
  };
  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    applyAnalyticsState(updated, false);
    showToast("Реквизиты исследования сохранены", "ok");
  } catch (err) {
    showToast(err.message, "err");
  }
}

function updateDraftWeightsBadge() {
  const activeCols = state.draftColumns.filter(
    (c) => c.is_scoring && (c.data_type === "number" || c.data_type === "formula")
  );
  const sum = activeCols.reduce((acc, c) => acc + (parseFloat(c.weight_pct) || 0), 0);
  const badge = document.getElementById("weights-sum-badge");
  const warnBanner = document.getElementById("columns-warning-banner");

  const valid = activeCols.length === 0 || Math.abs(sum - 100) < 0.01;
  badge.textContent = `Сумма весов: ${fmtNum(sum, 1)}%`;
  badge.className = `status-badge ${valid ? "badge-ok" : "badge-warn"}`;

  if (!valid) {
    warnBanner.textContent = `Внимание: сумма весов активных критериев равна ${fmtNum(
      sum,
      1
    )}% (≠ 100%). При расчёте Trade Study веса будут автоматически нормализованы пропорционально их долям.`;
    warnBanner.classList.remove("hidden");
  } else {
    warnBanner.classList.add("hidden");
  }
}

function renderColumnsBuilder() {
  const tbody = document.getElementById("columns-builder-tbody");
  tbody.innerHTML = "";
  document.getElementById("columns-error-banner").classList.add("hidden");

  state.draftColumns.forEach((col, idx) => {
    const tr = document.createElement("tr");
    const isText = col.data_type === "text";
    const isFormula = col.data_type === "formula";
    const op = isText ? "none" : col.limit_op || "none";
    const enableMin = !isText && (op === ">=" || op === "between");
    const enableMax = !isText && (op === "<=" || op === "between");

    tr.innerHTML = `
      <td class="center">
        <button type="button" class="btn-icon" data-act="up" data-idx="${idx}" title="Выше" ${idx === 0 ? "disabled" : ""}>↑</button>
        <button type="button" class="btn-icon" data-act="down" data-idx="${idx}" title="Ниже" ${idx === state.draftColumns.length - 1 ? "disabled" : ""}>↓</button>
      </td>
      <td><input type="text" class="cell-inp" data-field="key" data-idx="${idx}" value="${escapeHtml(col.key)}" /></td>
      <td><input type="text" class="cell-inp" data-field="label" data-idx="${idx}" value="${escapeHtml(col.label)}" /></td>
      <td>
        <select class="cell-inp" data-field="data_type" data-idx="${idx}">
          <option value="number" ${col.data_type === "number" ? "selected" : ""}>number</option>
          <option value="formula" ${col.data_type === "formula" ? "selected" : ""}>formula</option>
          <option value="text" ${col.data_type === "text" ? "selected" : ""}>text</option>
        </select>
      </td>
      <td><input type="text" class="cell-inp" data-field="unit" data-idx="${idx}" value="${escapeHtml(col.unit || "")}" placeholder="—" /></td>
      <td>
        <input type="text" class="cell-inp ${isFormula ? "cell-formula" : ""}" data-field="formula_expr" data-idx="${idx}"
          value="${escapeHtml(col.formula_expr || "")}"
          placeholder="${isFormula ? "={price}/{weight}" : "—"}"
          ${isFormula ? "" : "disabled"} />
      </td>
      <td>
        <select class="cell-inp" data-field="limit_op" data-idx="${idx}" ${isText ? "disabled" : ""}>
          <option value="none" ${op === "none" ? "selected" : ""}>нет</option>
          <option value="<=" ${op === "<=" ? "selected" : ""}>&lt;= (не более)</option>
          <option value=">=" ${op === ">=" ? "selected" : ""}>&gt;= (не менее)</option>
          <option value="between" ${op === "between" ? "selected" : ""}>[min; max]</option>
        </select>
      </td>
      <td>
        <input type="number" step="any" class="cell-inp num-right" data-field="limit_min" data-idx="${idx}"
          value="${col.limit_min !== null && col.limit_min !== undefined ? col.limit_min : ""}"
          ${enableMin ? "" : "disabled"} />
      </td>
      <td>
        <input type="number" step="any" class="cell-inp num-right" data-field="limit_max" data-idx="${idx}"
          value="${col.limit_max !== null && col.limit_max !== undefined ? col.limit_max : ""}"
          ${enableMax ? "" : "disabled"} />
      </td>
      <td>
        <input type="number" step="1" min="0" max="100" class="cell-inp num-right" data-field="warn_margin_pct" data-idx="${idx}"
          value="${col.warn_margin_pct ?? 10}" ${isText || op === "none" ? "disabled" : ""} />
      </td>
      <td class="center">
        <input type="checkbox" data-field="is_scoring" data-idx="${idx}" ${col.is_scoring && !isText ? "checked" : ""} ${isText ? "disabled" : ""} />
      </td>
      <td>
        <select class="cell-inp" data-field="score_direction" data-idx="${idx}" ${isText || !col.is_scoring ? "disabled" : ""}>
          <option value="max" ${col.score_direction === "max" ? "selected" : ""}>Больше — лучше ↑</option>
          <option value="min" ${col.score_direction === "min" ? "selected" : ""}>Меньше — лучше ↓</option>
        </select>
      </td>
      <td>
        <input type="number" step="0.5" min="0" max="100" class="cell-inp num-right" data-field="weight_pct" data-idx="${idx}"
          value="${col.weight_pct ?? 0}" ${isText || !col.is_scoring ? "disabled" : ""} />
      </td>
      <td class="center">
        <button type="button" class="btn-icon" data-act="del" data-idx="${idx}" title="Удалить столбец">✕</button>
      </td>
    `;
    tbody.appendChild(tr);
  });

  updateDraftWeightsBadge();
}

function addDraftColumn(dataType = "number") {
  const n = state.draftColumns.length + 1;
  let key = `param_${n}`;
  const existingKeys = new Set(state.draftColumns.map((c) => c.key));
  let counter = n;
  while (existingKeys.has(key)) {
    counter += 1;
    key = `param_${counter}`;
  }

  state.draftColumns.push({
    id: null,
    order_index: state.draftColumns.length,
    key,
    label:
      dataType === "formula"
        ? `Индекс ${counter}`
        : dataType === "text"
        ? `Примечание ${counter}`
        : `Параметр ${counter}`,
    data_type: dataType,
    unit: dataType === "text" ? "—" : "",
    formula_expr: dataType === "formula" ? "={trl}*10" : null,
    limit_op: "none",
    limit_min: null,
    limit_max: null,
    warn_margin_pct: 10.0,
    is_scoring: false,
    score_direction: "max",
    weight_pct: 0.0,
  });
  renderColumnsBuilder();
}

function normalizeDraftWeights() {
  const active = state.draftColumns.filter(
    (c) => c.is_scoring && (c.data_type === "number" || c.data_type === "formula")
  );
  if (active.length === 0) {
    showToast("Нет активных критериев с галочкой «Рейт.»", "err");
    return;
  }
  const sum = active.reduce((acc, c) => acc + (parseFloat(c.weight_pct) || 0), 0);
  if (sum <= 0) {
    const eq = Math.floor((100 / active.length) * 10) / 10;
    let rem = 100;
    active.forEach((c, i) => {
      c.weight_pct = i === active.length - 1 ? Number(rem.toFixed(1)) : eq;
      rem -= eq;
    });
  } else {
    let rem = 100;
    active.forEach((c, i) => {
      if (i === active.length - 1) {
        c.weight_pct = Number(Math.max(0, rem).toFixed(1));
      } else {
        const w = Number((((parseFloat(c.weight_pct) || 0) / sum) * 100).toFixed(1));
        c.weight_pct = w;
        rem -= w;
      }
    });
  }
  renderColumnsBuilder();
}

async function saveColumnsSchema() {
  if (!state.currentStudyId) return;
  const errBanner = document.getElementById("columns-error-banner");
  errBanner.classList.add("hidden");

  const payloadCols = state.draftColumns.map((c, idx) => ({
    id: c.id || null,
    order_index: idx,
    key: String(c.key || "").trim(),
    label: String(c.label || "").trim(),
    data_type: c.data_type,
    unit: String(c.unit || "").trim(),
    formula_expr: c.data_type === "formula" ? String(c.formula_expr || "").trim() : null,
    limit_op: c.data_type === "text" ? "none" : c.limit_op || "none",
    limit_min:
      c.limit_min === "" || c.limit_min === null || c.limit_min === undefined
        ? null
        : Number(c.limit_min),
    limit_max:
      c.limit_max === "" || c.limit_max === null || c.limit_max === undefined
        ? null
        : Number(c.limit_max),
    warn_margin_pct: Number(c.warn_margin_pct ?? 10),
    is_scoring: Boolean(c.is_scoring && c.data_type !== "text"),
    score_direction: c.score_direction || "max",
    weight_pct: Number(c.weight_pct ?? 0),
  }));

  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}/columns`, {
      method: "PUT",
      body: JSON.stringify({ columns: payloadCols }),
    });
    applyAnalyticsState(updated, true);
    showToast("Схема характеристик успешно применена", "ok");
  } catch (err) {
    errBanner.textContent = `Ошибка схемы столбцов: ${err.message}`;
    errBanner.classList.remove("hidden");
    showToast(err.message, "err");
  }
}

// ---------- TAB 2: VARIANTS DATABASE (AG GRID) ----------

function formatLimitHint(col) {
  const op = col.limit_op || "none";
  if (op === "<=" && col.limit_max !== null) return ` [≤${col.limit_max}]`;
  if (op === ">=" && col.limit_min !== null) return ` [≥${col.limit_min}]`;
  if (op === "between" && col.limit_min !== null && col.limit_max !== null) {
    return ` [${col.limit_min}..${col.limit_max}]`;
  }
  return "";
}

function buildAgGridColumnDefs(columns) {
  const defs = [
    {
      headerName: "",
      checkboxSelection: true,
      headerCheckboxSelection: false,
      width: 34,
      maxWidth: 34,
      pinned: "left",
      sortable: false,
      filter: false,
      resizable: false,
    },
    {
      headerName: "Название варианта",
      field: "name",
      pinned: "left",
      minWidth: 195,
      editable: true,
      filter: "agTextColumnFilter",
      floatingFilter: true,
      cellStyle: { fontWeight: "600" },
    },
    {
      headerName: "Производитель",
      field: "vendor",
      minWidth: 135,
      editable: true,
      filter: "agTextColumnFilter",
      floatingFilter: true,
    },
    {
      headerName: state.analytics?.study?.methodology === "incose" ? "TRL" : "УГТ",
      field: "trl",
      width: 74,
      editable: true,
      filter: "agNumberColumnFilter",
      floatingFilter: true,
      type: "numericColumn",
      valueParser: (params) => {
        if (params.newValue === "" || params.newValue === null) return null;
        const n = parseInt(params.newValue, 10);
        if (Number.isNaN(n)) return params.oldValue;
        return Math.min(9, Math.max(1, n));
      },
    },
    {
      headerName: "Статус отсева",
      field: "deal_status",
      width: 138,
      editable: false,
      filter: "agTextColumnFilter",
      floatingFilter: true,
      tooltipValueGetter: (p) => {
        if (!p.data) return "";
        const reasons = [
          ...(p.data.violation_reasons || []),
          ...(p.data.warning_reasons || []),
        ];
        return reasons.join(" | ") || "Все ограничения выполнены";
      },
      cellRenderer: (p) => {
        if (!p.data) return "";
        if (p.value === "rejected") {
          return `<span class="status-badge badge-bad" title="${escapeHtml(p.data.rejection_summary)}">Отсеян (${p.data.violation_reasons.length})</span>`;
        }
        if (p.value === "warning") {
          return `<span class="status-badge badge-warn">Буфер / Нет данных</span>`;
        }
        return `<span class="status-badge badge-ok">Проходит</span>`;
      },
    },
  ];

  for (const col of columns) {
    const unitPart = col.unit && col.unit !== "—" ? `, ${col.unit}` : "";
    const fxTag = col.data_type === "formula" ? "fx " : "";
    const limHint = formatLimitHint(col);
    const headerTitle = `${fxTag}${col.label}${unitPart}${limHint}`;
    const isNumeric = col.data_type === "number" || col.data_type === "formula";

    defs.push({
      headerName: headerTitle,
      headerTooltip:
        col.data_type === "formula"
          ? `${col.label} (${col.formula_expr})`
          : `${col.label}${unitPart}${limHint}`,
      colId: `dyn_${col.key}`,
      minWidth: 118,
      editable: col.data_type !== "formula",
      filter: isNumeric ? "agNumberColumnFilter" : "agTextColumnFilter",
      floatingFilter: true,
      type: isNumeric ? "numericColumn" : undefined,
      valueGetter: (p) => (p.data && p.data.values ? p.data.values[col.key] : null),
      valueSetter: (p) => {
        if (col.data_type === "formula") return false;
        if (!p.data._pendingValues) p.data._pendingValues = {};
        if (col.data_type === "number") {
          const raw = p.newValue;
          if (raw === "" || raw === null || raw === undefined) {
            p.data._pendingValues[col.key] = null;
          } else {
            const parsed = Number(String(raw).replace(",", "."));
            if (Number.isNaN(parsed) || !Number.isFinite(parsed)) {
              showToast(`Введите корректное число для «${col.label}»`, "err");
              return false;
            }
            p.data._pendingValues[col.key] = parsed;
          }
        } else {
          p.data._pendingValues[col.key] = p.newValue === null ? "" : String(p.newValue);
        }
        p.data._editedDynamicKey = col.key;
        return true;
      },
      valueFormatter: (p) => {
        if (col.data_type === "text") {
          return p.value || "";
        }
        if (p.value === null || p.value === undefined || p.value === "") {
          return "—";
        }
        return fmtNum(p.value, 3);
      },
      cellClass: (p) => {
        const classes = [];
        if (isNumeric) classes.push("num-right");
        if (col.data_type === "formula") classes.push("cell-formula");
        const st = p.data?.cell_status?.[col.key];
        if (st === "violation") classes.push("cell-violation");
        else if (st === "warning") classes.push("cell-warning");
        return classes.join(" ");
      },
    });
  }

  defs.push(
    {
      headerName: "Источник (URL)",
      field: "source_url",
      minWidth: 145,
      editable: true,
      filter: "agTextColumnFilter",
      floatingFilter: true,
    },
    {
      headerName: "Примечания",
      field: "notes",
      minWidth: 180,
      editable: true,
      filter: "agTextColumnFilter",
      floatingFilter: true,
    }
  );

  return defs;
}

function ensureVariantsGridInitialized() {
  if (state.gridApi) return;
  const gridDiv = document.getElementById("variants-grid");
  const gridOptions = {
    rowHeight: 28,
    headerHeight: 30,
    floatingFiltersHeight: 26,
    rowSelection: "single",
    animateRows: false,
    suppressMovableColumns: true,
    enableBrowserTooltips: true,
    getRowId: (params) => String(params.data.id),
    defaultColDef: {
      sortable: true,
      resizable: true,
      flex: 1,
    },
    isExternalFilterPresent: () => state.variantQuickFilter !== "all",
    doesExternalFilterPass: (node) => {
      if (!node.data) return true;
      const st = node.data.deal_status;
      if (state.variantQuickFilter === "passed_all") return st !== "rejected";
      if (state.variantQuickFilter === "warning") return st === "warning";
      if (state.variantQuickFilter === "rejected") return st === "rejected";
      return true;
    },
    onCellValueChanged: async (event) => {
      if (!state.currentStudyId || !event.data) return;
      const row = event.data;
      const field = event.colDef.field;
      const payload = {};

      if (field === "name") {
        if (!String(row.name || "").trim()) {
          showToast("Название варианта не может быть пустым", "err");
          await loadStudyDetail(state.currentStudyId, false);
          return;
        }
        payload.name = String(row.name).trim();
      } else if (field === "vendor") {
        payload.vendor = String(row.vendor || "");
      } else if (field === "trl") {
        if (row.trl === null || row.trl === "" || row.trl === undefined) {
          payload.clear_trl = true;
        } else {
          payload.trl = Number(row.trl);
        }
      } else if (field === "source_url") {
        payload.source_url = String(row.source_url || "");
      } else if (field === "notes") {
        payload.notes = String(row.notes || "");
      } else if (row._pendingValues) {
        payload.values = { ...row._pendingValues };
        delete row._pendingValues;
      } else {
        return;
      }

      try {
        const updated = await apiRequest(
          `/api/studies/${state.currentStudyId}/variants/${row.id}`,
          {
            method: "PATCH",
            body: JSON.stringify(payload),
          }
        );
        applyAnalyticsState(updated, false);
      } catch (err) {
        showToast(err.message, "err");
        await loadStudyDetail(state.currentStudyId, false);
      }
    },
  };

  state.gridApi = window.agGrid.createGrid(gridDiv, gridOptions);
}

function renderVariantsGrid() {
  if (!state.analytics) return;
  ensureVariantsGridInitialized();
  const colDefs = buildAgGridColumnDefs(state.analytics.columns);
  const rows = structuredClone(state.analytics.variants);
  state.gridApi.setGridOption("columnDefs", colDefs);
  state.gridApi.setGridOption("rowData", rows);
  state.gridApi.onFilterChanged();
}

async function addNewVariant() {
  if (!state.currentStudyId || !state.analytics) return;
  const nextNum = state.analytics.variants.length + 1;
  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}/variants`, {
      method: "POST",
      body: JSON.stringify({
        name: `Новый вариант #${nextNum}`,
        vendor: "",
        trl: 6,
        values: {},
      }),
    });
    applyAnalyticsState(updated, false);
    showToast("Добавлен новый вариант (дважды кликните по ячейке для ввода)", "ok");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function duplicateSelectedVariant() {
  if (!state.currentStudyId || !state.gridApi) return;
  const sel = state.gridApi.getSelectedRows();
  if (!sel || sel.length === 0) {
    showToast("Выберите строку варианта в таблице", "err");
    return;
  }
  try {
    const updated = await apiRequest(
      `/api/studies/${state.currentStudyId}/variants/${sel[0].id}/duplicate`,
      { method: "POST" }
    );
    applyAnalyticsState(updated, false);
    showToast("Вариант продублирован", "ok");
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function deleteSelectedVariant() {
  if (!state.currentStudyId || !state.gridApi) return;
  const sel = state.gridApi.getSelectedRows();
  if (!sel || sel.length === 0) {
    showToast("Выберите строку варианта для удаления", "err");
    return;
  }
  if (!confirm(`Удалить вариант «${sel[0].name}»?`)) return;
  try {
    const updated = await apiRequest(
      `/api/studies/${state.currentStudyId}/variants/${sel[0].id}`,
      { method: "DELETE" }
    );
    applyAnalyticsState(updated, false);
    showToast("Вариант удалён", "ok");
  } catch (err) {
    showToast(err.message, "err");
  }
}

// ---------- TAB 3: TRADE STUDY, TEO & RISKS ----------

function fundingLabel(code) {
  const map = {
    sgd_1pct: "1% СГД недропользователей",
    own: "Собственные средства",
    science_fund: "Грант АО «Фонд науки»",
    samruk: "АО «ФНБ «Самрук-Казына»",
  };
  return map[code] || "Собственные средства";
}

function renderTradeStudyAndTeo() {
  if (!state.analytics) return;
  const ts = state.analytics.trade_study;
  const teo = state.analytics.teo;
  const st = state.analytics.study;
  const isGost = st.methodology !== "incose";
  const trlLabel = isGost ? "УГТ" : "TRL";
  const activeFinalistSet = new Set(st.active_finalist_ids || []);

  document.getElementById("block-a-title").textContent = isGost
    ? "Блок А. Карта технического уровня и качества продукции (Квалиметрия ГОСТ 2.116-84)"
    : "Блок А. Матрица релевантности (Trade Study — Min-Max нормализация)";

  const baseWrap = document.getElementById("baseline-quick-wrap");
  baseWrap.classList.toggle("hidden", !isGost);
  if (isGost) {
    populateBaselineSelect(
      document.getElementById("sel-ts-baseline"),
      state.analytics.variants,
      st.baseline_variant_id
    );
  }

  document.getElementById("ts-candidates-badge").textContent = `Допущено: ${ts.ranking.length}`;

  const warnEl = document.getElementById("ts-weight-warning");
  if (!ts.weights_valid && ts.scoring_columns.length > 0) {
    warnEl.textContent = `Сумма коэффициентов весомости составляет ${fmtNum(
      ts.raw_weight_sum,
      1
    )}% (≠ 100%). Расчёт выполнен с авто-нормализацией весов до 100%.`;
    warnEl.classList.remove("hidden");
  } else if (ts.scoring_columns.length === 0) {
    warnEl.textContent =
      "В Паспорте исследования не отмечено ни одного критерия для оценки (колонка «Рейт.»).";
    warnEl.classList.remove("hidden");
  } else {
    warnEl.classList.add("hidden");
  }

  // Render Block A Table (GOST 2.116 Qualimetry vs INCOSE Min-Max)
  const thead = document.getElementById("trade-study-thead");
  const tbody = document.getElementById("trade-study-tbody");

  let headHtml = `<tr>
    <th style="width:52px" class="center">Место</th>
    <th style="width:54px" class="center" title="Выбрать кандидата для расчёта ТЭО (до 3 финалистов)">В ТЭО</th>
    <th style="min-width:205px">Наименование варианта</th>
    <th style="width:50px" class="center">${trlLabel}</th>
    <th style="width:175px">${
      isGost ? "Тех. уровень К<sub>ту</sub> (ГОСТ 2.116)" : "Итоговый балл (0–100)"
    }</th>`;

  for (const sc of ts.scoring_columns) {
    const dirArrow = sc.score_direction === "max" ? "↑" : "↓";
    const unitPart = sc.unit && sc.unit !== "—" ? `, ${sc.unit}` : "";
    const baseSub =
      isGost && sc.baseline_val !== null && sc.baseline_val !== undefined
        ? ` · эталон ${fmtNum(sc.baseline_val, 2)}`
        : "";
    headHtml += `<th class="num-right">
      ${escapeHtml(sc.label)}${escapeHtml(unitPart)} ${dirArrow}
      <span class="sub-norm">вес ${fmtNum(sc.normalized_weight_pct, 1)}%${escapeHtml(baseSub)}</span>
    </th>`;
  }
  headHtml += `</tr>`;
  thead.innerHTML = headHtml;

  if (ts.ranking.length === 0) {
    tbody.innerHTML = `<tr><td colspan="${5 + ts.scoring_columns.length}" class="center">Нет вариантов, соответствующих обязательным требованиям ТЗ.</td></tr>`;
  } else {
    tbody.innerHTML = ts.ranking
      .map((item) => {
        const rClass = item.rank <= 3 ? `rank-${item.rank}` : "";
        const trClass = item.is_top3 ? "row-top3" : "";
        const checked = activeFinalistSet.has(item.variant_id) ? "checked" : "";

        let cells = "";
        for (const sc of ts.scoring_columns) {
          const rawVal = item.values[sc.key];
          const norm = item.norm_scores[sc.key] ?? 0;
          const contrib = item.weighted_contributions[sc.key] ?? 0;
          const isMissing = rawVal === null || rawVal === undefined;
          const subText = isGost
            ? `q=${norm.toFixed(2)} (+${contrib.toFixed(2)})`
            : `n=${norm.toFixed(2)} (+${contrib.toFixed(1)})`;
          cells += `<td class="num-right ${isMissing ? "cell-warning" : ""}">
            <div>${isMissing ? "Нет данных" : fmtNum(rawVal, 3)}</div>
            <span class="sub-norm">${subText}</span>
          </td>`;
        }

        let scoreHtml;
        if (isGost) {
          const ktu = item.k_tu ?? 0;
          const vBadgeClass =
            ktu > 1.02 ? "badge-ok" : ktu >= 0.98 ? "" : "badge-warn";
          scoreHtml = `<div>
            <strong>К<sub>ту</sub> = ${ktu.toFixed(3)}</strong>
            <span class="sub-norm"><span class="status-badge ${vBadgeClass}" style="font-size:10px;padding:0 5px">${escapeHtml(
              item.gost_verdict
            )}</span></span>
          </div>`;
        } else {
          const pctWidth = Math.max(0, Math.min(100, item.total_score));
          scoreHtml = `<div class="score-bar-wrap">
            <strong>${item.total_score.toFixed(1)}</strong>
            <div class="score-bar-track"><div class="score-bar-fill" style="width:${pctWidth}%"></div></div>
          </div>`;
        }

        const baseTag =
          isGost && item.is_baseline
            ? ` <span class="status-badge badge-warn" style="font-size:10px;padding:0 5px">★ Базовый образец</span>`
            : "";

        return `<tr class="${trClass}">
          <td class="center"><span class="rank-badge ${rClass}">#${item.rank}</span></td>
          <td class="center">
            <input type="checkbox" class="chk-finalist" data-vid="${item.variant_id}" ${checked} />
          </td>
          <td>
            <strong>${escapeHtml(item.name)}</strong>${baseTag}
            ${item.vendor ? `<span class="sub-norm">${escapeHtml(item.vendor)}</span>` : ""}
          </td>
          <td class="center">${item.trl ?? "—"}</td>
          <td>${scoreHtml}</td>
          ${cells}
        </tr>`;
      })
      .join("");
  }

  // Render Block B: TEO (GOST / Republic of Kazakhstan vs International INCOSE)
  document.getElementById("block-b-title").textContent = isGost
    ? "Блок Б. Смета НИОКР и расчёт экономической эффективности внедрения (ГОСТ / НК РК)"
    : "Блок Б. Сравнительный калькулятор ТЭО финалистов (LCC / DCF: NPV, rNPV, IRR, PI, DPP / Cost-Effectiveness)";

  const taxPill = document.getElementById("teo-tax-pill");
  document.getElementById("teo-gost-cur-wrap").classList.toggle("hidden", !isGost);
  document.getElementById("teo-gost-fx-wrap").classList.toggle("hidden", !isGost);
  if (isGost) {
    const curSel = document.getElementById("sel-teo-currency");
    if (teo.currency === "$" || teo.currency === "₸") {
      curSel.value = teo.currency;
    }
    document.getElementById("inp-teo-fx").value = teo.exchange_rate_kzt ?? 500;
    const vatNote = teo.vat_recoverable
      ? `НДС ${fmtNum(teo.vat_rate_pct, 1)}% (в зачёт)`
      : `НДС ${fmtNum(teo.vat_rate_pct, 1)}% (в КВ)`;
    const shieldNote = teo.niokr_tax_incentive ? " · Льгота НИОКР НК РК" : "";
    taxPill.textContent = `Бивалютный ($ + ₸ по ${fmtNum(teo.exchange_rate_kzt ?? 500, 0)} ₸/$) · КПН ${fmtNum(
      teo.cit_rate_pct,
      1
    )}% · ${vatNote}${shieldNote}`;
    taxPill.classList.remove("hidden");
  } else {
    taxPill.classList.add("hidden");
  }

  document.getElementById("teo-helper-note").textContent = isGost
    ? "Бивалютный расчёт ГОСТ НИОКР для РК (по умолчанию в $, параллельный пересчёт в тенге ₸ по курсу USD/KZT): приведённые затраты З_пр, интегральный показатель I_кач (ГОСТ 2.116), ЧДД, ВНД и ИД после КПН с учётом вычетов на НИОКР по НК РК и доли ВЦ (%)."
    : "Финалисты формируются из Топ-3 рейтинга (или вручную галочкой «В ТЭО» выше). Калькулятор сочетает инженерную экономику ЖЦ (NASA/INCOSE LCC, Cost-Effectiveness, Парето-фронт) и инвестиционный DCF-анализ с поправкой на R&D-риск (Stage-Gate rNPV).";

  document.getElementById("inp-teo-horizon").value = teo.horizon_years;
  document.getElementById("inp-teo-discount").value = teo.discount_rate_pct ?? (isGost ? 16 : 12);
  const modeBadge = document.getElementById("teo-mode-badge");
  const resetBtn = document.getElementById("btn-reset-finalists");
  if (teo.is_manual_finalists) {
    modeBadge.textContent = "Ручной выбор финалистов";
    modeBadge.className = "status-badge badge-warn";
    resetBtn.classList.remove("hidden");
  } else {
    modeBadge.textContent = "Авто Топ-3";
    modeBadge.className = "status-badge badge-ok";
    resetBtn.classList.add("hidden");
  }

  const teoHead = document.getElementById("teo-thead");
  const teoBody = document.getElementById("teo-tbody");
  const cur = escapeHtml(teo.currency);
  const rPct = fmtNum(teo.discount_rate_pct, 1);
  const finalists = teo.finalists;

  if (finalists.length === 0) {
    teoHead.innerHTML = "";
    teoBody.innerHTML = `<tr><td class="center">Нет финалистов для расчёта ТЭО</td></tr>`;
    return;
  }

  teoHead.innerHTML = `<tr>
    <th style="width:325px">Статья затрат / Показатель (${cur})</th>
    ${finalists
      .map(
        (f) => `<th class="num-right" style="min-width:175px">
          #${f.rank} ${escapeHtml(f.name)}
          <span class="sub-norm">${
            isGost
              ? `К_ту: ${f.k_tu.toFixed(3)} · УГТ ${f.trl ?? "—"}${f.is_baseline ? " · ★ Эталон" : ""}`
              : `Балл Trade Study: ${f.total_score.toFixed(1)} · TRL ${f.trl ?? "—"}`
          }</span>
        </th>`
      )
      .join("")}
  </tr>`;

  const inputRow = (label, field, unitStr = cur, minAttr = 'min="0"', titleTip = "") => `<tr ${
    titleTip ? `title="${escapeHtml(titleTip)}"` : ""
  }>
    <td>${label}${unitStr ? `, ${unitStr}` : ""}</td>
    ${finalists
      .map(
        (f) => `<td class="num-right">
          <input type="number" ${minAttr} step="any" class="cell-inp num-right teo-inp"
            data-vid="${f.variant_id}" data-field="${field}" value="${f[field]}" />
        </td>`
      )
      .join("")}
  </tr>`;

  const colCount = 1 + finalists.length;

  if (isGost) {
    const minZpr = Math.min(...finalists.map((f) => f.z_pr));
    const maxIkach = Math.max(...finalists.map((f) => f.i_kach ?? 0));
    const maxChddUgt = Math.max(...finalists.map((f) => f.chdd_ugt));

    // Renders primary currency ($ or ₸) on top + parallel converted currency (₸ or $) underneath
    const dualMoney = (f, field, perYear = false) => {
      const yrSuf = perYear ? "/год" : "";
      const mainStr = `${fmtNum(f[field], 2)} ${cur}${yrSuf}`;
      const dc = f.dual_currency;
      if (!dc) return mainStr;
      if (teo.currency === "₸") {
        return `<div>${mainStr}</div><span class="sub-norm">≈ ${fmtNum(dc.usd[field], 2)} $${yrSuf}</span>`;
      }
      return `<div>${mainStr}</div><span class="sub-norm">≈ ${fmtNum(dc.kzt[field], 0)} ₸${yrSuf}</span>`;
    };

    teoBody.innerHTML = `
      <tr class="teo-section-row"><td colspan="${colCount}">1. Капитальные вложения и смета НИОКР (КВ по ГОСТ 15.101, без НДС · расчёт в $ и ₸)</td></tr>
      ${inputRow("Приобретение оборудования, комплектующих и лицензий", "capex_purchase")}
      ${inputRow("Доставка, таможенная очистка ЕАЭС и логистика", "capex_delivery")}
      ${inputRow(
        "Смета ОКР / НИР (разработка РКД литеры «О», опытный образец, испытания ПМИ)",
        "capex_nre",
        cur,
        'min="0"',
        "Затраты на научно-исследовательские и опытно-конструкторские работы (подлежат вычету по КПН согласно НК РК)"
      )}
      ${inputRow("Строительно-монтажные и пусконаладочные работы (СМР и ПНР)", "capex_integration")}
      ${inputRow("Подготовка и аттестация эксплуатационного персонала", "capex_training")}
      <tr class="teo-subtotal-row">
        <td>Сумма КВ и НИОКР (без НДС), $ / ₸</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "capex_total")}</td>`).join("")}
      </tr>
      <tr class="teo-subtotal-row" title="НДС РК (${fmtNum(teo.vat_rate_pct, 1)}%) по оборудованию, логистике и СМР">
        <td>Входной НДС РК (${fmtNum(teo.vat_rate_pct, 1)}%) — ${teo.vat_recoverable ? "принимается в зачёт" : "включается в КВ"}</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "vat_amount")}</td>`).join("")}
      </tr>
      <tr class="teo-kpi-row">
        <td>Полные капитальные вложения (K<sub>полн</sub>), $ / ₸</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "capex_effective")}</td>`).join("")}
      </tr>

      <tr class="teo-section-row"><td colspan="${colCount}">2. Текущие годовые эксплуатационные издержки (C<sub>год</sub>)</td></tr>
      ${inputRow("Техническое обслуживание, регламентный сервис и ремонт", "opex_maintenance")}
      ${inputRow("Расходные материалы и восполнение ЗИП", "opex_consumables")}
      ${inputRow("Сопровождение ПО и продление лицензий", "opex_licenses")}
      ${inputRow("Затраты на энергоносители / электроэнергию", "opex_energy")}
      <tr class="teo-subtotal-row">
        <td>Итого эксплуатационные издержки (C<sub>год</sub>), $ / ₸ в год</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "opex_yearly", true)}</td>`).join("")}
      </tr>

      <tr class="teo-section-row"><td colspan="${colCount}">3. Годовой эффект, локализация в РК (ВЦ) и готовность УГТ</td></tr>
      ${inputRow("Валовой годовой экономический эффект (экономия / прирост)", "annual_benefit")}
      ${inputRow("Ликвидационная стоимость (или «−» вывод из эксплуатации) в конце года N", "salvage_value", cur, "")}
      ${inputRow(
        "Доля внутристрановой ценности (ВЦ / местное содержание СТ-KZ)",
        "local_content_pct",
        "%",
        'min="0" max="100"',
        "Доля казахстанского содержания в оборудовании и работах НИОКР (критерий закупок недропользователей и АО ФНБ Самрук-Казына)"
      )}
      ${inputRow(
        "Вероятность успешного завершения и внедрения по УГТ (PoS)",
        "pos_pct",
        "%",
        'min="1" max="100"'
      )}

      <tr class="teo-section-row"><td colspan="${colCount}">4. Отраслевые показатели ГОСТ 2.116 и приведённые затраты (E<sub>н</sub> = ${rPct}%, в $ и ₸)</td></tr>
      <tr class="teo-kpi-row" title="Приведённые годовые затраты по ГОСТ: З_пр = C_год + E_н × K_полн (меньше — экономичнее)">
        <td>Приведённые годовые затраты по ГОСТ (З<sub>пр</sub> = C<sub>год</sub> + E<sub>н</sub>·K<sub>полн</sub>)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${
                finalists.length > 1 && Math.abs(f.z_pr - minZpr) < 0.01 ? "teo-kpi-good" : ""
              }">${dualMoney(f, "z_pr", true)}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-subtotal-row">
        <td>Дисконтированные совокупные затраты ЖЦ за ${teo.horizon_years} лет</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "pv_tco")}</td>`).join("")}
      </tr>
      <tr class="teo-kpi-row" title="Расчётный годовой экономический эффект от внедрения НИОКР: Э_год = (Эффект − C_год) − E_н × K_полн">
        <td>Годовой экономический эффект НИОКР (Э<sub>год</sub>)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${f.econ_effect_yearly < 0 ? "cell-violation" : ""}">${dualMoney(
                f,
                "econ_effect_yearly",
                true
              )}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row" title="Интегральный показатель технического уровня и качества по ГОСТ 2.116: I_кач = К_ту × (З_пр_эталона / З_пр) (> 1.0 — превосходит эталон с учётом затрат)">
        <td>Интегральный показатель качества по ГОСТ 2.116 (I<sub>кач</sub>)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${
                f.i_kach !== null && finalists.length > 1 && Math.abs(f.i_kach - maxIkach) < 0.002
                  ? "teo-kpi-good"
                  : ""
              }">${f.i_kach !== null ? f.i_kach.toFixed(3) : "—"}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-subtotal-row">
        <td>Соотношение «Тех. уровень / Затраты ЖЦ» (граница Парето)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right"><span class="status-badge ${
                f.is_pareto_optimal ? "badge-ok" : "badge-warn"
              }">${escapeHtml(f.pareto_label)}</span></td>`
          )
          .join("")}
      </tr>

      <tr class="teo-section-row"><td colspan="${colCount}">5. Эффективность инвестиций для РК после налогообложения (КПН ${fmtNum(
        teo.cit_rate_pct,
        1
      )}%, N = ${teo.horizon_years} лет, в $ и ₸)</td></tr>
      <tr class="teo-subtotal-row" title="Экономия по КПН в 1-й год за счёт вычета и налоговой преференции на расходы НИОКР по Налоговому кодексу РК">
        <td>Налоговый щит НИОКР по НК РК (экономия по КПН)</td>
        ${finalists.map((f) => `<td class="num-right">${dualMoney(f, "niokr_tax_shield")}</td>`).join("")}
      </tr>
      <tr class="teo-subtotal-row" title="Ежегодный чистый денежный поток предприятия после уплаты КПН (${fmtNum(
        teo.cit_rate_pct,
        1
      )}%) с учётом амортизации ФА">
        <td>Чистый годовой поток после КПН (CF<sub>год</sub>)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${f.net_effect_after_cit <= 0 ? "cell-violation" : ""}">${dualMoney(
                f,
                "net_effect_after_cit",
                true
              )}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row" title="Чистый дисконтированный доход (ЧДД / NPV) после КПН и налогового стимула НИОКР при ставке ${rPct}%">
        <td>ЧДД (Чистый дисконтированный доход после КПН), $ / ₸</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${f.chdd < 0 ? "cell-violation" : "teo-kpi-good"}">${dualMoney(
                f,
                "chdd"
              )}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row" title="ЧДД с поправкой на риск незавершения стадии УГТ (PoS%)">
        <td>ЧДД с учётом риска УГТ (риск-скорректированный), $ / ₸</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${
                f.chdd_ugt < 0
                  ? "cell-violation"
                  : finalists.length > 1 && Math.abs(f.chdd_ugt - maxChddUgt) < 0.01
                  ? "teo-kpi-good"
                  : ""
              }">${dualMoney(f, "chdd_ugt")}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row" title="Внутренняя норма доходности (ВНД / IRR) после КПН (сравнивается с нормативом ${rPct}%)">
        <td>ВНД (Внутренняя норма доходности после КПН)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${
                f.vnd_pct !== null && f.vnd_pct < teo.discount_rate_pct ? "cell-warning" : ""
              }">${escapeHtml(f.vnd_display)}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row" title="Индекс доходности дисконтированный (ИД / PI) после КПН. Эффективен при ИД >= 1.0">
        <td>ИД (Индекс доходности инвестиций)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${
                f.id_index !== null && f.id_index < 1.0 ? "cell-violation" : ""
              }">${escapeHtml(f.id_display)}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-subtotal-row">
        <td>Срок окупаемости простой (Т<sub>ок</sub> после КПН)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${f.tok_simple === null ? "cell-warning" : ""}">${escapeHtml(
                f.tok_simple_display
              )}</td>`
          )
          .join("")}
      </tr>
      <tr class="teo-kpi-row">
        <td>Срок окупаемости дисконтированный (Т<sub>ок.д</sub> при r = ${rPct}%)</td>
        ${finalists
          .map(
            (f) =>
              `<td class="num-right ${f.tok_disc === null ? "cell-warning" : ""}">${escapeHtml(
                f.tok_disc_display
              )}</td>`
          )
          .join("")}
      </tr>
    `;
    return;
  }

  const minPvTco = Math.min(...finalists.map((f) => f.pv_tco));
  const maxRnpv = Math.max(...finalists.map((f) => f.rnpv));

  teoBody.innerHTML = `
    <tr class="teo-section-row"><td colspan="${colCount}">1. Единовременные капитальные и R&amp;D-затраты (CAPEX + NRE)</td></tr>
    ${inputRow("Закупка оборудования / базовых лицензий", "capex_purchase")}
    ${inputRow("Доставка, таможня и логистика", "capex_delivery")}
    ${inputRow(
      "ОКР / NRE (разработка, портирование ПО, испытания, сертификация)",
      "capex_nre",
      cur,
      'min="0"',
      "Non-Recurring Engineering — разовые затраты R&D на адаптацию, драйверы, оснастку и квалификацию"
    )}
    ${inputRow("Интеграция, монтаж и пусконаладка", "capex_integration")}
    ${inputRow("Обучение персонала", "capex_training")}
    <tr class="teo-subtotal-row">
      <td>Итого CAPEX (включая NRE), ${cur}</td>
      ${finalists.map((f) => `<td class="num-right">${fmtNum(f.capex_total, 2)} ${cur}</td>`).join("")}
    </tr>

    <tr class="teo-section-row"><td colspan="${colCount}">2. Операционные затраты в год (OPEX / год)</td></tr>
    ${inputRow("Сервисное обслуживание и ремонт", "opex_maintenance")}
    ${inputRow("Расходные материалы и ЗИП", "opex_consumables")}
    ${inputRow("Подписки / продление ПО", "opex_licenses")}
    ${inputRow("Энергозатраты", "opex_energy")}
    <tr class="teo-subtotal-row">
      <td>Итого OPEX в год, ${cur}/год</td>
      ${finalists.map((f) => `<td class="num-right">${fmtNum(f.opex_yearly, 2)} ${cur}</td>`).join("")}
    </tr>

    <tr class="teo-section-row"><td colspan="${colCount}">3. Экономический эффект, завершение ЖЦ и вероятность успеха R&amp;D</td></tr>
    ${inputRow("Ожидаемый валовой годовой эффект (экономия/выгода)", "annual_benefit")}
    ${inputRow(
      "Остаточная стоимость (или «−» утилизация) в конце года N",
      "salvage_value",
      cur,
      "",
      "Ликвидационная стоимость актива в конце горизонта (укажите отрицательное число при затратах на демонтаж/утилизацию)"
    )}
    ${inputRow(
      "Вероятность технического успеха R&D (PoS)",
      "pos_pct",
      "%",
      'min="1" max="100"',
      "Probability of Technical Success (1–100%) для расчёта риск-скорректированного rNPV по методике Stage-Gate"
    )}

    <tr class="teo-section-row"><td colspan="${colCount}">4. Затраты жизненного цикла (LCC) и синтез «Цена — Качество» (INCOSE / NASA AoA)</td></tr>
    <tr class="teo-subtotal-row" title="Номинальная совокупная стоимость владения: CAPEX + N × OPEX − Остаточная стоимость">
      <td>TCO номинальный за ${teo.horizon_years} лет</td>
      ${finalists.map((f) => `<td class="num-right">${fmtNum(f.tco, 2)} ${cur}</td>`).join("")}
    </tr>
    <tr class="teo-kpi-row" title="Дисконтированная стоимость жизненного цикла (Net Present Cost) при ставке r = ${rPct}%">
      <td>Дисконтированный TCO (PV LCC при r = ${rPct}%)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${
              finalists.length > 1 && Math.abs(f.pv_tco - minPvTco) < 0.01 ? "teo-kpi-good" : ""
            }">${fmtNum(f.pv_tco, 2)} ${cur}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-subtotal-row" title="Equivalent Annual Cost — эквивалентная аннуитетная стоимость владения в год с учётом стоимости капитала">
      <td>Эквивалентные годовые затраты (EAC)</td>
      ${finalists.map((f) => `<td class="num-right">${fmtNum(f.eac, 2)} ${cur}/год</td>`).join("")}
    </tr>
    <tr class="teo-kpi-row" title="Удельные дисконтированные затраты ЖЦ на 1 балл технического рейтинга Trade Study (меньше — лучше)">
      <td>Цена 1 балла тех. качества (PV TCO / Балл)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right">${
              f.cost_per_score !== null ? `${fmtNum(f.cost_per_score, 2)} ${cur}/балл` : "—"
            }</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-subtotal-row" title="Анализ границы Парето (максимум тех. балла при минимуме PV TCO)">
      <td>Статус Cost-Effectiveness (граница Парето)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right"><span class="status-badge ${
              f.is_pareto_optimal ? "badge-ok" : "badge-warn"
            }">${escapeHtml(f.pareto_label)}</span></td>`
        )
        .join("")}
    </tr>

    <tr class="teo-section-row"><td colspan="${colCount}">5. Инвестиционная эффективность и окупаемость (DCF при r = ${rPct}%, N = ${teo.horizon_years} лет)</td></tr>
    <tr class="teo-subtotal-row">
      <td>Чистый годовой поток (E<sub>net</sub> = Эффект − OPEX)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${f.net_annual_effect <= 0 ? "cell-violation" : ""}">${fmtNum(
              f.net_annual_effect,
              2
            )} ${cur}/год</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-kpi-row" title="Net Present Value — чистая приведённая стоимость при ставке дисконтирования r = ${rPct}%">
      <td>NPV (Чистая приведённая стоимость)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${f.npv < 0 ? "cell-violation" : "teo-kpi-good"}">${fmtNum(
              f.npv,
              2
            )} ${cur}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-kpi-row" title="Risk-Adjusted NPV: будущие чистые притоки взвешены на вероятность успеха R&D (PoS%), а стартовый CAPEX+NRE несётся полностью">
      <td>rNPV (Риск-скорректированный NPV с учётом PoS)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${
              f.rnpv < 0
                ? "cell-violation"
                : finalists.length > 1 && Math.abs(f.rnpv - maxRnpv) < 0.01
                ? "teo-kpi-good"
                : ""
            }">${fmtNum(f.rnpv, 2)} ${cur}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-kpi-row" title="Internal Rate of Return — внутренняя норма доходности (сравнивается со ставкой барьера r = ${rPct}%)">
      <td>IRR (Внутренняя норма доходности)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${
              f.irr_pct !== null && f.irr_pct < teo.discount_rate_pct ? "cell-warning" : ""
            }">${escapeHtml(f.irr_display)}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-kpi-row" title="Profitability Index = PV(притоков) / CAPEX. При PI > 1.0 проект рентабелен с учётом стоимости капитала (ключевой критерий ранжирования при лимите бюджета R&D)">
      <td>PI (Индекс рентабельности инвестиций)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${
              f.pi !== null && f.pi < 1.0 ? "cell-violation" : ""
            }">${escapeHtml(f.pi_display)}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-subtotal-row" title="Простой (недисконтированный) срок окупаемости CAPEX / E_net">
      <td>Простой срок окупаемости (PP)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${f.payback_years === null ? "cell-warning" : ""}">${escapeHtml(
              f.payback_display
            )}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-kpi-row" title="Дисконтированный срок окупаемости с учётом временной стоимости денег (r = ${rPct}%)">
      <td>Дисконтированный срок окупаемости (DPP)</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${f.dpp_years === null ? "cell-warning" : ""}">${escapeHtml(
              f.dpp_display
            )}</td>`
        )
        .join("")}
    </tr>
    <tr class="teo-subtotal-row">
      <td>ROI номинальный за ${teo.horizon_years} лет</td>
      ${finalists
        .map(
          (f) =>
            `<td class="num-right ${
              f.roi_pct !== null && f.roi_pct < 0 ? "cell-violation" : ""
            }">${escapeHtml(f.roi_display)}</td>`
        )
        .join("")}
    </tr>
  `;
}

async function saveTeoColumnForVariant(variantId) {
  if (!state.currentStudyId) return;
  const inputs = document.querySelectorAll(`.teo-inp[data-vid="${variantId}"]`);
  const payload = { variant_id: Number(variantId) };
  inputs.forEach((inp) => {
    const field = inp.dataset.field;
    const raw = parseFloat(inp.value || "0") || 0;
    if (field === "salvage_value") {
      payload[field] = raw;
    } else if (field === "pos_pct") {
      payload[field] = Math.max(1, Math.min(100, raw));
    } else if (field === "local_content_pct") {
      payload[field] = Math.max(0, Math.min(100, raw));
    } else {
      payload[field] = Math.max(0, raw);
    }
  });
  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}/teo`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    applyAnalyticsState(updated, false);
  } catch (err) {
    showToast(err.message, "err");
  }
}

async function toggleManualFinalist(variantId, checked) {
  if (!state.currentStudyId || !state.analytics) return;
  const currentActive = [...(state.analytics.study.active_finalist_ids || [])];
  let nextIds;
  if (checked) {
    if (currentActive.includes(variantId)) return;
    if (currentActive.length >= 3) {
      showToast("В сравнительный расчёт ТЭО можно выбрать максимум 3 финалиста", "err");
      renderTradeStudyAndTeo();
      return;
    }
    nextIds = [...currentActive, variantId];
  } else {
    nextIds = currentActive.filter((id) => id !== variantId);
  }

  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({ finalist_ids: nextIds }),
    });
    applyAnalyticsState(updated, false);
  } catch (err) {
    showToast(err.message, "err");
  }
}

function renderRisksTable() {
  if (!state.analytics) return;
  const tbody = document.getElementById("risks-tbody");
  const risks = state.analytics.risks;
  const variants = state.analytics.variants;

  if (risks.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" class="center">Риски пока не добавлены. Нажмите «+ Добавить риск».</td></tr>`;
    return;
  }

  tbody.innerHTML = risks
    .map((r) => {
      const sevClass =
        r.severity === "high" ? "risk-high" : r.severity === "medium" ? "risk-medium" : "risk-low";
      const opts = variants
        .map(
          (v) =>
            `<option value="${v.id}" ${v.id === r.variant_id ? "selected" : ""}>${escapeHtml(
              v.name
            )}</option>`
        )
        .join("");
      const numOpts = (cur) =>
        [1, 2, 3, 4, 5]
          .map((n) => `<option value="${n}" ${n === cur ? "selected" : ""}>${n}</option>`)
          .join("");

      return `<tr data-risk-id="${r.id}">
        <td><select class="cell-inp risk-inp" data-rid="${r.id}" data-field="variant_id">${opts}</select></td>
        <td><input type="text" class="cell-inp risk-inp" data-rid="${r.id}" data-field="description" value="${escapeHtml(r.description)}" /></td>
        <td class="center"><select class="cell-inp center risk-inp" data-rid="${r.id}" data-field="probability">${numOpts(r.probability)}</select></td>
        <td class="center"><select class="cell-inp center risk-inp" data-rid="${r.id}" data-field="impact">${numOpts(r.impact)}</select></td>
        <td class="center"><span class="risk-pill ${sevClass}">${r.risk_index}</span></td>
        <td><input type="text" class="cell-inp risk-inp" data-rid="${r.id}" data-field="mitigation" value="${escapeHtml(r.mitigation)}" /></td>
        <td class="center"><button type="button" class="btn-icon btn-del-risk" data-rid="${r.id}" title="Удалить риск">✕</button></td>
      </tr>`;
    })
    .join("");
}

async function addNewRisk() {
  if (!state.currentStudyId || !state.analytics) return;
  const targetVarId =
    state.analytics.study.active_finalist_ids?.[0] || state.analytics.variants?.[0]?.id;
  if (!targetVarId) {
    showToast("Сначала добавьте хотя бы один вариант в базу", "err");
    return;
  }
  try {
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}/risks`, {
      method: "POST",
      body: JSON.stringify({
        variant_id: targetVarId,
        description: "Новый технический или поставочный риск",
        probability: 3,
        impact: 3,
        mitigation: "План снижения риска",
      }),
    });
    applyAnalyticsState(updated, false);
  } catch (err) {
    showToast(err.message, "err");
  }
}

// ---------- TAB 4: REJECTED VARIANTS (DEAL-BREAKERS) ----------

function renderRejectedTable() {
  if (!state.analytics) return;
  const cols = state.analytics.columns;
  const rejected = state.analytics.rejected_variants;
  const thead = document.getElementById("rejected-thead");
  const tbody = document.getElementById("rejected-tbody");

  let h = `<tr>
    <th style="min-width:185px">Вариант</th>
    <th style="width:130px">Производитель</th>
    <th style="min-width:260px">Причины отсева (Deal-breakers)</th>`;
  for (const c of cols) {
    const u = c.unit && c.unit !== "—" ? `, ${c.unit}` : "";
    h += `<th class="${c.data_type !== "text" ? "num-right" : ""}">${escapeHtml(c.label)}${escapeHtml(u)}</th>`;
  }
  h += `</tr>`;
  thead.innerHTML = h;

  if (rejected.length === 0) {
    tbody.innerHTML = `<tr><td colspan="${3 + cols.length}" class="center">Нарушителей нет — все варианты проходят жёсткие ограничения.</td></tr>`;
    return;
  }

  tbody.innerHTML = rejected
    .map((v) => {
      let cells = "";
      for (const c of cols) {
        const val = v.values[c.key];
        const st = v.cell_status[c.key];
        const cls = [
          c.data_type !== "text" ? "num-right" : "",
          st === "violation" ? "cell-violation" : st === "warning" ? "cell-warning" : "",
        ]
          .filter(Boolean)
          .join(" ");
        const disp = c.data_type === "text" ? escapeHtml(val || "—") : fmtNum(val, 3);
        cells += `<td class="${cls}">${disp}</td>`;
      }
      return `<tr>
        <td><strong>${escapeHtml(v.name)}</strong></td>
        <td>${escapeHtml(v.vendor || "—")}</td>
        <td class="cell-violation">${escapeHtml(v.rejection_summary)}</td>
        ${cells}
      </tr>`;
    })
    .join("");
}

// ---------- EXPORT MODAL WITH FORMULA DEPENDENCY CHECK ----------

function openExportModal(defaultScope = "full") {
  if (!state.analytics) return;
  const modal = document.getElementById("export-modal-backdrop");
  modal.classList.remove("hidden");

  const scopeRadios = document.querySelectorAll('input[name="export-scope"]');
  scopeRadios.forEach((r) => {
    r.checked = r.value === defaultScope;
  });

  const colsList = document.getElementById("export-columns-list");
  const cols = state.analytics.columns;
  const labelByKey = Object.fromEntries(cols.map((c) => [c.key, c.label]));
  labelByKey.trl = "TRL (1–9)";

  colsList.innerHTML = cols
    .map((c) => {
      const deps = (c.dependencies || []).filter((d) => d !== "trl");
      const depNames = deps.map((d) => labelByKey[d] || d).join(", ");
      return `<div class="exp-col-item">
        <label>
          <input type="checkbox" class="chk-exp-col" value="${escapeHtml(c.key)}" checked />
          <span>${escapeHtml(c.label)} ${c.data_type === "formula" ? "(fx)" : ""}</span>
        </label>
        ${
          depNames
            ? `<span class="exp-col-dep">Столбец зависит от: ${escapeHtml(depNames)}</span>`
            : ""
        }
      </div>`;
    })
    .join("");

  updateExportModalWarnings();
}

function updateExportModalWarnings() {
  if (!state.analytics) return;
  const fmt = document.querySelector('input[name="export-format"]:checked')?.value || "xlsx";
  document.getElementById("pdf-options-block").classList.toggle("hidden", fmt !== "pdf");

  const autoDeps = document.getElementById("chk-auto-deps").checked;
  const checkedSet = new Set(
    Array.from(document.querySelectorAll(".chk-exp-col:checked")).map((el) => el.value)
  );
  const cols = state.analytics.columns;
  const labelByKey = Object.fromEntries(cols.map((c) => [c.key, c.label]));

  const missingMessages = [];
  for (const c of cols) {
    if (c.data_type === "formula" && checkedSet.has(c.key)) {
      const missingDeps = (c.all_dependencies || []).filter(
        (d) => d !== "trl" && !checkedSet.has(d)
      );
      if (missingDeps.length > 0) {
        const names = missingDeps.map((d) => labelByKey[d] || d).join(", ");
        missingMessages.push(`«${c.label}» зависит от: ${names}`);
      }
    }
  }

  const depWarn = document.getElementById("export-dep-warning");
  if (missingMessages.length > 0) {
    if (autoDeps) {
      depWarn.textContent = `Включено авто-добавление зависимостей: при выгрузке будут автоматически добавлены столбцы (${missingMessages.join(
        "; "
      )}).`;
    } else {
      depWarn.textContent = `Зависимые столбцы отключены (${missingMessages.join(
        "; "
      )}): в Excel вместо живых формул будут записаны вычисленные значения с примечанием (для защиты от #REF!).`;
    }
    depWarn.classList.remove("hidden");
  } else {
    depWarn.classList.add("hidden");
  }

  // PDF wide table notice (> 11 total columns: 4 system + dynamic)
  const wideWarn = document.getElementById("export-wide-warning");
  const totalPdfCols = 4 + checkedSet.size;
  if (fmt === "pdf" && totalPdfCols > 11) {
    wideWarn.textContent = `Выбрано ${totalPdfCols} столбцов (> 11): в PDF широкая таблица будет автоматически разбита на читаемые секции с повтором названия варианта.`;
    wideWarn.classList.remove("hidden");
  } else {
    wideWarn.classList.add("hidden");
  }
}

async function runExportDownload() {
  if (!state.currentStudyId) return;
  const scope = document.querySelector('input[name="export-scope"]:checked')?.value || "full";
  const format = document.querySelector('input[name="export-format"]:checked')?.value || "xlsx";
  const pdfOrientation =
    document.querySelector('input[name="pdf-orientation"]:checked')?.value || "auto";
  const autoDeps = document.getElementById("chk-auto-deps").checked;
  const selectedKeys = Array.from(document.querySelectorAll(".chk-exp-col:checked")).map(
    (el) => el.value
  );

  const btn = document.getElementById("btn-confirm-export");
  const prevText = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Формирование...";

  try {
    const resp = await fetch(`/api/studies/${state.currentStudyId}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        scope,
        format,
        selected_keys: selectedKeys,
        auto_include_dependencies: autoDeps,
        pdf_orientation: pdfOrientation,
      }),
    });

    if (!resp.ok) {
      let msg = `Ошибка HTTP ${resp.status}`;
      try {
        const d = await resp.json();
        if (d.detail) msg = d.detail;
      } catch (_) {}
      throw new Error(msg);
    }

    const blob = await resp.blob();
    let filename = `rd_report.${format}`;
    const cd = resp.headers.get("Content-Disposition") || "";
    const utf8Match = cd.match(/filename\*=UTF-8''([^;\s]+)/i);
    const asciiMatch = cd.match(/filename="([^"]+)"/i);
    if (utf8Match) {
      filename = decodeURIComponent(utf8Match[1]);
    } else if (asciiMatch) {
      filename = asciiMatch[1];
    }

    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);

    document.getElementById("export-modal-backdrop").classList.add("hidden");
    showToast(`Файл «${filename}» успешно сформирован`, "ok");
  } catch (err) {
    showToast(err.message, "err");
  } finally {
    btn.disabled = false;
    btn.textContent = prevText;
  }
}

// ---------- EVENT LISTENERS ----------

function bindEvents() {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Study selector & management
  document.getElementById("study-select").addEventListener("change", async (e) => {
    const id = parseInt(e.target.value, 10);
    if (id) await loadStudyDetail(id, true);
  });

  document.getElementById("btn-new-study").addEventListener("click", () => {
    const cfg = state.appSettings || {};
    document.getElementById("new-study-title").value = "";
    document.getElementById("new-study-goal").value = "";
    document.getElementById("new-study-methodology").value = cfg.default_methodology || "gost_kz";
    document.getElementById("new-study-currency").value = cfg.default_currency || "$";
    document.getElementById("new-study-backdrop").classList.remove("hidden");
  });

  document.getElementById("new-study-methodology").addEventListener("change", (e) => {
    if (e.target.value === "gost_kz") {
      document.getElementById("new-study-currency").value = state.appSettings?.default_currency || "$";
    } else {
      document.getElementById("new-study-currency").value = "$";
    }
  });

  const closeNewStudy = () =>
    document.getElementById("new-study-backdrop").classList.add("hidden");
  document.getElementById("btn-close-new-study").addEventListener("click", closeNewStudy);
  document.getElementById("btn-cancel-new-study").addEventListener("click", closeNewStudy);

  document.getElementById("btn-create-study-confirm").addEventListener("click", async () => {
    const title = document.getElementById("new-study-title").value.trim();
    if (!title) {
      showToast("Введите название исследования", "err");
      return;
    }
    const meth = document.getElementById("new-study-methodology").value;
    try {
      const created = await apiRequest("/api/studies", {
        method: "POST",
        body: JSON.stringify({
          title,
          methodology: meth,
          author: document.getElementById("new-study-author").value.trim(),
          currency: document.getElementById("new-study-currency").value,
          goal: document.getElementById("new-study-goal").value.trim(),
        }),
      });
      closeNewStudy();
      await loadStudiesList(created.study.id);
      switchTab("passport");
      showToast("Создано новое исследование", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  // Global Settings Modal
  const openSettingsModal = async () => {
    await loadAppSettings();
    const cfg = state.appSettings;
    document.getElementById("cfg-methodology").value = cfg.default_methodology || "gost_kz";
    document.getElementById("cfg-currency").value = cfg.default_currency || "$";
    document.getElementById("cfg-fx").value = cfg.default_exchange_rate_kzt ?? 500;
    document.getElementById("cfg-horizon").value = cfg.default_horizon_years ?? 5;
    document.getElementById("cfg-discount").value = cfg.default_discount_rate_pct ?? 14;
    document.getElementById("cfg-cit").value = cfg.default_cit_rate_pct ?? 20;
    document.getElementById("cfg-vat").value = cfg.default_vat_rate_pct ?? 16;
    document.getElementById("cfg-funding").value = cfg.default_funding_source || "sgd_1pct";
    document.getElementById("cfg-org").value = cfg.default_org_name || "";
    document.getElementById("cfg-approver").value = cfg.default_approver_info || "";
    document.getElementById("cfg-vat-rec").checked = cfg.default_vat_recoverable !== false;
    document.getElementById("cfg-niokr-shield").checked = cfg.default_niokr_tax_incentive !== false;
    document.getElementById("settings-modal-backdrop").classList.remove("hidden");
  };

  document.getElementById("btn-open-settings").addEventListener("click", openSettingsModal);
  const closeSettings = () =>
    document.getElementById("settings-modal-backdrop").classList.add("hidden");
  document.getElementById("btn-close-settings").addEventListener("click", closeSettings);
  document.getElementById("btn-cancel-settings").addEventListener("click", closeSettings);

  document.getElementById("cfg-methodology").addEventListener("change", (e) => {
    if (e.target.value === "gost_kz") {
      document.getElementById("cfg-currency").value = "$";
      document.getElementById("cfg-discount").value = 14;
      document.getElementById("cfg-horizon").value = 5;
    } else {
      document.getElementById("cfg-currency").value = "$";
      document.getElementById("cfg-discount").value = 12;
      document.getElementById("cfg-horizon").value = 3;
    }
  });

  const persistSettings = async (applyToCurrent = false) => {
    const payload = {
      default_methodology: document.getElementById("cfg-methodology").value,
      default_currency: document.getElementById("cfg-currency").value,
      default_exchange_rate_kzt: Math.max(1, parseFloat(document.getElementById("cfg-fx").value || "500") || 500),
      default_horizon_years: Math.max(1, parseInt(document.getElementById("cfg-horizon").value || "5", 10)),
      default_discount_rate_pct: parseFloat(document.getElementById("cfg-discount").value || "14"),
      default_cit_rate_pct: parseFloat(document.getElementById("cfg-cit").value || "20"),
      default_vat_rate_pct: parseFloat(document.getElementById("cfg-vat").value || "16"),
      default_funding_source: document.getElementById("cfg-funding").value,
      default_org_name: document.getElementById("cfg-org").value.trim(),
      default_approver_info: document.getElementById("cfg-approver").value.trim(),
      default_vat_recoverable: document.getElementById("cfg-vat-rec").checked,
      default_niokr_tax_incentive: document.getElementById("cfg-niokr-shield").checked,
    };
    try {
      state.appSettings = await apiRequest("/api/settings", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      if (applyToCurrent && state.currentStudyId) {
        const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
          method: "PATCH",
          body: JSON.stringify({
            methodology: payload.default_methodology,
            currency: payload.default_currency,
            exchange_rate_kzt: payload.default_exchange_rate_kzt,
            rescale_teo_on_currency_change: true,
            horizon_years: payload.default_horizon_years,
            discount_rate_pct: payload.default_discount_rate_pct,
            cit_rate_pct: payload.default_cit_rate_pct,
            vat_rate_pct: payload.default_vat_rate_pct,
            funding_source: payload.default_funding_source,
            org_name: payload.default_org_name,
            approver_info: payload.default_approver_info,
            vat_recoverable: payload.default_vat_recoverable,
            niokr_tax_incentive: payload.default_niokr_tax_incentive,
          }),
        });
        applyAnalyticsState(updated, false);
      }
      closeSettings();
      showToast(
        applyToCurrent
          ? "Настройки сохранены и применены к активному исследованию"
          : "Настройки по умолчанию сохранены",
        "ok"
      );
    } catch (err) {
      showToast(err.message, "err");
    }
  };

  document
    .getElementById("btn-save-settings")
    .addEventListener("click", () => persistSettings(false));
  document
    .getElementById("btn-apply-settings-current")
    .addEventListener("click", () => persistSettings(true));

  document.getElementById("inp-study-methodology").addEventListener("change", (e) => {
    document
      .getElementById("gost-passport-fields")
      .classList.toggle("hidden", e.target.value !== "gost_kz");
  });

  document.getElementById("sel-ts-baseline").addEventListener("change", async (e) => {
    if (!state.currentStudyId) return;
    const v = e.target.value;
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({
        baseline_variant_id: v ? parseInt(v, 10) : null,
        clear_baseline_variant: !v,
      }),
    });
    applyAnalyticsState(updated, false);
  });

  document.getElementById("btn-clone-study").addEventListener("click", async () => {
    if (!state.currentStudyId) return;
    try {
      const cloned = await apiRequest(`/api/studies/${state.currentStudyId}/clone`, {
        method: "POST",
      });
      await loadStudiesList(cloned.study.id);
      showToast("Исследование клонировано", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  document.getElementById("btn-delete-study").addEventListener("click", async () => {
    if (!state.currentStudyId || !state.analytics) return;
    if (state.studiesList.length <= 1) {
      showToast("Нельзя удалить единственное исследование", "err");
      return;
    }
    if (!confirm(`Удалить исследование «${state.analytics.study.title}»?`)) return;
    try {
      await apiRequest(`/api/studies/${state.currentStudyId}`, { method: "DELETE" });
      state.currentStudyId = null;
      await loadStudiesList();
      showToast("Исследование удалено", "ok");
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  // Tab 1: Passport & Columns
  document.getElementById("btn-save-passport").addEventListener("click", savePassportFields);
  document
    .getElementById("btn-add-col-num")
    .addEventListener("click", () => addDraftColumn("number"));
  document
    .getElementById("btn-add-col-formula")
    .addEventListener("click", () => addDraftColumn("formula"));
  document
    .getElementById("btn-add-col-text")
    .addEventListener("click", () => addDraftColumn("text"));
  document
    .getElementById("btn-normalize-weights")
    .addEventListener("click", normalizeDraftWeights);
  document.getElementById("btn-save-columns").addEventListener("click", saveColumnsSchema);

  const colTbody = document.getElementById("columns-builder-tbody");
  colTbody.addEventListener("input", (e) => {
    const t = e.target;
    const idx = parseInt(t.dataset.idx, 10);
    const field = t.dataset.field;
    if (Number.isNaN(idx) || !field) return;
    const col = state.draftColumns[idx];
    if (!col) return;

    if (t.type === "checkbox") {
      col[field] = t.checked;
    } else {
      col[field] = t.value;
    }

    if (field === "weight_pct" || field === "is_scoring") {
      updateDraftWeightsBadge();
    }
  });

  colTbody.addEventListener("change", (e) => {
    const t = e.target;
    const idx = parseInt(t.dataset.idx, 10);
    const field = t.dataset.field;
    if (Number.isNaN(idx) || !field) return;
    if (field === "data_type" || field === "limit_op" || field === "is_scoring") {
      const col = state.draftColumns[idx];
      if (field === "data_type") {
        if (col.data_type === "formula" && !col.formula_expr) {
          col.formula_expr = "={trl}*10";
        }
        if (col.data_type === "text") {
          col.is_scoring = false;
          col.limit_op = "none";
        }
      }
      if (field === "is_scoring" && col.is_scoring && Number(col.weight_pct) === 0) {
        col.weight_pct = 10;
      }
      renderColumnsBuilder();
    }
  });

  colTbody.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const idx = parseInt(btn.dataset.idx, 10);
    const act = btn.dataset.act;
    if (act === "del") {
      state.draftColumns.splice(idx, 1);
      renderColumnsBuilder();
    } else if (act === "up" && idx > 0) {
      const tmp = state.draftColumns[idx - 1];
      state.draftColumns[idx - 1] = state.draftColumns[idx];
      state.draftColumns[idx] = tmp;
      renderColumnsBuilder();
    } else if (act === "down" && idx < state.draftColumns.length - 1) {
      const tmp = state.draftColumns[idx + 1];
      state.draftColumns[idx + 1] = state.draftColumns[idx];
      state.draftColumns[idx] = tmp;
      renderColumnsBuilder();
    }
  });

  // Tab 2: Variants toolbar
  document.getElementById("btn-add-variant").addEventListener("click", addNewVariant);
  document.getElementById("btn-dup-variant").addEventListener("click", duplicateSelectedVariant);
  document.getElementById("btn-del-variant").addEventListener("click", deleteSelectedVariant);

  document.querySelectorAll("#variants-quick-status .seg-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document
        .querySelectorAll("#variants-quick-status .seg-btn")
        .forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.variantQuickFilter = btn.dataset.filter;
      if (state.gridApi) state.gridApi.onFilterChanged();
    });
  });

  document.getElementById("variants-quick-search").addEventListener("input", (e) => {
    if (state.gridApi) state.gridApi.setGridOption("quickFilterText", e.target.value);
  });

  // Tab 3: Finalists, TEO, Horizon, Risks
  document.getElementById("trade-study-tbody").addEventListener("change", (e) => {
    if (e.target.classList.contains("chk-finalist")) {
      const vid = parseInt(e.target.dataset.vid, 10);
      toggleManualFinalist(vid, e.target.checked);
    }
  });

  document.getElementById("btn-reset-finalists").addEventListener("click", async () => {
    if (!state.currentStudyId) return;
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({ finalist_ids: [] }),
    });
    applyAnalyticsState(updated, false);
  });

  document.getElementById("inp-teo-horizon").addEventListener("change", async (e) => {
    if (!state.currentStudyId) return;
    const h = Math.max(1, Math.min(50, parseInt(e.target.value || "3", 10)));
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({ horizon_years: h }),
    });
    applyAnalyticsState(updated, false);
  });

  document.getElementById("inp-teo-discount").addEventListener("change", async (e) => {
    if (!state.currentStudyId) return;
    const raw = parseFloat(e.target.value || "14");
    const r = Math.max(0, Math.min(100, Number.isFinite(raw) ? raw : 14));
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({ discount_rate_pct: r }),
    });
    applyAnalyticsState(updated, false);
  });

  document.getElementById("sel-teo-currency").addEventListener("change", async (e) => {
    if (!state.currentStudyId) return;
    const newCur = e.target.value;
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({
        currency: newCur,
        rescale_teo_on_currency_change: true,
      }),
    });
    applyAnalyticsState(updated, false);
    showToast(`Базовая валюта сметы переключена на ${newCur} (пересчёт по курсу)`, "ok");
  });

  document.getElementById("inp-teo-fx").addEventListener("change", async (e) => {
    if (!state.currentStudyId) return;
    const fx = Math.max(1, parseFloat(e.target.value || "500") || 500);
    const updated = await apiRequest(`/api/studies/${state.currentStudyId}`, {
      method: "PATCH",
      body: JSON.stringify({ exchange_rate_kzt: fx }),
    });
    applyAnalyticsState(updated, false);
  });

  document.getElementById("teo-tbody").addEventListener("change", (e) => {
    if (e.target.classList.contains("teo-inp")) {
      saveTeoColumnForVariant(e.target.dataset.vid);
    }
  });

  document.getElementById("btn-add-risk").addEventListener("click", addNewRisk);

  document.getElementById("risks-tbody").addEventListener("change", async (e) => {
    if (!e.target.classList.contains("risk-inp") || !state.currentStudyId) return;
    const rid = parseInt(e.target.dataset.rid, 10);
    const field = e.target.dataset.field;
    let val = e.target.value;
    if (field === "variant_id" || field === "probability" || field === "impact") {
      val = parseInt(val, 10);
    }
    try {
      const updated = await apiRequest(
        `/api/studies/${state.currentStudyId}/risks/${rid}`,
        {
          method: "PATCH",
          body: JSON.stringify({ [field]: val }),
        }
      );
      applyAnalyticsState(updated, false);
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  document.getElementById("risks-tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest(".btn-del-risk");
    if (!btn || !state.currentStudyId) return;
    const rid = parseInt(btn.dataset.rid, 10);
    try {
      const updated = await apiRequest(
        `/api/studies/${state.currentStudyId}/risks/${rid}`,
        { method: "DELETE" }
      );
      applyAnalyticsState(updated, false);
    } catch (err) {
      showToast(err.message, "err");
    }
  });

  // Export Modal bindings (both top-right buttons)
  document
    .getElementById("btn-export-variants")
    .addEventListener("click", () => openExportModal("variants"));
  document
    .getElementById("btn-export-full")
    .addEventListener("click", () => openExportModal("full"));

  const closeExp = () => document.getElementById("export-modal-backdrop").classList.add("hidden");
  document.getElementById("btn-close-export").addEventListener("click", closeExp);
  document.getElementById("btn-cancel-export").addEventListener("click", closeExp);

  document.getElementById("btn-exp-all").addEventListener("click", () => {
    document.querySelectorAll(".chk-exp-col").forEach((c) => (c.checked = true));
    updateExportModalWarnings();
  });
  document.getElementById("btn-exp-none").addEventListener("click", () => {
    document.querySelectorAll(".chk-exp-col").forEach((c) => (c.checked = false));
    updateExportModalWarnings();
  });

  document.getElementById("export-modal-backdrop").addEventListener("change", (e) => {
    if (
      e.target.name === "export-format" ||
      e.target.id === "chk-auto-deps" ||
      e.target.classList.contains("chk-exp-col")
    ) {
      updateExportModalWarnings();
    }
  });

  document.getElementById("btn-confirm-export").addEventListener("click", runExportDownload);
}

document.addEventListener("DOMContentLoaded", async () => {
  bindEvents();
  try {
    await loadAppSettings();
    await loadStudiesList();
  } catch (err) {
    showToast(`Ошибка инициализации: ${err.message}`, "err");
  }
});
