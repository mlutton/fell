"""The environment a test hands to git: a placeholder core module, not product code."""

from collections.abc import Mapping


def git_environment(environ: Mapping[str, str], null_device: str) -> dict[str, str]:
    """The caller's environment with every GIT_ variable dropped and git's own config switched off."""
    env = {k: v for k, v in environ.items() if not k.startswith("GIT_")}
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_ATTR_NOSYSTEM"] = "1"
    env["GIT_CONFIG_GLOBAL"] = null_device
    return env
