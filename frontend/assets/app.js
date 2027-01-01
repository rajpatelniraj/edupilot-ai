const body = document.body;
body.classList.toggle("dark", localStorage.theme === "dark");
document.querySelector("#theme")?.addEventListener("click", () => {
  localStorage.theme = body.classList.toggle("dark") ? "dark" : "light";
});

// Mobile sidebar drawer + animated backdrop
const deskEl = document.querySelector(".desk");
if (deskEl && document.querySelector("aside")) {
  const backdrop = document.createElement("div");
  backdrop.className = "nav-backdrop";
  backdrop.addEventListener("click", () => body.classList.remove("open"));
  body.appendChild(backdrop);
  document.querySelector("#menu")?.addEventListener("click", () => body.classList.toggle("open"));
}

document.querySelector("#print")?.addEventListener("click", () => window.print());

// Password visibility toggle inside clean .pw-wrap container
for (const pw of document.querySelectorAll('input[type="password"]')) {
  if (pw.parentElement?.classList.contains("pw-wrap")) continue;
  const wrap = document.createElement("div");
  wrap.className = "pw-wrap";
  pw.parentNode.insertBefore(wrap, pw);
  wrap.appendChild(pw);
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "pw-toggle";
  toggle.setAttribute("aria-label", "Show password");
  toggle.innerHTML =
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>';
  toggle.addEventListener("click", () => {
    const show = pw.type === "password";
    pw.type = show ? "text" : "password";
    toggle.setAttribute("aria-label", show ? "Hide password" : "Show password");
  });
  wrap.appendChild(toggle);
}

// Submit loading indicator on auth forms
for (const form of document.querySelectorAll("form.auth-form")) {
  form.addEventListener("submit", (e) => {
    if (!form.checkValidity()) return;
    const btn = e.submitter || form.querySelector('button[type="submit"], button:not([type])');
    if (btn) btn.classList.add("is-loading");
  });
}

// Animated alert dismiss
for (const btn of document.querySelectorAll(".alert-close")) {
  btn.addEventListener("click", () => {
    const box = btn.closest(".alert");
    if (!box) return;
    box.classList.add("is-leaving");
    setTimeout(() => box.remove(), 260);
  });
}

// Attendance Mark All Present / Absent
for (const btn of document.querySelectorAll("[data-mark-all]")) {
  btn.addEventListener("click", () => {
    const v = btn.dataset.markAll;
    document
      .querySelectorAll('#attendance-form input[type="radio"][value="' + v + '"]')
      .forEach((r) => {
        r.checked = true;
      });
  });
}

// Online timed exam countdown
const timer = document.querySelector("[data-countdown]");
if (timer) {
  let secs = parseInt(timer.dataset.countdown, 10) || 0;
  const tick = () => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    timer.textContent = m + ":" + String(s).padStart(2, "0");
    if (secs <= 0) {
      timer.textContent = "Time Up";
      return;
    }
    secs -= 1;
    setTimeout(tick, 1000);
  };
  tick();
}

// Async AI job polling
const pollCard = document.querySelector("[data-poll-draft]");
if (pollCard) {
  const id = pollCard.dataset.pollDraft;
  const st = pollCard.querySelector("[data-poll-status]");
  const out = pollCard.querySelector("[data-poll-output]");
  const poll = () => {
    fetch("/ai-draft/" + id + "/status/", { credentials: "same-origin" })
      .then((r) => r.json())
      .then((d) => {
        if (st) st.textContent = d.status;
        if (d.status === "done") {
          if (out) out.textContent = d.output;
          if (st) {
            st.className = "badge badge-ok";
            st.textContent = "Ready";
          }
          return;
        }
        if (d.status === "failed") {
          if (out) out.textContent = d.error || "Failed";
          if (st) {
            st.className = "badge badge-bad";
            st.textContent = "Failed";
          }
          return;
        }
        setTimeout(poll, 2000);
      })
      .catch(() => setTimeout(poll, 4000));
  };
  setTimeout(poll, 1500);
}

