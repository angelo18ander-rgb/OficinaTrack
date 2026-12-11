const state = {
  clients: [],
  bikes: [],
  repairs: [],
  tasks: [],
  currentResource: null,
  editing: null,
  toastTimer: null
};

const resourceNames = {
  clientes: "Clientes",
  bicicletas: "Bicicletas",
  reparacoes: "Reparações",
  tarefas: "Tarefas"
};
const localDate = new Date();
const today = `${localDate.getFullYear()}-${String(localDate.getMonth() + 1).padStart(2, "0")}-${String(localDate.getDate()).padStart(2, "0")}`;

async function request(path, options = {}) {
  const response = await fetch(path, options);
  if (!response.ok) {
    let message = "Não foi possível concluir o pedido.";
    try {
      const body = await response.json();
      message = body.erro || message;
    } catch {}
    throw new Error(message);
  }
  const type = response.headers.get("content-type") || "";
  return type.includes("application/json") ? response.json() : response;
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

function euro(cents) {
  return new Intl.NumberFormat("pt-PT", { style: "currency", currency: "EUR" }).format((cents || 0) / 100);
}

function datePt(value) {
  if (!value) return "—";
  const [year, month, day] = value.split("-");
  return `${day}/${month}/${year}`;
}

function statusClass(value) {
  return ({
    "Recebida": "",
    "Em reparação": "badge-repair",
    "Aguarda peças": "badge-wait",
    "Pronta": "badge-ready",
    "Entregue": "badge-done",
    "Cancelada": "badge-cancel"
  })[value] || "";
}

function statusBadge(value) {
  return `<span class="badge ${statusClass(value)}">${esc(value)}</span>`;
}

function toast(message, error = false) {
  const element = document.querySelector("#toast");
  element.textContent = message;
  element.className = `toast show${error ? " error" : ""}`;
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => element.classList.remove("show"), 3600);
}

function navigate(view) {
  const allowed = ["painel", "clientes", "bicicletas", "reparacoes", "tarefas", "ajuda"];
  if (!allowed.includes(view)) view = "painel";
  document.querySelectorAll(".view").forEach(section => section.classList.toggle("active", section.id === `view-${view}`));
  document.querySelectorAll(".nav-link[data-view]").forEach(link => link.classList.toggle("active", link.dataset.view === view));
  document.querySelector("#page-name").textContent = view === "ajuda" ? "Ajuda e cópias" : view[0].toUpperCase() + view.slice(1);
  history.replaceState(null, "", `#${view}`);
  if (view === "painel") renderDashboard();
  else if (resourceNames[view]) renderResource(view);
}

function filtersFor(resource) {
  const controls = {
    clientes: `
      <select data-filter="ativo"><option value="">Todos os estados</option><option value="1">Ativos</option><option value="0">Inativos</option></select>`,
    bicicletas: `
      <select data-filter="tipo"><option value="">Todos os tipos</option>${[...new Set(state.bikes.map(item => item.tipo))].sort().map(type => `<option>${esc(type)}</option>`).join("")}</select>
      <select data-filter="cliente_id"><option value="">Todos os clientes</option>${state.clients.map(item => `<option value="${item.id}">${esc(item.nome)}</option>`).join("")}</select>
      <select data-filter="ativo"><option value="">Todas</option><option value="1">Ativas</option><option value="0">Inativas</option></select>`,
    reparacoes: `
      <select data-filter="estado"><option value="">Todos os estados</option>${["Recebida", "Em reparação", "Aguarda peças", "Pronta", "Entregue", "Cancelada"].map(item => `<option>${esc(item)}</option>`).join("")}</select>
      <select data-filter="prioridade"><option value="">Todas as prioridades</option>${["Urgente", "Alta", "Normal", "Baixa"].map(item => `<option>${item}</option>`).join("")}</select>
      <label class="filter-check"><input type="checkbox" data-filter="atrasadas" value="1"> Apenas atrasadas</label>`,
    tarefas: `
      <select data-filter="reparacao_id"><option value="">Todas as reparações</option>${state.repairs.map(item => `<option value="${item.id}">REP-${String(item.id).padStart(4, "0")} · ${esc(item.bicicleta_codigo)}</option>`).join("")}</select>
      <select data-filter="concluida"><option value="">Todas as tarefas</option><option value="0">Pendentes</option><option value="1">Concluídas</option></select>`
  };
  document.querySelector(`#filters-${resource}`).innerHTML = `
    <label class="filter-search"><input type="search" placeholder="Pesquisar ${resourceNames[resource].toLowerCase()}…" data-filter="q" aria-label="Pesquisar ${resourceNames[resource].toLowerCase()}"></label>
    ${controls[resource]}`;
  const container = document.querySelector(`#filters-${resource}`);
  container.querySelectorAll("[data-filter]").forEach(control => {
    control.addEventListener("input", () => renderResource(resource));
    control.addEventListener("change", () => renderResource(resource));
  });
}

