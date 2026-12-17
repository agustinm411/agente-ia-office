"use strict";
(function () {
  const { api, announce } = window.Ofi;
  const page = document.body.dataset.page;
  const params = new URLSearchParams(location.search);
  const err = () => document.getElementById("error");

  function safeReturn() {
    const v = params.get("volver") || "/";
    return v.startsWith("/") && !v.startsWith("//") ? v : "/";
  }

  if (page === "login") {
    const form = document.getElementById("login-form");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err().textContent = "";
      const body = {
        email: form.email.value.trim(),
        password: form.password.value,
      };
      const totpBox = document.getElementById("totp-box");
      if (!totpBox.hidden) body.totp = form.totp.value.trim();
      try {
        const res = await api("POST", "/api/auth/login", body, { allow401: true });
        if (res.need_totp) {
          totpBox.hidden = false;
          announce("Escribe el código de verificación de tu aplicación.");
          form.totp.focus();
          return;
        }
        location.href = safeReturn();
      } catch (ex) {
        err().textContent = ex.message;
      }
    });
    document.getElementById("email").focus();
  }

  if (page === "registro") {
    const token = params.get("token") || "";
    const form = document.getElementById("register-form");
    const intro = document.getElementById("intro");
    api("GET", "/api/auth/invitation/" + encodeURIComponent(token), null, { allow401: true })
      .then((info) => {
        intro.textContent = "Invitación para " + info.email + ". Completa tus datos.";
        form.hidden = false;
        form.name.focus();
      })
      .catch((ex) => { intro.textContent = ex.message; intro.setAttribute("role", "alert"); });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      err().textContent = "";
      if (form.password.value !== form.password2.value) {
        err().textContent = "Las contraseñas no coinciden.";
        form.password2.focus();
        return;
      }
      try {
        await api("POST", "/api/auth/register", { token, name: form.name.value, password: form.password.value });
        location.href = "/cuenta?bienvenida=1";
      } catch (ex) { err().textContent = ex.message; }
    });
  }

  if (page === "vincular") {
    const form = document.getElementById("code-form");
    const box = document.getElementById("confirm-box");
    const result = document.getElementById("result");
    let current = null;
    async function lookup(code) {
      err().textContent = "";
      try {
        const res = await api("GET", "/api/devices/lookup?code=" + encodeURIComponent(code));
        current = res.user_code;
        const info = res.info || {};
        const kind = info.kind === "extension" ? "Extensión de LibreOffice" : "Agente local";
        document.getElementById("device-info").textContent =
          kind + " en «" + (info.name || "equipo sin nombre") + "» (" + (info.os || "sistema desconocido") + "). Código " + res.user_code + ".";
        box.hidden = false;
        document.getElementById("confirm-title").focus();
      } catch (ex) { err().textContent = ex.message; }
    }
    async function decide(approve) {
      try {
        await api("POST", "/api/devices/approve", { user_code: current, approve });
        box.hidden = true;
        form.hidden = true;
        result.textContent = approve
          ? "Listo. El equipo quedó vinculado; puedes volver a LibreOffice."
          : "Rechazaste la vinculación.";
      } catch (ex) { err().textContent = ex.message; }
    }
    form.addEventListener("submit", (e) => { e.preventDefault(); lookup(form.code.value); });
    document.getElementById("approve").addEventListener("click", () => decide(true));
    document.getElementById("deny").addEventListener("click", () => decide(false));
    const pre = params.get("codigo");
    // Comprueba la sesión primero (si no hay, api() redirige a /login y vuelve aquí).
    api("GET", "/api/auth/me").then(() => {
      if (pre) { form.code.value = pre; lookup(pre); } else { form.code.focus(); }
    });
  }
})();
