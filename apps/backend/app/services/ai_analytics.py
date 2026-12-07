import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from app.config import settings
from app.models import (
    ActivityLog,
    Label,
    ProjectMembership,
    ProjectRole,
    Task,
    TaskLabel,
    TaskPriority,
    TaskStatus,
    User,
)
from app.schemas import RecommendAssigneeRequest, parse_optional_datetime, to_iso

CATEGORIES: tuple[str, ...] = (
    "Backend",
    "Frontend",
    "Отчёты и документация",
    "UI/UX",
    "Баги и тестирование",
    "Прочее",
)

WEEKDAYS_RU: tuple[str, ...] = (
    "Понедельник",
    "Вторник",
    "Среда",
    "Четверг",
    "Пятница",
    "Суббота",
    "Воскресенье",
)

# Ключевые слова для rule-based классификации задач по тексту и меткам
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Backend": (
        "api",
        "бэкенд",
        "backend",
        "сервер",
        "база данных",
        "бд",
        "sql",
        "postgres",
        "orm",
        "sqlalchemy",
        "fastapi",
        "миграц",
        "эндпоинт",
        "endpoint",
        "auth",
        "авторизац",
        "сесси",
        "роут",
        "router",
        "сервис",
        "интеграц",
        "docker",
    ),
    "Frontend": (
        "фронтенд",
        "frontend",
        "react",
        "vue",
        "typescript",
        "tsx",
        "компонент",
        "страниц",
        "вёрстк",
        "верстк",
        "маршрутиз",
        "state",
        "vite",
        "tailwind",
        "форма",
        "таблиц",
        "дашборд",
        "канбан",
        "модал",
        "клиент",
    ),
    "UI/UX": (
        "ui",
        "ux",
        "дизайн",
        "макет",
        "figma",
        "прототип",
        "интерфейс",
        "стил",
        "адаптив",
        "иконк",
        "шрифт",
        "палитр",
        "тема",
        "анимац",
        "эргономик",
        "цвет",
    ),
    "Баги и тестирование": (
        "баг",
        "bug",
        "ошибк",
        "фикс",
        "fix",
        "исправ",
        "тест",
        "test",
        "pytest",
        "jest",
        "qa",
        "отладк",
        "debug",
        "падает",
        "регресс",
        "проверк",
        "не работает",
        "почин",
    ),
    "Отчёты и документация": (
        "отчёт",
        "отчет",
        "документ",
        "readme",
        "презентац",
        "слайд",
        "пояснительн",
        "записк",
        "схем",
        "диаграмм",
        "тз",
        "спецификац",
        "инструкц",
        "руководств",
        "защит",
    ),
}

PRIORITY_HOURS_MULTIPLIER: dict[TaskPriority, float] = {
    TaskPriority.LOW: 0.8,
    TaskPriority.MEDIUM: 1.0,
    TaskPriority.HIGH: 1.25,
    TaskPriority.CRITICAL: 1.5,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _time_bucket(dt: datetime) -> str:
    hour = dt.hour
    if 6 <= hour < 12:
        return "Утро (08:00–12:00)"
    if 12 <= hour < 17:
        return "День (12:00–17:00)"
    return "Вечер (17:00–22:00)"


def _classify_rule_based(
    title: str, description: str, label_names: list[str]
) -> tuple[str, float]:
    # Метки имеют повышенный вес при определении категории
    text_body = f"{title} {description}".lower()
    labels_text = " ".join(label_names).lower()

    scores: dict[str, int] = {cat: 0 for cat in CATEGORIES if cat != "Прочее"}
    for cat, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw in labels_text:
                scores[cat] += 3
            if kw in text_body:
                scores[cat] += 1

    best_cat = max(scores, key=lambda c: scores[c])
    best_score = scores[best_cat]
    if best_score <= 0:
        return "Прочее", 0.5

    confidence = min(0.95, 0.55 + best_score * 0.08)
    return best_cat, round(confidence, 2)


def _call_llm_json(system_prompt: str, user_prompt: str) -> Optional[dict[str, Any]]:
    # Интеграция с OpenAI-совместимым API через httpx; при ошибке возвращаем None для fallback
    if not settings.llm_api_key:
        return None

    url = f"{settings.llm_api_url}/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.llm_api_key}",
        "Content-Type": "application/json",
    }
    payload = {
        "model": settings.llm_model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
    }

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception:
        return None


