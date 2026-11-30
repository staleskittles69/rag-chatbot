// Chat page behaviour. All message text is inserted with textContent (never innerHTML).
(function () {
  const data = JSON.parse(document.getElementById("initial-data").textContent);
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const list = document.getElementById("messages");
  const empty = document.getElementById("empty-chat");
  const form = document.getElementById("composer");
  const input = document.getElementById("question");
  const send = document.getElementById("send");
  const model = document.getElementById("model");
  let conversationId = data.conversation_id;
  let busy = false;  // one question at a time; the box stays editable so typing isn't lost

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // Lucide chevron-right, built as DOM nodes so nothing goes through innerHTML.
  function chevron() {
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "icon chev");
    svg.setAttribute("viewBox", "0 0 24 24");
    svg.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", "m9 18 6-6-6-6");
    svg.appendChild(path);
    return svg;
  }

  function render(msg, fresh) {
    empty.hidden = true;
    const wrap = el("div", `msg-row ${msg.role}${fresh ? " fresh" : ""}`);
    const bubble = el("div", `bubble ${msg.role}${msg.is_error ? " error" : ""}`);
    bubble.appendChild(el("div", "text", msg.content));
    if (msg.role === "assistant") {
      if (msg.sources && msg.sources.length) {
        const box = el("div", "sources");
        box.appendChild(el("div", "sources-title", "Sources"));
        msg.sources.forEach(s => {
          const item = el("details", "source");
          const summary = el("summary");
          summary.appendChild(chevron());
          summary.appendChild(el("span", "cite-n", `[${s.n}]`));
          const file = el("span", "cite-file", s.filename);
          file.title = s.filename;
          summary.appendChild(file);
          const tag = el("span", "page-tag", s.page ? `p. ${s.page}` : "no page");
          if (!s.page) tag.title = "This file has no page numbers";
          summary.appendChild(tag);
          item.appendChild(summary);
          item.appendChild(el("p", "snippet", s.snippet));
          box.appendChild(item);
        });
        bubble.appendChild(box);
      }
      if (msg.model) bubble.appendChild(el("div", "meta", msg.model));
    }
    wrap.appendChild(bubble);
    list.appendChild(wrap);
    list.scrollTop = list.scrollHeight;
    return wrap;
  }

  data.messages.forEach(m => render(m));

  async function ask(question) {
    busy = true;
    send.disabled = true;
    const pendingUser = render({role: "user", content: question}, true);
    const thinking = render({role: "assistant", content: `Searching your documents and asking ${model.value}…`}, true);
    thinking.classList.add("thinking");
    try {
      const resp = await fetch(data.chat_url, {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-CSRFToken": csrf},
        body: JSON.stringify({question, model: model.value, conversation_id: conversationId}),
      });
      const body = await resp.json().catch(() => ({error: `Server error (${resp.status}).`}));
      thinking.remove();
      if (!resp.ok) {
        render({role: "assistant", content: body.error || `Request failed (${resp.status}).`, is_error: true});
        return;
      }
      pendingUser.remove();
      body.messages.forEach(m => render(m, m.role === "assistant"));
      if (conversationId !== body.conversation_id) {
        conversationId = body.conversation_id;
        const url = data.conversation_url.replace(/\/0$/, `/${conversationId}`);
        history.replaceState(null, "", url);
        addToSidebar(body.title, url);
      }
    } catch (e) {
      thinking.remove();
      render({role: "assistant", content: "Could not reach the server. Is the app still running?", is_error: true});
    } finally {
      busy = false;
      send.disabled = false;
      input.focus();
    }
  }

  function addToSidebar(title, url) {
    const ul = document.getElementById("conv-list");
    const placeholder = ul.querySelector(".empty");
    if (placeholder) placeholder.remove();
    ul.querySelectorAll("a.active").forEach(a => a.classList.remove("active"));
    const li = el("li");
    const a = el("a", "active", title);
    a.href = url;
    li.appendChild(a);
    ul.prepend(li);
  }

  form.addEventListener("submit", e => {
    e.preventDefault();
    const q = input.value.trim();
    if (!q || busy) return;  // keep the typed text until the current answer arrives
    input.value = "";
    ask(q);
  });
  // Grow the composer with its content, up to the CSS max-height.
  function fit() {
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight + 2}px`;
  }
  input.addEventListener("input", fit);
  form.addEventListener("submit", () => requestAnimationFrame(fit));
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      form.requestSubmit();
    }
  });
  document.getElementById("toggle-sidebar").addEventListener("click", () => {
    document.getElementById("sidebar").classList.toggle("open");
  });
})();
