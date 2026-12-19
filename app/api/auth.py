from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.rate_limits import limit_login, limit_register
from app.database import get_session
from app.models import User
from app.schemas import RegisterRequest, TokenResponse, UserResponse
from app.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])

# Reads the "Authorization: Bearer <token>" header and answers 401 if it is
# missing. tokenUrl tells the Authorize button in /docs where to log in.
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


async def get_current_user(
    token: str = Depends(oauth2_scheme), session: AsyncSession = Depends(get_session)
) -> User:
    user = await auth_service.get_user_from_token(session, token)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=201,
    dependencies=[Depends(limit_register)],
)
async def register(
    request: RegisterRequest, session: AsyncSession = Depends(get_session)
) -> User:
    try:
        return await auth_service.register_user(session, request.email, request.password)
    except auth_service.EmailTakenError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(limit_login)])
async def login(
    form: OAuth2PasswordRequestForm = Depends(), session: AsyncSession = Depends(get_session)
) -> dict:
    # The form calls the email "username", because OAuth2 requires that name.
    user = await auth_service.authenticate_user(session, form.username, form.password)
    if user is None:
        # One message for both cases, so nobody can learn which emails exist.
        raise HTTPException(
            status_code=401,
            detail="Wrong email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return {"access_token": auth_service.create_access_token(user.id), "token_type": "bearer"}


@router.get("/me", response_model=UserResponse)
async def read_current_user(user: User = Depends(get_current_user)) -> User:
    return user
