"""Isolated end-to-end HTTP tests for admin statistics, analytics, and maintained admin endpoints.
Run with: python test_admin_stats.py
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

BASE = Path(__file__).resolve().parent
TEST_DB = BASE / "stats_test_taskflow.db"
TEST_DB.unlink(missing_ok=True)
os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB.as_posix()}"
os.environ["JWT_SECRET"] = "stats-test-secret-key-at-least-32-characters-long"
os.environ["MASTER_ADMIN_EMAIL"] = "masterstats@example.com"
os.environ["MASTER_ADMIN_PASSWORD"] = "stats-master-password"
os.environ["SEED_DEMO_ACCOUNTS"] = "false"
os.environ["SMTP_HOST"] = ""
os.environ["SMTP_USERNAME"] = ""
os.environ["SMTP_PASSWORD"] = ""
os.environ["SMTP_FROM"] = ""
sys.path.insert(0, str(BASE))

import uvicorn
from main import app

SERVER_URL = "http://127.0.0.1:8766"


def http_request(path, method="GET", data=None, token=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(f"{SERVER_URL}{path}", data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"detail": raw}
        return exc.code, payload


class ServerThread(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8766, log_level="warning"))

    def run(self):
        self.server.run()

    def stop(self):
        self.server.should_exit = True


def run():
    server = ServerThread()
    server.start()
    try:
        ready = False
        for _ in range(40):
            time.sleep(0.25)
            try:
                code, _ = http_request("/api/health")
                if code == 200:
                    ready = True
                    break
            except Exception:
                pass
        assert ready, "Uvicorn server did not become ready"

        # 1. Authenticate Master Admin and create + activate an Admin
        code, master = http_request(
            "/api/auth/master-admin/login",
            "POST",
            {"username": "masterstats@example.com", "password": "stats-master-password"},
        )
        assert code == 200, master
        master_token = master["access_token"]

        code, _ = http_request(
            "/api/auth/register-admin",
            "POST",
            {"name": "Stats Admin", "email": "statsadmin@example.com", "password": "adminpassword123", "reason": "Analytics"},
        )
        assert code == 201
        code, reqs = http_request("/api/master-admin/requests", token=master_token)
        assert code == 200
        req_id = next(r["user_id"] for r in reqs if r["email"] == "statsadmin@example.com")
        code, approved = http_request(f"/api/master-admin/requests/{req_id}/approve", "POST", token=master_token)
        assert code == 200
        code, verified = http_request(
            "/api/auth/admin-verify",
            "POST",
            {"email": "statsadmin@example.com", "password": "adminpassword123", "code": approved["code"]},
        )
        assert code == 200
        admin_token = verified["access_token"]

        # 2. Empty platform state: 0 users, 0 tasks (must not divide by zero)
        code, empty_analytics = http_request("/api/admin/analytics/users", token=admin_token)
        assert code == 200, empty_analytics
        assert empty_analytics["total_users"] == 0
        assert empty_analytics["total_tasks"] == 0
        assert empty_analytics["completion_rate"] == 0
        assert empty_analytics["users"] == []

        # 3. Register two regular users: Alice (with tasks) and Bob (0 tasks)
        code, alice = http_request(
            "/api/auth/register",
            "POST",
            {"name": "Alice Worker", "email": "alice@example.com", "password": "userpassword123"},
        )
        assert code == 201, alice
        alice_token = alice["access_token"]
        alice_id = alice["user"]["user_id"]

        code, bob = http_request(
            "/api/auth/register",
            "POST",
            {"name": "Bob ZeroTasks", "email": "bob@example.com", "password": "userpassword123"},
        )
        assert code == 201, bob
        bob_id = bob["user"]["user_id"]

        # 4. Create category & 4 tasks for Alice across statuses, priorities, and overdue date
        code, cat = http_request("/api/categories", "POST", {"category_name": "Backend"}, token=alice_token)
        assert code == 201
        cat_id = cat["category_id"]

        yesterday = (date.today() - timedelta(days=1)).isoformat()
        tomorrow = (date.today() + timedelta(days=1)).isoformat()

        t1 = http_request(
            "/api/tasks",
            "POST",
            {"title": "Build statistics API", "description": "Use DB queries", "status": "completed", "priority": "high", "category_id": cat_id, "due_date": yesterday},
            token=alice_token,
        )[1]
        http_request(
            "/api/tasks",
            "POST",
            {"title": "Fix overdue migration", "description": "Pending overdue item", "status": "pending", "priority": "high", "category_id": cat_id, "due_date": yesterday},
            token=alice_token,
        )
        http_request(
            "/api/tasks",
            "POST",
            {"title": "Write unit tests", "description": "Ongoing work", "status": "in_progress", "priority": "medium", "due_date": tomorrow},
            token=alice_token,
        )
        http_request(
            "/api/tasks",
            "POST",
            {"title": "Clean old logs", "description": "Low priority", "status": "pending", "priority": "low"},
            token=alice_token,
        )

        # 5. Verify GET /api/admin/users includes both Alice and Bob (0 tasks) with expected fields
        code, admin_users_list = http_request("/api/admin/users", token=admin_token)
        assert code == 200, admin_users_list
        assert len(admin_users_list) == 2
        alice_row = next(u for u in admin_users_list if u["user_id"] == alice_id)
        bob_row = next(u for u in admin_users_list if u["user_id"] == bob_id)
        for key in ("user_id", "name", "email", "role", "status", "total_tasks", "completed_tasks", "pending_tasks", "in_progress_tasks", "last_activity"):
            assert key in alice_row and key in bob_row, f"Missing {key}"
        assert (alice_row["total_tasks"], alice_row["completed_tasks"], alice_row["pending_tasks"], alice_row["in_progress_tasks"]) == (4, 1, 2, 1)
        assert (bob_row["total_tasks"], bob_row["completed_tasks"], bob_row["pending_tasks"], bob_row["in_progress_tasks"]) == (0, 0, 0, 0)
        assert bob_row["last_activity"] is not None

        # 6. Verify GET /api/admin/tasks returns all required fields + respects limit/offset/filters
        code, admin_tasks_list = http_request("/api/admin/tasks", token=admin_token)
        assert code == 200, admin_tasks_list
        assert len(admin_tasks_list) == 4
        required_task_fields = {
            "task_id", "user_id", "title", "description", "status", "priority",
            "category_name", "due_date", "created_at", "updated_at", "completed_at",
            "owner_name", "owner_email",
        }
        for item in admin_tasks_list:
            assert required_task_fields.issubset(item.keys()), f"Missing fields in {item}"
            assert item["owner_name"] == "Alice Worker"
            assert item["owner_email"] == "alice@example.com"
        cat_task = next(item for item in admin_tasks_list if item["task_id"] == t1["task_id"])
        assert cat_task["category_name"] == "Backend"

        # Pagination + max limit guard (>1000 rejected with 422)
        code, page1 = http_request("/api/admin/tasks?limit=2&offset=0", token=admin_token)
        code2, page2 = http_request("/api/admin/tasks?limit=2&offset=2", token=admin_token)
        assert code == 200 and code2 == 200
        assert len(page1) == 2 and len(page2) == 2
        assert {x["task_id"] for x in page1}.isdisjoint({x["task_id"] for x in page2})
        code_over, _ = http_request("/api/admin/tasks?limit=1001", token=admin_token)
        assert code_over == 422

        # Per-user task loading endpoint
        code, alice_tasks = http_request(f"/api/admin/users/{alice_id}/tasks", token=admin_token)
        assert code == 200 and len(alice_tasks) == 4
        code, bob_tasks = http_request(f"/api/admin/users/{bob_id}/tasks", token=admin_token)
        assert code == 200 and bob_tasks == []

        # 7. Verify GET /api/admin/overview DB-aggregated totals
        code, overview = http_request("/api/admin/overview", token=admin_token)
        assert code == 200, overview
        assert overview["total_users"] == 2
        assert overview["total_tasks"] == 4
        assert overview["completed_tasks"] == 1
        assert overview["pending_tasks"] == 2
        assert overview["in_progress_tasks"] == 1
        assert overview["overdue_tasks"] == 1
        assert overview["completion_rate"] == 25
        assert overview["priority_breakdown"] == {"low": 1, "medium": 1, "high": 2}

        # 8. Verify GET /api/admin/analytics/users (workload distribution + 0-task user)
        code, users_analytics = http_request("/api/admin/analytics/users", token=admin_token)
        assert code == 200, users_analytics
        assert users_analytics["total_users"] == 2
        assert users_analytics["active_users"] == 2
        assert users_analytics["total_tasks"] == 4
        assert users_analytics["overdue_tasks"] == 1
        assert users_analytics["completion_rate"] == 25
        assert users_analytics["users"][0]["user_id"] == alice_id
        assert users_analytics["users"][0]["workload_percentage"] == 100.0
        assert users_analytics["users"][0]["overdue_tasks"] == 1
        assert users_analytics["users"][1]["user_id"] == bob_id
        assert users_analytics["users"][1]["workload_percentage"] == 0.0
        assert users_analytics["users"][1]["total_tasks"] == 0

        # 9. Verify GET /api/admin/users/{user_id}/analytics (Alice, Bob, and non-regular admin 404)
        code, alice_analytics = http_request(f"/api/admin/users/{alice_id}/analytics?days=7&weeks=6", token=admin_token)
        assert code == 200, alice_analytics
        assert alice_analytics["summary"] == {
            "total": 4,
            "pending": 2,
            "in_progress": 1,
            "completed": 1,
            "overdue": 1,
            "completion_rate": 25,
        }
        assert alice_analytics["platform_total_tasks"] == 4
        assert alice_analytics["workload_percentage"] == 100.0
        assert alice_analytics["priority_breakdown"] == {"low": 1, "medium": 1, "high": 2}
        assert len(alice_analytics["daily_activity"]) == 7
        assert alice_analytics["daily_activity"][-1]["created_count"] == 4
        assert alice_analytics["daily_activity"][-1]["completed_count"] == 1
        assert len(alice_analytics["weekly_stats"]) == 6
        assert alice_analytics["weekly_stats"][-1]["tasks_created"] == 4
        assert alice_analytics["weekly_stats"][-1]["completed_tasks"] == 1
        cats = {c["category_name"]: c for c in alice_analytics["category_breakdown"]}
        assert cats["Backend"]["total_tasks"] == 2 and cats["Backend"]["completed_tasks"] == 1
        assert cats["Uncategorized"]["total_tasks"] == 2 and cats["Uncategorized"]["completed_tasks"] == 0

        code, bob_analytics = http_request(f"/api/admin/users/{bob_id}/analytics", token=admin_token)
        assert code == 200 and bob_analytics["workload_percentage"] == 0.0
        assert bob_analytics["summary"]["total"] == 0

        # Admin account should not be returned as a regular user in user analytics
        code_admin_target, _ = http_request(f"/api/admin/users/{req_id}/analytics", token=admin_token)
        assert code_admin_target == 404

        # 10. Verify GET /api/admin/search (matches by task text and by user name/email)
        q_task = urllib.parse.quote("statistics")
        code, search_task = http_request(f"/api/admin/search?q={q_task}", token=admin_token)
        assert code == 200, search_task
        assert len(search_task) == 1 and search_task[0]["user_id"] == alice_id
        assert len(search_task[0]["matching_tasks"]) == 1
        assert search_task[0]["matching_tasks"][0]["title"] == "Build statistics API"

        code, search_bob = http_request("/api/admin/search?q=bob", token=admin_token)
        assert code == 200 and len(search_bob) == 1
        assert search_bob[0]["user_id"] == bob_id and search_bob[0]["matching_tasks"] == []

        # 11. Verify regular user activity stats endpoint & role guard
        code, user_activity = http_request("/api/tasks/stats/activity", token=alice_token)
        assert code == 200, user_activity
        assert user_activity["summary"]["total"] == 4
        assert len(user_activity["daily_activity"]) == 7
        assert len(user_activity["weekly_stats"]) == 6

        code_forbidden, _ = http_request("/api/admin/analytics/users", token=alice_token)
        assert code_forbidden == 403
        code_forbidden2, _ = http_request(f"/api/admin/users/{alice_id}/analytics", token=alice_token)
        assert code_forbidden2 == 403
        code_forbidden3, _ = http_request("/api/admin/search?q=alice", token=alice_token)
        assert code_forbidden3 == 403

        print("ALL ADMIN STATISTICS & ANALYTICS API TESTS PASSED")
    finally:
        server.stop()
        server.join(timeout=3)
        from database import engine
        engine.dispose()
        TEST_DB.unlink(missing_ok=True)


if __name__ == "__main__":
    run()