def _classify_tasks_with_llm(
    tasks: list[Task],
) -> tuple[dict[UUID, str], Optional[str], Literal["llm", "fallback"]]:
    # Пытаемся классифицировать задачи батчем через LLM, иначе используем rule-based
    categories_map: dict[UUID, str] = {}
    if not tasks:
        return categories_map, None, "fallback"

    if settings.llm_api_key:
        items = [
            {
                "id": str(t.id),
                "title": t.title,
                "description": (t.description or "")[:200],
                "labels": [tl.label.name for tl in t.task_labels if tl.label],
            }
            for t in tasks[:50]
        ]
        sys_prompt = (
            "Ты аналитик учебных ИТ-проектов. Классифицируй каждую задачу строго в одну из "
            f"категорий: {', '.join(CATEGORIES)}. Верни JSON вида: "
            '{"categories": {"<id>": "<категория>"}, "summary": "краткий вывод 2-3 предложения на русском"}.'
        )
        llm_res = _call_llm_json(
            sys_prompt, json.dumps({"tasks": items}, ensure_ascii=False)
        )
        if llm_res and isinstance(llm_res.get("categories"), dict):
            raw_cats = llm_res["categories"]
            for t in tasks:
                cat = raw_cats.get(str(t.id))
                if cat in CATEGORIES:
                    categories_map[t.id] = cat
                else:
                    lbls = [tl.label.name for tl in t.task_labels if tl.label]
                    categories_map[t.id], _ = _classify_rule_based(
                        t.title, t.description or "", lbls
                    )
            ai_summary = (
                llm_res.get("summary")
                if isinstance(llm_res.get("summary"), str)
                else None
            )
            return categories_map, ai_summary, "llm"

    for t in tasks:
        lbls = [tl.label.name for tl in t.task_labels if tl.label]
        categories_map[t.id], _ = _classify_rule_based(
            t.title, t.description or "", lbls
        )
    return categories_map, None, "fallback"


def _load_completed_at_map(
    db: Session, project_id: UUID, tasks: list[Task]
) -> dict[UUID, datetime]:
    # Определяем completed_at по последнему переходу в DONE в activity_logs, fallback на Task.updated_at
    logs = (
        db.execute(
            select(ActivityLog)
            .where(
                ActivityLog.project_id == project_id,
                ActivityLog.entity_type == "TASK",
                ActivityLog.action == "STATUS_CHANGED",
                ActivityLog.task_id.is_not(None),
            )
            .order_by(ActivityLog.created_at.asc())
        )
        .scalars()
        .all()
    )

    done_from_logs: dict[UUID, datetime] = {}
    for log in logs:
        details_low = (log.details or "").lower()
        if "→ готово" in details_low or "-> done" in details_low or details_low.endswith("готово"):
            if log.task_id is not None:
                done_from_logs[log.task_id] = log.created_at

    completed_map: dict[UUID, datetime] = {}
    for t in tasks:
        if t.status == TaskStatus.DONE:
            completed_map[t.id] = done_from_logs.get(t.id, t.updated_at)
    return completed_map


