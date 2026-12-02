import base64
import json
from types import SimpleNamespace

import httpx
import pytest

import app.gateway as integration
from app.config import Settings
from app.gateway import Gateway, GenerationError


async def no_delay(seconds):
    assert seconds == 3


@pytest.mark.parametrize("id", ["ms-z-image", "ms-qwen"])
async def test_modelscope_async_pipeline(monkeypatch, id):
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
            assert json.loads(request.content)["model"] == (
                "Qwen/Qwen-Image" if id == "ms-qwen" else "Tongyi-MAI/Z-Image-Turbo"
            )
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

    config = Settings(
        modelscope_token="synthetic-token", modelscope_output_hosts=[model_host], modelscope_qwen=True
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as transport:
        gateway = Gateway(config, transport)
        assert gateway.configured(gateway.models[id])
        assert (await gateway.generate(gateway.models[id], "test")).content == image
    assert seen == ["/v1/images/generations", "/v1/tasks/job-id", "/result"]


async def test_horde_uses_requested_model_and_queue(monkeypatch):
    monkeypatch.setattr(integration, "asyncio", SimpleNamespace(sleep=no_delay))

    def response(request):
        if request.url.path.endswith("/async"):
            body = json.loads(request.content)
            assert body["models"] == ["stable_diffusion"] and body["r2"] is False
            assert request.headers["client-agent"].startswith("AIPhone:")
            return httpx.Response(202, json={"id": "job-id"})
        if request.url.path.endswith("/check/job-id"):
            return httpx.Response(200, json={"done": True})
        assert request.url.path.endswith("/status/job-id")
        return httpx.Response(200, json={"generations": [{"img": base64.b64encode(b"image").decode()}]})

    config = Settings(horde_key="synthetic-key", horde_contact="integration@example.test")
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as transport:
        gateway = Gateway(config, transport)
        assert (await gateway.generate(gateway.models["horde"], "test")).content == b"image"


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
