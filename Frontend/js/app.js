
(() => {
    const $ = (selector, parent = document) =>
        parent.querySelector(selector);

    function showToast(message, type = "success") {
        const container = $("#toastContainer");
        if (!container) return;

        const toast = document.createElement("div");
        toast.className = `toast toast-${type}`;
        toast.textContent = message;
        container.appendChild(toast);

        requestAnimationFrame(() => toast.classList.add("show"));

        setTimeout(() => {
            toast.classList.remove("show");
            setTimeout(() => toast.remove(), 250);
        }, 3000);
    }

    function openModal(modal) {
        if (!modal) return;
        modal.classList.add("show");
        modal.setAttribute("aria-hidden", "false");
    }

    function closeModal(modal) {
        if (!modal) return;
        modal.classList.remove("show");
        modal.setAttribute("aria-hidden", "true");
    }

    function getInitials(name) {
        return (name || "User")
            .trim()
            .split(/\s+/)
            .map(part => part[0])
            .slice(0, 2)
            .join("")
            .toUpperCase();
    }

    document.addEventListener("DOMContentLoaded", () => {
        const page = location.pathname.split("/").pop();

        let session = window.TaskFlowAPI ? window.TaskFlowAPI.getSession() : null;
        if (!session) {
            try {
                session = JSON.parse(
                    sessionStorage.getItem("taskflow_session") || localStorage.getItem("taskflow_session") || "null"
                );
            } catch (error) {
                console.error("Could not read session:", error);
            }
        }

        const protectedUserPages = [
            "dashboard.html",
            "add-task.html"
        ];

        if (!session) {
            const protectedPages = [
                ...protectedUserPages,
                "profile.html",
                "task-list.html",
                "admin-dashboard.html",
                "admin-task-overview.html",
                "user-overview-dashboard.html",
                "user-analytics.html",
                "master-admin-dashboard.html",
                "user-overview-dashboard.html"
            ];
            if (protectedPages.includes(page)) {
                location.replace("index.html");
                return;
            }
        }

        if (session) {
            if (
                protectedUserPages.includes(page) &&
                session.role !== "user"
            ) {
                location.replace(session.role === "master-admin" ? "master-admin-dashboard.html" : "admin-dashboard.html");
                return;
            }
        }

        // Task List is shared: regular users see their tasks; admins use it as Task Overview.
        if (
            page === "task-list.html" &&
            (!session || !["user", "admin"].includes(session.role))
        ) {
            location.replace("index.html");
            return;
        }

        if (
            (page === "admin-dashboard.html" || 
                page === "admin-task-overview.html" 
                || page === "user-overview-dashboard.html" 
                ||page === "user-analytics.html"||
                page === "user-overview-dashboard.html")&&
            (!session || session.role !== "admin")
        ) {
            location.replace("index.html");
            return;
        }

        // Update sidebar with the currently logged-in account.
            if (session) {
                const name = session.name || "User";
                const initials = getInitials(name);

                const roleLabels = {
                    "user": "TaskFlow User",
                    "admin": "TaskFlow Admin",
                    "master-admin": "TaskFlow Master Admin"
                };

                const role = roleLabels[session.role] || "User";

                document.querySelectorAll(".user-name-display").forEach(el => {
                    el.textContent = name;
                });

                document.querySelectorAll(".user-role-display").forEach(el => {
                    el.textContent = role;
                });

                document.querySelectorAll(".user-avatar-display").forEach(el => {
                    el.textContent = initials;
                });
            }

        const sidebar = $("#sidebar");
        const overlay = $("#sidebarOverlay");
        const hamburger = $("#hamburgerBtn");

        hamburger?.addEventListener("click", () => {
            sidebar?.classList.toggle("open");
            overlay?.classList.toggle("active");
        });

        overlay?.addEventListener("click", () => {
            sidebar?.classList.remove("open");
            overlay?.classList.remove("active");
        });

        document.querySelectorAll(".btn-logout-trigger, #logoutTrigger").forEach(button => {
    button.addEventListener("click", () => {
        openModal($("#logoutModalOverlay"));
    });
});

        $("#cancelLogoutBtn")?.addEventListener("click", () => {
            closeModal($("#logoutModalOverlay"));
        });

        $("#confirmLogoutBtn")?.addEventListener("click", () => {
            if (window.TaskFlowAPI) {
                window.TaskFlowAPI.logout();
            } else {
                sessionStorage.removeItem("taskflow_session");
                sessionStorage.removeItem("taskflow_auth");
                location.href = "index.html";
            }
        });

        document.querySelectorAll("[data-target].password-toggle-btn")
            .forEach(button => {
                button.addEventListener("click", () => {
                    const input = document.getElementById(button.dataset.target);

                    if (input) {
                        input.type =
                            input.type === "password" ? "text" : "password";
                    }
                });
            });

        document.addEventListener("keydown", event => {
            if (event.key === "Escape") {
                document.querySelectorAll(".modal-overlay.active")
                    .forEach(closeModal);

                sidebar?.classList.remove("open");
                overlay?.classList.remove("active");
            }
        });
    });

    window.TaskFlowApp = {
        showToast,
        openModal,
        closeModal
    };
})();
