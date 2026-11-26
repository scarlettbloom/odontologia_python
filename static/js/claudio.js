(function () {
  "use strict";

  const STATE_KEY = "claudio_ui_state";

  function csrfToken() {
    const m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function loadUiState() {
    try {
      return JSON.parse(localStorage.getItem(STATE_KEY) || "{}");
    } catch (_) {
      return {};
    }
  }

  function saveUiState(partial) {
    const cur = loadUiState();
    localStorage.setItem(STATE_KEY, JSON.stringify(Object.assign(cur, partial)));
  }

  function formatMarkdownLite(text) {
    const esc = String(text || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    return esc
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(/`([^`]+)`/g, "<code>$1</code>");
  }

  function init() {
    const root = document.getElementById("claudio-root");
    if (!root) return;

    const fab = document.getElementById("claudio-fab");
    const panel = document.getElementById("claudio-panel");
    const messagesEl = document.getElementById("claudio-messages");
    const form = document.getElementById("claudio-form");
    const input = document.getElementById("claudio-input");
    const typing = document.getElementById("claudio-typing");
    const btnMin = document.getElementById("claudio-minimize");
    const btnClose = document.getElementById("claudio-close");
    const btnReset = document.getElementById("claudio-reset");
    const suggestions = document.getElementById("claudio-suggestions");

    let abierto = false;
    let cargando = false;
    let historialCargado = false;

    function scrollBottom() {
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }

    function appendMessage(rol, contenido) {
      const div = document.createElement("div");
      div.className = "claudio-msg " + (rol === "usuario" ? "usuario" : "asistente");
      div.innerHTML = formatMarkdownLite(contenido);
      messagesEl.appendChild(div);
      scrollBottom();
    }

    function renderMensajes(lista) {
      messagesEl.innerHTML = "";
      (lista || []).forEach(function (m) {
        appendMessage(m.rol, m.contenido);
      });
    }

    function setTyping(on) {
      typing.classList.toggle("is-on", !!on);
      typing.setAttribute("aria-hidden", on ? "false" : "true");
      if (on) scrollBottom();
    }

    function syncFabVisibility(panelOpen) {
      // Al abrir el chat la burbuja desaparece por completo;
      // al minimizar/cerrar vuelve a mostrarse.
      fab.classList.toggle("is-hidden", !!panelOpen);
      fab.setAttribute("aria-hidden", panelOpen ? "true" : "false");
      fab.tabIndex = panelOpen ? -1 : 0;
    }

    function setOpen(open) {
      abierto = !!open;
      if (open) {
        panel.classList.add("is-open");
        panel.classList.remove("is-minimized");
        panel.setAttribute("aria-hidden", "false");
        root.classList.add("is-chat-open");
      } else {
        panel.classList.remove("is-open");
        panel.classList.add("is-minimized");
        panel.setAttribute("aria-hidden", "true");
        root.classList.remove("is-chat-open");
      }
      syncFabVisibility(abierto);
      saveUiState({ open: abierto, minimized: !abierto });
    }

    async function api(url, options) {
      const opts = Object.assign({ credentials: "same-origin" }, options || {});
      opts.headers = Object.assign(
        { "X-CSRFToken": csrfToken(), Accept: "application/json" },
        opts.headers || {}
      );
      const res = await fetch(url, opts);
      const data = await res.json().catch(function () { return {}; });
      if (!res.ok) {
        throw new Error(data.error || "Error de comunicación con Claudio");
      }
      return data;
    }

    async function abrirChat() {
      setOpen(true);
      if (historialCargado) {
        input.focus();
        return;
      }
      setTyping(true);
      try {
        const data = await api("/api/chatbot/abrir", { method: "POST", body: "{}" });
        renderMensajes(data.mensajes || []);
        historialCargado = true;
      } catch (e) {
        appendMessage("asistente", e.message || "No pude abrir el chat.");
      } finally {
        setTyping(false);
        input.focus();
      }
    }

    function cerrarChat() {
      setOpen(false);
    }

    async function enviar(texto) {
      const msg = (texto || "").trim();
      if (!msg || cargando) return;
      cargando = true;
      appendMessage("usuario", msg);
      input.value = "";
      input.style.height = "auto";
      setTyping(true);
      form.querySelector('button[type="submit"]').disabled = true;
      try {
        const data = await api("/api/chatbot/mensaje", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mensaje: msg }),
        });
        if (data.mensaje) appendMessage(data.mensaje.rol, data.mensaje.contenido);
      } catch (e) {
        appendMessage("asistente", e.message || "Hubo un problema al responder.");
      } finally {
        setTyping(false);
        cargando = false;
        form.querySelector('button[type="submit"]').disabled = false;
        input.focus();
      }
    }

    fab.addEventListener("click", function () {
      if (abierto) {
        cerrarChat();
      } else {
        abrirChat();
      }
    });

    btnMin.addEventListener("click", function () {
      cerrarChat();
    });

    if (btnClose) {
      btnClose.addEventListener("click", function () {
        cerrarChat();
      });
    }

    btnReset.addEventListener("click", async function () {
      if (!confirm("¿Reiniciar la conversación con Claudio?")) return;
      setTyping(true);
      try {
        const data = await api("/api/chatbot/reiniciar", { method: "POST", body: "{}" });
        renderMensajes(data.mensajes || []);
        historialCargado = true;
      } catch (e) {
        appendMessage("asistente", e.message || "No pude reiniciar.");
      } finally {
        setTyping(false);
      }
    });

    form.addEventListener("submit", function (e) {
      e.preventDefault();
      enviar(input.value);
    });

    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        enviar(input.value);
      }
    });

    input.addEventListener("input", function () {
      input.style.height = "auto";
      input.style.height = Math.min(input.scrollHeight, 110) + "px";
    });

    if (suggestions) {
      suggestions.addEventListener("click", function (e) {
        const btn = e.target.closest("[data-sugerencia]");
        if (!btn) return;
        if (!abierto) {
          abrirChat().then(function () { enviar(btn.getAttribute("data-sugerencia")); });
        } else {
          enviar(btn.getAttribute("data-sugerencia"));
        }
      });
    }

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && abierto) {
        cerrarChat();
      }
    });

    // Estado inicial: burbuja visible, panel cerrado
    syncFabVisibility(false);
    const ui = loadUiState();
    if (ui.open) {
      abrirChat();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
