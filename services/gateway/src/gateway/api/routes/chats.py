from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, Request, status
from gateway.chat_store import chat_store

router = APIRouter(prefix="/api/v1/chats", tags=["chats"])


@router.get("", summary="Get synchronized cross-device chat messages from database")
def get_chat_history(
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    q: Optional[str] = Query(default=None, description="Optional case-insensitive text search filter"),
) -> List[Dict[str, Any]]:
    return chat_store.get_messages(limit=limit, offset=offset, query=q)


@router.get("/stats", summary="Get chat database backend and total message count")
def get_chat_stats() -> Dict[str, Any]:
    return {
        "backend": chat_store.backend_name,
        "total_messages": chat_store.count_messages(),
    }


@router.post("", summary="Record a synchronized chat message in database")
async def record_chat_message(request: Request) -> Dict[str, Any]:
    body = await request.json()
    role = body.get("role", "user")
    text = body.get("text", "")
    device = body.get("device", "unknown")
    return chat_store.add_message(role=role, text=text, device=device)


@router.delete("", summary="Clear chat history in database")
def clear_chat_history(keep_greeting: bool = Query(default=True)) -> Dict[str, Any]:
    cleared = chat_store.clear_messages(keep_greeting=keep_greeting)
    return {"cleared": cleared, "backend": chat_store.backend_name}


@router.delete("/{message_id}", summary="Delete a single chat message by ID")
def delete_chat_message(message_id: str) -> Dict[str, Any]:
    if not chat_store.delete_message(message_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Message '{message_id}' not found")
    return {"deleted": message_id}