function getFilters(resource) {
  const params = new URLSearchParams();
  document.querySelectorAll(`#filters-${resource} [data-filter]`).forEach(control => {
    if (control.type === "checkbox" ? control.checked : control.value) params.set(control.dataset.filter, control.type === "checkbox" ? control.value : control.value);
  });
  return params.toString();
}

function tableMarkup(resource, rows) {
  if (!rows.length) return `<div class="table-empty"><strong>Não há registos para mostrar.</strong>Tente ajustar a pesquisa ou os filtros.</div>`;
  const rowsHtml = rows.map(row => {
    if (resource === "clientes") return `<tr>
      <td><strong>${esc(row.nome)}</strong><span class="cell-sub">${esc(row.codigo)}</span></td>
      <td>${esc(row.telefone || "—")}<span class="cell-sub">${esc(row.email || "")}</span></td>
      <td>${row.ativo ? '<span class="badge badge-done">Ativo</span>' : '<span class="badge badge-cancel">Inativo</span>'}</td>
      <td class="actions-cell"><button class="small-action" data-edit="${row.id}">Editar</button><button class="small-action" data-delete="${row.id}">Eliminar</button></td></tr>`;
    if (resource === "bicicletas") return `<tr>
      <td><strong>${esc(row.marca)} ${esc(row.modelo)}</strong><span class="cell-sub">${esc(row.codigo)} · ${esc(row.tipo)}</span></td>
      <td>${esc(row.cliente_nome)}<span class="cell-sub">${esc(row.cliente_codigo)}</span></td>
      <td>${esc(row.cor || "—")}</td><td>${row.ativo ? '<span class="badge badge-done">Ativa</span>' : '<span class="badge badge-cancel">Inativa</span>'}</td>
      <td class="actions-cell"><button class="small-action" data-edit="${row.id}">Editar</button><button class="small-action" data-delete="${row.id}">Eliminar</button></td></tr>`;
    if (resource === "reparacoes") {
      const overdue = ["Recebida", "Em reparação", "Aguarda peças"].includes(row.estado) && row.data_prevista < today;
      const progress = row.total_tarefas ? Math.round(row.tarefas_concluidas * 100 / row.total_tarefas) : 0;
      const final = ["Entregue", "Cancelada"].includes(row.estado);
      const deletable = row.estado === "Cancelada" && row.total_tarefas === 0;
      return `<tr>
        <td><span class="reference">REP-${String(row.id).padStart(4, "0")}</span><strong>${esc(row.descricao)}</strong><span class="cell-sub">${esc(row.bicicleta_codigo)} · ${esc(row.marca)} ${esc(row.modelo)}</span></td>
        <td>${statusBadge(row.estado)}${overdue ? '<span class="cell-sub overdue-text">Prazo ultrapassado</span>' : ""}</td>
        <td>${esc(row.cliente_nome)}<span class="cell-sub">${esc(row.responsavel)}</span></td>
        <td>${datePt(row.data_prevista)}<span class="cell-sub">${progress}% · ${row.tarefas_concluidas}/${row.total_tarefas} tarefas</span></td>
        <td><strong>${euro(row.total_centimos)}</strong><span class="cell-sub">${esc(row.prioridade)}</span></td>
        <td class="actions-cell"><button class="small-action" data-edit="${row.id}" ${final ? "disabled title=\"O histórico final não pode ser alterado\"" : ""}>${final ? "Histórico" : "Abrir"}</button>${deletable ? `<button class="small-action" data-delete="${row.id}">Eliminar</button>` : ""}</td></tr>`;
    }
    const taskLocked = ["Pronta", "Entregue", "Cancelada"].includes(row.reparacao_estado);
    return `<tr>
      <td><strong>${esc(row.descricao)}</strong><span class="cell-sub">${esc(row.bicicleta_codigo)} · REP-${String(row.reparacao_id).padStart(4, "0")}</span></td>
      <td>${esc(row.reparacao_descricao)}<span class="cell-sub">${statusBadge(row.reparacao_estado)}</span></td>
      <td>${row.concluida ? '<span class="badge badge-done">Concluída</span>' : '<span class="badge badge-wait">Pendente</span>'}</td>
      <td>${row.quantidade} × ${euro(row.preco_unitario_centimos)}<span class="cell-sub">${euro(row.quantidade * row.preco_unitario_centimos)}</span></td>
      <td class="actions-cell"><button class="small-action" data-toggle-task="${row.id}" data-next="${row.concluida ? 0 : 1}" ${taskLocked ? "disabled title=\"As tarefas de uma reparação pronta ou encerrada estão protegidas\"" : ""}>${row.concluida ? "Reabrir" : "Concluir"}</button><button class="small-action" data-edit="${row.id}" ${taskLocked ? "disabled" : ""}>Editar</button><button class="small-action" data-delete="${row.id}" ${taskLocked ? "disabled" : ""}>Eliminar</button></td></tr>`;
  }).join("");
  const heads = {
    clientes: ["Cliente", "Contacto", "Situação", "Ações"],
    bicicletas: ["Bicicleta", "Proprietário", "Cor", "Situação", "Ações"],
    reparacoes: ["Reparação / bicicleta", "Estado", "Cliente / responsável", "Prazo / progresso", "Valor previsto", "Ações"],
    tarefas: ["Tarefa", "Reparação", "Progresso", "Quantidade / valor", "Ações"]
  }[resource];
  return `<div class="table-wrap"><table class="data-table"><thead><tr>${heads.map(head => `<th>${head}</th>`).join("")}</tr></thead><tbody>${rowsHtml}</tbody></table></div><div class="table-footer">${rows.length} ${rows.length === 1 ? "registo" : "registos"}</div>`;
}