def _compute_best_window(tasks: list[Task], completed_map: dict[UUID, datetime]) -> dict[str, Any]:
    # Ищем лучший день недели и временное окно выдачи задач по доле выполненных в срок
    day_stats: dict[int, dict[str, int]] = {
        i: {"total": 0, "onTime": 0} for i in range(7)
    }
    window_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"total": 0, "onTime": 0}
    )

    for t in tasks:
        if t.status != TaskStatus.DONE:
            continue
        wd = t.created_at.weekday()
        wb = _time_bucket(t.created_at)
        comp_at = completed_map.get(t.id, t.updated_at)
        is_on_time = t.deadline is None or comp_at <= t.deadline

        day_stats[wd]["total"] += 1
        window_stats[wb]["total"] += 1
        if is_on_time:
            day_stats[wd]["onTime"] += 1
            window_stats[wb]["onTime"] += 1

    by_weekday = []
    best_day_idx = 1  # Вторник по умолчанию
    best_day_score = -1.0
    for idx in range(7):
        tot = day_stats[idx]["total"]
        ont = day_stats[idx]["onTime"]
        rate = round((ont / tot) * 100, 1) if tot > 0 else 0.0
        by_weekday.append(
            {
                "day": WEEKDAYS_RU[idx],
                "dayIndex": idx,
                "total": tot,
                "onTime": ont,
                "onTimeRate": rate,
            }
        )
        score = (ont / tot) * 100 + min(tot, 5) * 2 if tot > 0 else -1.0
        if score > best_day_score:
            best_day_score = score
            best_day_idx = idx

    by_window = []
    best_win = "Утро (08:00–12:00)"
    best_win_score = -1.0
    for win_name in ("Утро (08:00–12:00)", "День (12:00–17:00)", "Вечер (17:00–22:00)"):
        tot = window_stats[win_name]["total"]
        ont = window_stats[win_name]["onTime"]
        rate = round((ont / tot) * 100, 1) if tot > 0 else 0.0
        by_window.append(
            {"window": win_name, "total": tot, "onTime": ont, "onTimeRate": rate}
        )
        score = (ont / tot) * 100 + min(tot, 5) * 2 if tot > 0 else -1.0
        if score > best_win_score:
            best_win_score = score
            best_win = win_name

    return {
        "bestDay": WEEKDAYS_RU[best_day_idx],
        "bestTimeWindow": best_win,
        "byWeekday": by_weekday,
        "byTimeWindow": by_window,
    }


def _build_member_profile(
    user: User,
    role: ProjectRole,
    user_tasks: list[Task],
    categories_map: dict[UUID, str],
    completed_map: dict[UUID, datetime],
    now: datetime,
) -> dict[str, Any]:
    total = len(user_tasks)
    completed = [t for t in user_tasks if t.status == TaskStatus.DONE]
    active = [t for t in user_tasks if t.status not in (TaskStatus.DONE, TaskStatus.POSTPONED)]
    blocked = [t for t in user_tasks if t.status == TaskStatus.BLOCKED]
    overdue = [
        t for t in user_tasks if t.status != TaskStatus.DONE and t.deadline and t.deadline < now
    ]
    upcoming_7d = [
        t
        for t in active
        if t.deadline and now <= t.deadline <= now + timedelta(days=7)
    ]

    on_time_done = [
        t
        for t in completed
        if t.deadline is None or completed_map.get(t.id, t.updated_at) <= t.deadline
    ]
    durations_h = [
        max(0.5, (completed_map.get(t.id, t.updated_at) - t.created_at).total_seconds() / 3600)
        for t in completed
    ]
    avg_hours = round(sum(durations_h) / len(durations_h), 1) if durations_h else None

    completion_rate = round((len(completed) / total) * 100, 1) if total > 0 else 0.0
    on_time_rate = (
        round((len(on_time_done) / len(completed)) * 100, 1) if completed else 0.0
    )

    if total == 0:
        score = 0
    else:
        comp_pts = (len(completed) / total) * 40
        time_pts = (len(on_time_done) / len(completed)) * 35 if completed else 15.0
        high_done = sum(
            1 for t in completed if t.priority in (TaskPriority.HIGH, TaskPriority.CRITICAL)
        )
        bonus_pts = min(15.0, high_done * 3.0 + len(completed) * 1.0)
        penalty = min(25.0, len(overdue) * 8.0) + min(12.0, len(blocked) * 4.0)
        score = int(max(0, min(100, round(comp_pts + time_pts + bonus_pts - penalty))))

    # Профиль по категориям
    cat_buckets: dict[str, list[Task]] = defaultdict(list)
    for t in user_tasks:
        cat_buckets[categories_map.get(t.id, "Прочее")].append(t)

    category_stats = []
    for cat_name, cat_tasks in cat_buckets.items():
        c_done = [t for t in cat_tasks if t.status == TaskStatus.DONE]
        c_on_time = [
            t
            for t in c_done
            if t.deadline is None or completed_map.get(t.id, t.updated_at) <= t.deadline
        ]
        c_hours = [
            max(0.5, (completed_map.get(t.id, t.updated_at) - t.created_at).total_seconds() / 3600)
            for t in c_done
        ]
        eff = (
            int(
                round(
                    (len(c_done) / len(cat_tasks)) * 50
                    + ((len(c_on_time) / len(c_done)) * 50 if c_done else 20)
                )
            )
            if cat_tasks
            else 0
        )
        category_stats.append(
            {
                "category": cat_name,
                "total": len(cat_tasks),
                "completed": len(c_done),
                "onTime": len(c_on_time),
                "avgHours": round(sum(c_hours) / len(c_hours), 1) if c_hours else None,
                "efficiencyScore": eff,
            }
        )
    category_stats.sort(key=lambda x: x["efficiencyScore"], reverse=True)

    best_cat = category_stats[0]["category"] if category_stats else None
    weak_cat = category_stats[-1]["category"] if len(category_stats) > 1 else None
    window_info = _compute_best_window(user_tasks, completed_map)

    load_level = (
        "high" if len(active) >= 6 else "medium" if len(active) >= 3 else "low"
    )

    return {
        "userId": str(user.id),
        "fullName": user.full_name,
        "username": user.username,
        "avatar": user.avatar,
        "role": role.value,
        "score": score,
        "totalTasks": total,
        "completedTasks": len(completed),
        "activeTasks": len(active),
        "blockedTasks": len(blocked),
        "overdueTasks": len(overdue),
        "upcomingDeadlines7d": len(upcoming_7d),
        "loadLevel": load_level,
        "completionRate": completion_rate,
        "onTimeRate": on_time_rate,
        "avgCompletionHours": avg_hours,
        "bestCategory": best_cat,
        "weakCategory": weak_cat,
        "categoryStats": category_stats,
        "bestIssueDay": window_info["bestDay"],
        "bestIssueWindow": window_info["bestTimeWindow"],
    }


