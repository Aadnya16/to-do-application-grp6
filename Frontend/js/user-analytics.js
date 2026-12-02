(() => {
  "use strict";
  const api = window.TaskFlowAPI;
  const session = api?.getSession?.();
  if (!session || !["admin", "master-admin"].includes(session.role)) {
    location.replace("index.html");
    return;
  }
  // Static UI handoff page: the query parameter is reserved for future user-data integration.
  const params = new URLSearchParams(location.search);
  document.body.dataset.selectedUserId = params.get("id") || "";
  window.lucide?.createIcons?.();
})();
