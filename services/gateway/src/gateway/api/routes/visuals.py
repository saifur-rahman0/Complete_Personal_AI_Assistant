from typing import Dict, List

from contracts.visuals import Visual
from fastapi import APIRouter, HTTPException, Query, status

from gateway.visual_store import visual_store

router = APIRouter(prefix="/api/v1/visuals", tags=["visuals"])


@router.get("", response_model=List[Visual], summary="Diagrams the assistant drew, newest first")
def list_visuals(limit: int = Query(default=20, ge=1, le=50)) -> List[Visual]:
    return visual_store.list_newest(limit=limit)


@router.delete("/{visual_id}", summary="Delete one diagram")
def delete_visual(visual_id: str) -> Dict[str, str]:
    if not visual_store.delete(visual_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Visual '{visual_id}' not found")
    return {"deleted": visual_id}
