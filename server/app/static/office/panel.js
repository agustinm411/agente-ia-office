/* OfiAgente: panel del complemento para Word, Excel y PowerPoint.
 * Usa la misma vinculación por código y el mismo token de equipo que la
 * extensión de LibreOffice (cabecera Authorization: Bearer). */
(function () {
  "use strict";

  var TOKEN_KEY = "ofiagente.token", READER_KEY = "ofiagente.reader";
  var app = null;            // "Word", "Excel" o "PowerPoint"
  var conversationId = null, turnId = null, busy = false, generation = 0;
  var lastResponse = "", quota = null;
  var $ = function (id) { return document.getElementById(id); };

  // --------------------------------------------------------------- utilidades
  function token() { try { return localStorage.getItem(TOKEN_KEY); } catch (e) { return null; } }
  function setToken(t) { try { if (t) localStorage.setItem(TOKEN_KEY, t); else localStorage.removeItem(TOKEN_KEY); } catch (e) {} }
  function readerMode() { try { return localStorage.getItem(READER_KEY) === "1"; } catch (e) { return false; } }
  function setReaderMode(on) { try { localStorage.setItem(READER_KEY, on ? "1" : "0"); } catch (e) {} $("chk-reader").checked = on; }

  function status(text) { $("status").textContent = text; }

  function ApiError(status, message) { this.status = status; this.message = message; }

  function api(method, path, body) {
    var headers = { "Content-Type": "application/json" };
    var t = token();
    if (t) headers.Authorization = "Bearer " + t;
    return fetch(path, { method: method, headers: headers, body: body ? JSON.stringify(body) : undefined, credentials: "omit" })
      .then(function (r) {
        return r.text().then(function (txt) {
          var data = null;
          try { data = txt ? JSON.parse(txt) : null; } catch (e) { data = null; }
          if (!r.ok) throw new ApiError(r.status, (data && data.detail) || ("Error " + r.status));
          return data;
        });
      }, function () { throw new ApiError(0, "No hay conexión con el servidor."); });
  }

  function sleep(ms) { return new Promise(function (res) { setTimeout(res, ms); }); }

  // Pregunta Sí/No dentro del panel (Office no permite window.confirm).
  function ask(text, yesLabel) {
    return new Promise(function (resolve) {
      var box = $("confirm-box"), yes = $("btn-yes"), no = $("btn-no");
      $("confirm-text").textContent = text;
      yes.textContent = yesLabel || "Sí, autorizar";
      box.hidden = false;
      function done(v) { box.hidden = true; yes.onclick = no.onclick = null; resolve(v); }
      yes.onclick = function () { done(true); };
      no.onclick = function () { done(false); };
      no.focus();
    });
  }

  function addHistory(who, text) {
    var li = document.createElement("li");
    li.textContent = (who === "user" ? "Tú: " : "Asistente: ") + text;
    $("history").appendChild(li);
  }

  function showView() {
    var linked = !!token();
    $("link-box").hidden = linked;
    $("chat-box").hidden = !linked;
  }

  // ----------------------------------------------------------- vinculación
  function openUrl(url) {
    try {
      if (Office.context.requirements.isSetSupported("OpenBrowserWindowApi", "1.1")) {
        Office.context.ui.openBrowserWindow(url);
        return;
      }
    } catch (e) {}
    window.open(url, "_blank");
  }

  function link() {
    var btn = $("btn-link");
    btn.disabled = true;
    var platform = (Office.context.diagnostics && Office.context.diagnostics.platform) || "";
    var version = (Office.context.diagnostics && Office.context.diagnostics.version) || "";
    status("Pidiendo un código de vinculación…");
    api("POST", "/api/devices/start", {
      kind: "extension",
      name: "Microsoft " + app + (platform ? " (" + platform + ")" : ""),
      os: ("Microsoft Office " + platform).trim(),
      lo_version: version ? "Office " + version : ""
    }).then(function (start) {
      var p = $("link-code");
      p.hidden = false;
      p.textContent = "Código: " + start.user_code + ". Si el navegador no se abrió, entra en " + start.verification_uri + " y escribe el código.";
      status("Esperando la autorización en el navegador. Código " + start.user_code.split("").join(" ") + ".");
      openUrl(start.verification_uri_complete);
      var deadline = Date.now() + (start.expires_in || 900) * 1000;
      function poll() {
        if (Date.now() > deadline) throw new ApiError(410, "Se acabó el tiempo para autorizar. Vuelve a intentarlo.");
        return api("POST", "/api/devices/token", { device_code: start.device_code }).then(function (res) { return res; }, function (e) {
          if (e.status === 428 || e.status === 0) return sleep((start.interval || 3) * 1000).then(poll);
          throw e;
        });
      }
      return poll();
    }).then(function (res) {
      setToken(res.token);
      $("link-code").hidden = true;
      showView();
      status("Equipo vinculado" + (res.email ? " con " + res.email : "") + ". Ya puedes escribir.");
      refreshQuota();
      $("message").focus();
    }, function (e) {
      status("No se pudo vincular: " + e.message);
    }).then(function () { btn.disabled = false; });
  }

  function unlink() {
    ask("¿Desvincular este equipo? Tendrás que autorizarlo de nuevo.", "Sí, desvincular").then(function (yes) {
      if (!yes) return;
      setToken(null);
      conversationId = null;
      showView();
      status("Equipo desvinculado. Para quitarlo también de tu cuenta, revócalo en la web (Mi cuenta).");
      $("btn-link").focus();
    });
  }

  // --------------------------------------------------------------- contexto
  function docTitle() {
    try {
      var url = Office.context.document.url || "";
      return decodeURIComponent(url.split(/[\\/]/).pop() || "");
    } catch (e) { return ""; }
  }

  function selectionText() {
    if (app === "Word") {
      return Word.run(function (ctx) {
        var sel = ctx.document.getSelection(); sel.load("text");
        return ctx.sync().then(function () { return sel.text; });
      });
    }
    if (app === "Excel") {
      return Excel.run(function (ctx) {
        var sel = ctx.workbook.getSelectedRange(); sel.load("address,rowCount,columnCount");
        return ctx.sync().then(function () {
          var text = "rango " + sel.address;
          if (sel.rowCount * sel.columnCount <= 200) {
            sel.load("values");
            return ctx.sync().then(function () { return text + ": " + JSON.stringify(sel.values); });
          }
          return text + " (" + sel.rowCount + " filas y " + sel.columnCount + " columnas)";
        });
      });
    }
    return new Promise(function (resolve) {
      Office.context.document.getSelectedDataAsync(Office.CoercionType.Text, function (r) {
        resolve(r.status === Office.AsyncResultStatus.Succeeded ? String(r.value || "") : "");
      });
    });
  }

  function buildContext() {
    var ctx = { host: "office", app: app, title: docTitle() };
    return Promise.resolve().then(selectionText).then(function (sel) {
      if (sel) ctx.selection = sel;
      return ctx;
    }, function () { return ctx; });
  }

  // ----------------------------------------------------------------- turnos
  function send(prefill) {
    var box = $("message"), text = box.value.trim();
    if (busy) { status("Espera a que termine la petición en curso o cancélala con Ctrl+Alt+Mayús+X."); return; }
    if (!text) { status("Escribe un mensaje."); box.focus(); return; }
    busy = true;
    var gen = ++generation;
    addHistory("user", text);
    box.value = "";
    status("Pensando…");
    buildContext().then(function (context) {
      return api("POST", "/api/chat/turns", { message: text, conversation_id: conversationId, context: context });
    }).then(function (v) { onView(v, gen); }, function (e) { onError(e, gen); });
  }

  function onError(e, gen) {
    if (gen !== generation) return;
    var msg = e && e.message ? e.message : String(e);
    if (e && e.status === 401) {
      msg = "Este equipo ya no está autorizado. Vuelve a vincularlo.";
      setToken(null);
      showView();
    }
    finish(msg, true);
  }

  function onView(v, gen) {
    if (gen !== generation) return;
    turnId = v.turn_id;
    conversationId = v.conversation_id || conversationId;
    quota = v.quota || quota;
    if (v.progress && v.progress.length) status(v.progress[v.progress.length - 1] + "…");
    if (v.status === "waiting_actions") return runActions(v, gen);
    if (v.status === "waiting_confirm") return confirmAction(v, gen);
    if (v.status === "done" || v.status === "cancelled") return finish(v.text || "Listo.");
    if (v.status === "error") return finish(v.error || "Ocurrió un error.", true);
    return sleep(1500).then(function () { return api("GET", "/api/chat/turns/" + turnId); })
      .then(function (nv) { onView(nv, gen); }, function (e) { onError(e, gen); });
  }

  function runActions(v, gen) {
    var results = [], chain = Promise.resolve();
    (v.actions || []).forEach(function (a) {
      chain = chain.then(function () {
        if (gen !== generation) return;
        status("Ejecutando: " + a.name + "…");
        return OfiAcciones.ejecutar(app, a.name, a.input || {}).then(function (res) {
          results.push({ id: a.id, ok: res.ok, output: res.output === undefined ? null : res.output, error: res.error || null });
        });
      });
    });
    return chain.then(function () {
      if (gen !== generation) return;
      status("Enviando resultados…");
      return api("POST", "/api/chat/turns/" + v.turn_id + "/results", { results: results })
        .then(function (nv) { onView(nv, gen); }, function (e) { onError(e, gen); });
    });
  }

  function confirmAction(v, gen) {
    var c = v.confirm;
    return ask(c.description + " ¿Autorizas esta acción?").then(function (approved) {
      if (gen !== generation) return;
      status(approved ? "Autorizado. Continuando…" : "Rechazado.");
      return api("POST", "/api/chat/turns/" + v.turn_id + "/confirm", { id: c.id, approved: approved })
        .then(function (nv) { onView(nv, gen); }, function (e) { onError(e, gen); });
    });
  }

  function finish(text, error) {
    busy = false;
    turnId = null;
    lastResponse = text;
    addHistory("assistant", text);
    $("response").textContent = text;
    status(error ? "Error." : "Respuesta lista.");
    if (readerMode() || error) $("response").focus();
  }

  function cancel() {
    if (!busy) { status("No hay ninguna petición en curso."); return; }
    var t = turnId;
    generation++;
    busy = false;
    turnId = null;
    addHistory("assistant", "(Petición cancelada)");
    status("Petición cancelada.");
    if (t) api("POST", "/api/chat/turns/" + t + "/cancel").catch(function () {});
  }

  function newConversation() {
    if (busy) cancel();
    conversationId = null;
    $("history").textContent = "";
    $("response").textContent = "";
    lastResponse = "";
    status("Conversación nueva.");
    $("message").focus();
  }

  function refreshQuota() {
    return api("GET", "/api/me/quota").then(function (q) { quota = q; }, function () {});
  }

  function sayStatus() {
    refreshQuota().then(function () {
      var text = busy ? "Hay una petición en curso." : "No hay peticiones en curso.";
      if (quota && quota.limit) text += " Peticiones: " + quota.used + " de " + quota.limit + " este mes.";
      status(text);
    });
  }

  function readLast() {
    $("response").textContent = lastResponse || "Todavía no hay respuestas.";
    $("response").focus();
  }

  function toggleHelp() {
    var h = $("help");
    h.hidden = !h.hidden;
    if (!h.hidden) h.focus();
  }

  // ------------------------------------------------------------------ teclado
  function onKey(e) {
    if (e.key === "Enter" && e.target === $("message") && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey) {
      e.preventDefault();
      send();
      return;
    }
    if (!((e.ctrlKey || e.metaKey) && e.altKey && e.shiftKey)) return;
    var k = (e.code || "").replace(/^Key/, "");
    var acts = {
      A: function () { $("message").focus(); },
      S: function () { var m = $("message"); if (!/^Sobre la selección/.test(m.value)) m.value = "Sobre la selección: " + m.value; m.focus(); },
      L: readLast, X: cancel, E: sayStatus, N: newConversation,
      M: function () { var on = !readerMode(); setReaderMode(on); status("Modo lector de pantalla " + (on ? "activado." : "desactivado.")); },
      H: toggleHelp
    };
    if (acts[k] && token()) { e.preventDefault(); acts[k](); }
  }

  // ------------------------------------------------------------------- inicio
  function init(info) {
    app = info && info.host ? String(info.host) : null;
    if (["Word", "Excel", "PowerPoint"].indexOf(app) < 0) {
      status("Este panel funciona dentro de Word, Excel o PowerPoint.");
      return;
    }
    $("btn-link").onclick = link;
    $("btn-send").onclick = function () { send(); };
    $("btn-cancel").onclick = cancel;
    $("btn-new").onclick = newConversation;
    $("btn-help").onclick = toggleHelp;
    $("btn-unlink").onclick = unlink;
    $("chk-reader").onchange = function () { setReaderMode($("chk-reader").checked); };
    $("chk-reader").checked = readerMode();
    document.addEventListener("keydown", onKey);
    showView();
    if (token()) {
      status("Listo para " + app + ". Escribe tu mensaje.");
      refreshQuota();
      $("message").focus();
    } else {
      status("Vincula este equipo para empezar.");
      $("btn-link").focus();
    }
  }

  if (typeof Office !== "undefined" && Office.onReady) Office.onReady(init);
  else document.addEventListener("DOMContentLoaded", function () { init(null); });
})();