def get_project_analytics_overview(db: Session, project_id: UUID) -> dict[str, Any]:
    now = _utc_now()

    tasks = (
        db.execute(
            select(Task)
            .options(
                joinedload(Task.assignee),
                joinedload(Task.task_labels).joinedload(TaskLabel.label),
            )
            .where(Task.project_id == project_id, Task.deleted_at.is_(None))
        )
        .unique()
        .scalars()
        .all()
    )

    memberships = (
        db.execute(
            select(ProjectMembership)
            .options(joinedload(ProjectMembership.user))
            .where(ProjectMembership.project_id == project_id)
        )
        .scalars()
        .all()
    )

    completed_map = _load_completed_at_map(db, project_id, tasks)
    categories_map, llm_summary, ai_mode = _classify_tasks_with_llm(tasks)

    # Группируем задачи по исполнителям
    tasks_by_user: dict[UUID, list[Task]] = defaultdict(list)
    for t in tasks:
        if t.assignee_id:
            tasks_by_user[t.assignee_id].append(t)

    member_ratings = []
    for m in memberships:
        if m.role == ProjectRole.OBSERVER:
            continue
        u_tasks = tasks_by_user.get(m.user_id, [])
        # Руководителя включаем в рейтинг только если у него есть назначенные задачи
        if m.role == ProjectRole.LEADER and not u_tasks:
            continue
        member_ratings.append(
            _build_member_profile(
                m.user, m.role, u_tasks, categories_map, completed_map, now
            )
        )

    member_ratings.sort(key=lambda x: x["score"], reverse=True)
    ranked_with_tasks = [m for m in member_ratings if m["totalTasks"] > 0]
    best_performers = ranked_with_tasks[:3]
    worst_performers = sorted(ranked_with_tasks, key=lambda x: x["score"])[:2]

    # Статистика по категориям проекта
    cat_overview = []
    for cat in CATEGORIES:
        c_tasks = [t for t in tasks if categories_map.get(t.id, "Прочее") == cat]
        c_done = [t for t in c_tasks if t.status == TaskStatus.DONE]
        c_prog = [
            t for t in c_tasks if t.status in (TaskStatus.IN_PROGRESS, TaskStatus.IN_REVIEW)
        ]
        c_over = [
            t for t in c_tasks if t.status != TaskStatus.DONE and t.deadline and t.deadline < now
        ]
        c_hours = [
            max(0.5, (completed_map.get(t.id, t.updated_at) - t.created_at).total_seconds() / 3600)
            for t in c_done
        ]
        cat_overview.append(
            {
                "category": cat,
                "total": len(c_tasks),
                "completed": len(c_done),
                "inProgress": len(c_prog),
                "overdue": len(c_over),
                "completionRate": round((len(c_done) / len(c_tasks)) * 100, 1)
                if c_tasks
                else 0.0,
                "avgHours": round(sum(c_hours) / len(c_hours), 1) if c_hours else None,
            }
        )

    # Узкие места проекта
    bottlenecks: list[dict[str, Any]] = []
    blocked_tasks = [t for t in tasks if t.status == TaskStatus.BLOCKED]
    if blocked_tasks:
        bottlenecks.append(
            {
                "type": "blocked_tasks",
                "severity": "high" if len(blocked_tasks) >= 2 else "medium",
                "title": f"Заблокированные задачи ({len(blocked_tasks)})",
                "description": "Часть задач остановлена и требует вмешательства руководителя.",
                "affectedCount": len(blocked_tasks),
            }
        )

    overdue_tasks = [
        t for t in tasks if t.status != TaskStatus.DONE and t.deadline and t.deadline < now
    ]
    if overdue_tasks:
        bottlenecks.append(
            {
                "type": "overdue_tasks",
                "severity": "high" if len(overdue_tasks) >= 3 else "medium",
                "title": f"Просроченные задачи ({len(overdue_tasks)})",
                "description": "Срок выполнения истёк, необходимо перераспределить нагрузку или обновить дедлайны.",
                "affectedCount": len(overdue_tasks),
            }
        )

    overloaded = [m for m in member_ratings if m["activeTasks"] >= 5 or m["overdueTasks"] >= 2]
    for ov in overloaded:
        bottlenecks.append(
            {
                "type": "overloaded_member",
                "severity": "medium",
                "title": f"Перегрузка исполнителя: {ov['fullName']}",
                "description": f"Активных задач: {ov['activeTasks']}, просрочено: {ov['overdueTasks']}.",
                "affectedCount": ov["activeTasks"],
            }
        )

    # Общая сводка
    done_all = [t for t in tasks if t.status == TaskStatus.DONE]
    on_time_all = [
        t
        for t in done_all
        if t.deadline is None or completed_map.get(t.id, t.updated_at) <= t.deadline
    ]
    all_hours = [
        max(0.5, (completed_map.get(t.id, t.updated_at) - t.created_at).total_seconds() / 3600)
        for t in done_all
    ]
    summary = {
        "totalTasks": len(tasks),
        "completedTasks": len(done_all),
        "activeTasks": len(
            [t for t in tasks if t.status not in (TaskStatus.DONE, TaskStatus.POSTPONED)]
        ),
        "overdueTasks": len(overdue_tasks),
        "blockedTasks": len(blocked_tasks),
        "unassignedTasks": len([t for t in tasks if t.assignee_id is None]),
        "completionRate": round((len(done_all) / len(tasks)) * 100, 1) if tasks else 0.0,
        "onTimeRate": round((len(on_time_all) / len(done_all)) * 100, 1)
        if done_all
        else 0.0,
        "avgCompletionHours": round(sum(all_hours) / len(all_hours), 1)
        if all_hours
        else None,
    }

    if not llm_summary:
        top_name = best_performers[0]["fullName"] if best_performers else "нет данных"
        llm_summary = (
            f"В проекте {summary['totalTasks']} задач (выполнено {summary['completionRate']}%, "
            f"в срок {summary['onTimeRate']}%). Лидер по эффективности: {top_name}. "
            f"Выявлено узких мест: {len(bottlenecks)}."
        )

    return {
        "aiMode": ai_mode,
        "aiSummary": llm_summary,
        "summary": summary,
        "memberRatings": member_ratings,
        "bestPerformers": best_performers,
        "worstPerformers": worst_performers,
        "categories": cat_overview,
        "bestIssueSchedule": _compute_best_window(tasks, completed_map),
        "bottlenecks": bottlenecks,
    }


