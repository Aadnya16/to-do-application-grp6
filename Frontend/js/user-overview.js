(() => {
  "use strict";
  const api = window.TaskFlowAPI;
  const session = api?.getSession?.();
  if (!session || !["admin", "master-admin"].includes(session.role)) {
    location.replace("index.html");
    return;
  }
  const search = document.getElementById("userDirectorySearch");
  const rows = [...document.querySelectorAll("#userDirectoryBody tr")];
  search?.addEventListener("input", () => {
    const query = search.value.trim().toLowerCase();
    rows.forEach(row => { row.hidden = !row.textContent.toLowerCase().includes(query); });
  });
  window.lucide?.createIcons?.();
})();
