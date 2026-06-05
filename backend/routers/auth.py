from auth import (
    create_access_token,
    create_user,
    get_current_user,
    get_user,
    verify_password,
)
from config import settings
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from utils.ratelimit import rate_limit

router = APIRouter()

_auth_rate_limit = rate_limit(settings.rate_limit_auth_per_minute, "auth")


class RegisterRequest(BaseModel):
    username: str = Field(max_length=settings.auth_username_max_length)
    password: str = Field(max_length=settings.auth_password_max_length)


@router.post(
    "/register",
    summary="Зарегистрировать пользователя",
    description="Создаёт пользователя и сохраняет bcrypt-хеш пароля в Redis.",
    dependencies=[Depends(_auth_rate_limit)],
)
async def register(req: RegisterRequest):
    if len(req.username) < 3 or len(req.password) < 6:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Логин от 3 символов, пароль от 6",
        )
    if get_user(req.username):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Пользователь уже существует",
        )
    create_user(req.username, req.password)
    return {"message": "ok"}


@router.post(
    "/login",
    summary="Войти в аккаунт",
    description="Проверяет логин и пароль, затем возвращает JWT access token для Bearer-авторизации.",
    dependencies=[Depends(_auth_rate_limit)],
)
async def login(form: OAuth2PasswordRequestForm = Depends()):
    if len(form.username) > settings.auth_username_max_length or len(form.password) > settings.auth_password_max_length:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Слишком длинный логин или пароль")
    user = get_user(form.username)
    if not user or not verify_password(form.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Неверный логин или пароль",
        )
    token = create_access_token(form.username)
    return {"access_token": token, "token_type": "bearer"}


@router.get(
    "/me",
    summary="Получить текущего пользователя",
    description="Возвращает имя пользователя и дату создания аккаунта по Bearer token. Без токена вернёт гостевого пользователя.",
)
async def me(username: str = Depends(get_current_user)):
    user = get_user(username)
    return {
        "username": username,
        "created_at": user.get("created_at") if user else None,
    }
