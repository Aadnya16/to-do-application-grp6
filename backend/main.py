import os
import secrets
import smtplib
from email.message import EmailMessage
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import and_, case, desc, func, or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, joinedload

from database import Base, SessionLocal, engine, get_db
from models import Category, Task, User
from schemas import (
    AdminOverviewOut, AdminRegisterIn, AdminRequestOut, AdminTaskOut,
    AdminUserAnalyticsOut, AdminUserOut, AdminUsersAnalyticsOut,
    AdminUserSearchOut, AdminVerifyIn, CategoryCreate, CategoryOut, LoginIn,
    MasterLoginIn, MasterOverviewOut, MessageOut, PasswordChange,
    ProfileUpdate, RegisterIn, TaskActivityStatsOut, TaskCreate, TaskOut,
    TaskStatsOut, TaskUpdate, TokenOut, UserOut, validate_new_password,
)
from security import (
    DUMMY_HASH, create_access_token, decode_access_token, hash_password,
    login_limiter, verify_password,
)

APP_ENV = os.getenv("APP_ENV", "development")


def send_configured_email(to_email: str, subject: str, body: str) -> bool:
    """Send an email when SMTP is configured; return False when unavailable/failing."""
    host = os.getenv("SMTP_HOST", "").strip()
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", username).strip()
    if not host or not sender or not username or not password:
        return False
    try:
        msg = EmailMessage()
        msg["From"] = sender
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(body)
        port = int(os.getenv("SMTP_PORT", "587"))
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.starttls()
            server.login(username, password)
            server.send_message(msg)
        return True
    except Exception as exc:
        print(f"Email delivery failed: {exc}")
        return False


# ---------------------------------------------------------------- STARTUP SEEDING
def seed_initial_accounts():
    """Seed the configured Master Admin and optional classroom demo accounts."""
    db = SessionLocal()
    try:
        master_email = os.getenv("MASTER_ADMIN_EMAIL", "").strip().lower()
        master_password = os.getenv("MASTER_ADMIN_PASSWORD", "")
        if master_email and master_password and master_password not in {"REPLACE_WITH_STRONG_PASSWORD", "YOUR_PASSWORD", "changeme"}:
            existing_master = db.query(User).filter(func.lower(User.email) == master_email).first()
            if not existing_master:
                db.add(User(
                    name=os.getenv("MASTER_ADMIN_NAME", "Master Admin"),
                    email=master_email,
                    password_hash=hash_password(master_password),
                    role="master_admin",
                    status="active",
                    created_at=datetime.now(timezone.utc),
                ))

        if os.getenv("SEED_DEMO_ACCOUNTS", "false").lower() == "true":
            user_email = os.getenv("DEMO_USER_EMAIL", "testuser1@mail.com").strip().lower()
            user_password = os.getenv("DEMO_USER_PASSWORD", "")
            admin_email = os.getenv("DEMO_ADMIN_EMAIL", "testadmin1@mail.com").strip().lower()
            admin_password = os.getenv("DEMO_ADMIN_PASSWORD", "")
            if user_password and admin_password:
                existing_user = db.query(User).filter(func.lower(User.email) == user_email).first()
                if not existing_user:
                    demo_user = User(
                        name="Demo User", email=user_email, password_hash=hash_password(user_password),
                        role="user", status="active", created_at=datetime.now(timezone.utc)
                    )
                    db.add(demo_user)
                    db.flush()
                    db.add_all([
                        Task(user_id=demo_user.user_id, title="Complete assignment", description="Finish and review the assignment before submission.", priority="high", status="in_progress", created_at=datetime.now(timezone.utc)),
                        Task(user_id=demo_user.user_id, title="Buy groceries", description="Pick up essentials for the week.", priority="medium", status="pending", created_at=datetime.now(timezone.utc)),
                        Task(user_id=demo_user.user_id, title="Read chapter 4", description="Review chapter notes.", priority="low", status="completed", completed_at=datetime.now(timezone.utc), created_at=datetime.now(timezone.utc)),
                    ])
                existing_admin = db.query(User).filter(func.lower(User.email) == admin_email).first()
                if not existing_admin:
                    db.add(User(
                        name="Demo Admin", email=admin_email, password_hash=hash_password(admin_password),
                        role="admin", status="pending", reason="Demo administrator request",
                        created_at=datetime.now(timezone.utc)
                    ))
            else:
                print("Demo seeding skipped: set DEMO_USER_PASSWORD and DEMO_ADMIN_PASSWORD.")
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"Initial seed warning: {e}")
    finally:
        db.close()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_initial_accounts()
    yield


