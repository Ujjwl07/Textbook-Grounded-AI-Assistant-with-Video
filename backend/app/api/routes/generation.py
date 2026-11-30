import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, WebSocket, WebSocketDisconnect

from app.core.runtime_keys import KEY_GROUPS, MissingProviderKey, require_runtime_values
from app.core.config import get_settings
from app.llm.llm_router import is_task_configured
from app.models.schemas import GenerateRequest, GenerateResponse
from app.services.auth_service import get_current_user, get_user_from_token
from app.services.database import database
from app.services.job_queue import job_queue
from app.services.websocket_manager import websocket_manager

router = APIRouter(tags=["generation"])
logger = logging.getLogger(__name__)


@router.post("/generate", response_model=GenerateResponse)
async def generate_video(
    request: GenerateRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
) -> GenerateResponse:
    require_runtime_values("QDRANT_API_KEY")
    if not is_task_configured("video_script"):
        raise MissingProviderKey("No AI API key for video scripts is configured in MongoDB.")
    settings = get_settings()
    if settings.video_storage == "cloudinary":
        require_runtime_values(*KEY_GROUPS["cloudinary"])
    if settings.vmake_enabled:
        require_runtime_values("VMAKE_API_KEY")
    if request.voice_language != "en-IN" or (request.caption_language or request.voice_language) != "en-IN":
        require_runtime_values("SARVAM_API_KEY")
    job = await job_queue.create_job(request, user_id=current_user["id"])
    background_tasks.add_task(job_queue.run_generation, job.job_id)
    logger.info(
        "Generation request accepted: job %s, topic %r, subject %s, class %s",
        job.job_id, request.topic, request.subject or "auto", request.class_level or "auto",
    )
    return GenerateResponse(
        job_id=job.job_id,
        status=job.status,
        message="Generation job queued",
    )


@router.get("/status/{job_id}")
async def get_generation_status(job_id: str, current_user: dict = Depends(get_current_user)) -> dict:
    job = job_queue.get_job(job_id)
    if job:
        if job.user_id != current_user["id"]:
            raise HTTPException(status_code=403, detail="Cannot access another user's job")
        return job.model_dump(mode="json")

    record = await database.get_video_record(job_id)
    if not record:
        raise HTTPException(status_code=404, detail="Job not found")
    if record.get("user_id") != current_user["id"]:
        raise HTTPException(status_code=403, detail="Cannot access another user's job")
    return record


@router.websocket("/ws/{job_id}")
async def generation_websocket(websocket: WebSocket, job_id: str) -> None:
    token = websocket.query_params.get("token")
    if not token:
        logger.warning("WebSocket for job %s rejected: no token", job_id)
        await websocket.close(code=1008)
        return
    try:
        current_user = await get_user_from_token(token)
    except HTTPException:
        logger.warning("WebSocket for job %s rejected: invalid token", job_id)
        await websocket.close(code=1008)
        return

    job = job_queue.get_job(job_id)
    record = None if job else await database.get_video_record(job_id)
    owner_id = job.user_id if job else record.get("user_id") if record else None
    if owner_id != current_user["id"]:
        logger.warning("WebSocket for job %s rejected: not found or not the owner", job_id)
        await websocket.close(code=1008)
        return

    await websocket_manager.connect(job_id, websocket)
    try:
        if job:
            await websocket.send_json(job.model_dump(mode="json"))
        elif record:
            await websocket.send_json(record)
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        websocket_manager.disconnect(job_id, websocket)
