// Utilidades comunes. Todo el DOM se crea con h() (sin innerHTML) para evitar XSS.
"use strict";

window.Ofi = (function () {
  function h(tag, attrs) {
    const el = document.createElement(tag);
    if (attrs) {
      for (const [k, v] of Object.entries(attrs)) {
        if (v === null || v === undefined || v === false) continue;
        if (k === "text") el.textContent = v;
        else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
        else if (k === "dataset") Object.assign(el.dataset, v);
        else el.setAttribute(k, v === true ? "" : v);
      }
    }
    for (let i = 2; i < arguments.length; i++) {
      const c = arguments[i];
      if (c === null || c === undefined || c === false) continue;
      if (Array.isArray(c)) c.forEach((x) => x != null && el.append(x));
      else el.append(c);
    }
    return el;
  }

  async function api(method, url, body, opts) {
    opts = opts || {};
    const headers = { "X-Requested-With": "ofiagente" };
    let payload;
    if (body !== undefined && body !== null) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(body);
    }
    const res = await fetch(url, { method, headers, body: payload, credentials: "same-origin" });
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (res.status === 401 && !opts.allow401) {
      location.href = "/login?volver=" + encodeURIComponent(location.pathname + location.search);
      throw new Error("Sesión expirada");
    }
    if (!res.ok) {
      let msg = (data && data.detail) || ("Error " + res.status);
      if (Array.isArray(msg)) msg = msg.map((d) => d.msg).join("; ");
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  // Anuncia un mensaje a lectores de pantalla en una región viva.
  function announce(text, assertive) {
    const id = assertive ? "announce-assertive" : "announce-polite";
    let region = document.getElementById(id);
    if (!region) {
      region = h("div", { id, class: "visually-hidden", "aria-live": assertive ? "assertive" : "polite", role: assertive ? "alert" : "status" });
      document.body.append(region);
    }
    region.textContent = "";
    setTimeout(() => { region.textContent = text; }, 50);
  }

  function fmtDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    return d.toLocaleString("es-CL", { dateStyle: "medium", timeStyle: "short" });
  }

  function clp(n) {
    return new Intl.NumberFormat("es-CL", { style: "currency", currency: "CLP", maximumFractionDigits: 0 }).format(n || 0);
  }

  function setError(el, msg) {
    el.textContent = msg || "";
    if (msg) el.focus && el.setAttribute("tabindex", "-1");
  }

  async function logout() {
    await api("POST", "/api/auth/logout").catch(() => {});
    location.href = "/login";
  }

  document.addEventListener("click", (e) => {
    const t = e.target.closest("[data-logout]");
    if (t) { e.preventDefault(); logout(); }
  });

  return { h, api, announce, fmtDate, clp, setError, logout };
})();