async function renderResource(resource) {
  const container = document.querySelector(`#list-${resource}`);
  if (!container) return;
  try {
    const query = getFilters(resource);
    const rows = await request(`/api/${resource}${query ? `?${query}` : ""}`);
    container.innerHTML = `<div class="panel list-panel">${tableMarkup(resource, rows)}</div>`;
    container.querySelectorAll("[data-edit]").forEach(button => button.addEventListener("click", () => openForm(resource, Number(button.dataset.edit))));
    container.querySelectorAll("[data-delete]").forEach(button => button.addEventListener("click", () => deleteRecord(resource, Number(button.dataset.delete))));
    container.querySelectorAll("[data-toggle-task]").forEach(button => button.addEventListener("click", () => toggleTask(Number(button.dataset.toggleTask), button.dataset.next === "1")));
  } catch (error) {
    container.innerHTML = `<div class="panel table-empty"><strong>Não foi possível carregar os registos.</strong>${esc(error.message)}</div>`;
  }
}

function renderDashboard() {
  const values = state.summary;
  if (!values) return;
  const cards = [
    ["Reparações abertas", values.reparacoes_abertas, "Ordens ainda na oficina", "◷", ""],
    ["Atrasadas", values.atrasadas, `${values.urgentes_atrasadas} urgentes`, "!", "danger"],
    ["À espera de peças", values.a_aguardar_pecas, "Bloqueios de material", "↗", "warning"],
    ["Prontas para levantar", values.prontas_levantamento, "Aguarda o cliente", "✓", "ready"]
  ];
  document.querySelector("#dashboard-stats").innerHTML = cards.map(([label, amount, hint, icon, variant]) => `<article class="stat-card ${variant}"><div class="stat-top"><span class="stat-label">${label}</span><span class="stat-icon">${icon}</span></div><div class="stat-value">${amount}</div><div class="stat-foot">${hint}</div></article>`).join("");
  document.querySelector("#nav-open").textContent = values.reparacoes_abertas;
  const urgent = state.repairs.filter(row => row.prioridade === "Urgente" && !["Entregue", "Cancelada"].includes(row.estado));
  const waiting = values.a_aguardar_pecas;
  const items = [
    ["⏱", "Prazos ultrapassados", `${values.atrasadas} reparações · ${values.urgentes_atrasadas} urgentes`, values.atrasadas, "red"],
    ["◷", "À espera de peças", "Confirme encomendas e prazos", waiting, ""],
    ["✓", "Prontas para levantamento", "Avise o cliente quando possível", values.prontas_levantamento, ""]
  ];
  document.querySelector("#attention-list").innerHTML = items.map(([icon, title, caption, amount, variant]) => `<div class="attention-item ${variant}"><span class="attention-icon">${icon}</span><span><strong>${title}</strong><small>${caption}</small></span><span class="attention-value">${amount}</span></div>`).join("");
  document.querySelector("#pending-count").textContent = values.tarefas_pendentes;
  const activeRepairIds = new Set(state.repairs.filter(item => !["Entregue", "Cancelada"].includes(item.estado)).map(item => item.id));
  const activeCompleted = state.tasks.filter(task => activeRepairIds.has(task.reparacao_id) && task.concluida).length;
  const denominator = Math.max(1, values.tarefas_pendentes + activeCompleted);
  document.querySelector("#pending-progress").style.width = `${Math.min(100, values.tarefas_pendentes * 100 / denominator)}%`;
  document.querySelector("#progress-caption").textContent = `${values.tarefas_pendentes} tarefas por concluir nas reparações abertas`;
  const recent = state.repairs.slice(0, 5);
  document.querySelector("#recent-repairs").innerHTML = tableMarkup("reparacoes", recent).replace(/<div class="table-footer">[\s\S]*?<\/div>$/, "");
  const urgentButton = document.querySelector("#view-painel .button-primary");
  urgentButton?.setAttribute("aria-label", "Criar nova reparação");
}

