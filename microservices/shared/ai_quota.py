"""Fail-closed daily request guard shared by the AI calling services."""

from datetime import datetime, time, timedelta, timezone


async def reserve_cloudflare_request(redis_url: str, daily_limit: int) -> int:
    """Atomically reserve one app-wide Cloudflare request until the next UTC day.

    Cloudflare's Free plan remains the billing boundary. This Redis guard is an
    additional request ceiling and deliberately fails closed if Redis is down.
    """
    from redis.asyncio import from_url

    limit = max(1, int(daily_limit))
    now = datetime.now(timezone.utc)
    reset = datetime.combine(now.date() + timedelta(days=1), time.min, timezone.utc)
    key = f"trainersync:ai-quota:cloudflare:{now:%Y-%m-%d}"
    script = """
    local current = tonumber(redis.call('GET', KEYS[1]) or '0')
    local limit = tonumber(ARGV[1])
    if current >= limit then return 0 end
    local value = redis.call('INCR', KEYS[1])
    if value == 1 then redis.call('EXPIREAT', KEYS[1], tonumber(ARGV[2])) end
    return value
    """
    client = from_url(redis_url, decode_responses=True, socket_connect_timeout=3,
                      socket_timeout=3, retry_on_timeout=False)
    try:
        count = int(await client.eval(script, 1, key, limit, int(reset.timestamp())))
    finally:
        await client.aclose()
    if count == 0:
        raise RuntimeError(
            f"Cloudflare daily application limit reached ({limit} requests); retry after 00:00 UTC."
        )
    return count
