(() => {
  const header = document.getElementById("lp-top");
  const onScroll = () => {
    header?.classList.toggle("is-scrolled", window.scrollY > 12);
  };
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  const menuBtn = document.getElementById("lp-menu-btn");
  const drawer = document.getElementById("lp-drawer");
  if (menuBtn && drawer) {
    const closeDrawer = () => {
      drawer.hidden = true;
      menuBtn.setAttribute("aria-expanded", "false");
    };
    menuBtn.addEventListener("click", () => {
      const open = drawer.hidden;
      drawer.hidden = !open;
      menuBtn.setAttribute("aria-expanded", String(open));
    });
    drawer.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", closeDrawer);
    });
  }

  const tabs = Array.from(document.querySelectorAll(".lp-role-tab"));
  const panels = Array.from(document.querySelectorAll(".lp-role-panel"));
  const selectRole = (role) => {
    for (const tab of tabs) {
      const active = tab.dataset.role === role;
      tab.classList.toggle("is-active", active);
      tab.setAttribute("aria-selected", String(active));
    }
    for (const panel of panels) {
      const active = panel.id === `panel-${role}`;
      panel.hidden = !active;
      panel.classList.toggle("is-active", active);
    }
  };
  tabs.forEach((tab, idx) => {
    tab.addEventListener("click", () => selectRole(tab.dataset.role));
    tab.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
      e.preventDefault();
      const next = (idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
      tabs[next].focus();
      selectRole(tabs[next].dataset.role);
    });
  });
})();
