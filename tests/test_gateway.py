import base64
import json

import httpx
import pytest

from app.config import Settings
from app.gateway import Gateway, GenerationError
from app.storage import normalize_image


@pytest.mark.parametrize(
    "model_id", ["klein", "schnell", "ovh-sdxl", "z-image", "sdxl-turbo", "dreamshaper"]
)
async def test_provider_contract(model_id):
    image = b"synthetic-provider-bytes"
    secret = "synthetic-token"

    def response(req):
        assert req.method == "POST"
        if model_id in {"klein", "schnell"}:
            assert req.url.host == "api.cloudflare.com"
            assert req.headers["authorization"] == f"Bearer {secret}"
            if model_id == "klein":
                assert b"input_image_0" in req.read()
                assert b"768" in req.read()
            else:
                assert json.loads(req.read())["steps"] == 4
            return httpx.Response(200, json={"result": {"image": base64.b64encode(image).decode()}})
        if model_id == "ovh-sdxl":
            assert req.url.host == "oai.endpoints.kepler.ai.cloud.ovh.net"
            assert json.loads(req.read())["model"] == "stable-diffusion-xl-base-v10"
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(image).decode()}]})
        assert req.url.host == f"{model_id}.modal.run"
        assert req.headers["modal-secret"] == secret
        return httpx.Response(200, content=image)

    settings = Settings(
        cf_account="a" * 32,
        cf_token=secret,
        ovh_token=secret,
        modal_url="https://z-image.modal.run",
        modal_key=secret,
        modal_secret=secret,
        modal_sdxl_url="https://sdxl-turbo.modal.run",
        modal_dreamshaper_url="https://dreamshaper.modal.run",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(response)) as client:
        gateway = Gateway(settings, client)
        model = gateway.models[model_id]
        assert gateway.configured(model)
        assert (
            await gateway.generate(model, "test", b"source" if model_id == "klein" else None)
        ).content == image


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1/img",
        "file:///etc/passwd",
        "https://good.example@127.0.0.1/img",
        "https://good.example:8080/img",
        "https://[::1]/img",
        "https://169.254.169.254/latest/",
    ],
)
async def test_disallowed_downloads(url):
    async with httpx.AsyncClient() as client:
        gateway = Gateway(Settings(modelscope_output_hosts=["good.example"]), client)
        with pytest.raises(GenerationError, match="invalid_image_url"):
            await gateway.download(url)


def test_image_validation():
    with pytest.raises(GenerationError):
        normalize_image(b"<svg></svg>")
    with pytest.raises(GenerationError):
        normalize_image(b"A" * (6 * 1024**2 + 1))
