import asyncio
import os
import sys
from datetime import timedelta

import httpx
from pydantic import SecretStr
from sqlalchemy import select, update

from app.models import AdminAudit, ModelPricing, QuotaReservation, RequestLog, User, utcnow
from app.repositories.usage import begin_request, finish_request
from app.services.quota_service import recover_expired_reservations, renew_reservation, reserve_request
from tests.conftest import account, authorization


async def test_fenced_recovery_is_atomic_and_retains_uncertain_usage(app_factory, tmp_path):
    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'recovery.db'}")
    async with app_factory(database_url=db) as (first, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        request_id, owner = "req_recovery_test", "worker-a"
        async with first.state.sessions.begin() as session:
            admin = await session.scalar(select(User).where(User.role == "admin"))
            session.add(ModelPricing(model="deepseek-flash", effective_at=utcnow(), currency="USD", unit_tokens=1000000,
                                     input_price="1", output_price="1", cache_hit_price="1", cache_miss_price="1", created_by=admin.id))
        await begin_request(first.state.sessions, request_id=request_id, user_id=user_id, endpoint="/api/v1/chat/completions")
        payload = {"messages": [{"role": "user", "content": "hello"}], "model": "deepseek-flash", "max_tokens": 100}
        await reserve_request(first.state.sessions, first.state.settings, user_id, request_id, payload, owner)
        assert await renew_reservation(first.state.sessions, request_id, owner, 60)
        assert await recover_expired_reservations(first.state.sessions) == 0
        async with first.state.sessions.begin() as session:
            await session.execute(update(QuotaReservation).where(QuotaReservation.request_id == request_id).values(lease_expires_at=utcnow() - timedelta(seconds=1)))
        async with app_factory(database_url=db) as (second, _, _):
            results = await asyncio.gather(recover_expired_reservations(first.state.sessions), recover_expired_reservations(second.state.sessions))
            assert sorted(results) == [0, 1]
            assert not await renew_reservation(second.state.sessions, request_id, owner, 60)
            await finish_request(first.state.sessions, request_id, reservation_owner=owner, completion_status="completed", usage_status="complete", total_tokens=1)
            async with first.state.sessions() as session:
                reservation = await session.get(QuotaReservation, request_id)
                log = await session.scalar(select(RequestLog).where(RequestLog.request_id == request_id))
                audits = (await session.scalars(select(AdminAudit).where(AdminAudit.action == "reservation_recovered"))).all()
                assert reservation.recovered_at and reservation.finished_at and reservation.reserved_tokens > 0
                assert reservation.reserved_cost is not None and float(reservation.reserved_cost) > 0
                assert reservation.consumed_tokens is None
                assert log.completion_status == "interrupted" and log.total_tokens is None
                assert len(audits) == 1
    async with app_factory(database_url=db) as (third, _, _):
        assert await recover_expired_reservations(third.state.sessions) == 0
        async with third.state.sessions() as session:
            assert (await session.get(QuotaReservation, request_id)).recovered_at is not None


async def test_active_upstream_heartbeat_renews_lease(app_factory):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"choices": []})

    async with app_factory(upstream, reservation_lease_seconds=15, reservation_heartbeat_seconds=1) as (app, client, _):
        key = (await account(client))["auth_key"]
        task = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"}))
        await asyncio.wait_for(entered.wait(), 5)
        async with app.state.sessions() as session:
            initial = await session.scalar(select(QuotaReservation))
            request_id, old_heartbeat = initial.request_id, initial.heartbeat_at

        async def wait_for_heartbeat():
            while True:
                async with app.state.sessions() as session:
                    current = await session.get(QuotaReservation, request_id)
                    if current.heartbeat_at > old_heartbeat:
                        return
                await asyncio.sleep(0.05)

        await asyncio.wait_for(wait_for_heartbeat(), 4)
        assert await recover_expired_reservations(app.state.sessions) == 0
        release.set()
        assert (await task).status_code == 200