app = FastAPI(
    title="TaskFlow API",
    version="2.1.0",
    lifespan=lifespan,
    docs_url=None if APP_ENV == "production" else "/docs",
    redoc_url=None,
    openapi_url=None if APP_ENV == "production" else "/openapi.json",
)

# Allow local dev ports, Live Server origins, and configured origins
configured_origins = [origin.strip() for origin in os.getenv("ALLOWED_ORIGINS", "").split(",") if origin.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:\d+)?$",
    allow_origins=configured_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Accept"],
)


# ---------------------------------------------------------------- AUTH DEPENDENCIES
bearer_scheme = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user_id = decode_access_token(credentials.credentials)
    user = db.get(User, user_id)
    if user is None or user.status not in ("active", "approved"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session or account is inactive. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role not in ("admin", "master_admin") or user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required.")
    return user


def require_master_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "master_admin" or user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Master Administrator access required.")
    return user


# ---------------------------------------------------------------- SYSTEM / HEALTH
@app.get("/")
def root():
    return {"message": "TaskFlow API is running", "version": "2.1.0"}


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "connected"}
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="Database connection failed.")


# ---------------------------------------------------------------- AUTH ROUTES
@app.post("/api/auth/register", response_model=TokenOut, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    existing = db.query(User).filter(func.lower(User.email) == payload.email).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    new_user = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="user",
        status="active",
        created_at=datetime.now(timezone.utc),
    )
    db.add(new_user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")
    db.refresh(new_user)

    token = create_access_token(new_user.user_id)
    return {"access_token": token, "token_type": "bearer", "user": new_user}


@app.post("/api/auth/register-admin", response_model=MessageOut, status_code=status.HTTP_201_CREATED)
def register_admin(payload: AdminRegisterIn, db: Session = Depends(get_db)):
    existing = db.query(User).filter(func.lower(User.email) == payload.email).first()
    if existing:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")

    admin_request = User(
        name=payload.name,
        email=payload.email,
        password_hash=hash_password(payload.password),
        role="admin",
        status="pending",
        reason=payload.reason or "",
        created_at=datetime.now(timezone.utc),
    )
    db.add(admin_request)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists.")
    master_email = os.getenv("MASTER_ADMIN_EMAIL", "").strip()
    email_sent = send_configured_email(
        master_email,
        "TaskFlow administrator access request",
        f"A new administrator access request is pending.\n\nName: {payload.name}\nEmail: {payload.email}\nReason: {payload.reason or 'Not provided'}\n\nLog in to TaskFlow Master Admin to review it.",
    ) if master_email else False
    return {"message": "Administrator access request submitted. It is now pending Master Admin approval.", "email_sent": email_sent}


@app.post("/api/auth/login", response_model=TokenOut)
def login(payload: LoginIn, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if (request and request.client) else "unknown"
    key = f"{client_ip}:{payload.email}"
    if request:
        login_limiter.check(key)

    user = db.query(User).filter(func.lower(User.email) == payload.email).first()
    password_ok = verify_password(payload.password, user.password_hash if user else DUMMY_HASH)

    if user is None or not password_ok:
        login_limiter.register_failure(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email or password is incorrect.")

    login_limiter.reset(key)

    if user.role == "admin":
        if user.status == "pending":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your administrator request is still awaiting Master Admin approval.",
            )
        if user.status == "approved":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Awaiting verification code. Please complete the verification step.",
                headers={"X-Auth-State": "NEEDS_VERIFICATION"},
            )
        if user.status == "rejected":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your administrator access request was rejected.",
            )

    if user.status != "active":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Account is not active.")

    token = create_access_token(user.user_id)
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/api/auth/admin-verify", response_model=TokenOut)
def verify_admin(payload: AdminVerifyIn, db: Session = Depends(get_db)):
    key = f"admin-verify:{payload.email}"
    login_limiter.check(key)
    user = db.query(User).filter(func.lower(User.email) == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        login_limiter.register_failure(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials or verification code.")

    if user.role != "admin" or user.status != "approved":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Account is not in an approved awaiting verification state.",
        )

    now = datetime.now(timezone.utc)
    expires_at = user.verification_expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if not user.verification_code or not secrets.compare_digest(user.verification_code, payload.code):
        login_limiter.register_failure(key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code is incorrect.")
    if not expires_at or expires_at < now:
        user.verification_code = None
        user.verification_expires_at = None
        db.commit()
        login_limiter.register_failure(key)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Verification code expired. Contact the Master Admin to request a new approval code.")
    login_limiter.reset(key)

    # Activate account
    user.status = "active"
    user.verification_code = None
    user.verification_expires_at = None
    user.approved_at = now
    db.commit()
    db.refresh(user)

    token = create_access_token(user.user_id)
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.post("/api/auth/master-admin/login", response_model=TokenOut)
def master_admin_login(payload: MasterLoginIn, request: Request, db: Session = Depends(get_db)):
    client_ip = request.client.host if (request and request.client) else "unknown"
    key = f"master:{client_ip}:{payload.username}"
    login_limiter.check(key)
    user = db.query(User).filter(
        User.role == "master_admin",
        or_(func.lower(User.email) == payload.username, func.lower(User.name) == payload.username),
    ).first()

    password_ok = verify_password(payload.password, user.password_hash if user else DUMMY_HASH)
    if not user or not password_ok:
        login_limiter.register_failure(key)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect Master Admin username/email or password.")
    login_limiter.reset(key)

    token = create_access_token(user.user_id)
    return {"access_token": token, "token_type": "bearer", "user": user}


@app.get("/api/auth/me", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)):
    return user


@app.put("/api/auth/me", response_model=UserOut)
def update_me(payload: ProfileUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.name:
        user.name = payload.name
    if payload.email and payload.email != user.email:
        taken = db.query(User).filter(func.lower(User.email) == payload.email, User.user_id != user.user_id).first()
        if taken:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This email is already in use.")
        user.email = payload.email

    db.commit()
    db.refresh(user)
    return user


@app.post("/api/auth/change-password", response_model=MessageOut)
def change_password(payload: PasswordChange, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect.")
    if payload.current_password == payload.new_password:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="New password must be different from current password.")

    user.password_hash = hash_password(payload.new_password)
    db.commit()
    return {"message": "Password changed successfully."}


# ---------------------------------------------------------------- CATEGORY ROUTES
@app.get("/api/categories", response_model=List[CategoryOut])
def get_categories(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.query(Category).filter(Category.user_id == user.user_id).order_by(Category.category_name).all()


@app.post("/api/categories", response_model=CategoryOut, status_code=status.HTTP_201_CREATED)
def create_category(payload: CategoryCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.query(Category).filter(
        Category.user_id == user.user_id,
        func.lower(Category.category_name) == payload.category_name.lower(),
    ).first()
    if existing:
        return existing

    cat = Category(
        user_id=user.user_id,
        category_name=payload.category_name,
        created_at=datetime.now(timezone.utc),
    )
    db.add(cat)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.query(Category).filter(
            Category.user_id == user.user_id,
            func.lower(Category.category_name) == payload.category_name.lower(),
        ).first()
        if existing:
            return existing
        raise HTTPException(status_code=409, detail="Could not create category.")
    db.refresh(cat)
    return cat


@app.delete("/api/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category(category_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    cat = db.query(Category).filter(Category.category_id == category_id, Category.user_id == user.user_id).first()
    if not cat:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    db.delete(cat)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- TASK & STATS HELPERS
def task_to_dict(task: Task) -> dict:
    return {
        "task_id": task.task_id,
        "user_id": task.user_id,
        "category_id": task.category_id,
        "category_name": task.category.category_name if task.category else None,
        "title": task.title,
        "description": task.description,
        "status": task.status,
        "priority": task.priority,
        "due_date": task.due_date,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "completed_at": task.completed_at,
    }


def _to_utc_date(dt: Optional[datetime]) -> Optional[date]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).date()
    return dt.date()


def _apply_task_filters_and_sort(
    query,
    status_filter: Optional[str] = None,
    priority_filter: Optional[str] = None,
    category_id: Optional[int] = None,
    q: Optional[str] = None,
    sort: Optional[str] = "newest",
):
    if status_filter:
        query = query.filter(Task.status == status_filter)
    if priority_filter:
        query = query.filter(Task.priority == priority_filter)
    if category_id:
        query = query.filter(Task.category_id == category_id)
    if q and q.strip():
        search_term = f"%{q.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Task.title).like(search_term),
                func.lower(func.coalesce(Task.description, "")).like(search_term),
            )
        )

    if sort == "oldest":
        return query.order_by(Task.created_at.asc(), Task.task_id.asc())
    if sort == "due_date":
        return query.order_by(Task.due_date.asc().nullslast(), Task.created_at.desc(), Task.task_id.desc())
    if sort == "priority":
        priority_order = case(
            (Task.priority == "high", 1),
            (Task.priority == "medium", 2),
            else_=3,
        )
        return query.order_by(priority_order, Task.created_at.desc(), Task.task_id.desc())
    return query.order_by(desc(Task.created_at), desc(Task.task_id))


def _compute_task_summary(
    db: Session,
    user_id: Optional[int] = None,
    regular_users_only: bool = False,
) -> dict:
    """Aggregate task counts and breakdowns directly in the database."""
    today = date.today()
    query = db.query(
        func.count(Task.task_id),
        func.coalesce(func.sum(case((Task.status == "pending", 1), else_=0)), 0),
        func.coalesce(func.sum(case((Task.status == "in_progress", 1), else_=0)), 0),
        func.coalesce(func.sum(case((Task.status == "completed", 1), else_=0)), 0),
        func.coalesce(
            func.sum(
                case(
                    (and_(Task.status != "completed", Task.due_date.is_not(None), Task.due_date < today), 1),
                    else_=0,
                )
            ),
            0,
        ),
        func.coalesce(func.sum(case((Task.priority == "low", 1), else_=0)), 0),
        func.coalesce(func.sum(case((Task.priority == "medium", 1), else_=0)), 0),
        func.coalesce(func.sum(case((Task.priority == "high", 1), else_=0)), 0),
    )
    if regular_users_only:
        query = query.join(User, User.user_id == Task.user_id).filter(User.role == "user")
    if user_id is not None:
        query = query.filter(Task.user_id == user_id)

    total, pending, in_progress, completed, overdue, low, medium, high = query.one()
    total_i = int(total or 0)
    completed_i = int(completed or 0)
    return {
        "total": total_i,
        "pending": int(pending or 0),
        "in_progress": int(in_progress or 0),
        "completed": completed_i,
        "overdue": int(overdue or 0),
        "completion_rate": round(completed_i / total_i * 100) if total_i > 0 else 0,
        "priority_breakdown": {
            "low": int(low or 0),
            "medium": int(medium or 0),
            "high": int(high or 0),
        },
    }


def _build_category_breakdown(db: Session, user_id: int) -> list[dict]:
    rows = (
        db.query(
            Task.category_id,
            Category.category_name,
            func.count(Task.task_id),
            func.coalesce(func.sum(case((Task.status == "completed", 1), else_=0)), 0),
        )
        .outerjoin(Category, Category.category_id == Task.category_id)
        .filter(Task.user_id == user_id)
        .group_by(Task.category_id, Category.category_name)
        .order_by(desc(func.count(Task.task_id)), Category.category_name.asc())
        .all()
    )
    return [
        {
            "category_id": cat_id,
            "category_name": cat_name or "Uncategorized",
            "total_tasks": int(total or 0),
            "completed_tasks": int(completed or 0),
        }
        for cat_id, cat_name, total, completed in rows
    ]


def _build_user_activity_series(
    db: Session,
    user_id: int,
    days: int = 7,
    weeks: int = 6,
) -> tuple[list[dict], list[dict]]:
    """Build zero-filled daily and weekly activity series from database timestamps."""
    today = datetime.now(timezone.utc).date()
    daily_start = today - timedelta(days=days - 1)
    this_monday = today - timedelta(days=today.weekday())
    weekly_start = this_monday - timedelta(weeks=weeks - 1)
    earliest = min(daily_start, weekly_start)
    earliest_dt = datetime(earliest.year, earliest.month, earliest.day)

    rows = (
        db.query(Task.status, Task.created_at, Task.completed_at)
        .filter(
            Task.user_id == user_id,
            or_(Task.created_at >= earliest_dt, Task.completed_at >= earliest_dt),
        )
        .all()
    )

    daily_map: dict[date, dict[str, int]] = {
        daily_start + timedelta(days=offset): {"created_count": 0, "completed_count": 0}
        for offset in range(days)
    }
    weekly_map: dict[date, dict[str, int]] = {
        weekly_start + timedelta(weeks=offset): {
            "tasks_created": 0,
            "pending_tasks": 0,
            "in_progress_tasks": 0,
            "completed_tasks": 0,
        }
        for offset in range(weeks)
    }

    for task_status, created_at, completed_at in rows:
        created_d = _to_utc_date(created_at)
        completed_d = _to_utc_date(completed_at)
        if created_d and created_d in daily_map:
            daily_map[created_d]["created_count"] += 1
        if completed_d and completed_d in daily_map:
            daily_map[completed_d]["completed_count"] += 1
        if created_d:
            wk = created_d - timedelta(days=created_d.weekday())
            if wk in weekly_map:
                weekly_map[wk]["tasks_created"] += 1
                if task_status == "pending":
                    weekly_map[wk]["pending_tasks"] += 1
                elif task_status == "in_progress":
                    weekly_map[wk]["in_progress_tasks"] += 1
                elif task_status == "completed":
                    weekly_map[wk]["completed_tasks"] += 1

    daily_activity = [{"date": d, **counts} for d, counts in sorted(daily_map.items())]
    weekly_stats = [{"week_start": wk, **counts} for wk, counts in sorted(weekly_map.items())]
    return daily_activity, weekly_stats


def _query_admin_users_with_stats(db: Session) -> list[dict]:
    """Fetch all regular users with SQL-aggregated task counts, including 0-task users."""
    today = date.today()
    rows = (
        db.query(
            User,
            func.count(Task.task_id),
            func.coalesce(func.sum(case((Task.status == "completed", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Task.status == "pending", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Task.status == "in_progress", 1), else_=0)), 0),
            func.coalesce(
                func.sum(
                    case(
                        (and_(Task.status != "completed", Task.due_date.is_not(None), Task.due_date < today), 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.max(func.coalesce(Task.completed_at, Task.updated_at, Task.created_at)),
        )
        .outerjoin(Task, Task.user_id == User.user_id)
        .filter(User.role == "user")
        .group_by(User.user_id)
        .order_by(User.name.asc(), User.user_id.asc())
        .all()
    )

    result = []
    for u, total, completed, pending, in_progress, overdue, last_task_at in rows:
        total_i = int(total or 0)
        completed_i = int(completed or 0)
        result.append({
            "user_id": u.user_id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "status": u.status,
            "created_at": u.created_at,
            "total_tasks": total_i,
            "completed_tasks": completed_i,
            "pending_tasks": int(pending or 0),
            "in_progress_tasks": int(in_progress or 0),
            "overdue_tasks": int(overdue or 0),
            "completion_rate": round(completed_i / total_i * 100) if total_i > 0 else 0,
            "last_activity": last_task_at or u.created_at,
        })
    return result


# ---------------------------------------------------------------- TASK ROUTES
@app.get("/api/tasks", response_model=List[TaskOut])
def get_tasks(
    status: Optional[str] = None,
    priority: Optional[str] = None,
    category_id: Optional[int] = None,
    q: Optional[str] = None,
    sort: Annotated[Optional[str], Query()] = "newest",
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    query = db.query(Task).options(joinedload(Task.category)).filter(Task.user_id == user.user_id)
    query = _apply_task_filters_and_sort(query, status, priority, category_id, q, sort)
    tasks = query.all()
    return [task_to_dict(t) for t in tasks]


@app.get("/api/tasks/stats/summary", response_model=TaskStatsOut)
def get_task_stats(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    stats = _compute_task_summary(db, user_id=user.user_id)
    return {
        "total": stats["total"],
        "pending": stats["pending"],
        "in_progress": stats["in_progress"],
        "completed": stats["completed"],
        "overdue": stats["overdue"],
        "completion_rate": stats["completion_rate"],
    }


@app.get("/api/tasks/stats/activity", response_model=TaskActivityStatsOut)
def get_task_activity_stats(
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    weeks: Annotated[int, Query(ge=1, le=26)] = 6,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stats = _compute_task_summary(db, user_id=user.user_id)
    daily_activity, weekly_stats = _build_user_activity_series(db, user.user_id, days=days, weeks=weeks)
    return {
        "summary": {
            "total": stats["total"],
            "pending": stats["pending"],
            "in_progress": stats["in_progress"],
            "completed": stats["completed"],
            "overdue": stats["overdue"],
            "completion_rate": stats["completion_rate"],
        },
        "priority_breakdown": stats["priority_breakdown"],
        "category_breakdown": _build_category_breakdown(db, user.user_id),
        "daily_activity": daily_activity,
        "weekly_stats": weekly_stats,
    }


@app.post("/api/tasks", response_model=TaskOut, status_code=status.HTTP_201_CREATED)
def create_task(payload: TaskCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if payload.category_id:
        cat = db.query(Category).filter(Category.category_id == payload.category_id, Category.user_id == user.user_id).first()
        if not cat:
            raise HTTPException(status_code=400, detail="Invalid category ID.")

    now = datetime.now(timezone.utc)
    task = Task(
        user_id=user.user_id,
        category_id=payload.category_id,
        title=payload.title,
        description=payload.description or "",
        status=payload.status,
        priority=payload.priority,
        due_date=payload.due_date,
        created_at=now,
        completed_at=now if payload.status == "completed" else None,
    )
    db.add(task)
    db.commit()
    db.refresh(task)
    return task_to_dict(task)


@app.get("/api/tasks/{task_id}", response_model=TaskOut)
def get_task(task_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.task_id == task_id, Task.user_id == user.user_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    return task_to_dict(task)


@app.put("/api/tasks/{task_id}", response_model=TaskOut)
def update_task(task_id: int, payload: TaskUpdate, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.task_id == task_id, Task.user_id == user.user_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")

    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates and updates["category_id"]:
        cat = db.query(Category).filter(Category.category_id == updates["category_id"], Category.user_id == user.user_id).first()
        if not cat:
            raise HTTPException(status_code=400, detail="Invalid category ID.")

    for field, value in updates.items():
        setattr(task, field, value)

    # Manage completed_at timestamp on status transition
    if "status" in updates:
        if updates["status"] == "completed":
            if not task.completed_at:
                task.completed_at = datetime.now(timezone.utc)
        else:
            task.completed_at = None

    task.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(task)
    return task_to_dict(task)


@app.delete("/api/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(task_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    task = db.query(Task).filter(Task.task_id == task_id, Task.user_id == user.user_id).first()
    if not task:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    db.delete(task)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------- ADMIN ROUTES
@app.get("/api/admin/overview", response_model=AdminOverviewOut)
def admin_overview(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    total_users = db.query(User).filter(User.role == "user", User.status == "active").count()
    stats = _compute_task_summary(db, regular_users_only=True)

    status_breakdown = {
        "pending": stats["pending"],
        "in_progress": stats["in_progress"],
        "completed": stats["completed"],
    }

    # Recent activity across regular user tasks
    recent_tasks = (
        db.query(Task, User.name)
        .join(User, User.user_id == Task.user_id)
        .filter(User.role == "user")
        .order_by(desc(Task.created_at), desc(Task.task_id))
        .limit(10)
        .all()
    )
    recent_activity = [
        {
            "task_id": t.task_id,
            "title": t.title,
            "status": t.status,
            "priority": t.priority,
            "owner_name": name,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "kind": "completed" if t.status == "completed" else "created",
        }
        for t, name in recent_tasks
    ]

    return {
        "total_users": total_users,
        "total_tasks": stats["total"],
        "completed_tasks": stats["completed"],
        "pending_tasks": stats["pending"],
        "in_progress_tasks": stats["in_progress"],
        "overdue_tasks": stats["overdue"],
        "completion_rate": stats["completion_rate"],
        "status_breakdown": status_breakdown,
        "priority_breakdown": stats["priority_breakdown"],
        "recent_activity": recent_activity,
    }


@app.get("/api/admin/users", response_model=List[AdminUserOut])
def admin_users(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = _query_admin_users_with_stats(db)
    return [
        {
            "user_id": row["user_id"],
            "name": row["name"],
            "email": row["email"],
            "role": row["role"],
            "status": row["status"],
            "total_tasks": row["total_tasks"],
            "completed_tasks": row["completed_tasks"],
            "pending_tasks": row["pending_tasks"],
            "in_progress_tasks": row["in_progress_tasks"],
            "last_activity": row["last_activity"],
        }
        for row in rows
    ]


@app.get("/api/admin/analytics/users", response_model=AdminUsersAnalyticsOut)
def admin_users_analytics(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = _query_admin_users_with_stats(db)
    platform_stats = _compute_task_summary(db, regular_users_only=True)
    platform_total = platform_stats["total"]
    active_users = sum(1 for r in rows if r["status"] == "active")

    users_with_workload = [
        {
            **r,
            "workload_percentage": round(r["total_tasks"] * 100.0 / platform_total, 2) if platform_total > 0 else 0.0,
        }
        for r in sorted(rows, key=lambda item: (-item["total_tasks"], item["name"].lower(), item["user_id"]))
    ]

    return {
        "total_users": len(rows),
        "active_users": active_users,
        "total_tasks": platform_total,
        "pending_tasks": platform_stats["pending"],
        "in_progress_tasks": platform_stats["in_progress"],
        "completed_tasks": platform_stats["completed"],
        "overdue_tasks": platform_stats["overdue"],
        "completion_rate": platform_stats["completion_rate"],
        "status_breakdown": {
            "pending": platform_stats["pending"],
            "in_progress": platform_stats["in_progress"],
            "completed": platform_stats["completed"],
        },
        "priority_breakdown": platform_stats["priority_breakdown"],
        "users": users_with_workload,
    }


@app.get("/api/admin/users/{user_id}/analytics", response_model=AdminUserAnalyticsOut)
def admin_user_analytics(
    user_id: int,
    days: Annotated[int, Query(ge=1, le=90)] = 7,
    weeks: Annotated[int, Query(ge=1, le=26)] = 6,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.query(User).filter(User.user_id == user_id, User.role == "user").first()
    if not target:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regular user not found.")

    user_stats = _compute_task_summary(db, user_id=user_id)
    platform_stats = _compute_task_summary(db, regular_users_only=True)
    platform_total = platform_stats["total"]
    last_task_at = (
        db.query(func.max(func.coalesce(Task.completed_at, Task.updated_at, Task.created_at)))
        .filter(Task.user_id == user_id)
        .scalar()
    )
    daily_activity, weekly_stats = _build_user_activity_series(db, user_id, days=days, weeks=weeks)

    return {
        "user": {
            "user_id": target.user_id,
            "name": target.name,
            "email": target.email,
            "role": target.role,
            "status": target.status,
            "total_tasks": user_stats["total"],
            "completed_tasks": user_stats["completed"],
            "pending_tasks": user_stats["pending"],
            "in_progress_tasks": user_stats["in_progress"],
            "last_activity": last_task_at or target.created_at,
        },
        "summary": {
            "total": user_stats["total"],
            "pending": user_stats["pending"],
            "in_progress": user_stats["in_progress"],
            "completed": user_stats["completed"],
            "overdue": user_stats["overdue"],
            "completion_rate": user_stats["completion_rate"],
        },
        "platform_total_tasks": platform_total,
        "workload_percentage": round(user_stats["total"] * 100.0 / platform_total, 2) if platform_total > 0 else 0.0,
        "priority_breakdown": user_stats["priority_breakdown"],
        "category_breakdown": _build_category_breakdown(db, user_id),
        "daily_activity": daily_activity,
        "weekly_stats": weekly_stats,
    }


@app.get("/api/admin/users/{user_id}/tasks", response_model=List[TaskOut])
def admin_user_tasks(
    user_id: int,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    q: Optional[str] = None,
    sort: Annotated[Optional[str], Query()] = "newest",
    limit: Annotated[Optional[int], Query(ge=1, le=1000)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
    query = db.query(Task).options(joinedload(Task.category)).filter(Task.user_id == user_id)
    query = _apply_task_filters_and_sort(query, status, priority, None, q, sort)
    if offset:
        query = query.offset(offset)
    if limit is not None:
        query = query.limit(limit)
    tasks = query.all()
    return [task_to_dict(t) for t in tasks]


@app.get("/api/admin/tasks", response_model=List[AdminTaskOut])
def admin_all_tasks(
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
    offset: Annotated[int, Query(ge=0)] = 0,
    user_id: Annotated[Optional[int], Query(gt=0)] = None,
    status: Optional[str] = None,
    priority: Optional[str] = None,
    q: Optional[str] = None,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = (
        db.query(Task, User.name, User.email)
        .join(User, User.user_id == Task.user_id)
        .options(joinedload(Task.category))
        .filter(User.role == "user")
    )
    if user_id is not None:
        query = query.filter(Task.user_id == user_id)
    if status:
        query = query.filter(Task.status == status)
    if priority:
        query = query.filter(Task.priority == priority)
    if q and q.strip():
        search_term = f"%{q.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(User.name).like(search_term),
                func.lower(User.email).like(search_term),
                func.lower(Task.title).like(search_term),
                func.lower(func.coalesce(Task.description, "")).like(search_term),
            )
        )

    rows = (
        query
        .order_by(desc(Task.created_at), desc(Task.task_id))
        .offset(offset)
        .limit(limit)
        .all()
    )
    result = []
    for task, name, email in rows:
        d = task_to_dict(task)
        d["owner_name"] = name
        d["owner_email"] = email
        result.append(d)
    return result


@app.get("/api/admin/search", response_model=List[AdminUserSearchOut])
def admin_search_users_and_tasks(
    q: Annotated[str, Query(min_length=1, max_length=200)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Search query cannot be empty.")

    search_term = f"%{cleaned.lower()}%"
    task_match_clause = or_(
        func.lower(Task.title).like(search_term),
        func.lower(func.coalesce(Task.description, "")).like(search_term),
    )

    matched_users = (
        db.query(
            User,
            func.count(Task.task_id),
            func.coalesce(func.sum(case((Task.status == "pending", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Task.status == "in_progress", 1), else_=0)), 0),
            func.coalesce(func.sum(case((Task.status == "completed", 1), else_=0)), 0),
        )
        .outerjoin(Task, Task.user_id == User.user_id)
        .filter(
            User.role == "user",
            or_(
                func.lower(User.name).like(search_term),
                func.lower(User.email).like(search_term),
                User.tasks.any(task_match_clause),
            ),
        )
        .group_by(User.user_id)
        .order_by(User.name.asc(), User.user_id.asc())
        .limit(limit)
        .all()
    )

    if not matched_users:
        return []

    user_ids = [u.user_id for u, *_ in matched_users]
    matching_task_rows = (
        db.query(Task)
        .options(joinedload(Task.category))
        .filter(Task.user_id.in_(user_ids), task_match_clause)
        .order_by(desc(Task.created_at), desc(Task.task_id))
        .all()
    )
    tasks_by_user: dict[int, list[dict]] = {uid: [] for uid in user_ids}
    for task in matching_task_rows:
        tasks_by_user[task.user_id].append(task_to_dict(task))

    return [
        {
            "user_id": u.user_id,
            "name": u.name,
            "email": u.email,
            "role": u.role,
            "status": u.status,
            "total_tasks": int(total or 0),
            "pending_tasks": int(pending or 0),
            "in_progress_tasks": int(in_progress or 0),
            "completed_tasks": int(completed or 0),
            "matching_tasks": tasks_by_user.get(u.user_id, []),
        }
        for u, total, pending, in_progress, completed in matched_users
    ]


# ---------------------------------------------------------------- MASTER ADMIN ROUTES
@app.get("/api/master-admin/overview", response_model=MasterOverviewOut)
def master_admin_overview(_: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    total_users = db.query(User).filter(User.role == "user", User.status == "active").count()
    total_admins = db.query(User).filter(User.role == "admin", User.status == "active").count()
    pending_requests = db.query(User).filter(User.role == "admin", User.status == "pending").count()
    active_accounts = db.query(User).filter(User.status == "active").count()

    stats = _compute_task_summary(db, regular_users_only=False)

    return {
        "total_users": total_users,
        "total_admins": total_admins,
        "pending_requests": pending_requests,
        "active_accounts": active_accounts,
        "global_tasks": stats["total"],
        "global_completed": stats["completed"],
        "global_pending": stats["pending"],
        "global_in_progress": stats["in_progress"],
        "completion_rate": stats["completion_rate"],
    }


@app.get("/api/master-admin/requests", response_model=List[AdminRequestOut])
def master_admin_requests(_: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    requests = db.query(User).filter(User.role == "admin", User.status == "pending").order_by(desc(User.created_at)).all()
    return requests


@app.post("/api/master-admin/requests/{user_id}/approve", response_model=MessageOut)
def master_admin_approve(user_id: int, _: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or target.role != "admin" or target.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pending administrator request not found.")

    # Generate 6-digit verification code
    code = f"{secrets.randbelow(900000) + 100000}"
    target.status = "approved"
    target.verification_code = code
    target.verification_expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    target.approved_at = datetime.now(timezone.utc)
    db.commit()
    email_sent = send_configured_email(
        target.email,
        "Your TaskFlow administrator request was approved",
        f"Hello {target.name},\n\nYour administrator access request has been approved. Your 6-digit verification code is: {code}\nIt expires in 15 minutes.\n\nReturn to TaskFlow Administrator Login, enter your email and password, then complete verification.\n\nIf you did not request this access, contact the Master Admin.",
    )

    return {
        "message": f"Administrator request for {target.name} approved.",
        "code": code,
        "email_sent": email_sent,
    }


@app.post("/api/master-admin/requests/{user_id}/reject", response_model=MessageOut)
def master_admin_reject(user_id: int, _: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or target.role != "admin" or target.status != "pending":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pending administrator request not found.")

    target.status = "rejected"
    target.verification_code = None
    target.verification_expires_at = None
    db.commit()
    email_sent = send_configured_email(
        target.email,
        "Your TaskFlow administrator request was rejected",
        f"Hello {target.name},\n\nYour administrator access request was not approved. If you believe this was a mistake, contact the Master Admin.",
    )

    return {"message": f"Administrator request for {target.name} rejected.", "email_sent": email_sent}


@app.post("/api/master-admin/administrators/{user_id}/reissue-code", response_model=MessageOut)
def master_admin_reissue_code(user_id: int, _: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    target = db.get(User, user_id)
    if not target or target.role != "admin" or target.status != "approved":
        raise HTTPException(status_code=404, detail="Administrator awaiting verification not found.")
    code = f"{secrets.randbelow(900000) + 100000}"
    target.verification_code = code
    target.verification_expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)
    db.commit()
    email_sent = send_configured_email(
        target.email,
        "Your new TaskFlow administrator verification code",
        f"Hello {target.name},\n\nYour new six-digit verification code is: {code}\nIt expires in 15 minutes.\n\nUse your email and password on TaskFlow Administrator Login to complete verification.",
    )
    return {"message": "Verification code reissued.", "code": code, "email_sent": email_sent}


@app.get("/api/master-admin/administrators", response_model=List[UserOut])
def master_admin_get_admins(_: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    return db.query(User).filter(User.role == "admin").order_by(User.name).all()


@app.get("/api/master-admin/users", response_model=List[UserOut])
def master_admin_get_users(_: User = Depends(require_master_admin), db: Session = Depends(get_db)):
    return db.query(User).filter(User.role == "user").order_by(desc(User.created_at)).all()
