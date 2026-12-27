"""Compatibility import for existing core API unit tests and tooling.

The live HTTP router is mounted by agent-control-service, not core-api.
"""
import sys

from shared import agent_runtime as runtime

worker_only_paths = {"/run", "/agents/{agent_role}/run"}
runtime.router.routes = [route for route in runtime.router.routes if route.path not in worker_only_paths]
sys.modules[__name__] = runtime
