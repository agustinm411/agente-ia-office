"use strict";
(function () {
  const { h, api, fmtDate, announce } = window.Ofi;
  const params = new URLSearchParams(location.search);
  const SUB = { exempt: "Sin cobro (invitado)", active: "Activa", expiring: "Por vencer", expired: "Vencida (en días de gracia)", suspended: "Suspendida" };
  let presets = {};

  function dl(pairs) {
    const el = document.getElementById("plan-info");
    el.replaceChildren();
    for (const [k, v] of pairs) el.append(h("dt", { text: k }), h("dd", { text: v }));
  }

  async function loadMe() {
    const me = await api("GET", "/api/auth/me");
    const q = me.quota;
    dl([
      ["Nombre", me.name || "—"], ["Correo", me.email], ["Plan", me.plan || "Sin plan"],
      ["Apps habilitadas", me.apps.join(", ") || "ninguna"],
      ["Peticiones este mes", q.used + " de " + q.limit + (q.extra_requests ? " (incluye " + q.extra_requests + " extra)" : "")],
      ["Suscripción", SUB[me.subscription.status] || me.subscription.status],
      ["Vence", me.subscription.period_end ? fmtDate(me.subscription.period_end) : "—"],
    ]);
    document.getElementById("pay").hidden = me.subscription.status === "exempt";
    if (me.role === "admin") {
      document.getElementById("totp-section").hidden = false;
      document.getElementById("totp-state").textContent = me.totp_enabled ? "Activo." : "No configurado. El panel de control lo exige.";
      document.getElementById("totp-start").hidden = me.totp_enabled;
    }
  }

  async function loadDownloads() {
    const ul = document.getElementById("downloads");
    const data = await api("GET", "/api/downloads");
    ul.replaceChildren();
    const names = { windows: "Windows (.msi)", macos: "macOS (.pkg)", deb: "Linux Debian/Ubuntu (.deb)", rpm: "Linux Fedora/openSUSE (.rpm)", any: "Extensión de LibreOffice (.oxt)" };
    for (const [comp, entry] of Object.entries(data)) {
      for (const [k, href] of Object.entries(entry.files || {})) {
        ul.append(h("li", null, h("a", { href }, (names[k] || k) + " – versión " + entry.version)));
      }
    }
    if (!ul.children.length) ul.append(h("li", { text: "Aún no hay instaladores publicados. Pide uno al administrador." }));
  }

  async function loadDevices() {
    const data = await api("GET", "/api/devices/mine");
    const t = document.getElementById("devices");
    const cap = t.querySelector("caption");
    t.replaceChildren(cap);
    t.append(h("thead", null, h("tr", null, ["Equipo", "Tipo", "Sistema", "LibreOffice", "Estado", "Acción"].map((x) => h("th", { scope: "col", text: x })))));
    const tb = h("tbody");
    for (const d of data.devices) {
      const state = d.revoked ? "Revocado" : d.online ? "Conectado" : "Desconectado (visto " + fmtDate(d.last_seen) + ")";
      const btn = d.revoked ? "—" : h("button", { type: "button", class: "secondary", "aria-label": "Revocar " + (d.name || "equipo"),
        onclick: async () => { if (confirm("¿Revocar este equipo? Dejará de funcionar hasta volver a vincularlo.")) { await api("POST", "/api/devices/" + d.id + "/revoke"); announce("Equipo revocado."); loadDevices(); } } }, "Revocar");
      tb.append(h("tr", null, h("td", { text: d.name || "—" }), h("td", { text: d.kind === "agent" ? "Agente local" : (/^Microsoft Office/.test(d.os || "") ? "Complemento de Office" : "Extensión") }),
        h("td", { text: d.os || "—" }), h("td", { text: d.lo_version || "—" }), h("td", { text: state }), h("td", null, btn)));
    }
    if (!data.devices.length) tb.append(h("tr", null, h("td", { colspan: "6", text: "Sin equipos vinculados." })));
    t.append(tb);
  }

  async function loadMail() {
    const data = await api("GET", "/api/me/mail");
    presets = data.presets;
    const a = data.account;
    if (a) {
      for (const k of ["smtp_host", "smtp_port", "security", "username", "from_addr", "from_name"]) document.getElementById(k).value = a[k];
    }
  }

  document.getElementById("preset").addEventListener("change", (e) => {
    const p = presets[e.target.value];
    document.getElementById("preset-note").textContent = p ? p.note : "";
    if (p) { for (const k of ["smtp_host", "smtp_port", "security"]) document.getElementById(k).value = p[k]; }
  });
  document.getElementById("from_addr").addEventListener("change", (e) => {
    const u = document.getElementById("username");
    if (!u.value) u.value = e.target.value;
  });
  document.getElementById("mail-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = document.getElementById("mail-msg");
    const v = (id) => document.getElementById(id).value;
    try {
      await api("PUT", "/api/me/mail", { smtp_host: v("smtp_host"), smtp_port: Number(v("smtp_port")), security: v("security"),
        username: v("username"), password: v("mail_password") || null, from_addr: v("from_addr"), from_name: v("from_name") });
      document.getElementById("mail_password").value = "";
      msg.className = "ok"; msg.textContent = "Correo guardado.";
    } catch (ex) { msg.className = "error"; msg.textContent = ex.message; }
  });
  document.getElementById("mail-test").addEventListener("click", async () => {
    const msg = document.getElementById("mail-msg");
    msg.className = ""; msg.textContent = "Enviando prueba…";
    try { await api("POST", "/api/me/mail/test"); msg.className = "ok"; msg.textContent = "Correo de prueba enviado. Revisa tu bandeja."; }
    catch (ex) { msg.className = "error"; msg.textContent = ex.message; }
  });
  document.getElementById("mail-delete").addEventListener("click", async () => {
    if (!confirm("¿Desconectar tu correo?")) return;
    await api("DELETE", "/api/me/mail");
    document.getElementById("mail-msg").textContent = "Correo desconectado.";
  });
  document.getElementById("pw-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = document.getElementById("pw-msg");
    try {
      await api("POST", "/api/auth/password", { current: document.getElementById("pw-current").value, new: document.getElementById("pw-new").value });
      msg.className = "ok"; msg.textContent = "Contraseña cambiada.";
      e.target.reset();
    } catch (ex) { msg.className = "error"; msg.textContent = ex.message; }
  });
  document.getElementById("totp-start").addEventListener("click", async () => {
    const data = await api("POST", "/api/auth/totp/setup");
    document.getElementById("totp-secret").textContent = data.secret.replace(/(.{4})/g, "$1 ").trim();
    document.getElementById("totp-uri").textContent = data.uri;
    document.getElementById("totp-setup").hidden = false;
    document.getElementById("totp-code").focus();
  });
  document.getElementById("totp-enable").addEventListener("click", async () => {
    const msg = document.getElementById("totp-msg");
    try {
      await api("POST", "/api/auth/totp/enable", { code: document.getElementById("totp-code").value });
      msg.className = "ok"; msg.textContent = "Segundo factor activado.";
      document.getElementById("totp-setup").hidden = true;
      loadMe();
    } catch (ex) { msg.className = "error"; msg.textContent = ex.message; }
  });
  document.getElementById("pay").addEventListener("click", async () => {
    const msg = document.getElementById("pay-msg");
    try { const r = await api("POST", "/api/me/subscribe"); location.href = r.url; }
    catch (ex) { msg.className = "error"; msg.textContent = ex.message; }
  });

  if (params.get("bienvenida")) document.getElementById("welcome").textContent = "¡Cuenta creada! Instala el programa en tu equipo para usar el asistente en LibreOffice.";
  loadMe(); loadDownloads(); loadDevices(); loadMail();
})();
