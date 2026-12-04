
/* TaskFlow — User Overview Dashboard
   Live users and tasks integration with refresh support.
*/
(() => {
  "use strict";

  const api = window.TaskFlowAPI;
  const shell = window.TaskFlowAdminShell;

  if (!api || !shell) {
    console.error("TaskFlow API or Admin Shell is unavailable.");
    return;
  }

  const $ = (selector, root = document) => root.querySelector(selector);

  const safe = (value = "") =>
    String(value ?? "").replace(/[&<>"']/g, char => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;"
    }[char]));

  let users = [];
  let tasks = [];
  let loadFailed = false;
  let isLoading = false;

  function render(filter = "") {
    const body = $("#directoryBody");
    const count = $("#directoryCount");

    if (!body || !count) return;

    const query = filter.trim().toLowerCase();

    const rows = users.filter(user =>
      `${user.name || ""} ${user.email || ""}`
        .toLowerCase()
        .includes(query)
    );

    if (loadFailed) {
      body.innerHTML = `
        <tr>
          <td colspan="4">
            <div class="log-empty">
              Could not load users. Check the backend and refresh.
            </div>
          </td>
        </tr>`;
      count.textContent = "";
      return;
    }

    if (!users.length) {
      body.innerHTML = `
        <tr>
          <td colspan="4">
            <div class="log-empty">
              No users have registered yet.
            </div>
          </td>
        </tr>`;
      count.textContent = "Showing 0 users";
      return;
    }

    if (!rows.length) {
      body.innerHTML = `
        <tr>
          <td colspan="4">
            <div class="log-empty">
              No users match "${safe(filter.trim())}".
            </div>
          </td>
        </tr>`;
      count.textContent = `Showing 0 of ${users.length} users`;
      return;
    }

    body.innerHTML = rows.map(user => `
      <tr>
        <td>
          <div class="user-cell">
            <span class="table-avatar">
              ${safe(shell.initials(user.name))}
            </span>
            <strong>${safe(user.name)}</strong>
          </div>
        </td>
        <td>${safe(user.email)}</td>
        <td>
          <span class="account-chip ${safe(user.status)}">
            ${safe(user.status || "active")}
          </span>
        </td>
        <td>
          <a
            class="view-details-link"
            href="user-analytics.html?id=${encodeURIComponent(user.user_id)}"
            aria-label="View details for ${safe(user.name)}"
          >
            View Details
          </a>
        </td>
      </tr>
    `).join("");

    count.textContent =
      `Showing ${rows.length} of ${users.length} users`;
  }


  // Render platform-wide user contribution and task status charts.
  function renderPlatformCharts() {
    const contributionChart = document.querySelector(
      "#contributionPanel .chart-placeholder"
    );

    const statusChart = document.querySelector(
      "#statusPanel .chart-placeholder"
    );

    if (!contributionChart || !statusChart) return;

    const getUserId = user =>
      String(user.user_id ?? user.userId ?? user.id ?? "");

    const getTaskUserId = task =>
      String(task.userId ?? task.user_id ?? "");

    const getEmail = value =>
      String(value ?? "").trim().toLowerCase();

    const getName = value =>
      String(value ?? "").trim().toLowerCase();

    const getStatus = task => {
      const status = String(task.status ?? "pending")
        .trim()
        .toLowerCase()
        .replace(/[\s-]+/g, "_");

      if (status === "completed" || status === "complete") {
        return "completed";
      }

      if (
        status === "ongoing" ||
        status === "in_progress" ||
        status === "inprogress"
      ) {
        return "ongoing";
      }

      return "pending";
    };

    const getUserTasks = user => {
      return tasks.filter(task => {
        const userId = getUserId(user);
        const taskUserId = getTaskUserId(task);

        if (userId && taskUserId) {
          return userId === taskUserId;
        }

        const email = getEmail(user.email);
        const taskEmail = getEmail(task.ownerEmail);

        if (email && taskEmail) {
          return email === taskEmail;
        }

        return (
          getName(user.name) &&
          getName(user.name) === getName(task.ownerName)
        );
      });
    };

    const totalTasks = tasks.length;

    const contributionData = users.map(user => ({
      name: user.name || "Unknown user",
      count: getUserTasks(user).length
    }));

    // -------- CONTRIBUTION DONUT CHART --------

    if (totalTasks === 0) {
      contributionChart.innerHTML = `
        <div class="ph-caption">
          No platform tasks available yet.
        </div>
      `;
    } else {
      const colors = [
        "#2563eb",
        "#8b5cf6",
        "#10b981",
        "#f59e0b",
        "#ec4899",
        "#06b6d4",
        "#64748b"
      ];

      let currentPercentage = 0;

      const segments = contributionData
        .filter(item => item.count > 0)
        .map((item, index) => {
          const percentage = (item.count / totalTasks) * 100;
          const start = currentPercentage;

          currentPercentage += percentage;

          return {
            name: item.name,
            count: item.count,
            percentage: Math.round(percentage),
            color: colors[index % colors.length],
            start,
            end: currentPercentage
          };
        });

      if (currentPercentage < 100) {
        segments.push({
          name: "Unassigned / Other",
          count: totalTasks - contributionData.reduce(
            (sum, item) => sum + item.count, 0
          ),
          percentage: Math.round(100 - currentPercentage),
          color: "#cbd5e1",
          start: currentPercentage,
          end: 100
        });
      }

      const gradient = segments.map(item =>
        `${item.color} ${item.start}% ${item.end}%`
      ).join(", ");

      contributionChart.innerHTML = `
        <div style="
          display:flex;
          flex-direction:column;
          align-items:center;
          justify-content:center;
          min-height:270px;
          gap:20px;
          padding:20px;
        ">
          <div style="
            width:170px;
            height:170px;
            border-radius:50%;
            background:conic-gradient(${gradient});
            display:flex;
            align-items:center;
            justify-content:center;
          ">
            <div style="
              width:115px;
              height:115px;
              border-radius:50%;
              background:#fff;
              display:flex;
              flex-direction:column;
              align-items:center;
              justify-content:center;
            ">
              <strong style="font-size:28px;">
                ${totalTasks}
              </strong>
              <span style="font-size:12px;color:#64748b;">
                Total Tasks
              </span>
            </div>
          </div>

          <div style="
            display:flex;
            flex-wrap:wrap;
            justify-content:center;
            gap:12px;
          ">
            ${segments.map(item => `
              <div style="font-size:12px;color:#64748b;">
                <span style="
                  display:inline-block;
                  width:9px;
                  height:9px;
                  border-radius:50%;
                  background:${item.color};
                  margin-right:5px;
                "></span>
                ${safe(item.name)}
                (${item.percentage}%)
              </div>
            `).join("")}
          </div>
        </div>
      `;
    }

    // -------- TASK STATUS DISTRIBUTION --------

    const statusData = users.map(user => {
      const userTasks = getUserTasks(user);

      return {
        name: user.name || "Unknown user",
        pending: userTasks.filter(
          task => getStatus(task) === "pending"
        ).length,
        ongoing: userTasks.filter(
          task => getStatus(task) === "ongoing"
        ).length,
        completed: userTasks.filter(
          task => getStatus(task) === "completed"
        ).length
      };
    }).filter(user =>
      user.pending + user.ongoing + user.completed > 0
    ).sort((a, b) =>
      (b.pending + b.ongoing + b.completed) -
      (a.pending + a.ongoing + a.completed)
    );

    if (statusData.length === 0) {
      statusChart.innerHTML = `
        <div class="ph-caption">
          No user task activity available yet.
        </div>
      `;
    } else {
      statusChart.innerHTML = `
        <div style="
          display:flex;
          flex-direction:column;
          gap:20px;
          padding:24px;
          width:100%;
          box-sizing:border-box;
        ">
          ${statusData.map(user => {
            const total =
              user.pending + user.ongoing + user.completed;

            return `
              <div>
                <div style="
                  display:flex;
                  justify-content:space-between;
                  margin-bottom:8px;
                  gap:10px;
                ">
                  <strong style="font-size:13px;">
                    ${safe(user.name)}
                  </strong>
                  <span style="font-size:12px;color:#64748b;">
                    ${total} tasks
                  </span>
                </div>

                <div style="
                  display:flex;
                  height:18px;
                  width:100%;
                  overflow:hidden;
                  border-radius:5px;
                  background:#e2e8f0;
                ">
                  <div style="
                    width:${user.pending / total * 100}%;
                    background:#2563eb;
                  "></div>

                  <div style="
                    width:${user.ongoing / total * 100}%;
                    background:#f59e0b;
                  "></div>

                  <div style="
                    width:${user.completed / total * 100}%;
                    background:#10b981;
                  "></div>
                </div>

                <div style="
                  display:flex;
                  gap:14px;
                  margin-top:7px;
                  flex-wrap:wrap;
                  font-size:11px;
                  color:#64748b;
                ">
                  <span>Pending: ${user.pending}</span>
                  <span>Ongoing: ${user.ongoing}</span>
                  <span>Completed: ${user.completed}</span>
                </div>
              </div>
            `;
          }).join("")}
        </div>
      `;
    }
  }

  // Receives both live API arrays.
  function setData(newUsers, newTasks) {
    users = Array.isArray(newUsers) ? newUsers : [];
    tasks = Array.isArray(newTasks) ? newTasks : [];

    loadFailed = false;

    render($("#directorySearch")?.value || "");
    
    renderPlatformCharts();

    console.log("User Overview updated:", {
      users: users.length,
      tasks: tasks.length
    });
  }

  // Expose the dashboard data method globally.
  window.TaskFlowUserOverview = {
    setData
  };

  // Fetch users and tasks together from the backend.
  async function load() {
    const refreshButton = $("#uodRefreshBtn");

    if (isLoading) return;

    isLoading = true;

    if (refreshButton) {
      refreshButton.disabled = true;
      refreshButton.textContent = "Refreshing...";
    }

    try {
      const [liveUsers, liveTasks] = await Promise.all([
        api.adminGetUsers(),
        api.adminGetAllTasks()
      ]);

      window.TaskFlowUserOverview.setData(
        liveUsers,
        liveTasks
      );

      window.TaskFlowApp?.showToast?.(
        "Dashboard data refreshed successfully.",
        "success"
      );

    } catch (error) {
      console.error("User Overview API error:", error);

      loadFailed = true;

      render($("#directorySearch")?.value || "");

      window.TaskFlowApp?.showToast?.(
        error.message || "Failed to load dashboard data.",
        "error"
      );

    } finally {
      isLoading = false;

      if (refreshButton) {
        refreshButton.disabled = false;
        refreshButton.textContent = "Refresh";
      }
    }
  }

  // User directory search.
  $("#directorySearch")?.addEventListener("input", event => {
    render(event.target.value);
  });

  // Manual refresh.
  $("#uodRefreshBtn")?.addEventListener("click", load);

  // Initial dashboard data.
  load();

})();
