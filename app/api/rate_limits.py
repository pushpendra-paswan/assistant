from fastapi import HTTPException, Request

from app.services import rate_limit_service

# The limits by user are in chat.py and documents.py, next to their routes. They
# need get_current_user from auth.py, and auth.py imports this file, so they
# cannot live here without the two files importing each other.


async def check_limits(name: str, subject: str, limits: list[tuple[int, int]]) -> None:
    """Count the request against each limit in order, and answer 429 at the first one that is over."""
    for limit, window_seconds in limits:
        key = f"rate:{name}:{subject}:{window_seconds}"
        retry_after = await rate_limit_service.hit(key, limit, window_seconds)
        if retry_after is not None:
            raise HTTPException(
                status_code=429,
                detail=f"Too many requests. Try again in {retry_after} seconds.",
                headers={"Retry-After": str(retry_after)},
            )


# Login and register have no user yet, so they count per client IP address. The
# X-Forwarded-For header is not read: there is no trusted proxy, so anyone
# could write any address in it.
async def limit_login(request: Request) -> None:
    await check_limits("login", request.client.host, [rate_limit_service.LOGIN_PER_MINUTE])


async def limit_register(request: Request) -> None:
    await check_limits("register", request.client.host, [rate_limit_service.REGISTER_PER_HOUR])