async def test_expired_owner_cannot_deliver_or_finalize_late_response(app_factory):
    entered, release = asyncio.Event(), asyncio.Event()

    async def upstream(request):
        entered.set()
        await release.wait()
        return httpx.Response(200, json={"model": "deepseek-flash", "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3}})

    async with app_factory(upstream) as (app, client, _):
        key = (await account(client))["auth_key"]
        task = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello"}))
        await asyncio.wait_for(entered.wait(), 5)
        async with app.state.sessions.begin() as session:
            row = await session.scalar(select(QuotaReservation))
            request_id = row.request_id
            row.lease_expires_at = utcnow() - timedelta(seconds=1)
        assert await recover_expired_reservations(app.state.sessions) == 1
        release.set()
        response = await task
        assert response.status_code == 503 and response.json()["error"]["code"] == "RESERVATION_EXPIRED"
        async with app.state.sessions() as session:
            log = await session.scalar(select(RequestLog).where(RequestLog.request_id == request_id))
            assert log.completion_status == "interrupted" and log.total_tokens is None


async def test_restart_periodically_recovers_abandoned_reservation(app_factory, tmp_path):
    db = SecretStr(f"sqlite+aiosqlite:///{tmp_path / 'restart-recovery.db'}")
    request_id = "req_crash_simulation"
    async with app_factory(database_url=db, reservation_recovery_interval_seconds=1) as (app, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        await begin_request(app.state.sessions, request_id=request_id, user_id=user_id, endpoint="/api/v1/chat/completions")
        await reserve_request(app.state.sessions, app.state.settings, user_id, request_id,
                              {"messages": [{"role": "user", "content": "hello"}], "model": "deepseek-flash", "max_tokens": 100}, "dead-worker")
        async with app.state.sessions.begin() as session:
            await session.execute(update(QuotaReservation).where(QuotaReservation.request_id == request_id).values(lease_expires_at=utcnow() - timedelta(seconds=1)))
    # The next application instance uses the same persistent database; no finalizer ran.
    async with app_factory(database_url=db, reservation_recovery_interval_seconds=1) as (app, _, _):
        async def wait_for_recovery():
            while True:
                async with app.state.sessions() as session:
                    row = await session.get(QuotaReservation, request_id)
                    if row.recovered_at:
                        return row.reserved_tokens
                await asyncio.sleep(0.05)
        assert await asyncio.wait_for(wait_for_recovery(), 4) > 0


async def test_stream_heartbeat_stays_active_between_sse_chunks(app_factory):
    entered, release = asyncio.Event(), asyncio.Event()

    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'data: {"choices":[]}\n\n'
            entered.set()
            await release.wait()
            yield b'data: [DONE]\n\n'

    async def upstream(request):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=SlowStream())

    async with app_factory(upstream, reservation_lease_seconds=15, reservation_heartbeat_seconds=1) as (app, client, _):
        key = (await account(client))["auth_key"]
        task = asyncio.create_task(client.post("/api/v1/chat/completions", headers=authorization(key), json={"prompt": "hello", "stream": True}))
        await asyncio.wait_for(entered.wait(), 5)
        async with app.state.sessions() as session:
            row = await session.scalar(select(QuotaReservation))
            request_id, old_heartbeat = row.request_id, row.heartbeat_at

        async def renewed():
            while True:
                async with app.state.sessions() as session:
                    if (await session.get(QuotaReservation, request_id)).heartbeat_at > old_heartbeat:
                        return
                await asyncio.sleep(0.05)

        await asyncio.wait_for(renewed(), 4)
        assert await recover_expired_reservations(app.state.sessions) == 0
        release.set()
        response = await task
        assert response.status_code == 200 and b"data: [DONE]" in response.content


async def test_abrupt_worker_process_exit_leaves_recoverable_reservation(app_factory, tmp_path):
    db_value = f"sqlite+aiosqlite:///{tmp_path / 'process-crash.db'}"
    async with app_factory(database_url=SecretStr(db_value)) as (app, client, _):
        key = (await account(client))["auth_key"]
        user_id = (await client.get("/api/v1/users/me", headers=authorization(key))).json()["id"]
        script = '''
import asyncio, os
from pydantic import SecretStr
from app.core.config import Settings
from app.database.connection import create_database
from app.repositories.usage import begin_request
from app.services.quota_service import reserve_request
async def main():
    settings = Settings(_env_file=None, app_env="test", database_url=SecretStr(os.environ["TEST_QUOTA_DB"]))
    engine, sessions = create_database(settings)
    uid = int(os.environ["TEST_QUOTA_USER"])
    await begin_request(sessions, request_id="req_process_exit", user_id=uid, endpoint="/api/v1/chat/completions")
    await reserve_request(sessions, settings, uid, "req_process_exit", {"messages":[{"role":"user","content":"test"}],"model":"deepseek-flash","max_tokens":100}, "crashed-worker")
    os._exit(0)
asyncio.run(main())
'''
        env = {**os.environ, "TEST_QUOTA_DB": db_value, "TEST_QUOTA_USER": str(user_id)}
        child = await asyncio.create_subprocess_exec(sys.executable, "-c", script, cwd=str(__import__("pathlib").Path(__file__).resolve().parents[1]), env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        _, stderr = await asyncio.wait_for(child.communicate(), 15)
        assert child.returncode == 0, stderr.decode(errors="replace")
        async with app.state.sessions.begin() as session:
            row = await session.get(QuotaReservation, "req_process_exit")
            assert row and row.finished_at is None
            row.lease_expires_at = utcnow() - timedelta(seconds=1)
        assert await recover_expired_reservations(app.state.sessions) == 1
