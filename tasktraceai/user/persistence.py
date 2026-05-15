"""Load and save UserProfile to disk."""

from __future__ import annotations

import json
from pathlib import Path

from ..paths import resolve_data_path
from .profile import UserProfile


def _profile_path(user_id: str = "default") -> Path:
    path = resolve_data_path(f"user_profile_{user_id}.json", is_dir=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def load_user_profile(user_id: str = "default") -> UserProfile:
    """Load user profile from disk, or create a fresh one."""
    path = _profile_path(user_id)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return UserProfile.from_dict(data)
        except (json.JSONDecodeError, TypeError):
            pass
    return UserProfile(user_id=user_id)


def save_user_profile(profile: UserProfile) -> None:
    """Save user profile to disk."""
    path = _profile_path(profile.user_id)
    path.write_text(
        json.dumps(profile.to_dict(), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
