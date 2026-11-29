"""Non-billable real HTTP smoke test. Run with the local backend already started."""

import asyncio
import os
import secrets

import httpx


async def main():
    base = os.environ.get("SMOKE_BASE_URL", "http://localhost:8000")
    suffix = secrets.token_hex(5)
    data = {
        "username": f"smoke_{suffix}",
        "email": f"smoke_{suffix}@example.com",
        "password": secrets.token_urlsafe(18),
    }
    async with httpx.AsyncClient(base_url=base, trust_env=False) as client:
        assert (await client.get("/health")).json()["status"] == "healthy"
        assert (await client.get("/docs")).status_code == 200
        assert (await client.get("/openapi.json")).status_code == 200
        assert (
            await client.post("/api/v1/auth/register", json=data)
        ).status_code == 201
        login = await client.post(
            "/api/v1/auth/login",
            json={"email": data["email"], "password": data["password"]},
        )
        assert login.status_code == 200
        old = {"Authorization": "Bearer " + login.json()["auth_key"]}
        profile = await client.get("/api/v1/users/me", headers=old)
        assert profile.status_code == 200 and profile.json()["total_requests"] == 0
        rotated = await client.post("/api/v1/auth/regenerate-key", headers=old)
        assert rotated.status_code == 200
        assert (await client.get("/api/v1/users/me", headers=old)).status_code == 401
        new = {"Authorization": "Bearer " + rotated.json()["auth_key"]}
        assert (await client.get("/api/v1/users/me", headers=new)).status_code == 200
        assert (
            await client.post("/api/v1/auth/logout", headers=new)
        ).status_code == 200
        assert (await client.get("/api/v1/users/me", headers=new)).status_code == 200
        repeated = await client.post(
            "/api/v1/auth/login",
            json={"email": data["email"], "password": data["password"]},
        )
        assert repeated.status_code == 200
        assert repeated.json()["auth_key"] == rotated.json()["auth_key"]
    print(
        "PASS: health, docs, registration, login, profile, rotation, old-key rejection, logout, persistent key on re-login. No DeepSeek calls."
    )


if __name__ == "__main__":
    asyncio.run(main())
