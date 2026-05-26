import json
import logging

from auth import get_current_user
from config import settings
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from models.schemas import PostCollectionSummary, SavedPostCollection
from redis import Redis

logger = logging.getLogger(__name__)
router = APIRouter()
_redis = Redis.from_url(settings.redis_url)

_TYPE_EMOJIS = {
    "meaningful": "🧵",
    "trigger": "🔥",
    "bite": "💥",
}

_PLATFORM_LABELS = {
    "threads": "Threads",
    "x": "X / Twitter",
}


def _decode(value: bytes | str | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return value


@router.get(
    "",
    response_model=list[PostCollectionSummary],
    summary="Получить коллекции постов",
    description="Возвращает сохранённые коллекции сгенерированных постов текущего пользователя.",
)
def list_posts(
    search: str | None = None,
    platform: str | None = None,
    limit: int = 20,
    offset: int = 0,
    username: str = Depends(get_current_user),
):
    key = f"posts:{username}"
    raw = _redis.hgetall(key)
    if not raw:
        return []

    collections = []
    for collection_id, value in raw.items():
        collection_id = _decode(collection_id)
        value = _decode(value)
        if not value:
            continue
        try:
            data = json.loads(value)
            collections.append(data)
        except json.JSONDecodeError:
            logger.warning(f"Невалидный JSON в posts хеше для {username}, поле {collection_id}")
            continue

    if search:
        search_lower = search.lower()
        collections = [c for c in collections if search_lower in c.get("video_title", "").lower()]

    if platform:
        collections = [c for c in collections if any(post.get("platform") == platform for post in c.get("posts", []))]

    limit = min(limit, settings.posts_max_limit)
    collections = collections[offset : offset + limit]

    result = []
    for c in collections:
        posts = c.get("posts", [])
        platforms = list({post.get("platform") for post in posts if post.get("platform")})
        result.append(
            PostCollectionSummary(
                id=c["id"],
                video_title=c.get("video_title", ""),
                created_at=c.get("created_at", ""),
                post_count=len(posts),
                platforms=platforms,
            )
        )

    return result


@router.get(
    "/{collection_id}",
    response_model=SavedPostCollection,
    summary="Получить коллекцию постов",
    description="Возвращает одну сохранённую коллекцию постов, принадлежащую текущему пользователю.",
)
def get_post_collection(collection_id: str, username: str = Depends(get_current_user)):
    key = f"posts:{username}"
    raw = _redis.hget(key, collection_id)
    if not raw:
        raise HTTPException(status_code=404, detail="Коллекция не найдена")

    value = _decode(raw)
    if not value:
        raise HTTPException(status_code=500, detail="Ошибка чтения коллекции")

    try:
        data = json.loads(value)
        return SavedPostCollection(**data)
    except (json.JSONDecodeError, ValueError) as e:
        logger.error(f"Ошибка парсинга коллекции {collection_id}: {e}")
        raise HTTPException(status_code=500, detail="Ошибка чтения коллекции") from None


@router.delete(
    "/{collection_id}",
    summary="Удалить коллекцию постов",
    description="Удаляет выбранную сохранённую коллекцию постов текущего пользователя.",
)
def delete_post_collection(collection_id: str, username: str = Depends(get_current_user)):
    key = f"posts:{username}"
    raw = _redis.hget(key, collection_id)
    if not raw:
        raise HTTPException(status_code=404, detail="Коллекция не найдена")

    _redis.hdel(key, collection_id)
    if _redis.hlen(key) == 0:
        _redis.delete(key)

    return {"ok": True}


@router.get(
    "/{collection_id}/download",
    summary="Скачать коллекцию постов",
    description="Скачивает сохранённую коллекцию постов в виде текстового файла.",
)
def download_post_collection(
    collection_id: str,
    username: str = Depends(get_current_user),
):
    key = f"posts:{username}"
    raw = _redis.hget(key, collection_id)
    if not raw:
        raise HTTPException(status_code=404, detail="Коллекция не найдена")

    value = _decode(raw)
    if not value:
        raise HTTPException(status_code=500, detail="Ошибка чтения коллекции")

    try:
        data = json.loads(value)
    except json.JSONDecodeError:
        raise HTTPException(status_code=500, detail="Ошибка чтения коллекции") from None

    posts = data.get("posts", [])
    if not posts:
        raise HTTPException(status_code=404, detail="Посты не найдены")

    video_title = data.get("video_title", "Untitled")
    lines = []
    lines.append(f"📹 {video_title}")
    lines.append("=" * 40)
    lines.append("")

    for i, post in enumerate(posts, 1):
        post_type = post.get("type", "")
        platform = post.get("platform", "")
        hook = post.get("hook")
        body = post.get("body")
        content = post.get("content", "")

        emoji = _TYPE_EMOJIS.get(post_type, "📝")
        platform_label = _PLATFORM_LABELS.get(platform, platform)

        lines.append(f"{emoji} Пост #{i} — {platform_label}")
        lines.append("-" * 30)

        if hook:
            lines.append("🔥 HOOK:")
            lines.append(hook)
            lines.append("")

        if body:
            lines.append("📝 BODY:")
            lines.append(body)
            lines.append("")

        if not hook and not body and content:
            lines.append(content)
            lines.append("")

        lines.append("")

    text = "\n".join(lines)
    safe_title = "".join(c for c in video_title if c.isalnum() or c in " _-").strip()[:50] or "posts"

    return PlainTextResponse(
        text,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_title}.txt"'},
    )
