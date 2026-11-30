import asyncio
from pathlib import Path
from typing import Optional

from app.core.config import get_settings
from app.core.runtime_keys import KEY_GROUPS, require_runtime_values


class VideoStorage:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.settings.video_output_dir.mkdir(parents=True, exist_ok=True)

    async def upload_video(self, local_path: str, public_id: Optional[str] = None) -> str:
        path = Path(local_path)
        if self.settings.video_storage == "cloudinary":
            cloud_name, api_key, api_secret = require_runtime_values(*KEY_GROUPS["cloudinary"])
            import cloudinary.uploader

            result = await asyncio.to_thread(
                cloudinary.uploader.upload_large,
                str(path),
                resource_type="video",
                public_id=public_id,
                folder=self.settings.cloudinary_folder,
                overwrite=True,
                cloud_name=cloud_name,
                api_key=api_key,
                api_secret=api_secret,
            )
            return result["secure_url"]
        return f"/api/video-file/{path.name}"


video_storage = VideoStorage()
