/* Shared shell behaviour for the Users admin pages (user-overview / user-analytics).
   Guards access, fills the sidebar identity, and wires the profile menu, logout and clock.
   Hamburger / overlay / logout confirm are handled by app.js; sidebar collapse by sidebar.js. */
(() => {
  "use strict";

  const api = window.TaskFlowAPI;
  const $ = (s, root = document) => root.querySelector(s);
  const session = api?.getSession?.();

  if (!session || (session.role !== "admin" && session.role !== "master-admin")) {
    location.replace("index.html");
    return;
  }

  const initials = (name = "User") => name.trim().split(/\s+/).slice(0, 2).map(x => x[0] || "").join("").toUpperCase();

  function init() {
    const name = session.name || "Administrator";
    $("#sidebarName").textContent = name;
    $("#sidebarAvatar").textContent = initials(name);
    $("#sidebarRole").textContent = session.role === "master-admin" ? "Master Admin" : "Administrator";

    const trigger = $("#profileTrigger");
    const menu = $("#profileMenu");
    trigger?.addEventListener("click", () => {
      const open = trigger.getAttribute("aria-expanded") === "true";
      trigger.setAttribute("aria-expanded", String(!open));
      menu.hidden = open;
      menu.classList.toggle("open", !open);
    });
    document.addEventListener("click", e => {
      if (!e.target.closest(".profile-menu-wrap") && menu) {
        menu.hidden = true;
        menu.classList.remove("open");
        trigger?.setAttribute("aria-expanded", "false");
      }
    });

    $("#logoutTrigger")?.addEventListener("click", () => $("#logoutModalOverlay")?.classList.add("show"));
    document.addEventListener("keydown", e => {
      if (e.key === "Escape") $("#logoutModalOverlay")?.classList.remove("show");
    });

    const tick = () => {
      const d = new Date();
      $("#currentDateDisplay").textContent = d.toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric", year: "numeric" });
      $("#currentTimeDisplay").textContent = d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    };
    tick();
    setInterval(tick, 1000);
    window.lucide?.createIcons();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();

  window.TaskFlowAdminShell = { session, initials };
})();
