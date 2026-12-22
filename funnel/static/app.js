"use strict";

const $ = (sel) => document.querySelector(sel);
let state = null;
let currentTab = "leads";

async function api(path, body) {
  const opts = body === undefined
    ? {}
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  const data = await res.json().catch(() => ({ error: `ответ ${res.status}` }));
  if (!res.ok) throw new Error(data.error || `ответ ${res.status}`);
  return data;
}

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else node.setAttribute(k, v);
  }
  for (const child of children) {
    if (child === null || child === undefined) continue;
    node.append(child instanceof Node ? child : String(child));
  }
  return node;
}

const rub = (kopecks) =>
  (kopecks / 100).toLocaleString("ru-RU", { style: "currency", currency: "RUB", maximumFractionDigits: 2 });

function badge(text, kind) {
  return el("span", { class: `badge badge--${kind}` }, text);
}

// --- сводка ---------------------------------------------------------------

function todayInMoscow() {
  // sv-SE даёт формат ГГГГ-ММ-ДД
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow" }).format(new Date());
}

async function loadReport() {
  const day = $("#day").value;
  if (!day) {
    // поле очистили: не оставлять на экране цифры прошлого дня
    for (const id of ["#kpi-leads", "#kpi-prepayments", "#kpi-nights"]) $(id).textContent = "—";
    $("#report-date").textContent = "выберите день";
    $("#report tbody").replaceChildren();
    $("#report tfoot").replaceChildren();
    $("#report").hidden = true;
    $("#report-empty").hidden = true;
    return;
  }
  const data = await api(`/api/report?date=${encodeURIComponent(day)}`);
  $("#kpi-leads").textContent = data.total.leads;
  $("#kpi-prepayments").textContent = data.total.first_prepayments;
  $("#kpi-nights").textContent = data.total.house_nights;
  $("#report-date").textContent = new Date(`${data.date}T12:00:00`).toLocaleDateString("ru-RU", {
    day: "numeric", month: "long", year: "numeric",
  });

  const tbody = $("#report tbody");
  const tfoot = $("#report tfoot");
  tbody.replaceChildren(...data.rows.map((r) => el("tr", {},
    el("td", {}, channelLabel(r.channel)),
    el("td", { class: "num" }, r.leads),
    el("td", { class: "num" }, r.first_prepayments),
    el("td", { class: "num" }, r.house_nights),
  )));
  tfoot.replaceChildren(el("tr", {},
    el("th", {}, "Итого"),
    el("th", { class: "num" }, data.total.leads),
    el("th", { class: "num" }, data.total.first_prepayments),
    el("th", { class: "num" }, data.total.house_nights),
  ));
  $("#report-empty").hidden = data.rows.length > 0;
  $("#report").hidden = data.rows.length === 0;
}

function channelLabel(channel) {
  const [source, rest] = channel.split(/:(.*)/s);
  if (source === "vk") return el("span", {}, badge("ВК", "vk"), ` кабинет ${rest}`);
  if (source === "site") return el("span", {}, badge("Сайт", "site"), ` ${rest}`);
  return el("span", { class: "muted" }, channel);
}

// --- состояние базы ---------------------------------------------------------

async function loadState({ pickDay = false } = {}) {
  state = await api("/api/state");
  const c = state.counts;
  $("#counts").textContent =
    `заявок ${c.leads} · визитов ${c.visits} · броней ${c.bookings} · оплат ${c.payments} · расхождений ${c.import_conflicts}`;
  if (pickDay && state.days.length && !state.days.includes($("#day").value)) {
    $("#day").value = state.days[0];
  }
  renderTab();
}

const TABS = {
  leads: {
    empty: "Заявок нет",
    head: ["Создана (МСК)", "Источник", "Кабинет", "ID", "Визит", "Канал"],
    row: (r) => [r.created_at, r.source === "vk" ? "ВК" : "Сайт", r.cabinet_id || "—", r.lead_id,
      r.visit_id || "—", channelLabel(r.channel)],
  },
  visits: {
    empty: "Визитов нет",
    head: ["Начало (МСК)", "Визит", "utm_source", "utm_medium", "utm_campaign"],
    row: (r) => [r.started_at, r.visit_id, r.utm_source || "—", r.utm_medium || "—", r.utm_campaign || "—"],
  },
  bookings: {
    empty: "Броней нет",
    head: ["Бронь", "Канал", "Заезд", "Выезд", "Домиков", "Домо-ночи", "Первая оплата (МСК)", "Оплачено", "Статус"],
    row: (r) => [r.booking_id, channelLabel(r.channel), r.check_in, r.check_out, r.houses, r.house_nights,
      r.first_paid_at || "—", r.payments ? `${rub(r.paid_kopecks)} (${r.payments})` : "—",
      badge(r.status, { "продана": "ok", "отменена": "bad", "ждёт оплату": "wait" }[r.status])],
  },
  payments: {
    empty: "Оплат нет",
    head: ["Оплачено (МСК)", "Оплата", "Бронь", "Сумма", ""],
    row: (r) => [r.paid_at, r.payment_id, r.booking_id, rub(r.amount_kopecks),
      r.is_first ? badge("первая предоплата", "ok") : badge("доплата", "wait")],
  },
  conflicts: {
    empty: "Расхождений нет: все повторы совпали с сохранённой версией",
    head: ["Таблица", "Ключ", "Сохранено", "Пришло"],
    row: (r) => [r.entity, r.entity_key, el("code", {}, r.stored), el("code", {}, r.incoming)],
  },
};

