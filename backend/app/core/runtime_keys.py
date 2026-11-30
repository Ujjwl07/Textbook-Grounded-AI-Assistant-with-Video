"""Process-local view of encrypted provider overrides loaded from MongoDB."""

# A group is replaced as a unit so Cloudinary never sees a partial credential set.
KEY_GROUPS = {
    "clerk": ("CLERK_SECRET_KEY",),
    "gemini": ("GEMINI_API_KEY",),
    "groq": ("GROQ_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "sarvam": ("SARVAM_API_KEY",),
    "qdrant": ("QDRANT_API_KEY",),
    "vmake": ("VMAKE_API_KEY",),
    "cloudinary": ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"),
    "gemini-pyq": ("GEMINI_PYQ_API_KEYS",),
}

_overrides: dict[str, str] = {}


def replace_overrides(values: dict[str, str]) -> None:
    global _overrides
    _overrides = values.copy()


def runtime_values(*names: str) -> tuple[str, ...]:
    """Resolve related keys from the same MongoDB snapshot."""
    overrides = _overrides
    return tuple(overrides.get(name, "") for name in names)


def runtime_value(name: str) -> str:
    return runtime_values(name)[0]


class MissingProviderKey(RuntimeError):
    """A configured feature needs a key that is absent from MongoDB."""


def require_runtime_values(*names: str) -> tuple[str, ...]:
    values = runtime_values(*names)
    missing = [name for name, value in zip(names, values) if not value.strip()]
    if missing:
        raise MissingProviderKey(f"Missing provider credentials in MongoDB: {', '.join(missing)}")
    return values