def _evaluate_candidate(
    member_profile: dict[str, Any],
    user_tasks: list[Task],
    detected_category: str,
    priority: TaskPriority,
    requested_deadline: Optional[datetime],
    selected_assignee_id: Optional[UUID],
    now: datetime,
) -> dict[str, Any]:
    cat_stat = next(
        (c for c in member_profile["categoryStats"] if c["category"] == detected_category),
        None,
    )
    cat_eff = cat_stat["efficiencyScore"] if cat_stat else 50
    cat_completed = cat_stat["completed"] if cat_stat else 0

    # Оценка пригодности (0-100): общий рейтинг + опыт в категории - штраф за загрузку
    load_penalty = member_profile["activeTasks"] * 6 + member_profile["overdueTasks"] * 10
    match_score = int(
        max(
            0,
            min(
                100,
                round(member_profile["score"] * 0.45 + cat_eff * 0.45 + min(cat_completed * 3, 15) - load_penalty),
            ),
        )
    )

    base_hours = (
        cat_stat["avgHours"]
        if cat_stat and cat_stat["avgHours"] is not None
        else member_profile["avgCompletionHours"] or 16.0
    )
    est_hours = round(base_hours * PRIORITY_HOURS_MULTIPLIER.get(priority, 1.0), 1)
    # Учитываем текущую загрузку и плотность дедлайнов кандидата
    load_buffer_days = member_profile["activeTasks"] * 0.8 + member_profile["overdueTasks"] * 1.2
    rec_days = max(2, int(round(est_hours / 6.0 + load_buffer_days)))
    rec_deadline = now + timedelta(days=rec_days)

    deadline_risk: Literal["low", "medium", "high"] = "low"
    deadline_warning: Optional[str] = None
    if requested_deadline is not None:
        colliding = sum(
            1
            for t in user_tasks
            if t.status != TaskStatus.DONE
            and t.deadline
            and abs((t.deadline - requested_deadline).total_seconds()) <= 2 * 86400
        )
        if requested_deadline < now:
            deadline_risk = "high"
            deadline_warning = "Указанный дедлайн уже в прошлом."
        elif requested_deadline < rec_deadline - timedelta(days=1):
            deadline_risk = "high"
            deadline_warning = (
                f"Высокий риск срыва: с учётом загрузки ({member_profile['activeTasks']} акт. задач) "
                f"рекомендуемый срок — не ранее {rec_deadline.strftime('%d.%m.%Y')}."
            )
        elif colliding >= 2 or member_profile["loadLevel"] == "high":
            deadline_risk = "medium"
            deadline_warning = (
                f"Умеренный риск: у исполнителя {colliding} близких дедлайнов и "
                f"{member_profile['activeTasks']} активных задач."
            )

    reason_parts = [
        f"Рейтинг {member_profile['score']}/100",
        f"в категории «{detected_category}» выполнено {cat_completed} задач"
        if cat_stat
        else f"нет завершённых задач в «{detected_category}» (оценка по общему профилю)",
        f"активных задач: {member_profile['activeTasks']}",
    ]

    return {
        "userId": member_profile["userId"],
        "fullName": member_profile["fullName"],
        "username": member_profile["username"],
        "avatar": member_profile["avatar"],
        "role": member_profile["role"],
        "matchScore": match_score,
        "overallRating": member_profile["score"],
        "categoryStats": cat_stat
        or {
            "category": detected_category,
            "total": 0,
            "completed": 0,
            "onTime": 0,
            "avgHours": None,
            "efficiencyScore": 50,
        },
        "currentLoad": {
            "activeTasks": member_profile["activeTasks"],
            "overdueTasks": member_profile["overdueTasks"],
            "upcomingDeadlines7d": member_profile["upcomingDeadlines7d"],
            "loadLevel": member_profile["loadLevel"],
        },
        "reason": ", ".join(reason_parts) + ".",
        "personalForecast": {
            "optimalIssueDay": member_profile["bestIssueDay"],
            "optimalIssueWindow": member_profile["bestIssueWindow"],
            "estimatedHours": est_hours,
            "recommendedDeadline": to_iso(rec_deadline),
            "recommendedDeadlineDays": rec_days,
            "deadlineRisk": deadline_risk,
            "deadlineWarning": deadline_warning,
        },
        "isSelected": str(selected_assignee_id) == member_profile["userId"]
        if selected_assignee_id
        else False,
    }


