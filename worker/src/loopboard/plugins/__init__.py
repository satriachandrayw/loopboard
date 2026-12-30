"""The plugins of this build (docs/plugins.md): one line each. A plugin is off until the setting PLUGINS names it."""
from .base import MAX_BYTES, Plugin, enabled, scope
from .sandboxes import PLUGIN as SANDBOXES

PLUGINS: dict[str, Plugin] = {p.id: p for p in (
    SANDBOXES,
)}

__all__ = ["MAX_BYTES", "PLUGINS", "Plugin", "enabled", "scope"]
