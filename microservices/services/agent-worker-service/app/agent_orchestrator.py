"""Worker entrypoint for the shared, role-scoped agent runtime."""
from shared import agent_runtime as runtime

router = runtime.router
globals().update({name: getattr(runtime, name) for name in dir(runtime) if not name.startswith("__")})
