"""How many AI calls a shop may cause per day. The platform pays for them."""

from config.platform import env
from database import db

_LIMITS = {"replies": ("AI_REPLIES_PER_DAY", "300"), "tasks": ("AI_TASKS_PER_DAY", "300")}


async def spend(kind: str) -> bool:
    """False when today's limit is reached. replies: messages. tasks: captions and product checks."""
    return bool(await db.fetchval(f"""
        INSERT INTO ai_usage (workspace_id, day, {kind}) VALUES (:ws, CURRENT_DATE, 1)
        ON CONFLICT (workspace_id, day) DO UPDATE SET {kind} = ai_usage.{kind} + 1 WHERE ai_usage.{kind} < $1
        RETURNING {kind}
    """, int(env(*_LIMITS[kind]))))