function renderTab() {
  for (const btn of document.querySelectorAll(".tabs button")) {
    btn.setAttribute("aria-selected", String(btn.dataset.tab === currentTab));
  }
  const spec = TABS[currentTab];
  const rows = state ? state[currentTab] : [];
  if (!rows.length) {
    $("#tab-body").replaceChildren(el("p", { class: "empty" }, spec.empty));
    return;
  }
  $("#tab-body").replaceChildren(el("div", { class: "scroll" }, el("table", { class: "grid" },
    el("thead", {}, el("tr", {}, ...spec.head.map((h) => el("th", {}, h)))),
    el("tbody", {}, ...rows.map((r) => el("tr", {}, ...spec.row(r).map((v) => el("td", {}, v))))),
  )));
}

// --- импорт ----------------------------------------------------------------

function showResult(data, title) {
  const box = $("#result");
  const parts = [
    el("strong", {}, title),
    el("span", {}, `новых записей: ${data.inserted}`),
    el("span", {}, `повторов: ${data.duplicates}`),
    el("span", {}, `расхождений: ${data.conflicts}`),
    el("span", {}, `ошибок: ${data.errors_total}`),
  ];
  // Пояснения обычными словами, только для того, что случилось.
  const notes = [];
  if (data.inserted) notes.push(`Новые события (${data.inserted}) записаны в базу, сводка пересчитана.`);
  if (data.duplicates) notes.push(`Повторы (${data.duplicates}): эти события уже были в базе, они пропущены и цифры не меняют.`);
  if (data.conflicts) notes.push(`Расхождения (${data.conflicts}): событие с уже известным ID пришло с другими данными. Оставлена первая версия, разница во вкладке «Расхождения».`);
  if (data.errors_total) notes.push(`Строки с ошибками (${data.errors_total}) пропущены, остальные загружены:`);
  if (!notes.length) notes.push("В файле не нашлось событий.");
  const children = [
    el("div", { class: "result__line" }, ...parts),
    el("ul", { class: "notes" }, ...notes.map((n) => el("li", {}, n))),
  ];
  if (data.errors.length) {
    children.push(el("ul", { class: "errors" },
      ...data.errors.map((e) => el("li", {}, `строка ${e.line}: ${e.message}`))));
  }
  box.className = `result ${data.errors_total ? "result--bad" : "result--ok"}`;
  box.replaceChildren(...children);
  box.hidden = false;
}

function showError(err) {
  const box = $("#result");
  box.className = "result result--bad";
  box.replaceChildren(el("strong", {}, `Ошибка: ${err.message}`));
  box.hidden = false;
}

async function afterImport(data, title) {
  showResult(data, title);
  await loadState({ pickDay: true });
  await loadReport();
}

async function guarded(button, fn) {
  button.disabled = true;
  try { await fn(); } catch (err) { showError(err); } finally { button.disabled = false; }
}

function bind() {
  $("#day").addEventListener("change", () => loadReport().catch(showError));

  $("#btn-sample").addEventListener("click", (e) => guarded(e.currentTarget, async () => {
    await afterImport(await api("/api/sample", { shuffle: false }), "Пример загружен.");
  }));
  $("#btn-shuffle").addEventListener("click", (e) => guarded(e.currentTarget, async () => {
    await afterImport(await api("/api/sample", { shuffle: true }), "Пример загружен в случайном порядке.");
  }));
  $("#btn-reset").addEventListener("click", (e) => guarded(e.currentTarget, async () => {
    if (!confirm("Удалить все события из базы?")) return;
    await api("/api/reset", {});
    $("#result").hidden = true;
    await loadState();
    await loadReport();
  }));
  $("#btn-import").addEventListener("click", (e) => guarded(e.currentTarget, async () => {
    const text = $("#jsonl").value;
    if (!text.trim()) throw new Error("вставьте события или выберите файл");
    await afterImport(await api("/api/import", { text }), "Импорт завершён.");
  }));
  $("#file").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (file) $("#jsonl").value = await file.text();
  });
  for (const btn of document.querySelectorAll(".tabs button")) {
    btn.addEventListener("click", () => { currentTab = btn.dataset.tab; renderTab(); });
  }
}

async function init() {
  bind();
  try {
    await loadState();
    $("#day").value = state.days[0] || todayInMoscow();
    await loadReport();
  } catch (err) {
    showError(err);
  }
}

init();
