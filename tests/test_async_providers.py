import json
from types import SimpleNamespace

import httpx
import pytest

import app.gateway as integration
from app.config import Settings
from app.gateway import Gateway, GenerationError


async def no_delay(seconds):
    assert seconds == 3


async def test_modelscope_async_pipeline(monkeypatch):
    model_id = "ms-z-image"
    image = b"synthetic-image"
    model_host = "images.modelscope.example"
    seen = []

    async def resolve(host, port, **kw):
        assert host == model_host and port == 443
        return [(None, None, None, None, ("1.1.1.1", 443))]

    monkeypatch.setattr(
        integration,
        "asyncio",
        SimpleNamespace(
            sleep=no_delay,
            get_running_loop=lambda: SimpleNamespace(getaddrinfo=resolve),
        ),
    )

    def response(request):
        seen.append(request.url.path)
        if request.url.path == "/v1/images/generations":
            assert request.url.host == "api-inference.modelscope.ai"
            assert request.headers["X-ModelScope-Async-Mode"] == "true"
            assert json.loads(request.content)["model"] == "Tongyi-MAI/Z-Image-Turbo"
            return httpx.Response(200, json={"task_id": "job-id"})
        if request.url.path == "/v1/tasks/job-id":
            assert request.url.host == "api-inference.modelscope.ai"
            assert request.headers["X-ModelScope-Task-Type"] == "image_generation"
            return httpx.Response(
                200, json={"task_status": "SUCCEED", "output_images": [f"https://{model_host}/result"]}
            )
        assert request.url.host == "1.1.1.1"
        assert request.headers["host"] == model_host
        assert request.extensions["sni_hostname"] == model_host
        assert "authorization" not in request.headers
        return httpx.Response(200, content=image)

    config = Settings(modelscope_token="synthetic-token", modelscope_output_hosts=[model_host])
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as transport:
        gateway = Gateway(config, transport)
        assert gateway.configured(gateway.models[model_id])
        assert (await gateway.generate(gateway.models[model_id], "test")).content == image
    assert seen == ["/v1/images/generations", "/v1/tasks/job-id", "/result"]


async def test_translation_contract():
    def provider(request):
        assert request.url.host == "api-free.deepl.com"
        assert request.headers["authorization"].startswith("DeepL-Auth-Key ")
        assert json.loads(request.content)["source_lang"] == "UK"
        return httpx.Response(200, json={"translations": [{"text": "An otter repairs the Moon"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as transport:
        gateway = Gateway(Settings(deepl_free_key="synthetic"), transport)
        assert await gateway.translate("Видра ремонтує Місяць") == "An otter repairs the Moon"


async def test_modelscope_denies_private_dns_before_request(monkeypatch):
    async def resolve(*args, **kwargs):
        return [(None, None, None, None, ("127.0.0.1", 443))]

    monkeypatch.setattr(
        integration,
        "asyncio",
        SimpleNamespace(
            get_running_loop=lambda: SimpleNamespace(getaddrinfo=resolve),
        ),
    )

    def denied(request):
        raise AssertionError("Forbidden address fetched")

    async with httpx.AsyncClient(transport=httpx.MockTransport(denied)) as transport:
        gateway = Gateway(Settings(modelscope_output_hosts=["images.example"]), transport)
        with pytest.raises(GenerationError, match="invalid_image_url"):
            await gateway.download("https://images.example/test")
