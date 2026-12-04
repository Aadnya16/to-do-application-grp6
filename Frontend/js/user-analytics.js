
/* TaskFlow — Live User Analytics */
(() => {
  "use strict";

  const api = window.TaskFlowAPI;
  const shell = window.TaskFlowAdminShell;

  if (!api || !shell) {
    console.error("TaskFlow API or Admin Shell unavailable.");
    return;
  }

  const $ = id => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const userId = params.get("id");

  const safe = value =>
    String(value ?? "").replace(/[&<>"']/g, char => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[char]));

  function showUnavailable(title, message) {
    $("profileAvatar").textContent = "?";
    $("profileName").textContent = title;
    $("profileEmail").textContent = message;
    document.title = "TaskFlow — User Analytics";
  }

  function normalizeStatus(status) {
    const value = String(status || "pending")
      .toLowerCase()
      .replace(/[\s-]+/g, "_");

    if (value === "in_progress" || value === "inprogress") {
      return "ongoing";
    }

    return value;
  }

  function formatDate(value) {
    if (!value) return "—";

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) {
      return String(value).slice(0, 10);
    }

    return date.toLocaleDateString("en-IN", {
      day: "2-digit",
      month: "short",
      year: "numeric"
    });
  }

  function updateMetric(id, labelId, value) {
    $(id).textContent = value;
    $(labelId).textContent = "Live backend data";
  }

  function renderMetrics(tasks) {
    const counts = {
      total: tasks.length,
      pending: 0,
      ongoing: 0,
      completed: 0
    };

    tasks.forEach(task => {
      const status = normalizeStatus(task.status);

      if (status === "pending") counts.pending++;
      if (status === "ongoing") counts.ongoing++;
      if (status === "completed") counts.completed++;
    });

    updateMetric("uaTotalTasks", "uaTotalLabel", counts.total);
    updateMetric("uaPendingTasks", "uaPendingLabel", counts.pending);
    updateMetric("uaOngoingTasks", "uaOngoingLabel", counts.ongoing);
    updateMetric("uaCompletedTasks", "uaCompletedLabel", counts.completed);
  }

  function renderTasks(tasks) {
    const body = $("uaTaskListBody");

    if (!body) return;

    if (!tasks.length) {
      body.innerHTML = `
        <tr>
          <td colspan="4">
            <div class="log-empty">
              This user has not created any tasks yet.
            </div>
          </td>
        </tr>`;
      return;
    }

    body.innerHTML = tasks.map(task => {
      const status = normalizeStatus(task.status);
      const priority = String(task.priority || "medium").toLowerCase();

      return `
        <tr>
          <td><strong>${safe(task.title || "Untitled task")}</strong></td>
          <td>
            <span class="account-chip ${safe(status)}">
              ${safe(status.charAt(0).toUpperCase() + status.slice(1))}
            </span>
          </td>
          <td>${safe(priority.charAt(0).toUpperCase() + priority.slice(1))}</td>
          <td>${safe(formatDate(task.dueDate))}</td>
        </tr>`;
    }).join("");
  }

function renderContributionChart(userTasks, allTasks) {
  const chart = document.querySelector(
    ".ua-chart-grid article:first-child .chart-placeholder"
  );

  if (!chart) return;

  const total = allTasks.length;
  const userTotal = userTasks.length;

  const percentage = total > 0
    ? Math.round((userTotal / total) * 100)
    : 0;

  const circumference = 408.4;
  const progress = (percentage / 100) * circumference;

  chart.innerHTML = `
    <div style="display:flex; flex-direction:column;
      align-items:center; justify-content:center; min-height:270px;">

      <svg viewBox="0 0 180 180"
        width="180" height="180"
        role="img"
        aria-label="${percentage}% of platform tasks">

        <circle cx="90" cy="90" r="65"
          fill="none"
          stroke="#e2e8f0"
          stroke-width="16"/>

        <circle cx="90" cy="90" r="65"
          fill="none"
          stroke="#2563eb"
          stroke-width="16"
          stroke-linecap="round"
          stroke-dasharray="${progress} ${circumference}"
          transform="rotate(-90 90 90)"/>

        <text x="90" y="85"
          text-anchor="middle"
          font-size="30"
          font-weight="700"
          fill="#1e293b">${percentage}%</text>

        <text x="90" y="108"
          text-anchor="middle"
          font-size="12"
          fill="#64748b">of platform</text>
      </svg>

      <p class="ph-caption">
        ${userTotal} of ${total} platform tasks
      </p>
    </div>
  `;
}
function renderDailyActivityChart(tasks) {
  const chart = document.querySelector(
    ".ua-chart-grid article:nth-child(2) .chart-placeholder"
  );

  if (!chart) return;

  const days = [];

  for (let i = 6; i >= 0; i--) {
    const date = new Date();
    date.setDate(date.getDate() - i);

    days.push({
      date,
      label: date.toLocaleDateString("en-IN", {
        weekday: "short"
      }),
      count: 0
    });
  }
console.log("Daily Activity Debug:", tasks.map(task => ({
  title: task.title,
  createdAt: task.createdAt
})));
  tasks.forEach(task => {
    if (!task.createdAt) return;

    const taskDate = new Date(task.createdAt);
    if (Number.isNaN(taskDate.getTime())) return;

    const day = days.find(item =>
      item.date.toDateString() === taskDate.toDateString()
    );

    if (day) day.count++;
  });

  const max = Math.max(...days.map(day => day.count), 1);

  chart.innerHTML = `
    <div style="display:flex; align-items:flex-end;
      justify-content:space-around; height:220px;
      padding:25px 10px 10px; gap:12px;">

      ${days.map(day => `
        <div style="display:flex; flex-direction:column;
          align-items:center; flex:1; height:100%;
          justify-content:flex-end;">

          <strong style="font-size:12px; margin-bottom:6px;">
            ${day.count}
          </strong>

          <div style="width:100%; max-width:42px;
            height:${Math.max((day.count / max) * 140, 4)}px;
            background:#2563eb; border-radius:6px 6px 0 0;">
          </div>

          <small style="margin-top:8px;">
            ${day.label}
          </small>
        </div>
      `).join("")}

    </div>
    <p class="ph-caption">Tasks created over the last 7 days</p>
  `;
}

  function setLoadingState() {
    [
      "uaTotalTasks",
      "uaPendingTasks",
      "uaOngoingTasks",
      "uaCompletedTasks"
    ].forEach(id => {
      $(id).textContent = "…";
    });
  }

  function setErrorState() {
    [
      "uaTotalTasks",
      "uaPendingTasks",
      "uaOngoingTasks",
      "uaCompletedTasks"
    ].forEach(id => {
      $(id).textContent = "—";
    });

    [
      "uaTotalLabel",
      "uaPendingLabel",
      "uaOngoingLabel",
      "uaCompletedLabel"
    ].forEach(id => {
      $(id).textContent = "Could not load data";
    });

    $("uaTaskListBody").innerHTML = `
      <tr>
        <td colspan="4">
          <div class="log-empty">
            Could not load this user's tasks. Please refresh.
          </div>
        </td>
      </tr>`;
  }

  async function load() {
    if (!userId || !/^\d+$/.test(userId)) {
      showUnavailable(
        "No user selected",
        "Choose a user from the User Overview directory."
      );
      return;
    }

    $("profileId").textContent = `#${userId}`;
    setLoadingState();

    try {
      // Fetch registered users and identify the selected account.
      const users = await api.adminGetUsers();

      const user = users.find(
        item => String(item.user_id) === userId
      );

      if (!user) {
        showUnavailable(
          "User not found",
          "This user does not exist or is not a regular user account."
        );
        return;
      }

      // Populate identity.
      $("profileAvatar").textContent = shell.initials(user.name);
      $("profileName").textContent = user.name;
      $("profileEmail").textContent = user.email;
      $("profileRole").textContent = user.role;
      $("profileStatus").textContent = user.status;

      document.title = `TaskFlow — ${user.name}`;

     
// Fetch this user's live tasks.
const tasks = await api.adminGetUserTasks(userId);

renderMetrics(tasks);
renderTasks(tasks);

// Fetch all platform tasks for contribution calculation.
const response = await api.adminGetAllTasks();

const allTasks = Array.isArray(response)
  ? response
  : response?.tasks || response?.data || [];

renderContributionChart(tasks, allTasks);
renderDailyActivityChart(tasks);

      console.log("User Analytics loaded:", {
        userId,
        userName: user.name,
        totalTasks: tasks.length
      });

    } catch (error) {
      console.error("User analytics error:", error);

      setErrorState();

      window.TaskFlowApp?.showToast?.(
        error.message || "Failed to load user analytics",
        "error"
      );
    }
  }

  load();
})();
