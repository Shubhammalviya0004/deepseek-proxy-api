from fastapi import APIRouter, Depends, Request, Response

from app import schemas
from app.dependencies import Auth, auth_limit, bearer
from app.core.exceptions import invalid_key
from app.services import auth_service

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


@router.post(
    "/register",
    status_code=201,
    response_model=schemas.RegistrationResponse,
    dependencies=[Depends(auth_limit)],
    summary="Register an account",
    description="Register a pending account. Administrator approval is required before login can issue an API key.",
    responses={
        409: {"model": schemas.ErrorResponse},
        422: {"model": schemas.ErrorResponse},
        429: {"model": schemas.ErrorResponse},
    },
)
async def register(data: schemas.Register, request: Request):
    user = await auth_service.register(request.app, data)
    return {"message": "Your registration is successful. Please wait for administrator approval.", "user": user}


@router.post(
    "/login",
    response_model=schemas.KeyResponse,
    dependencies=[Depends(auth_limit)],
    summary="Log in and retrieve your proxy key",
    description="Return the current key, including an expired key, or issue the first key. Revoked keys cannot be restored by login.",
    responses={
        401: {"model": schemas.ErrorResponse},
        403: {"model": schemas.ErrorResponse},
        429: {"model": schemas.ErrorResponse},
    },
)
async def login(data: schemas.Login, request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return await auth_service.login(request.app, data)


@router.get("/renew-key", dependencies=[Depends(auth_limit)])
async def renewal_eligibility(request: Request, response: Response, credentials=Depends(bearer)):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise invalid_key()
    await auth_service.renewal_candidate(request.app, credentials.credentials)
    response.headers["Cache-Control"] = "no-store"
    return {"eligible": True}


@router.post("/renew-key", dependencies=[Depends(auth_limit)])
async def renew_key(data: schemas.RenewKeyRequest, request: Request, response: Response, credentials=Depends(bearer)):
    if not credentials or credentials.scheme.lower() != "bearer":
        raise invalid_key()
    result = await auth_service.renew_key(request.app, credentials.credentials, data.password.get_secret_value())
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/regenerate-key",
    response_model=schemas.KeyResponse,
    summary="Rotate the current key",
    description="Atomically revoke the current key and issue a replacement. Already authenticated requests may finish.",
    responses={401: {"model": schemas.ErrorResponse}},
)
async def regenerate(request: Request, response: Response, auth: Auth):
    response.headers["Cache-Control"] = "no-store"
    result = await auth_service.issue_key(request.app, auth.user.id, auth.key.id)
    result["message"] = "API key regenerated successfully"
    return result


@router.post(
    "/logout",
    response_model=schemas.MessageResponse,
    summary="Sign out without changing your proxy key",
    description="The browser clears its in-memory session. The proxy key remains valid for API integrations and future logins. Use regenerate-key to replace it.",
    responses={401: {"model": schemas.ErrorResponse}},
)
async def logout(auth: Auth, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return {"message": "Logout successful"}
