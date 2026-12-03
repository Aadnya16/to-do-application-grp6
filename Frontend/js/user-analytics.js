/* User analytics: charts, KPIs and task list are static placeholders.
   Only the identity block is filled, from the existing admin users API, using ?id=<user_id>. */
(() => {
  "use strict";

  const api = window.TaskFlowAPI;
  const shell = window.TaskFlowAdminShell;
  if (!api || !shell) return;

  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const userId = params.get("id");

  function showUnavailable(title, message) {
    $("profileAvatar").textContent = "?";
    $("profileName").textContent = title;
    $("profileEmail").textContent = message;
    document.title = "TaskFlow — User Analytics";
  }

  async function load() {
    if (!userId || !/^\d+$/.test(userId)) {
      showUnavailable("No user selected", "Choose a user from the User Overview directory.");
      return;
    }
    $("profileId").textContent = `#${userId}`;

    try {
      const users = await api.adminGetUsers();
      const user = users.find(u => String(u.user_id) === userId);
      if (!user) {
        showUnavailable("User not found", "This user does not exist or is not a regular user account.");
        return;
      }
      $("profileAvatar").textContent = shell.initials(user.name);
      $("profileName").textContent = user.name;
      $("profileEmail").textContent = user.email;
      $("profileRole").textContent = user.role;
      $("profileStatus").textContent = user.status;
      document.title = `TaskFlow — ${user.name}`;
    } catch (err) {
      console.error("User analytics load error:", err);
      showUnavailable("User details unavailable", "Could not reach the TaskFlow server. Refresh to try again.");
      window.TaskFlowApp?.showToast?.(err.message || "Failed to load user", "error");
    }
  }

  load();
})();
