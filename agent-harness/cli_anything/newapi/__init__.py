"""cli-anything-newapi — agent-operable CLI for the new-api backend.

A stateful command-line interface that wraps the new-api admin REST API,
letting AI agents (and humans) operate the gateway without the web dashboard.

Backend engine: the new-api ``/api/*`` HTTP API (an httpx client, not a
subprocess). See ``utils/newapi_backend.py``.
"""

__version__ = "1.0.0"
