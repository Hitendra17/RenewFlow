from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth_routes import get_current_user, require_roles
from app.db.session import get_session
from app.models import User
from app.schemas.analytics import RecommendationReviewRequest, RecommendationScoreRequest
from app.services.analytics import (
    agent_priorities,
    list_recommendations,
    portfolio_analytics,
    review_recommendation,
    score_policy,
)

router = APIRouter(
    prefix="/api/v1/admin/analytics",
    tags=["advanced analytics"],
    dependencies=[Depends(require_roles("ADMIN", "AGENT"))],
)
SessionDep = Annotated[AsyncSession, Depends(get_session)]
UserDep = Annotated[User | None, Depends(get_current_user)]


@router.get("/portfolio")
async def get_portfolio_analytics(session: SessionDep):
    return await portfolio_analytics(session)


@router.get("/agent-priorities")
async def get_agent_priorities(session: SessionDep, limit: int = Query(default=100, ge=1, le=500)):
    return await agent_priorities(session, limit)


@router.get("/recommendations")
async def get_recommendations(
    session: SessionDep,
    review_status: Literal["PENDING_REVIEW", "APPROVED", "REJECTED", "MODIFIED"] | None = None,
    limit: int = Query(default=100, ge=1, le=500),
):
    return await list_recommendations(session, review_status, limit)


@router.post("/recommendations/score", status_code=201)
async def create_recommendation(
    payload: RecommendationScoreRequest,
    session: SessionDep,
    user: UserDep,
):
    return await score_policy(
        session, payload.policy_id, payload.renewal_id, user.user_id if user else None
    )


@router.post("/recommendations/{recommendation_id}/review")
async def review_recommendation_record(
    recommendation_id: str,
    payload: RecommendationReviewRequest,
    session: SessionDep,
    user: UserDep,
):
    return await review_recommendation(
        session,
        recommendation_id,
        payload.decision,
        user.user_id if user else None,
        payload.note,
        payload.modified_premium,
    )