function field(label, key, value = "", type = "text", options = {}) {
  const full = options.full ? " full" : "";
  let control;
  if (type === "select") {
    control = `<select name="${key}" ${options.disabled ? "disabled" : ""} ${options.required === false ? "" : "required"}>${options.options || ""}</select>`;
  } else if (type === "textarea") {
    control = `<textarea name="${key}" maxlength="${options.maxlength || 1000}" ${options.required === false ? "" : "required"}>${esc(value)}</textarea>`;
  } else if (type === "checkbox") {
    control = `<label class="check-control"><input name="${key}" type="checkbox" ${value ? "checked" : ""} ${options.disabled ? "disabled" : ""}><span>${options.help || "Ativo"}</span></label>`;
  } else {
    control = `<input name="${key}" type="${type}" value="${esc(value)}" ${options.required === false ? "" : "required"} ${options.disabled ? "disabled" : ""} ${options.step ? `step="${options.step}"` : ""} ${options.min !== undefined ? `min="${options.min}"` : ""} ${options.max !== undefined ? `max="${options.max}"` : ""} ${options.maxlength ? `maxlength="${options.maxlength}"` : ""}>`;
  }
  return `<label class="form-field${full}"><span>${label}</span>${control}${options.note ? `<small class="field-help">${options.note}</small>` : ""}</label>`;
}

