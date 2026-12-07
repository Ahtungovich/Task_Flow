"""Идемпотентный скрипт наполнения БД демо-данными для модуля ИИ-аналитики.

Запуск из папки apps/backend:
    python -m scripts.seed_analytics_demo
    python -m scripts.seed_analytics_demo --reset
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

# Добавляем корень apps/backend в sys.path для запуска напрямую
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.database import SessionLocal
from app.models import (
    AccountType,
    ActivityLog,
    Label,
    Project,
    ProjectMembership,
    ProjectRole,
    ProjectStatus,
    Task,
    TaskLabel,
    TaskPriority,
    TaskStatus,
    User,
)
from app.security import hash_password

DEMO_PROJECT_NAME = "ИИ-платформа TaskFlow (Демо-аналитика)"
DEMO_TEACHER_EMAIL = "teacher.analytics@taskflow.local"

DEMO_STUDENTS = [
    ("alexey.sokolov@taskflow.local", "alexey_sokolov", "Алексей Соколов"),
    ("maria.ivanova@taskflow.local", "maria_ivanova", "Мария Иванова"),
    ("dmitry.petrov@taskflow.local", "dmitry_petrov", "Дмитрий Петров"),
    ("elena.smirnova@taskflow.local", "elena_smirnova", "Елена Смирнова"),
    ("ivan.kozlov@taskflow.local", "ivan_kozlov", "Иван Козлов"),
]

DEMO_LABELS = [
    ("Backend", "#2563eb"),
    ("Frontend", "#7c3aed"),
    ("UI/UX", "#db2777"),
    ("Баги и тестирование", "#dc2626"),
    ("Отчёты и документация", "#059669"),
    ("Срочно", "#ea580c"),
]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _get_or_create_user(
    db, email: str, username: str, full_name: str, account_type: AccountType, verified: bool = False
) -> User:
    user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user:
        return user
    user = User(
        email=email,
        username=username,
        password_hash=hash_password("DemoPass123!"),
        full_name=full_name,
        account_type=account_type,
        is_teacher_verified=verified,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    return user


def seed_demo(reset: bool = False) -> None:
    db = SessionLocal()
    try:
        existing = db.execute(
            select(Project).where(Project.name == DEMO_PROJECT_NAME)
        ).scalar_one_or_none()

        if existing and not reset:
            print(f"Демо-проект «{DEMO_PROJECT_NAME}» уже существует. Используйте --reset для пересоздания.")
            return

        if existing and reset:
            db.delete(existing)
            db.commit()
            print(f"Удалён существующий демо-проект «{DEMO_PROJECT_NAME}».")

        now = _utc_now()
        teacher = _get_or_create_user(
            db,
            DEMO_TEACHER_EMAIL,
            "teacher_analytics",
            "Преподаватель Аналитики",
            AccountType.TEACHER,
            verified=True,
        )
        students = [
            _get_or_create_user(db, email, uname, fname, AccountType.STUDENT)
            for email, uname, fname in DEMO_STUDENTS
        ]

        project = Project(
            name=DEMO_PROJECT_NAME,
            description="Учебный проект с историей задач для демонстрации ИИ-аналитики и подбора исполнителей.",
            creator_id=teacher.id,
            leader_id=teacher.id,
            start_date=now - timedelta(days=30),
            end_date=now + timedelta(days=30),
            status=ProjectStatus.ACTIVE,
        )
        db.add(project)
        db.flush()

        db.add(ProjectMembership(project_id=project.id, user_id=teacher.id, role=ProjectRole.LEADER))
        for st in students:
            db.add(ProjectMembership(project_id=project.id, user_id=st.id, role=ProjectRole.MEMBER))

        labels_map: dict[str, Label] = {}
        for lname, lcolor in DEMO_LABELS:
            lbl = Label(project_id=project.id, name=lname, color=lcolor)
            db.add(lbl)
            labels_map[lname] = lbl
        db.flush()

        # 35 задач: (title, desc, student_idx, label_name, status, priority, created_days_ago, deadline_offset_days, done_hours_after_create)
        # student_idx: 0=Алексей(Backend), 1=Мария(Frontend/UI), 2=Дмитрий(QA), 3=Елена(Docs), 4=Иван(проблемный)
        tasks_spec = [
            # Алексей (Backend) — 7 задач, быстрый и без просрочек
            ("Спроектировать REST API авторизации", "FastAPI эндпоинты входа и сессий", 0, "Backend", TaskStatus.DONE, TaskPriority.HIGH, 24, 5, 18),
            ("Настроить PostgreSQL и миграции", "Схема БД и индексы SQLAlchemy", 0, "Backend", TaskStatus.DONE, TaskPriority.CRITICAL, 22, 4, 20),
            ("Реализовать сервис уведомлений", "Фоновая проверка дедлайнов", 0, "Backend", TaskStatus.DONE, TaskPriority.MEDIUM, 18, 4, 14),
            ("Оптимизировать SQL-запросы задач", "Убрать N+1 в роутере tasks", 0, "Backend", TaskStatus.DONE, TaskPriority.HIGH, 14, 3, 12),
            ("Интеграция с LLM через httpx", "Клиент OpenAI API с таймаутом", 0, "Backend", TaskStatus.DONE, TaskPriority.HIGH, 10, 4, 16),
            ("Кэширование аналитики проекта", "Добавить слой кэша в сервис", 0, "Backend", TaskStatus.IN_PROGRESS, TaskPriority.MEDIUM, 3, 5, None),
            ("Экспорт отчёта в JSON/CSV", "Эндпоинт выгрузки метрик", 0, "Backend", TaskStatus.NEW, TaskPriority.LOW, 1, 7, None),

            # Мария (Frontend & UI/UX) — 7 задач, сильная, но 3 активных
            ("Сверстать канбан-доску проекта", "React + Tailwind колонки и карточки", 1, "Frontend", TaskStatus.DONE, TaskPriority.HIGH, 23, 6, 26),
            ("Создать дизайн-систему в Figma", "Палитра, типографика, отступы", 1, "UI/UX", TaskStatus.DONE, TaskPriority.MEDIUM, 20, 5, 22),
            ("Модальное окно создания задачи", "Форма с валидацией и метками", 1, "Frontend", TaskStatus.DONE, TaskPriority.MEDIUM, 15, 4, 19),
            ("Адаптивная вёрстка профиля", "Мобильная версия личного кабинета", 1, "UI/UX", TaskStatus.DONE, TaskPriority.LOW, 11, 4, 15),
            ("Страница ИИ-аналитики дашборд", "Графики рейтинга и узких мест", 1, "Frontend", TaskStatus.IN_PROGRESS, TaskPriority.HIGH, 4, 4, None),
            ("Улучшить UX подбора исполнителя", "Подсветка рисков дедлайна в UI", 1, "UI/UX", TaskStatus.IN_REVIEW, TaskPriority.MEDIUM, 5, 3, None),
            ("Тёмная тема интерфейса", "Переключатель темы в шапке", 1, "UI/UX", TaskStatus.NEW, TaskPriority.LOW, 2, 8, None),

            # Дмитрий (Баги и тестирование) — 7 задач, стабильный QA
            ("Написать pytest для авторизации", "Тесты регистрации и cookie", 2, "Баги и тестирование", TaskStatus.DONE, TaskPriority.HIGH, 21, 5, 24),
            ("Починить баг дублирования меток", "Исправить ошибку уникальности", 2, "Баги и тестирование", TaskStatus.DONE, TaskPriority.CRITICAL, 17, 3, 10),
            ("Тестирование ролевой модели", "Проверка прав TEACHER/STUDENT", 2, "Баги и тестирование", TaskStatus.DONE, TaskPriority.HIGH, 13, 4, 20),
            ("Исправить падение при пустом файле", "Валидация UploadFile на бэкенде", 2, "Баги и тестирование", TaskStatus.DONE, TaskPriority.MEDIUM, 9, 3, 14),
            ("Регрессионный тест канбана", "Проверка drag-and-drop статусов", 2, "Баги и тестирование", TaskStatus.IN_PROGRESS, TaskPriority.MEDIUM, 3, 4, None),
            ("Отладка уведомлений о дедлайнах", "Проверить дедупликацию", 2, "Баги и тестирование", TaskStatus.IN_REVIEW, TaskPriority.HIGH, 4, 2, None),
            ("Нагрузочное тестирование API", "Замер времени ответа /overview", 2, "Баги и тестирование", TaskStatus.NEW, TaskPriority.LOW, 1, 9, None),

            # Елена (Отчёты и документация) — 7 задач, пунктуальная
            ("Подготовить ТЗ учебного проекта", "Спецификация ролей и модулей", 3, "Отчёты и документация", TaskStatus.DONE, TaskPriority.HIGH, 26, 5, 28),
            ("Описать схему базы данных", "ER-диаграмма и описание таблиц", 3, "Отчёты и документация", TaskStatus.DONE, TaskPriority.MEDIUM, 19, 4, 20),
            ("Написать README по запуску", "Инструкция установки и .env", 3, "Отчёты и документация", TaskStatus.DONE, TaskPriority.MEDIUM, 14, 4, 16),
            ("Подготовить слайды к защите", "Презентация архитектуры TaskFlow", 3, "Отчёты и документация", TaskStatus.DONE, TaskPriority.HIGH, 8, 5, 22),
            ("Руководство пользователя", "Скриншоты и сценарии работы", 3, "Отчёты и документация", TaskStatus.IN_PROGRESS, TaskPriority.MEDIUM, 3, 6, None),
            ("Отчёт по тестированию API", "Сводка покрытых эндпоинтов", 3, "Отчёты и документация", TaskStatus.DONE, TaskPriority.LOW, 6, 4, 12),
            ("Пояснительная записка (черновик)", "Раздел по ИИ-аналитике", 3, "Отчёты и документация", TaskStatus.NEW, TaskPriority.MEDIUM, 1, 10, None),

            # Иван (отстающий/перегруженный) — 7 задач: просрочки, BLOCKED, опоздания
            ("Настроить Docker Compose", "Контейнеры backend и postgres", 4, "Backend", TaskStatus.DONE, TaskPriority.MEDIUM, 25, 3, 120),
            ("Сверстать форму обратной связи", "Простая форма с отправкой", 4, "Frontend", TaskStatus.DONE, TaskPriority.LOW, 20, 2, 96),
            ("Исправить баг с датами в Safari", "Проблема парсинга ISO-строк", 4, "Баги и тестирование", TaskStatus.BLOCKED, TaskPriority.HIGH, 14, -3, None),
            ("Добавить фильтрацию по меткам", "Фильтр на доске задач", 4, "Frontend", TaskStatus.IN_PROGRESS, TaskPriority.HIGH, 12, -2, None),
            ("Синхронизация ролей проекта", "Проверка прав OBSERVER", 4, "Backend", TaskStatus.BLOCKED, TaskPriority.MEDIUM, 10, -1, None),
            ("Обновить иконки в меню", "Заменить старые SVG", 4, "UI/UX", TaskStatus.IN_PROGRESS, TaskPriority.LOW, 7, 1, None),
            ("Подготовить стенд для демо", "Проверить тестовые аккаунты", 4, "Прочее", TaskStatus.POSTPONED, TaskPriority.MEDIUM, 5, 2, None),
        ]

        for idx, (title, desc, st_idx, lbl_name, status, prio, c_days, dl_days, done_h) in enumerate(tasks_spec):
            created_at = now - timedelta(days=c_days)
            # Задаём утреннее время выдачи для успешных задач
            if st_idx in (0, 2, 3):
                created_at = created_at.replace(hour=10, minute=15)
            deadline = created_at + timedelta(days=dl_days) if dl_days is not None else None
            completed_at = (
                created_at + timedelta(hours=done_h) if status == TaskStatus.DONE and done_h else None
            )

            task = Task(
                project_id=project.id,
                author_id=teacher.id,
                assignee_id=students[st_idx].id,
                title=title,
                description=desc,
                status=status,
                priority=prio,
                position=idx,
                start_date=created_at,
                deadline=deadline,
                created_at=created_at,
                updated_at=completed_at or (created_at + timedelta(days=1)),
            )
            db.add(task)
            db.flush()

            if lbl_name in labels_map:
                db.add(TaskLabel(task_id=task.id, label_id=labels_map[lbl_name].id))

            db.add(
                ActivityLog(
                    project_id=project.id,
                    actor_id=teacher.id,
                    task_id=task.id,
                    entity_type="TASK",
                    action="CREATED",
                    summary=f"Создал задачу «{title}»",
                    created_at=created_at,
                )
            )
            if completed_at:
                db.add(
                    ActivityLog(
                        project_id=project.id,
                        actor_id=students[st_idx].id,
                        task_id=task.id,
                        entity_type="TASK",
                        action="STATUS_CHANGED",
                        summary=f"Переместил задачу «{title}»",
                        details="На проверке → Готово",
                        created_at=completed_at,
                    )
                )

        db.commit()
        print(f"Успешно создан демо-проект «{DEMO_PROJECT_NAME}» с 5 студентами и {len(tasks_spec)} задачами.")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed demo data for AI analytics.")
    parser.add_argument("--reset", action="store_true", help="Удалить и пересоздать демо-проект")
    args = parser.parse_args()
    seed_demo(reset=args.reset)
