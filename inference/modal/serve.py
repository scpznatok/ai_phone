import io
import os
import time
from pathlib import Path

import modal

Z_IMAGE = "Tongyi-MAI/Z-Image-Turbo"
Z_REV = "f332072aa78be7aecdf3ee76d5c247082da564a6"
ENCODER = "BennyDaBall/Qwen3-4b-Z-Image-Turbo-AbliteratedV1"
ENCODER_REV = "f3b6fc678771ca5a983c9dd4d5946f666c14c467"
SDXL = "stabilityai/sdxl-turbo"
SDXL_REV = "71153311d3dbb46851df1931d3ca6e939de83304"
DREAM = "Lykon/dreamshaper-8"
DREAM_REV = "a7e52b98680b1ba8ff7bce97c7f9f2e2e5337917"
LCM = "latent-consistency/lcm-lora-sdv1-5"
LCM_REV = "cf2fced511dbe7e26c8d1d397e728fbab875db4b"

MODEL = os.getenv("AI_PHONE_INFERENCE_MODEL", "z-image")
if MODEL not in {"z-image", "sdxl-turbo", "dreamshaper"}:
    raise ValueError("Invalid AI_PHONE_INFERENCE_MODEL")


def number(name, default, low, high):
    value = int(os.getenv(name, str(default)))
    if not low <= value <= high:
        raise ValueError(f"Out of range: {name}")
    return value


RESOLUTION = number("AI_PHONE_INFERENCE_SIZE", 512, 256, 1024)
if RESOLUTION % 16:
    raise ValueError("Resolution must be a multiple of 16")
STEPS = number(
    "AI_PHONE_INFERENCE_STEPS", {"z-image": 9, "sdxl-turbo": 2, "dreamshaper": 4}[MODEL], 1, 20
)
MAX_CONTAINERS = number("AI_PHONE_INFERENCE_MAX_CONTAINERS", 1, 1, 4)
IDLE = number("AI_PHONE_INFERENCE_IDLE", 60, 2, 300)

app = modal.App(f"ai-phone-{MODEL}")
volume = modal.Volume.from_name("ai-phone-weights", create_if_missing=True)
cache = Path("/weights")
image = modal.Image.debian_slim(python_version="3.12").pip_install_from_requirements(
    str(Path(__file__).with_name("requirements.txt"))
)


def download(repo, rev, **kwargs):
    from huggingface_hub import snapshot_download

    return snapshot_download(
        repo,
        revision=rev,
        cache_dir=cache,
        allow_patterns=["*.safetensors", "*.json", "*.txt", "LICENSE*"],
        **kwargs,
    )


@app.function(image=image, volumes={str(cache): volume}, timeout=1800, max_containers=1)
def prepare():
    if MODEL == "z-image":
        download(Z_IMAGE, Z_REV, ignore_patterns=["text_encoder/*"])
        download(ENCODER, ENCODER_REV)
    elif MODEL == "sdxl-turbo":
        download(
            SDXL,
            SDXL_REV,
            ignore_patterns=["sd_xl*", "*/model.safetensors", "*/diffusion_pytorch_model.safetensors"],
        )
    else:
        download(
            DREAM,
            DREAM_REV,
            ignore_patterns=["*/model.safetensors", "*/diffusion_pytorch_model.safetensors"],
        )
        download(LCM, LCM_REV)
    volume.commit()


@app.local_entrypoint()
def cache_weights():
    prepare.remote()


@app.cls(
    image=image,
    gpu="L4",
    memory=32768,
    cpu=2,
    volumes={str(cache): volume},
    min_containers=0,
    max_containers=MAX_CONTAINERS,
    scaledown_window=IDLE,
    timeout=150,
)
class Inference:
    @modal.enter()
    def load(self):
        import torch
        from diffusers import (
            LCMScheduler,
            StableDiffusionPipeline,
            StableDiffusionXLPipeline,
            ZImagePipeline,
        )
        from transformers import Qwen3Model

        local = {"cache_dir": cache, "local_files_only": True, "use_safetensors": True}
        if MODEL == "z-image":
            encoder = Qwen3Model.from_pretrained(
                ENCODER,
                revision=ENCODER_REV,
                dtype=torch.bfloat16,
                **local,
            )
            self.pipe = ZImagePipeline.from_pretrained(
                Z_IMAGE,
                revision=Z_REV,
                text_encoder=encoder,
                torch_dtype=torch.bfloat16,
                **local,
            )
            self.pipe.enable_model_cpu_offload()
        elif MODEL == "sdxl-turbo":
            self.pipe = StableDiffusionXLPipeline.from_pretrained(
                SDXL,
                revision=SDXL_REV,
                variant="fp16",
                torch_dtype=torch.float16,
                **local,
            ).to("cuda")
        else:
            self.pipe = StableDiffusionPipeline.from_pretrained(
                DREAM,
                revision=DREAM_REV,
                variant="fp16",
                torch_dtype=torch.float16,
                **local,
            ).to("cuda")
            self.pipe.scheduler = LCMScheduler.from_config(self.pipe.scheduler.config)
            self.pipe.load_lora_weights(
                LCM,
                revision=LCM_REV,
                weight_name="pytorch_lora_weights.safetensors",
                **local,
            )

    @modal.fastapi_endpoint(method="POST", requires_proxy_auth=True, docs=False)
    def generate(self, body: dict):
        import torch
        from fastapi import HTTPException, Response

        prompt = body.get("prompt")
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1000:
            raise HTTPException(422, "Invalid prompt")
        started = time.monotonic()
        with torch.inference_mode():
            result = self.pipe(
                prompt=prompt,
                width=RESOLUTION,
                height=RESOLUTION,
                num_inference_steps=STEPS,
                guidance_scale=0.0,
            )
        if getattr(result, "nsfw_content_detected", None) and result.nsfw_content_detected[0]:
            raise HTTPException(422, "Content rejected")
        output = io.BytesIO()
        result.images[0].save(output, "WEBP", quality=88)
        return Response(
            output.getvalue(),
            media_type="image/webp",
            headers={"X-Inference-Seconds": f"{time.monotonic() - started:.3f}"},
        )