function modalFields(resource, item) {
  const isNew = !item;
  if (resource === "clientes") return [
    field("Código", "codigo", item?.codigo || "", "text", { maxlength: 24 }),
    field("Nome", "nome", item?.nome || "", "text", { maxlength: 100 }),
    field("Telefone", "telefone", item?.telefone || "", "tel", { required: false, maxlength: 30 }),
    field("E-mail", "email", item?.email || "", "email", { required: false, maxlength: 120 }),
    field("Observações", "observacoes", item?.observacoes || "", "textarea", { full: true, required: false, maxlength: 500 }),
    field("Estado", "ativo", item ? Boolean(item.ativo) : true, "checkbox", { help: "Cliente ativo" })
  ].join("");
  if (resource === "bicicletas") {
    const customers = state.clients.filter(client => client.ativo || client.id === item?.cliente_id);
    const options = customers.map(client => `<option value="${client.id}" ${item?.cliente_id === client.id ? "selected" : ""}>${esc(client.nome)} · ${esc(client.codigo)}</option>`).join("");
    const types = ["Urbana", "Montanha", "Estrada", "Elétrica", "BMX", "Outra"];
    return [
      field("Código", "codigo", item?.codigo || "", "text", { maxlength: 24 }),
      field("Proprietário", "cliente_id", item?.cliente_id || "", "select", { options }),
      field("Marca", "marca", item?.marca || "", "text", { maxlength: 60 }),
      field("Modelo", "modelo", item?.modelo || "", "text", { maxlength: 60 }),
      field("Tipo", "tipo", item?.tipo || "", "select", { options: `<option value="">Selecione</option>${types.map(type => `<option ${item?.tipo === type ? "selected" : ""}>${type}</option>`).join("")}` }),
      field("Cor", "cor", item?.cor || "", "text", { required: false, maxlength: 40 }),
      field("Observações", "observacoes", item?.observacoes || "", "textarea", { full: true, required: false, maxlength: 500 }),
      field("Estado", "ativo", item ? Boolean(item.ativo) : true, "checkbox", { help: "Bicicleta ativa" })
    ].join("");
  }
  if (resource === "reparacoes") {
    const busy = new Set(state.repairs.filter(row => !["Entregue", "Cancelada"].includes(row.estado)).map(row => row.bicicleta_id));
    const bikes = state.bikes.filter(bike => (bike.ativo && state.clients.find(client => client.id === bike.cliente_id)?.ativo && (!busy.has(bike.id) || item?.bicicleta_id === bike.id)));
    const bikeOptions = bikes.map(bike => `<option value="${bike.id}" ${item?.bicicleta_id === bike.id ? "selected" : ""}>${esc(bike.codigo)} · ${esc(bike.marca)} ${esc(bike.modelo)} — ${esc(bike.cliente_nome)}</option>`).join("");
    const priority = ["Urgente", "Alta", "Normal", "Baixa"];
    const statuses = ["Recebida", "Em reparação", "Aguarda peças", "Pronta", "Entregue", "Cancelada"];
    return [
      field("Bicicleta", "bicicleta_id", item?.bicicleta_id || "", "select", { options: bikeOptions, disabled: !isNew }),
      field("Prioridade", "prioridade", item?.prioridade || "Normal", "select", { options: priority.map(value => `<option ${item?.prioridade === value ? "selected" : ""}>${value}</option>`).join("") }),
      field("Descrição do serviço", "descricao", item?.descricao || "", "text", { full: true, maxlength: 500 }),
      field("Responsável", "responsavel", item?.responsavel || "", "text", { maxlength: 100 }),
      field("Data de entrada", "data_entrada", item?.data_entrada || today, "date", { disabled: !isNew, max: today }),
      field("Prazo previsto", "data_prevista", item?.data_prevista || today, "date", { min: item?.data_entrada || today }),
      ...(item ? [field("Estado", "estado", item.estado, "select", { options: statuses.map(value => `<option ${item.estado === value ? "selected" : ""}>${value}</option>`).join("") })] : []),
      field("Observações", "observacoes", item?.observacoes || "", "textarea", { full: true, required: false, maxlength: 1000 })
    ].join("");
  }
  const repairs = state.repairs.filter(repair => !["Pronta", "Entregue", "Cancelada"].includes(repair.estado) || repair.id === item?.reparacao_id);
  const repairOptions = repairs.map(repair => `<option value="${repair.id}" ${item?.reparacao_id === repair.id ? "selected" : ""}>REP-${String(repair.id).padStart(4, "0")} · ${esc(repair.bicicleta_codigo)} · ${esc(repair.descricao)}</option>`).join("");
  const euros = item ? (item.preco_unitario_centimos / 100).toFixed(2).replace(".", ",") : "";
  return [
    field("Reparação", "reparacao_id", item?.reparacao_id || "", "select", { options: repairOptions, disabled: !isNew }),
    field("Quantidade", "quantidade", item?.quantidade || 1, "number", { min: 1, maxlength: 2 }),
    field("Descrição da tarefa", "descricao", item?.descricao || "", "text", { full: true, maxlength: 200 }),
    field("Preço unitário (€)", "preco_unitario", euros, "text", { note: "Até duas casas decimais. Exemplo: 9,00.", maxlength: 7 }),
    field("Progresso", "concluida", item ? Boolean(item.concluida) : false, "checkbox", { help: "Tarefa concluída", disabled: item?.reparacao_estado === "Pronta" })
  ].join("");
}

