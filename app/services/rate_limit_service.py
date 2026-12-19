import logging

from redis import RedisError
from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

from app.config import settings

logger = logging.getLogger(__name__)

# Redis runs next to the app and answers in about a millisecond, so after 1 s it
# is down or stuck. The request then goes on without a limit instead of waiting.
REDIS_TIMEOUT_SECONDS = 1

# Each limit is (most requests, window in seconds).
# Chat and approval call the model, which costs money. Ten a minute is fast for
# a person typing, and 200 a day caps the cost of one account.
CHAT_PER_MINUTE = (10, 60)
CHAT_PER_DAY = (200, 24 * 60 * 60)
# An upload embeds the whole PDF, so it is the most expensive request.
UPLOAD_PER_HOUR = (10, 60 * 60)
# Enough for a person who mistypes a few times, far too few to guess passwords.
LOGIN_PER_MINUTE = (10, 60)
# A person registers once. This stops one address from creating many accounts.
REGISTER_PER_HOUR = (5, 60 * 60)

# One client for the whole app. It keeps a pool of connections and opens them
# only when needed, so the app starts even if Redis is down.
client = Redis.from_url(
    settings.redis_url,
    socket_timeout=REDIS_TIMEOUT_SECONDS,
    socket_connect_timeout=REDIS_TIMEOUT_SECONDS,
    # No retries. A retried INCR could count one request twice. Set on purpose:
    # Redis() itself retries 10 times by default, from_url only happens not to.
    retry=Retry(NoBackoff(), 0),
)


async def hit(key: str, limit: int, window_seconds: int) -> int | None:
    """Count one request. Return None if it is allowed, or the seconds until the window ends."""
    try:
        # MULTI ... EXEC: the three commands run together, with no other
        # request's commands in between.
        async with client.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            # nx: only the first request of a window sets the time. Later
            # requests must not push the end of the window further away.
            pipe.expire(key, window_seconds, nx=True)
            pipe.ttl(key)
            count, _, seconds_left = await pipe.execute()
    except RedisError as error:
        # Better to allow requests without a limit than to stop the whole app.
        logger.warning("Rate limit not checked for %s, Redis failed: %s", key, error)
        return None
    if count <= limit:
        return None
    # TTL is rounded, so it can be 0 in the last moment of a window.
    return max(seconds_left, 1)
