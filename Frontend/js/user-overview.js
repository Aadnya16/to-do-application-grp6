/* Users overview: the two charts are intentionally empty placeholders (no statistics).
   The directory lists accounts (name, email, account status) from the existing admin users API. */
(() => {
  "use strict";

  const api = window.TaskFlowAPI;
  const shell = window.TaskFlowAdminShell;
  if (!api || !shell) return;

  const $ = (s, root = document) => root.querySelector(s);
  const safe = (v = "") => String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let users = [];
  let loadFailed = false;

  function render(filter = "") {
    const body = $("#directoryBody");
    const count = $("#directoryCount");
    const q = filter.trim().toLowerCase();
    const rows = users.filter(u => `${u.name || ""} ${u.email || ""}`.toLowerCase().includes(q));

    if (loadFailed) {
      body.innerHTML = `<tr><td colspan="4"><div class="log-empty">Could not load the user directory. Check that the TaskFlow server is running, then refresh.</div></td></tr>`;
      count.textContent = "";
      return;
    }
    if (!users.length) {
      body.innerHTML = `<tr><td colspan="4"><div class="log-empty">No users have registered yet.</div></td></tr>`;
      count.textContent = "Showing 0 users";
      return;
    }
    if (!rows.length) {
      body.innerHTML = `<tr><td colspan="4"><div class="log-empty">No users match “${safe(filter.trim())}”.</div></td></tr>`;
      count.textContent = `Showing 0 of ${users.length} users`;
      return;
    }

    body.innerHTML = rows.map(u => `
      <tr>
        <td><div class="user-cell"><span class="table-avatar">${safe(shell.initials(u.name))}</span><strong>${safe(u.name)}</strong></div></td>
        <td>${safe(u.email)}</td>
        <td><span class="account-chip ${safe(u.status)}">${safe(u.status)}</span></td>
        <td><a class="view-details-link" href="user-analytics.html?id=${encodeURIComponent(u.user_id)}" aria-label="View details for ${safe(u.name)}">View Details</a></td>
      </tr>`).join("");
    count.textContent = `Showing ${rows.length} of ${users.length} users`;
  }

  async function load() {
    try {
      users = await api.adminGetUsers();
    } catch (err) {
      console.error("User directory load error:", err);
      loadFailed = true;
      window.TaskFlowApp?.showToast?.(err.message || "Failed to load users", "error");
    }
    render($("#directorySearch")?.value || "");
  }

  $("#directorySearch")?.addEventListener("input", e => render(e.target.value));
  load();
})();