async function openForm(resource, editId = null) {
  state.currentResource = resource;
  state.editing = editId;
  let item = null;
  try {
    if (editId) {
      const list = await request(`/api/${resource}`);
      item = list.find(entry => entry.id === editId);
      if (!item) throw new Error("O registo já não está disponível.");
    }
    const form = document.querySelector("#record-form");
    form.dataset.resource = resource;
    form.dataset.id = editId || "";
    document.querySelector("#dialog-title").textContent = `${editId ? "Editar" : "Novo"} ${resource === "reparacoes" ? "reparação" : resource === "tarefas" ? "tarefa" : resource === "bicicletas" ? "bicicleta" : "cliente"}`;
    document.querySelector("#dialog-eyebrow").textContent = editId ? "ATUALIZAR REGISTO" : "NOVO REGISTO";
    document.querySelector("#form-fields").innerHTML = modalFields(resource, item);
    if (resource === "reparacoes" && !editId) {
      const entry = form.elements.data_entrada;
      const due = form.elements.data_prevista;
      entry.addEventListener("change", () => { due.min = entry.value; if (due.value < entry.value) due.value = entry.value; });
    }
    document.querySelector("#record-dialog").showModal();
  } catch (error) {
    toast(error.message, true);
  }
}

async function submitForm(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const resource = form.dataset.resource;
  const id = form.dataset.id;
  const fields = new FormData(form);
  const data = Object.fromEntries(fields.entries());
  for (const input of form.querySelectorAll('input[type="checkbox"]')) data[input.name] = input.checked;
  for (const key of ["cliente_id", "bicicleta_id", "reparacao_id", "quantidade"]) {
    if (data[key]) data[key] = Number(data[key]);
  }
  if (resource === "reparacoes" && id) {
    const original = state.repairs.find(repair => repair.id === Number(id));
    if (original) {
      data.bicicleta_id = original.bicicleta_id;
      data.data_entrada = original.data_entrada;
    }
  }
  if (resource === "tarefas" && id) {
    const original = state.tasks.find(task => task.id === Number(id));
    if (original) data.reparacao_id = original.reparacao_id;
  }
  try {
    await request(id ? `/api/${resource}/${id}` : `/api/${resource}`, {
      method: id ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data)
    });
    document.querySelector("#record-dialog").close();
    toast(id ? "Registo atualizado com sucesso." : "Registo criado com sucesso.");
    await refreshData();
    if (document.querySelector(`#view-${resource}`).classList.contains("active")) {
      filtersFor(resource);
      renderResource(resource);
    }
  } catch (error) {
    toast(error.message, true);
  }
}

