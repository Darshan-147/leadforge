"""Private S3 CSV export endpoint."""

from fastapi import APIRouter, Depends, Query

from core.rate_limiter import user_rate_limit
from core.security import AuthenticatedUser, get_user_db, require_user
from services.export_service import export_leads_csv_to_s3


router = APIRouter(tags=["exports"])


@router.get(
    "/api/exports/leads",
    dependencies=[Depends(user_rate_limit("export", 3, 60))],
)
def export_leads_to_s3(
    search: str = Query(default="", max_length=150),
    status: str = Query(
        default="all",
        pattern="^(all|new|reviewed|qualified|disqualified)$",
    ),
    min_score: int = Query(default=0, ge=0, le=100),
    user: AuthenticatedUser = Depends(require_user),
) -> dict:
    """Build a private user-scoped CSV export and return a temporary URL."""
    return export_leads_csv_to_s3(
        get_user_db(user),
        user.id,
        search=search,
        status=status,
        min_score=min_score,
    )
