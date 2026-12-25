"""Tells whoever runs this nore.ge that something needs their hands."""

import logging

import activity
from tenancy import OWNER_WORKSPACE, use_workspace

log = logging.getLogger(__name__)


async def notify_platform_owner(message: str) -> None:
    log.error("Needs the platform owner: %s", message)
    with use_workspace(OWNER_WORKSPACE):
        await activity.record("platform", message, level="error")
