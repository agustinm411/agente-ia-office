"use strict";
(function () {
  const { h, api, fmtDate, clp, announce } = window.Ofi;
  const panel = document.getElementById("panel");
  const tabs = document.getElementById("tabs");
  const APPS_LABEL = { writer: "Writer", calc: "Calc", impress: "Impress", base: "Base", email: "Correo" };
  const SUB = { exempt: "Sin cobro", active: "Activa", expiring: "Por vencer", expired: "Vencida", suspended: "Suspendida" };
  let plans = [];

  const SECTIONS = [
    ["usuarios", "Usuarios", renderUsers],
    ["planes", "Planes", renderPlans],
    ["pagos", "Pagos", renderPayments],
    ["consumo", "Consumo", renderUsage],
    ["equipos", "Equipos", renderDevices],
    ["bitacora", "Bitácora", renderAudit],
    ["config", "Configuración", renderConfig],
  ];

  function table(caption, headers, rows) {
    return h("div", { class: "table-wrap" }, h("table", null,
      h("caption", { text: caption }),
      h("thead", null, h("tr", null, headers.map((x) => h("th", { scope: "col", text: x })))),
      h("tbody", null, rows.length ? rows : [h("tr", null, h("td", { colspan: String(headers.length), text: "Sin datos." }))])));
  }

  function field(label, input, hint) {
    const id = input.id || ("f" + Math.random().toString(36).slice(2));
    input.id = id;
    return h("div", null, h("label", { for: id, text: label }), input, hint ? h("p", { class: "hint", text: hint }) : null);
  }

  function appsFieldset(legend, selected, name) {
    return h("fieldset", null, h("legend", { text: legend }),
      Object.entries(APPS_LABEL).map(([k, v]) => {
        const id = name + "-" + k;
        return h("div", { class: "row" }, h("input", { type: "checkbox", id, name, value: k, checked: selected.includes(k) }), h("label", { for: id, text: v, style: null }));
      }));
  }
  function checked(form, name) { return [...form.querySelectorAll("input[name='" + name + "']:checked")].map((x) => x.value); }

  function msgEl() { return h("p", { role: "status" }); }
  async function act(msg, fn, okText) {
    try { await fn(); msg.className = "ok"; msg.textContent = okText || "Listo."; announce(okText || "Listo."); return true; }
    catch (ex) { msg.className = "error"; msg.textContent = ex.message; announce(ex.message, true); return false; }
  }

  // ------------------------------------------------------------ usuarios
  const STATUS_LABEL = { active: "Activo", suspended: "Suspendido", pending: "Pendiente de aprobación", unverified: "Correo sin confirmar" };

  async function renderUsers() {
    const [data, pl] = await Promise.all([api("GET", "/api/admin/users"), api("GET", "/api/admin/plans")]);
    plans = pl.plans;
    const planSelect = (sel, withNone) => h("select", null, withNone ? h("option", { value: "", text: "Sin plan" }) : null,
      plans.map((p) => h("option", { value: String(p.id), selected: p.id === sel, text: p.name })));

    const inviteForm = h("form", { novalidate: true });
    const email = h("input", { type: "email", required: true, autocomplete: "off" });
    const plan = planSelect(plans[0] && plans[0].id, true);
    const role = h("select", null, h("option", { value: "user", text: "Usuario" }), h("option", { value: "admin", text: "Administrador" }));
    const imsg = msgEl();
    inviteForm.append(h("h3", { text: "Invitar usuario" }), field("Correo", email), field("Plan", plan), field("Rol", role), imsg,
      h("button", { type: "submit" }, "Enviar invitación"));
    inviteForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      let link = "";
      const ok = await act(imsg, async () => {
        const r = await api("POST", "/api/admin/invitations", { email: email.value, plan_id: plan.value ? Number(plan.value) : null, role: role.value });
        link = r.link + (r.email_sent ? "" : " (no se pudo enviar correo: copia el enlace)");
      }, "Invitación creada.");
      if (ok) {
        imsg.textContent = "Invitación creada. Enlace: " + link;
        const fresh = await api("GET", "/api/admin/users");
        document.getElementById("invites-box").replaceChildren(invitesTable(fresh.invitations));
        email.value = "";
      }
    });

    const rows = data.users.map((u) => {
      const q = u.quota;
      return h("tr", null,
        h("th", { scope: "row" }, h("button", { type: "button", class: "secondary", onclick: () => editUser(u) }, u.email)),
        h("td", { text: u.name || "—" }), h("td", { text: u.role === "admin" ? "Admin" : "Usuario" }),
        h("td", { text: STATUS_LABEL[u.status] || u.status }), h("td", { text: u.plan || "—" }),
        h("td", { text: u.apps.map((a) => APPS_LABEL[a]).join(", ") }),
        h("td", { text: q.used + " / " + q.limit + (q.blocked ? " (bloqueado)" : q.alert ? " (80 %)" : "") }),
        h("td", { text: (SUB[u.subscription.status] || u.subscription.status) + (u.subscription.period_end ? " hasta " + fmtDate(u.subscription.period_end) : "") }));
    });
    const planName = (id) => (plans.find((x) => x.id === id) || {}).name || "Sin plan";
    const invitesTable = (list) => table("Invitaciones pendientes", ["Correo", "Plan", "Vigencia", "Acción"], list.map((i) => h("tr", null,
      h("td", { text: i.email }), h("td", { text: planName(i.plan_id) }), h("td", { text: (i.expired ? "Expirada " : "Vence ") + fmtDate(i.expires_at) }),
      h("td", null, h("button", { type: "button", class: "secondary", "aria-label": "Anular invitación de " + i.email, onclick: async () => { await api("DELETE", "/api/admin/invitations/" + i.id); renderUsers(); } }, "Anular")))));
    const invitesBox = h("div", { id: "invites-box" }, invitesTable(data.invitations));
    const pendingUsers = data.users.filter((u) => u.status === "pending");
    const pendingBox = pendingUsers.length ? h("div", null, table("Solicitudes de cuenta por aprobar", ["Correo", "Nombre", "Pedida el", "Acción"],
      pendingUsers.map((u) => h("tr", null, h("td", { text: u.email }), h("td", { text: u.name || "—" }), h("td", { text: u.created_at ? fmtDate(u.created_at) : "—" }),
        h("td", null, h("div", { class: "row" },
          h("button", { type: "button", "aria-label": "Aprobar a " + u.email, onclick: async () => {
            await api("PATCH", "/api/admin/users/" + u.id, { status: "active" }); announce("Cuenta de " + u.email + " aprobada."); renderUsers();
          } }, "Aprobar"),
          h("button", { type: "button", class: "secondary", "aria-label": "Rechazar a " + u.email, onclick: async () => {
            if (!confirm("¿Rechazar y eliminar la solicitud de " + u.email + "?")) return;
            await api("DELETE", "/api/admin/users/" + u.id); announce("Solicitud de " + u.email + " rechazada."); renderUsers();
          } }, "Rechazar"))))))) : null;
    panel.replaceChildren(h("h2", { text: "Usuarios" }), pendingBox || "",
      table("Usuarios (elige un correo para editar)", ["Correo", "Nombre", "Rol", "Estado", "Plan", "Apps", "Peticiones del mes", "Suscripción"], rows),
      h("div", { id: "user-editor" }),
      inviteForm,
      invitesBox);

    function editUser(u) {
      const box = document.getElementById("user-editor");
      const form = h("form", { class: "card", novalidate: true });
      const name = h("input", { type: "text", value: u.name || "" });
      const status = h("select", null, Object.entries(STATUS_LABEL).map(([k, v]) => h("option", { value: k, selected: u.status === k, text: v })));
      const planSel = planSelect(u.plan_id, true);
      const override = h("input", { type: "checkbox", id: "ov-" + u.id, checked: u.apps_override !== null });
      const msg = msgEl();
      const extra = h("input", { type: "number", value: "50" });
      const reason = h("input", { type: "text", placeholder: "Motivo (opcional)" });
      const billingSel = h("select", null, h("option", { value: "exempt", selected: u.subscription.status === "exempt", text: "Sin cobro (invitado)" }), h("option", { value: "paid", selected: u.subscription.status !== "exempt", text: "Con cobro mensual" }));
      const periodEnd = h("input", { type: "date", value: u.subscription.period_end ? u.subscription.period_end.slice(0, 10) : "" });
      form.append(h("h3", { tabindex: "-1", text: "Editar " + u.email }),
        field("Nombre", name), field("Estado", status), field("Plan", planSel),
        h("div", { class: "row" }, override, h("label", { for: override.id, text: "Elegir apps manualmente (en vez de las del plan)" })),
        appsFieldset("Apps habilitadas", u.apps, "apps-" + u.id),
        h("div", { class: "row" }, h("button", { type: "submit" }, "Guardar cambios")),
        h("h4", { text: "Sumar peticiones extra este mes" }), field("Cantidad", extra), field("Motivo", reason),
        h("button", { type: "button", onclick: () => act(msg, () => api("POST", "/api/admin/users/" + u.id + "/adjustments", { extra_requests: Number(extra.value), reason: reason.value }), "Peticiones sumadas.").then(renderUsersKeep) }, "Sumar peticiones"),
        h("h4", { text: "Cobro" }), field("Modalidad", billingSel), field("Vence el (si tiene cobro)", periodEnd),
        h("button", { type: "button", onclick: () => act(msg, () => api("PATCH", "/api/admin/users/" + u.id + "/subscription", { billing: billingSel.value, period_end: periodEnd.value ? new Date(periodEnd.value + "T23:59:00").toISOString() : null }), "Cobro actualizado.").then(renderUsersKeep) }, "Guardar cobro"),
        h("h4", { text: "Zona de peligro" }),
        h("button", { type: "button", class: "danger", onclick: async () => {
          if (!confirm("¿Eliminar a " + u.email + "? Se borran sus datos personales y se revocan sus equipos.")) return;
          await act(msg, () => api("DELETE", "/api/admin/users/" + u.id), "Usuario eliminado."); renderUsers();
        } }, "Eliminar usuario"),
        msg);
      form.addEventListener("submit", (e) => {
        e.preventDefault();
        const body = { name: name.value, status: status.value, plan_id: planSel.value ? Number(planSel.value) : null };
        if (override.checked) body.apps_override = checked(form, "apps-" + u.id); else body.clear_apps_override = true;
        act(msg, () => api("PATCH", "/api/admin/users/" + u.id, body), "Usuario actualizado.").then(renderUsersKeep);
      });
      box.replaceChildren(form);
      form.querySelector("h3").focus();
    }
    function renderUsersKeep(ok) { if (ok) setTimeout(renderUsers, 1200); }
  }

  // --------------------------------------------------------------- planes
  async function renderPlans() {
    const data = await api("GET", "/api/admin/plans");
    const rows = data.plans.map((p) => h("tr", null,
      h("th", { scope: "row", text: p.name }), h("td", { text: clp(p.price_clp) }), h("td", { text: String(p.monthly_requests) }),
      h("td", { text: p.apps.map((a) => APPS_LABEL[a]).join(", ") }), h("td", { text: p.active ? "Sí" : "No" }), h("td", { text: String(p.users) }),
      h("td", null, h("div", { class: "row" },
        h("button", { type: "button", class: "secondary", "aria-label": "Editar " + p.name, onclick: () => planForm(p) }, "Editar"),
        h("button", { type: "button", class: "secondary", "aria-label": "Quitar " + p.name, onclick: async () => {
          if (!confirm("¿Quitar el plan " + p.name + "?")) return;
          try { await api("DELETE", "/api/admin/plans/" + p.id); renderPlans(); } catch (ex) { announce(ex.message, true); alert(ex.message); }
        } }, "Quitar")))));
    panel.replaceChildren(h("h2", { text: "Planes" }),
      table("Planes", ["Nombre", "Precio mensual", "Peticiones al mes", "Apps", "Activo", "Usuarios", "Acciones"], rows),
      h("button", { type: "button", onclick: () => planForm(null) }, "Agregar plan"), h("div", { id: "plan-editor" }));

    function planForm(p) {
      const form = h("form", { class: "card", novalidate: true });
      const name = h("input", { type: "text", required: true, value: p ? p.name : "" });
      const price = h("input", { type: "number", min: "0", required: true, value: p ? String(p.price_clp) : "0" });
      const reqs = h("input", { type: "number", min: "0", required: true, value: p ? String(p.monthly_requests) : "100" });
      const active = h("input", { type: "checkbox", id: "plan-active", checked: p ? p.active : true });
      const msg = msgEl();
      form.append(h("h3", { tabindex: "-1", text: p ? "Editar plan " + p.name : "Nuevo plan" }),
        field("Nombre", name), field("Precio mensual en pesos chilenos (CLP)", price), field("Peticiones al mes", reqs, "Cada mensaje del usuario cuenta como una petición. No se acumulan."),
        appsFieldset("Apps incluidas", p ? p.apps : ["writer", "calc", "impress"], "plan-apps"),
        h("div", { class: "row" }, active, h("label", { for: "plan-active", text: "Plan activo" })), msg,
        h("button", { type: "submit" }, "Guardar plan"));
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = { name: name.value, price_clp: Number(price.value), monthly_requests: Number(reqs.value), apps: checked(form, "plan-apps"), active: active.checked };
        if (await act(msg, () => api(p ? "PUT" : "POST", "/api/admin/plans" + (p ? "/" + p.id : ""), body), "Plan guardado.")) setTimeout(renderPlans, 1000);
      });
      document.getElementById("plan-editor").replaceChildren(form);
      form.querySelector("h3").focus();
    }
  }

  // ---------------------------------------------------------------- pagos
  async function renderPayments() {
    const [data, users] = await Promise.all([api("GET", "/api/admin/payments"), api("GET", "/api/admin/users")]);
    const rows = data.payments.map((p) => h("tr", null,
      h("td", { text: fmtDate(p.paid_at) }), h("td", { text: p.email }), h("td", { text: clp(p.amount_clp) }), h("td", { text: p.method }),
      h("td", { text: p.reference || "—" }),
      h("td", null, p.has_receipt ? h("a", { href: "/api/admin/payments/" + p.id + "/receipt" }, "Descargar " + (p.receipt_name || "")) : "—"),
      h("td", { text: { pending: "Pendiente", validated: "Validado", rejected: "Rechazado" }[p.status] }),
      h("td", null, p.status === "pending" ? h("div", { class: "row" },
        h("button", { type: "button", onclick: async () => { await api("POST", "/api/admin/payments/" + p.id + "/validate"); announce("Pago validado."); renderPayments(); } }, "Validar"),
        h("button", { type: "button", class: "secondary", onclick: async () => { await api("POST", "/api/admin/payments/" + p.id + "/reject"); announce("Pago rechazado."); renderPayments(); } }, "Rechazar")) : "—")));
    const subs = data.subscriptions.map((s) => h("tr", null, h("td", { text: s.email }), h("td", { text: SUB[s.status] || s.status }),
      h("td", { text: s.period_end ? fmtDate(s.period_end) : "—" }), h("td", { text: s.provider === "mercadopago" ? "Mercado Pago" : "Manual" })));

    const form = h("form", { class: "card", novalidate: true });
    const user = h("select", null, users.users.map((u) => h("option", { value: String(u.id), text: u.email })));
    const amount = h("input", { type: "number", min: "1", required: true });
    const method = h("select", null, h("option", { value: "transferencia", text: "Transferencia" }), h("option", { value: "efectivo", text: "Efectivo" }));
    const date = h("input", { type: "date", value: new Date().toISOString().slice(0, 10) });
    const ref = h("input", { type: "text" });
    const file = h("input", { type: "file", accept: "image/*,application/pdf" });
    const validateNow = h("input", { type: "checkbox", id: "pay-validate", checked: true });
    const msg = msgEl();
    form.append(h("h3", { text: "Registrar pago manual" }), field("Cliente", user), field("Monto (CLP)", amount), field("Medio", method),
      field("Fecha de pago", date), field("Referencia o número de operación", ref), field("Comprobante (opcional, máx. 5 MB)", file),
      h("div", { class: "row" }, validateNow, h("label", { for: "pay-validate", text: "Validar ahora (activa un mes de servicio)" })), msg,
      h("button", { type: "submit" }, "Registrar pago"));
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      let receipt = null, receiptName = null;
      if (file.files[0]) {
        const buf = await file.files[0].arrayBuffer();
        let bin = ""; new Uint8Array(buf).forEach((b) => { bin += String.fromCharCode(b); });
        receipt = btoa(bin); receiptName = file.files[0].name;
      }
      if (await act(msg, () => api("POST", "/api/admin/payments", { user_id: Number(user.value), amount_clp: Number(amount.value), method: method.value,
        paid_at: new Date(date.value + "T12:00:00").toISOString(), reference: ref.value, receipt_base64: receipt, receipt_name: receiptName, validate_now: validateNow.checked }), "Pago registrado.")) setTimeout(renderPayments, 1000);
    });
    panel.replaceChildren(h("h2", { text: "Pagos" }), form,
      table("Pagos registrados", ["Fecha", "Cliente", "Monto", "Medio", "Referencia", "Comprobante", "Estado", "Acciones"], rows),
      table("Suscripciones", ["Cliente", "Estado", "Vence", "Medio"], subs),
      h("button", { type: "button", class: "secondary", onclick: async () => { const r = await api("POST", "/api/admin/subscriptions/refresh"); announce("Estados actualizados: " + JSON.stringify(r)); renderPayments(); } }, "Recalcular estados ahora"));
  }

  // -------------------------------------------------------------- consumo
  async function renderUsage(month) {
    const data = await api("GET", "/api/admin/usage" + (month ? "?month=" + month : ""));
    const sel = h("select", { id: "usage-month", onchange: (e) => renderUsage(e.target.value) },
      (data.months.length ? data.months : [data.month]).map((m) => h("option", { value: m, selected: m === data.month, text: m })));
    const rows = data.users.map((u) => h("tr", null, h("th", { scope: "row", text: u.email }), h("td", { text: String(u.requests) }),
      h("td", { text: "US$ " + u.cost_usd.toFixed(4) }), h("td", { text: clp(u.cost_clp) }), h("td", { text: "US$ " + u.cost_per_request_usd.toFixed(4) }),
      h("td", { text: u.input_tokens + " / " + u.output_tokens + " / " + u.cache_read_tokens })));
    panel.replaceChildren(h("h2", { text: "Consumo" }), field("Mes", sel),
      h("p", { text: "Total: " + data.total_requests + " peticiones, US$ " + data.total_cost_usd.toFixed(2) + " (" + clp(data.total_cost_clp) + "). Límite global: US$ " + data.spend_limit_usd + "." }),
      table("Consumo por usuario", ["Usuario", "Peticiones", "Costo API (USD)", "Costo API (CLP aprox.)", "Costo por petición", "Tokens entrada / salida / caché"], rows));
  }

  // -------------------------------------------------------------- equipos
  async function renderDevices() {
    const data = await api("GET", "/api/admin/devices");
    const rows = data.devices.map((d) => h("tr", null, h("td", { text: d.email }), h("td", { text: d.name || "—" }),
      h("td", { text: d.kind === "agent" ? "Agente local" : (/^Microsoft Office/.test(d.os || "") ? "Complemento de Office" : "Extensión") }), h("td", { text: d.os || "—" }), h("td", { text: d.lo_version || "—" }),
      h("td", { text: d.agent_version || "—" }), h("td", { text: d.revoked ? "Revocado" : d.online ? "Conectado" : "Desconectado" }), h("td", { text: fmtDate(d.last_seen) }),
      h("td", null, d.revoked ? "—" : h("button", { type: "button", class: "secondary", onclick: async () => {
        if (!confirm("¿Revocar este equipo?")) return; await api("POST", "/api/admin/devices/" + d.id + "/revoke"); announce("Equipo revocado."); renderDevices();
      } }, "Revocar"))));
    panel.replaceChildren(h("h2", { text: "Equipos vinculados" }),
      table("Agentes locales y extensiones", ["Usuario", "Equipo", "Tipo", "Sistema", "LibreOffice", "Versión agente", "Estado", "Última conexión", "Acción"], rows));
  }

  // ------------------------------------------------------------- bitácora
  async function renderAudit() {
    const kind = h("input", { type: "search", placeholder: "Ej.: action, login, payment" });
    const list = h("div");
    async function load() {
      const data = await api("GET", "/api/admin/audit?limit=200" + (kind.value ? "&kind=" + encodeURIComponent(kind.value) : ""));
      list.replaceChildren(table("Últimos eventos", ["Fecha", "Evento", "Usuario", "Por", "Detalle"], data.entries.map((e) => h("tr", null,
        h("td", { text: fmtDate(e.created_at) }), h("td", { text: e.kind }), h("td", { text: e.user || "—" }), h("td", { text: e.actor || "—" }),
        h("td", { text: JSON.stringify(e.detail) })))));
    }
    const form = h("form", { class: "row", onsubmit: (e) => { e.preventDefault(); load(); } }, field("Filtrar por tipo de evento", kind), h("button", { type: "submit" }, "Filtrar"));
    panel.replaceChildren(h("h2", { text: "Bitácora" }), form, list);
    load();
  }

  // -------------------------------------------------------- configuración
  async function renderConfig() {
    const [c, pl] = await Promise.all([api("GET", "/api/admin/config"), api("GET", "/api/admin/plans")]);
    const form = h("form", { novalidate: true });
    const signupModes = { invite: "Solo por invitación", open: "Registro abierto (cualquiera puede crear su cuenta)", approval: "Registro con aprobación del administrador" };
    const signupMode = h("select", null, Object.entries(signupModes).map(([k, v]) => h("option", { value: k, selected: c.signup_mode === k, text: v })));
    const signupPlan = h("select", null, h("option", { value: "0", text: "Sin plan" }),
      pl.plans.map((p) => h("option", { value: String(p.id), selected: p.id === c.signup_plan_id, text: p.name })));
    const inputs = {};
    const num = (k, label, hint, step) => { inputs[k] = h("input", { type: "number", step: step || "any", value: String(c[k]) }); return field(label, inputs[k], hint); };
    inputs.model = h("input", { type: "text", value: c.model });
    inputs.effort = h("select", null, ["low", "medium", "high", "xhigh", "max"].map((e) => h("option", { value: e, selected: e === c.effort, text: e })));
    const kinds = { send: "Enviar correos", delete: "Borrar", overwrite: "Sobrescribir archivos" };
    const msg = msgEl();
    form.append(h("h2", { text: "Configuración global" }),
      h("fieldset", null, h("legend", { text: "Alta de usuarios" }),
        field("Modo de alta", signupMode, "Con registro abierto o con aprobación, la página de inicio de sesión muestra «Crear una cuenta» y cada persona debe confirmar su correo con un enlace."),
        c.system_mail_enabled ? null : h("p", { class: "error", text: "Atención: el correo del sistema (SMTP) no está configurado en el servidor. Sin él no se pueden enviar los enlaces de confirmación y el registro sin invitación no funcionará." }),
        field("Plan para quienes se registran sin invitación", signupPlan)),
      field("Modelo", inputs.model, "Identificador del modelo de Anthropic."),
      field("Esfuerzo de razonamiento", inputs.effort, "Más esfuerzo = mejores resultados en tareas difíciles, pero más costo."),
      num("monthly_spend_limit_usd", "Límite total de gasto mensual (USD)", "Al llegar al límite se bloquean las peticiones de todos."),
      h("fieldset", null, h("legend", { text: "Acciones que requieren confirmación" }),
        Object.entries(kinds).map(([k, v]) => h("div", { class: "row" }, h("input", { type: "checkbox", id: "ck-" + k, name: "confirm", value: k, checked: c.confirm_kinds.includes(k) }), h("label", { for: "ck-" + k, text: v })))),
      num("max_message_chars", "Tamaño máximo por petición (caracteres)", null, "1"),
      num("max_tool_iterations", "Pasos máximos por petición", null, "1"),
      num("max_tokens", "Tokens máximos por respuesta", null, "1"),
      num("price_input", "Precio entrada (USD por millón de tokens)"), num("price_output", "Precio salida (USD por millón)"),
      num("price_cache_read", "Precio lectura de caché (USD por millón)"), num("price_cache_write", "Precio escritura de caché (USD por millón)"),
      num("usd_to_clp", "Tipo de cambio USD a CLP"), num("alert_ratio", "Umbral de alerta de cuota (0 a 1)"),
      num("grace_days", "Días de gracia antes de suspender", null, "1"), num("expiring_notice_days", "Días de aviso antes del vencimiento", null, "1"),
      msg, h("button", { type: "submit" }, "Guardar configuración"));
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const body = { model: inputs.model.value, effort: inputs.effort.value, confirm_kinds: checked(form, "confirm"),
        signup_mode: signupMode.value, signup_plan_id: Number(signupPlan.value) };
      for (const k of Object.keys(inputs)) if (!["model", "effort"].includes(k)) body[k] = Number(inputs[k].value);
      act(msg, () => api("PUT", "/api/admin/config", body), "Configuración guardada.");
    });
    panel.replaceChildren(form);
  }

  // ---------------------------------------------------------- pestañas
  function select(key) {
    for (const b of tabs.querySelectorAll("button")) {
      const on = b.dataset.key === key;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.tabIndex = on ? 0 : -1;
    }
    const sec = SECTIONS.find((s) => s[0] === key);
    panel.setAttribute("aria-label", sec[1]);
    history.replaceState(null, "", "#" + key);
    sec[2]().catch((ex) => { panel.replaceChildren(h("p", { class: "error", role: "alert", text: ex.message })); });
  }
  SECTIONS.forEach(([key, label], i) => {
    tabs.append(h("button", { type: "button", role: "tab", dataset: { key }, "aria-controls": "panel", onclick: () => select(key) }, label));
  });
  tabs.addEventListener("keydown", (e) => {
    const btns = [...tabs.querySelectorAll("button")];
    const i = btns.indexOf(document.activeElement);
    if (i < 0) return;
    let j = null;
    if (e.key === "ArrowRight") j = (i + 1) % btns.length;
    if (e.key === "ArrowLeft") j = (i - 1 + btns.length) % btns.length;
    if (e.key === "Home") j = 0;
    if (e.key === "End") j = btns.length - 1;
    if (j !== null) { e.preventDefault(); btns[j].focus(); select(btns[j].dataset.key); }
  });

  api("GET", "/api/admin/config").then(() => {
    const start = (location.hash || "#usuarios").slice(1);
    select(SECTIONS.some((s) => s[0] === start) ? start : "usuarios");
  }).catch((ex) => {
    document.getElementById("gate").textContent = ex.message + (ex.status === 403 ? " Ve a Mi cuenta > Seguridad." : "");
  });
})();
