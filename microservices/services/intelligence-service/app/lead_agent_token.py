"""The token the PC search agent sends in X-Lead-Agent-Token.

No separate secret is configured. The token is derived from INTERNAL_SERVICE_TOKEN, which the
deploy already writes into .env:

    hmac_sha256(key=INTERNAL_SERVICE_TOKEN, msg=b"trainersync-lead-agent-v1").hexdigest()

Print it on the server with:

    docker exec ts-intelligence-service python -m app.lead_agent_token

The token is never logged. When INTERNAL_SERVICE_TOKEN is empty the agent endpoints are disabled (503).
"""
import hashlib
import hmac
import os
import sys

SECRET_ENV = 'INTERNAL_SERVICE_TOKEN'
MESSAGE = b'trainersync-lead-agent-v1'


def agent_token() -> str:
    """The expected agent token, or '' when no server secret is configured."""
    secret = os.environ.get(SECRET_ENV) or ''
    if not secret.strip():
        return ''
    return hmac.new(secret.encode('utf-8'), MESSAGE, hashlib.sha256).hexdigest()


def token_matches(supplied) -> bool:
    expected = agent_token()
    if not expected or not supplied:
        return False
    return hmac.compare_digest(str(supplied).strip().encode('utf-8'), expected.encode('utf-8'))


def main() -> int:
    token = agent_token()
    if not token:
        print(f'{SECRET_ENV} is not set in this container; the PC agent endpoints are disabled.', file=sys.stderr)
        return 1
    print(token)
    return 0


if __name__ == '__main__':
    sys.exit(main())