// Open #add drawer on hash
if (location.hash === "#add" && document.querySelector("#add")) {
  document.querySelector("#add").open = true;
}

// Sidebar crisp SVG icons
const paths = {
  Billing: "M5 3h14v18l-4-2-3 2-3-2-4 2z M8 8h8 M8 12h6",
  Overview: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  Students: "M3 21v-3q0-5 6-5t6 5v3 M9 3a4 4 0 1 0 .01 0 M16 4q6 3 0 7 M18 14q4 1 3 7",
  Batches: "M2 7l10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5",
  Enquiries: "M4 4h16v12H7l-3 3z M8 8h8 M8 12h5",
  Attendance: "M4 4h16v17H4z M8 2v4 M16 2v4 M4 9h16 M8 14l3 3 5-5",
  Fees: "M3 5h18v14H3z M3 10h18 M7 15h3",
  Classroom: "M12 6Q6 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14",
  Practice: "M4 20l1-5L17 3l4 4L9 19z M14 6l4 4",
  Exams: "M9 5h11 M9 12h11 M9 19h11 M4 5h.01 M4 12h.01 M4 19h.01",
  Accounts: "M12 3a4 4 0 1 0 .01 0 M4 21q0-7 8-7t8 7z",
  "AI Studio": "M10 3Q10 12 2 13q8 1 8 9 1-8 9-9-8-1-9-10 M19 2v6 M16 5h6",
};
for (const el of document.querySelectorAll("[data-icon]")) {
  if (paths[el.dataset.icon]) {
    el.innerHTML =
      '<svg width="19" height="19" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" fill="none"><path d="' +
      paths[el.dataset.icon] +
      '"/></svg>';
  }
}

// Logged-in Dashboard Animations (respects prefers-reduced-motion)
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
if (deskEl && !reduceMotion) {
  // Smooth KPI count-up for clean numeric cards
  const countEls = deskEl.querySelectorAll(".stats strong, .mini-stat strong");
  for (const el of countEls) {
    const raw = (el.textContent || "").trim();
    const m = raw.match(/^(₹?)(\d+(?:,\d+)*)(%?)$/);
    if (!m) continue;
    const prefix = m[1];
    const target = parseInt(m[2].replace(/,/g, ""), 10);
    const suffix = m[3];
    if (!target || target <= 0) continue;
    const start = performance.now();
    const duration = 620;
    const step = (now) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      el.textContent = prefix + Math.round(target * eased).toLocaleString("en-IN") + suffix;
      if (t < 1) requestAnimationFrame(step);
      else el.textContent = raw;
    };
    requestAnimationFrame(step);
  }

  // Smooth progress bar fill animation
  for (const bar of deskEl.querySelectorAll("progress")) {
    const target = parseFloat(bar.getAttribute("value") || "0");
    if (target > 0) {
      bar.value = 0;
      setTimeout(() => {
        bar.value = target;
      }, 120);
    }
  }

  // Scroll-reveal for cards below the fold
  if ("IntersectionObserver" in window) {
    const targets = Array.from(
      deskEl.querySelectorAll("section > article, section > details")
    );
    const vh = window.innerHeight || 800;
    const io = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            io.unobserve(entry.target);
          }
        }
      },
      { threshold: 0.06 }
    );
    for (const el of targets) {
      const rect = el.getBoundingClientRect();
      if (rect.top > vh * 0.95) {
        el.classList.add("ep-reveal");
        io.observe(el);
      }
    }
  }

  // Tactile loading indicator on form submit (keeps name/value intact)
  for (const form of deskEl.querySelectorAll("form")) {
    form.addEventListener("submit", (e) => {
      if (!form.checkValidity()) return;
      const btn = e.submitter || form.querySelector('button[type="submit"], button:not([type])');
      if (btn && !btn.classList.contains("plain") && !btn.dataset.markAll) {
        btn.classList.add("is-loading");
      }
    });
  }
}

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js");
