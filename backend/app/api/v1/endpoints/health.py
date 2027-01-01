from datetime import datetime, timezone

from fastapi import APIRouter

from app.core.shared_storage import check_shared_storage

router = APIRouter()


@router.get("")
def health():
    """Report API liveness and the independent experimental-storage condition."""
    return {
        "status": "ok",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "shared_storage": check_shared_storage(),
    }
