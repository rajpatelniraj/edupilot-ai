(() => {
  const root = document.getElementById("lp-bot");
  if (!root) return;

  const fab = document.getElementById("lp-bot-fab");
  const panel = document.getElementById("lp-bot-panel");
  const closeBtn = document.getElementById("lp-bot-close");
  const resetBtn = document.getElementById("lp-bot-reset");
  const log = document.getElementById("lp-bot-log");
  const form = document.getElementById("lp-bot-form");
  const input = document.getElementById("lp-bot-input");
  const sendBtn = document.getElementById("lp-bot-send");
  const modeBadge = document.getElementById("lp-bot-mode");
  const chipsWrap = document.getElementById("lp-bot-chips");
  const endpoint = root.dataset.endpoint || "/api/assistant/";

  const history = [];
  let busy = false;

  const MODE_LABELS = {
    openai: "RAG · GPT",
    gemini: "RAG · Gemini",
    "rag-local": "RAG · Local",
  };

  function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    if (meta && meta.content && meta.content !== "NOTPROVIDED") {
      return meta.content;
    }
    const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  }

  function safeHref(href) {
    if (typeof href !== "string") return "#";
    if (href.startsWith("/") && !href.startsWith("//")) return href;
    if (href.startsWith("#")) return href;
    return "#";
  }

  function scrollToBottom() {
    log.scrollTop = log.scrollHeight;
  }

  function setOpen(open) {
    panel.hidden = !open;
    fab.setAttribute("aria-expanded", String(open));
    root.classList.toggle("is-open", open);
    if (open) {
      input.focus();
      scrollToBottom();
    } else {
      fab.focus();
    }
  }

  function addMessage(role, text, meta) {
    const row = document.createElement("div");
    row.className = `lp-bot-msg lp-bot-msg-${role}`;

    const bubble = document.createElement("div");
    bubble.className = "lp-bot-bubble";
    bubble.textContent = text;
    row.appendChild(bubble);

    if (role === "bot" && meta) {
      if (Array.isArray(meta.actions) && meta.actions.length) {
        const actions = document.createElement("div");
        actions.className = "lp-bot-actions";
        meta.actions.forEach((act) => {
          const a = document.createElement("a");
          a.className = "lp-bot-action-btn";
          a.href = safeHref(act.href);
          a.textContent = act.label || "Learn more";
          if (a.getAttribute("href").startsWith("#")) {
            a.addEventListener("click", () => setOpen(false));
          }
          actions.appendChild(a);
        });
        row.appendChild(actions);
      }
      if (Array.isArray(meta.sources) && meta.sources.length) {
        const srcWrap = document.createElement("div");
        srcWrap.className = "lp-bot-sources";
        const label = document.createElement("span");
        label.className = "lp-bot-sources-label";
        label.textContent = "Sources:";
        srcWrap.appendChild(label);
        meta.sources.forEach((src) => {
          const pill = document.createElement("a");
          pill.className = "lp-bot-source-pill";
          pill.href = safeHref(src.href);
          const pct = Math.round((src.score || 0) * 100);
          pill.textContent = pct > 0 ? `${src.title} · ${pct}%` : src.title;
          if (pill.getAttribute("href").startsWith("#")) {
            pill.addEventListener("click", () => setOpen(false));
          }
          srcWrap.appendChild(pill);
        });
        row.appendChild(srcWrap);
      }
    }

    log.appendChild(row);
    scrollToBottom();
    return row;
  }

  function addTyping() {
    const row = document.createElement("div");
    row.className = "lp-bot-msg lp-bot-msg-bot lp-bot-typing-row";
    const bubble = document.createElement("div");
    bubble.className = "lp-bot-bubble lp-bot-typing";
    bubble.setAttribute("aria-label", "Assistant is thinking");
    for (let i = 0; i < 3; i += 1) {
      bubble.appendChild(document.createElement("span"));
    }
    row.appendChild(bubble);
    log.appendChild(row);
    scrollToBottom();
    return row;
  }

  function resetConversation() {
    history.length = 0;
    log.textContent = "";
    addMessage(
      "bot",
      "Hi! I’m the EduPilot AI assistant (RAG + LLM). Ask me anything in English, Hinglish, or हिन्दी about features, pricing, free trial, Email OTP / Google login, or setup!"
    );
    if (chipsWrap) chipsWrap.hidden = false;
  }

  async function ask(text) {
    const q = (text || "").trim();
    if (!q || busy) return;
    busy = true;
    sendBtn.disabled = true;
    if (chipsWrap) chipsWrap.hidden = true;

    addMessage("user", q);
    input.value = "";
    const typingEl = addTyping();

    try {
      const res = await fetch(endpoint, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": getCsrfToken(),
        },
        body: JSON.stringify({
          message: q,
          history: history.slice(-6),
        }),
      });
      const data = await res.json().catch(() => ({}));
      typingEl.remove();

      if (!res.ok) {
        addMessage(
          "bot",
          data.error || "Sorry, something went wrong. Please try again in a moment."
        );
      } else {
        const reply = data.reply || "I could not generate a response right now.";
        if (data.mode && modeBadge) {
          modeBadge.textContent = MODE_LABELS[data.mode] || "RAG · Local";
          modeBadge.dataset.mode = data.mode;
        }
        addMessage("bot", reply, {
          sources: data.sources,
          actions: data.actions,
        });
        history.push({ role: "user", content: q });
        history.push({ role: "assistant", content: reply });
      }
    } catch {
      typingEl.remove();
      addMessage(
        "bot",
        "Network error — please check your connection and try again."
      );
    } finally {
      busy = false;
      sendBtn.disabled = false;
      input.focus();
    }
  }

  fab.addEventListener("click", () => setOpen(panel.hidden));
  closeBtn.addEventListener("click", () => setOpen(false));
  resetBtn.addEventListener("click", resetConversation);

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    ask(input.value);
  });

  if (chipsWrap) {
    chipsWrap.querySelectorAll("[data-prompt]").forEach((btn) => {
      btn.addEventListener("click", () => ask(btn.dataset.prompt || btn.textContent));
    });
  }

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !panel.hidden) {
      setOpen(false);
    }
  });

  resetConversation();
})();