async function deleteRecord(resource, id) {
  if (!window.confirm("Tem a certeza de que pretende eliminar este registo? A ação só é permitida quando não destrói histórico.")) return;
  try {
    await request(`/api/${resource}/${id}`, { method: "DELETE" });
    toast("Registo eliminado.");
    await refreshData();
    filtersFor(resource);
    renderResource(resource);
  } catch (error) {
    toast(error.message, true);
  }
}

async function toggleTask(id, completed) {
  const task = state.tasks.find(item => item.id === id);
  if (!task) return;
  try {
    await request(`/api/tarefas/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        reparacao_id: task.reparacao_id,
        descricao: task.descricao,
        quantidade: task.quantidade,
        preco_unitario_centimos: task.preco_unitario_centimos,
        concluida: completed
      })
    });
    toast(completed ? "Tarefa concluída." : "Tarefa reaberta.");
    await refreshData();
    renderResource("tarefas");
  } catch (error) {
    toast(error.message, true);
  }
}

async function refreshData() {
  try {
    const [clients, bikes, repairs, tasks, summary] = await Promise.all([
      request("/api/clientes"), request("/api/bicicletas"), request("/api/reparacoes"),
      request("/api/tarefas"), request("/api/resumo")
    ]);
    state.clients = clients;
    state.bikes = bikes;
    state.repairs = repairs;
    state.tasks = tasks;
    state.summary = summary;
    renderDashboard();
    for (const resource of Object.keys(resourceNames)) {
      if (document.querySelector(`#view-${resource}`).classList.contains("active")) {
        filtersFor(resource);
        renderResource(resource);
      }
    }
  } catch (error) {
    toast(error.message, true);
  }
}

async function restoreBackup(file) {
  if (!file) return;
  if (!window.confirm("O restauro vai substituir todos os dados atuais. Continue apenas se tiver a certeza.")) return;
  try {
    await request("/api/restauro", {
      method: "POST",
      headers: { "Content-Type": "application/vnd.sqlite3" },
      body: file
    });
    toast("Cópia restaurada. A atualizar os dados…");
    await refreshData();
    navigate("painel");
  } catch (error) {
    toast(error.message, true);
  } finally {
    document.querySelector("#restore-file").value = "";
  }
}

document.querySelectorAll("[data-view]").forEach(button => button.addEventListener("click", () => navigate(button.dataset.view)));
document.querySelectorAll("[data-create]").forEach(button => button.addEventListener("click", () => openForm(button.dataset.create)));
document.querySelector("#record-form").addEventListener("submit", submitForm);
document.querySelector("#dialog-close").addEventListener("click", () => document.querySelector("#record-dialog").close());
document.querySelector("#dialog-cancel").addEventListener("click", () => document.querySelector("#record-dialog").close());
document.querySelector("#backup-button").addEventListener("click", () => window.location.assign("/api/backup"));
document.querySelector("#restore-file").addEventListener("change", event => restoreBackup(event.target.files[0]));
window.addEventListener("hashchange", () => navigate(location.hash.slice(1)));
refreshData().then(() => navigate(location.hash.slice(1) || "painel"));
