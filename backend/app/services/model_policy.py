from app.core.exceptions import ProxyError
from app.models import ModelPolicy, UserModelPolicy


async def enforce_model_policy(sessions, user_id, payload):
    model = payload["model"]
    async with sessions() as session:
        policy = await session.get(ModelPolicy, model)
        permission = await session.get(UserModelPolicy, (user_id, model)) if policy else None
        if (policy and not policy.enabled) or (permission and not permission.allowed):
            raise ProxyError(403, "MODEL_FORBIDDEN", "This model is not permitted for your account.")
        if policy and policy.max_output_tokens is not None:
            requested = payload.get("max_tokens")
            if requested is not None and requested > policy.max_output_tokens:
                raise ProxyError(403, "MODEL_FORBIDDEN", "Requested output exceeds the model limit.")
            if requested is None:
                payload["max_tokens"] = policy.max_output_tokens
