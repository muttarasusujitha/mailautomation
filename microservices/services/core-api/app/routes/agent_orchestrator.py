"""Expose agent administration in Core API, leaving execution to workers."""
import sys

from shared import agent_runtime as runtime

worker_only_paths = {"/run", "/agents/{agent_role}/run"}
runtime.router.routes = [route for route in runtime.router.routes if route.path not in worker_only_paths]
# Keep the established module import path as an alias so existing callers and
# instrumentation patch the actual runtime functions used by the endpoints.
sys.modules[__name__] = runtime