def recommend_task_assignee(
    db: Session, project_id: UUID, payload: RecommendAssigneeRequest
) -> dict[str, Any]:
    now = _utc_now()
    requested_deadline = parse_optional_datetime(payload.deadline)
    priority = payload.priority or TaskPriority.MEDIUM

    label_names: list[str] = []
    if payload.label_ids:
        labels = (
            db.execute(
                select(Label).where(
                    Label.project_id == project_id, Label.id.in_(payload.label_ids)
                )
            )
            .scalars()
            .all()
        )
        label_names = [lbl.name for lbl in labels]

    # Определяем категорию черновика (LLM с fallback на ключевые слова)
    ai_mode: Literal["llm", "fallback"] = "fallback"
    detected_category, confidence = _classify_rule_based(
        payload.title, payload.description or "", label_names
    )
    if settings.llm_api_key:
        llm_res = _call_llm_json(
            f"Классифицируй задачу в одну из категорий: {', '.join(CATEGORIES)}. "
            'Верни JSON {"category": "<категория>", "confidence": 0.85}.',
            json.dumps(
                {
                    "title": payload.title,
                    "description": (payload.description or "")[:300],
                    "labels": label_names,
                },
                ensure_ascii=False,
            ),
        )
        if llm_res and llm_res.get("category") in CATEGORIES:
            detected_category = llm_res["category"]
            confidence = float(llm_res.get("confidence", 0.85))
            ai_mode = "llm"

    tasks = (
        db.execute(
            select(Task)
            .options(joinedload(Task.task_labels).joinedload(TaskLabel.label))
            .where(Task.project_id == project_id, Task.deleted_at.is_(None))
        )
        .unique()
        .scalars()
        .all()
    )
    memberships = (
        db.execute(
            select(ProjectMembership)
            .options(joinedload(ProjectMembership.user))
            .where(ProjectMembership.project_id == project_id)
        )
        .scalars()
        .all()
    )

    completed_map = _load_completed_at_map(db, project_id, tasks)
    categories_map: dict[UUID, str] = {}
    for t in tasks:
        lbls = [tl.label.name for tl in t.task_labels if tl.label]
        categories_map[t.id], _ = _classify_rule_based(
            t.title, t.description or "", lbls
        )

    tasks_by_user: dict[UUID, list[Task]] = defaultdict(list)
    for t in tasks:
        if t.assignee_id:
            tasks_by_user[t.assignee_id].append(t)

    candidates = []
    selected_candidate = None
    for m in memberships:
        if m.role == ProjectRole.OBSERVER:
            continue
        u_tasks = tasks_by_user.get(m.user_id, [])
        profile = _build_member_profile(
            m.user, m.role, u_tasks, categories_map, completed_map, now
        )
        evaluated = _evaluate_candidate(
            profile,
            u_tasks,
            detected_category,
            priority,
            requested_deadline,
            payload.assignee_id,
            now,
        )
        if payload.assignee_id and m.user_id == payload.assignee_id:
            selected_candidate = evaluated
        # Руководителя без задач не предлагаем в топ-3 автоматически, если его не выбрали явно
        if m.role == ProjectRole.LEADER and not u_tasks:
            continue
        candidates.append(evaluated)

    candidates.sort(key=lambda c: c["matchScore"], reverse=True)
    top_3 = candidates[:3]
    top_warning = (
        selected_candidate["personalForecast"]["deadlineWarning"]
        if selected_candidate
        else (top_3[0]["personalForecast"]["deadlineWarning"] if top_3 else None)
    )

    return {
        "aiMode": ai_mode,
        "detectedCategory": detected_category,
        "categoryConfidence": confidence,
        "recommendations": top_3,
        "selectedCandidate": selected_candidate,
        "deadlineWarning": top_warning,
    }
