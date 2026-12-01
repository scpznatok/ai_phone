import asyncio
import base64
import binascii
import ipaddress
import re
import socket
from dataclasses import asdict, dataclass
from urllib.parse import urlsplit

import httpx

from app.config import Settings

MAX_IMAGE = 6 * 1024 * 1024
MAX_REPLY = 9 * 1024 * 1024


@dataclass(frozen=True)
class Model:
    id: str
    name: str
    provider: str
    remote: str
    description: str
    categories: tuple[str, ...]
    editing: bool = False
    size: int | None = None
    estimate: int | None = None
    encoder: str | None = None

    def public(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Generated:
    content: bytes
    inference_seconds: float | None = None


class GenerationError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class Gateway:
    def __init__(self, settings: Settings, http: httpx.AsyncClient):
        self.settings = settings
        self.http = http
        self.models = {
            m.id: m
            for m in (
                Model(
                    "klein",
                    "FLUX Klein",
                    "cloudflare",
                    "@cf/black-forest-labs/flux-2-klein-4b",
                    "Генерує сцену з тексту або змінює попереднє зображення.",
                    ("Універсальна", "Редагування"),
                    True,
                    768,
                ),
                Model(
                    "schnell",
                    "FLUX Schnell",
                    "cloudflare",
                    "@cf/black-forest-labs/flux-1-schnell",
                    "Модель FLUX.1 із чотирма кроками генерації.",
                    ("Швидка",),
                    estimate=660,
                ),
                Model(
                    "ms-z-image",
                    "Z-Image",
                    "modelscope",
                    "Tongyi-MAI/Z-Image-Turbo",
                    "Оригінальна модель Z-Image Turbo.",
                    ("Реалістична",),
                    estimate=0,
                ),
                Model(
                    "ms-qwen",
                    "Qwen Image",
                    "modelscope",
                    "Qwen/Qwen-Image",
                    "Модель Qwen для генерації з тексту.",
                    ("Деталізована",),
                    estimate=0,
                ),
                Model(
                    "horde",
                    "Stable Diffusion",
                    "horde",
                    "stable_diffusion",
                    "Stable Diffusion 1.5 у спільнотній черзі.",
                    ("Універсальна",),
                    size=512,
                    estimate=0,
                ),
                Model(
                    "z-image",
                    "Z-Image Turbo",
                    "modal",
                    "Tongyi-MAI/Z-Image-Turbo",
                    "Реалістична універсальна модель для детальних зображень",
                    ("Реалістична",),
                    encoder="BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1",
                ),
                Model(
                    "sdxl-turbo",
                    "SDXL Turbo",
                    "modal",
                    "stabilityai/sdxl-turbo",
                    "Версія SDXL із малою кількістю кроків.",
                    ("Швидка",),
                ),
                Model(
                    "dreamshaper",
                    "DreamShaper",
                    "modal",
                    "Lykon/dreamshaper-8",
                    "DreamShaper 8 із прискоренням LCM.",
                    ("Стилізована",),
                ),
                Model(
                    "ovh-sdxl",
                    "SDXL",
                    "ovh",
                    "stable-diffusion-xl-base-v10",
                    "Stable Diffusion XL від Stability AI.",
                    ("Деталізована",),
                    size=1024,
                    estimate=0,
                ),
            )
        }

    def configured(self, model: Model) -> bool:
        s = self.settings
        return bool(
            {
                "cloudflare": s.cf_account and s.cf_token.get_secret_value(),
                "modelscope": s.modelscope_token.get_secret_value()
                and s.modelscope_output_hosts
                and (model.id != "ms-qwen" or s.modelscope_qwen),
                "ovh": s.ovh_token.get_secret_value(),
                "horde": s.horde_key.get_secret_value() and s.horde_contact,
                "modal": self.modal_endpoint(model)
                and s.modal_key.get_secret_value()
                and s.modal_secret.get_secret_value(),
            }[model.provider]
        )

    def modal_endpoint(self, model: Model) -> str:
        return {
            "z-image": self.settings.modal_url,
            "sdxl-turbo": self.settings.modal_sdxl_url,
            "dreamshaper": self.settings.modal_dreamshaper_url,
        }.get(model.id, "")

    def cost(self, model: Model, policy: dict) -> int | None:
        explicit = policy.get("estimates", {}).get(model.id)
        if model.provider == "cloudflare" and self.settings.cf_free_plan:
            return 0
        if model.provider == "modal" and not explicit:
            return None
        return model.estimate if explicit is None else explicit

    async def request(self, method: str, url: str, **kwargs) -> httpx.Response:
        async with self.http.stream(method, url, **kwargs) as response:
            if response.status_code == 429:
                raise GenerationError("rate_limited")
            if response.status_code == 402:
                raise GenerationError("quota_exhausted")
            if response.status_code in {400, 403, 422}:
                raise GenerationError("provider_rejected")
            if not response.is_success:
                raise GenerationError("provider_error")
            content = bytearray()
            async for part in response.aiter_bytes():
                content.extend(part)
                if len(content) > MAX_REPLY:
                    raise GenerationError("invalid_image")
            return httpx.Response(
                response.status_code,
                content=bytes(content),
                headers={
                    key: value
                    for key, value in response.headers.items()
                    if key in {"content-type", "x-inference-seconds"}
                },
            )

    async def download(self, url: str) -> bytes:
        parts = urlsplit(url)
        host = parts.hostname
        if (
            parts.scheme != "https"
            or not host
            or parts.netloc != host
            or host not in self.settings.modelscope_output_hosts
            or parts.fragment
        ):
            raise GenerationError("invalid_image_url")
        resolved = await asyncio.get_running_loop().getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        ips = {result[4][0] for result in resolved}
        if not ips or any(
            not ipaddress.ip_address(ip).is_global or ipaddress.ip_address(ip).is_multicast for ip in ips
        ):
            raise GenerationError("invalid_image_url")
        addr = min(ips)
        if ":" in addr:
            addr = f"[{addr}]"
        pinned = parts._replace(netloc=addr).geturl()
        result = await self.request(
            "GET",
            pinned,
            headers={"Host": host, "Connection": "close"},
            extensions={"sni_hostname": host},
        )
        return result.content

    async def translate(self, prompt: str) -> str:
        try:
            async with asyncio.timeout(8):
                result = await self.request(
                    "POST",
                    "https://api-free.deepl.com/v2/translate",
                    headers={
                        "Authorization": "DeepL-Auth-Key "
                        + self.settings.deepl_free_key.get_secret_value()
                    },
                    json={"text": [prompt], "source_lang": "UK", "target_lang": "EN-US"},
                )
            text = result.json()["translations"][0]["text"]
            if not isinstance(text, str) or not 1 <= len(text.strip()) <= 1000:
                raise ValueError("translation length")
            return text.strip()
        except (
            GenerationError,
            httpx.HTTPError,
            TimeoutError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
        ):
            raise GenerationError("translation_failed") from None

    async def generate(self, model: Model, prompt: str, source: bytes | None = None) -> Generated:
        try:
            match model.provider:
                case "cloudflare":
                    return Generated(await self.cloudflare(model, prompt, source))
                case "horde":
                    return Generated(await self.horde(model, prompt))
                case "modelscope":
                    return Generated(await self.modelscope(model, prompt))
                case "modal":
                    return await self.modal(model, prompt)
                case "ovh":
                    return Generated(await self.ovh(model, prompt))
                case _:
                    raise GenerationError("provider_error")
        except httpx.TimeoutException:
            raise GenerationError("timeout") from None
        except (httpx.HTTPError, OSError):
            raise GenerationError("provider_error") from None
        except (ValueError, KeyError, IndexError, TypeError, binascii.Error):
            raise GenerationError("invalid_response") from None

    async def cloudflare(self, model: Model, prompt: str, source: bytes | None) -> bytes:
        s = self.settings
        url = f"https://api.cloudflare.com/client/v4/accounts/{s.cf_account}/ai/run/{model.remote}"
        headers = {"Authorization": f"Bearer {s.cf_token.get_secret_value()}"}
        if model.editing:
            parts = {
                "prompt": (None, prompt),
                "width": (None, str(model.size)),
                "height": (None, str(model.size)),
            }
            if source:
                parts["input_image_0"] = ("input.webp", source, "image/webp")
            response = await self.request("POST", url, headers=headers, files=parts)
        else:
            response = await self.request(
                "POST", url, headers=headers, json={"prompt": prompt, "steps": 4}
            )
        return base64.b64decode(response.json()["result"]["image"], validate=True)

    async def ovh(self, model: Model, prompt: str) -> bytes:
        url = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/images/generations"
        response = await self.request(
            "POST",
            url,
            headers={
                "Authorization": f"Bearer {self.settings.ovh_token.get_secret_value()}",
            },
            json={"model": model.remote, "prompt": prompt, "size": "1024x1024"},
        )
        return base64.b64decode(response.json()["data"][0]["b64_json"], validate=True)

    async def modal(self, model: Model, prompt: str) -> Generated:
        s = self.settings
        response = await self.request(
            "POST",
            self.modal_endpoint(model),
            headers={
                "Modal-Key": s.modal_key.get_secret_value(),
                "Modal-Secret": s.modal_secret.get_secret_value(),
            },
            json={"prompt": prompt},
        )
        duration = float(response.headers.get("x-inference-seconds", "nan"))
        return Generated(response.content, duration if 0 <= duration <= 150 else None)

    async def modelscope(self, model: Model, prompt: str) -> bytes:
        endpoint = "https://api-inference.modelscope.cn/v1"
        headers = {"Authorization": f"Bearer {self.settings.modelscope_token.get_secret_value()}"}
        response = await self.request(
            "POST",
            f"{endpoint}/images/generations",
            headers={**headers, "X-ModelScope-Async-Mode": "true"},
            json={"model": model.remote, "prompt": prompt},
        )
        job = safe_id(response.json()["task_id"])
        while True:
            await asyncio.sleep(3)
            result = (
                await self.request(
                    "GET",
                    f"{endpoint}/tasks/{job}",
                    headers={
                        **headers,
                        "X-ModelScope-Task-Type": "image_generation",
                    },
                )
            ).json()
            if result["task_status"] == "SUCCEED":
                return await self.download(result["output_images"][0])
            if result["task_status"] not in {"PENDING", "RUNNING", "QUEUED"}:
                raise GenerationError("provider_error")

    async def horde(self, model: Model, prompt: str) -> bytes:
        endpoint = "https://aihorde.net/api/v2/generate"
        headers = {
            "apikey": self.settings.horde_key.get_secret_value(),
            "Client-Agent": f"AIPhone:0.1:{self.settings.horde_contact}",
        }
        response = await self.request(
            "POST",
            f"{endpoint}/async",
            headers=headers,
            json={
                "prompt": prompt,
                "params": {"n": 1, "width": 512, "height": 512, "steps": 20},
                "models": [model.remote],
                "r2": False,
                "shared": False,
                "nsfw": False,
                "censor_nsfw": True,
                "slow_workers": True,
            },
        )
        job = safe_id(response.json()["id"])
        completed = False
        try:
            while True:
                await asyncio.sleep(3)
                check = (await self.request("GET", f"{endpoint}/check/{job}", headers=headers)).json()
                if check.get("faulted"):
                    raise GenerationError("provider_error")
                if check["done"]:
                    break
            result = (await self.request("GET", f"{endpoint}/status/{job}", headers=headers)).json()
            completed = True
            image = result["generations"][0]
            if image.get("censored"):
                raise GenerationError("provider_rejected")
            return base64.b64decode(image["img"], validate=True)
        finally:
            if not completed:
                try:
                    async with asyncio.timeout(3):
                        await self.request("DELETE", f"{endpoint}/status/{job}", headers=headers)
                except (GenerationError, httpx.HTTPError, TimeoutError):
                    pass


def safe_id(value: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise GenerationError("invalid_response")
    return value
