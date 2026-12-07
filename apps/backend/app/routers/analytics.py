from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import (
    ProjectAccessContext,
    get_project_access,
    require_analytics_access,
)
from app.models import User
from app.schemas import RecommendAssigneeRequest
from app.services.ai_analytics import (
    get_project_analytics_overview,
    recommend_task_assignee,
)

router = APIRouter(prefix="/projects/{project_id}/analytics", tags=["AI Analytics"])


@router.get("/overview")
def analytics_overview(
    ctx: ProjectAccessContext = Depends(get_project_access),
    _: User = Depends(require_analytics_access),
    db: Session = Depends(get_db),
) -> dict:
    # Сводная ИИ-аналитика по проекту: рейтинг, категории, окна выдачи и узкие места
    return get_project_analytics_overview(db, ctx.project.id)


@router.post("/recommend-assignee")
def analytics_recommend_assignee(
    payload: RecommendAssigneeRequest,
    ctx: ProjectAccessContext = Depends(get_project_access),
    _: User = Depends(require_analytics_access),
    db: Session = Depends(get_db),
) -> dict:
    # Подбор топ-3 исполнителей и персональный прогноз сроков для черновика задачи
    return recommend_task_assignee(db, ctx.project.id, payload)
