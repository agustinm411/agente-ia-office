"use strict";
(function () {
  const { h, api, announce } = window.Ofi;
  const log = document.getElementById("log");
  const statusEl = document.getElementById("status");
  const form = document.getElementById("composer");
  const input = document.getElementById("message");
  const sendBtn = document.getElementById("send");
  const cancelBtn = document.getElementById("cancel");
  const quotaEl = document.getElementById("quota");
  const convList = document.getElementById("conv-list");
  const dialog = document.getElementById("confirm-dialog");

  let conversationId = null;
  let currentTurn = null;
  let polling = null;
  let lastAnnouncedProgress = 0;

  function addMessage(role, text, extraClass) {
    const label = role === "user" ? "Tú" : "Asistente";
    const el = h("article", { class: "msg " + role + (extraClass ? " " + extraClass : "") },
      h("h3", { text: label }), h("div", { text: text }));
    log.append(el);
    log.scrollTop = log.scrollHeight;
    return el;
  }

  function showQuota(q) {
    if (!q) return;
    let text = "Peticiones de este mes: " + q.used + " de " + q.limit + ".";
    if (q.blocked) text += " Llegaste al límite.";
    else if (q.alert) text += " Atención: ya usaste más del 80 %.";
    quotaEl.textContent = text;
  }

  function busy(on) {
    sendBtn.disabled = on;
    cancelBtn.hidden = !on;
    input.setAttribute("aria-busy", on ? "true" : "false");
  }

  async function loadConversations() {
    const data = await api("GET", "/api/chat/conversations");
    convList.replaceChildren();
    for (const c of data.conversations) {
      const btn = h("button", { type: "button", "aria-current": c.id === conversationId ? "true" : "false",
        onclick: () => openConversation(c.id) }, c.title || "(sin título)");
      convList.append(h("li", null, btn));
    }
  }

  async function openConversation(id) {
    const data = await api("GET", "/api/chat/conversations/" + id);
    conversationId = id;
    log.replaceChildren();
    for (const m of data.messages) addMessage(m.role, m.text);
    announce("Conversación abierta: " + (data.title || "") + ". " + data.messages.length + " mensajes.");
    loadConversations();
    input.focus();
  }

  function newConversation() {
    conversationId = null;
    log.replaceChildren();
    statusEl.textContent = "";
    announce("Nueva conversación.");
    loadConversations();
    input.focus();
  }

  function stopPolling() {
    if (polling) clearTimeout(polling);
    polling = null;
  }

  async function handleView(view) {
    currentTurn = view.turn_id;
    conversationId = view.conversation_id;
    showQuota(view.quota);
    const prog = view.progress || [];
    if (prog.length > lastAnnouncedProgress) {
      statusEl.textContent = prog[prog.length - 1] + "…";
      lastAnnouncedProgress = prog.length;
    }
    if (view.status === "waiting_confirm" && view.confirm) {
      busy(true);
      askConfirm(view.confirm);
      return;
    }
    if (view.status === "done" || view.status === "cancelled") {
      stopPolling();
      busy(false);
      statusEl.textContent = view.status === "cancelled" ? "Petición cancelada." : "Respuesta lista.";
      addMessage("assistant", view.text || "(sin texto)");
      currentTurn = null;
      loadConversations();
      input.focus();
      return;
    }
    if (view.status === "error") {
      stopPolling();
      busy(false);
      addMessage("assistant", view.error || "Ocurrió un error.", "error");
      announce(view.error || "Ocurrió un error.", true);
      currentTurn = null;
      input.focus();
      return;
    }
    // Sigue en curso (esperando al agente local): consultar de nuevo.
    busy(true);
    stopPolling();
    polling = setTimeout(async () => {
      try { handleView(await api("GET", "/api/chat/turns/" + view.turn_id)); }
      catch (ex) { busy(false); announce(ex.message, true); }
    }, 1500);
  }

  function askConfirm(c) {
    document.getElementById("confirm-text").textContent = c.description;
    const yes = document.getElementById("confirm-yes");
    const no = document.getElementById("confirm-no");
    const decide = async (approved) => {
      yes.onclick = no.onclick = null;
      dialog.close();
      statusEl.textContent = approved ? "Autorizado. Continuando…" : "Rechazado.";
      try {
        handleView(await api("POST", "/api/chat/turns/" + currentTurn + "/confirm", { id: c.id, approved }));
      } catch (ex) { busy(false); announce(ex.message, true); }
    };
    yes.onclick = () => decide(true);
    no.onclick = () => decide(false);
    dialog.oncancel = (e) => { e.preventDefault(); decide(false); };
    dialog.showModal();
    no.focus(); // la opción segura recibe el foco
  }

  async function send(text) {
    addMessage("user", text);
    busy(true);
    lastAnnouncedProgress = 0;
    statusEl.textContent = "Pensando…";
    try {
      const view = await api("POST", "/api/chat/turns", { message: text, conversation_id: conversationId });
      handleView(view);
    } catch (ex) {
      busy(false);
      statusEl.textContent = "";
      addMessage("assistant", ex.message, "error");
      announce(ex.message, true);
    }
  }

  async function cancel() {
    if (!currentTurn) return;
    stopPolling();
    try { handleView(await api("POST", "/api/chat/turns/" + currentTurn + "/cancel")); }
    catch (ex) { announce(ex.message, true); }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const text = input.value.trim();
    if (!text || sendBtn.disabled) return;
    input.value = "";
    send(text);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
    if (e.key === "Escape" && currentTurn) { e.preventDefault(); cancel(); }
  });
  cancelBtn.addEventListener("click", cancel);
  document.getElementById("new-conv").addEventListener("click", newConversation);

  // Atajos globales: Alt+Mayúsculas+letra (en Mac: Opción+Mayúsculas+letra).
  document.addEventListener("keydown", (e) => {
    if (!e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey) return;
    const actions = {
      KeyM: () => input.focus(),
      KeyN: newConversation,
      KeyL: () => {
        const msgs = log.querySelectorAll(".msg.assistant");
        const last = msgs[msgs.length - 1];
        if (last) { last.setAttribute("tabindex", "-1"); last.focus(); announce(last.textContent); }
        else announce("Aún no hay respuestas.");
      },
      KeyC: () => { const b = convList.querySelector("button"); if (b) b.focus(); else announce("No hay conversaciones."); },
      KeyX: cancel,
      KeyE: () => announce((quotaEl.textContent || "") + " " + (statusEl.textContent || "")),
      KeyH: () => { location.href = "/ayuda"; },
    };
    const fn = actions[e.code];
    if (fn) { e.preventDefault(); fn(); }
  });

  (async function init() {
    const me = await api("GET", "/api/auth/me");
    if (me.role === "admin") document.getElementById("admin-link").hidden = false;
    showQuota(me.quota);
    const devs = await api("GET", "/api/devices/mine");
    const online = devs.devices.filter((d) => d.kind === "agent" && d.online && !d.revoked);
    document.getElementById("device-state").textContent = online.length
      ? "Agente local conectado en: " + online.map((d) => d.name || d.os).join(", ") + "."
      : "Ningún agente local conectado: podrás conversar, pero no trabajar con tus archivos.";
    await loadConversations();
    input.focus();
  })();
})();
