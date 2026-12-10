from temporalio.client import Client

from app.core.config import settings


async def temporal_client() -> Client:
    if settings.temporal_api_key:
        return await Client.connect(
            settings.temporal_address,
            namespace=settings.temporal_namespace,
            api_key=settings.temporal_api_key,
            tls=True,
        )
    return await Client.connect(settings.temporal_address, namespace=settings.temporal_namespace)
