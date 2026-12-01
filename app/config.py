from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="AI_PHONE_", env_file=".env", extra="ignore")

    name: str = "AI Phone"
    start_countdown: int = Field(default=3, ge=0, le=10)
    origin: str = "http://127.0.0.1:5173"
    production: bool = False
    data: Path = Path("data")
    telegram_client_id: str = ""
    telegram_secret: SecretStr = SecretStr("")
    admin_telegram_id: str = ""
    cf_account: str = ""
    cf_token: SecretStr = SecretStr("")
    cf_free_plan: bool = False
    modelscope_token: SecretStr = SecretStr("")
    modelscope_qwen: bool = False
    ovh_token: SecretStr = SecretStr("")
    modal_sdxl_url: str = ""
    modal_dreamshaper_url: str = ""
    modelscope_output_hosts: list[str] = []
    horde_key: SecretStr = SecretStr("")
    horde_contact: str = ""
    modal_url: str = ""
    modal_key: SecretStr = SecretStr("")
    modal_secret: SecretStr = SecretStr("")
    disk_limit_mb: int = 2048
    deepl_free_key: SecretStr = SecretStr("")

    @model_validator(mode="after")
    def validate_settings(self):
        origin = urlsplit(self.origin)
        if (
            origin.scheme not in {"https", "http"}
            or not origin.hostname
            or (origin.path or origin.query or origin.fragment or origin.username or origin.password)
        ):
            raise ValueError("AI_PHONE_ORIGIN має містити лише схему, хост і порт")
        if self.production and (
            origin.scheme != "https"
            or not self.telegram_client_id.isdecimal()
            or not self.telegram_secret.get_secret_value()
            or not self.admin_telegram_id.isdecimal()
        ):
            raise ValueError("Production потребує HTTPS, Telegram OIDC і Telegram ID адміністратора")
        if self.cf_account and (
            len(self.cf_account) != 32 or any(c not in "0123456789abcdef" for c in self.cf_account)
        ):
            raise ValueError("Некоректний Cloudflare account ID")
        for url in filter(None, (self.modal_url, self.modal_sdxl_url, self.modal_dreamshaper_url)):
            modal = urlsplit(url)
            if (
                modal.scheme != "https"
                or not (modal.hostname or "").endswith(".modal.run")
                or modal.netloc != modal.hostname
                or modal.query
                or modal.fragment
            ):
                raise ValueError("Очікується HTTPS endpoint *.modal.run")
        return self
