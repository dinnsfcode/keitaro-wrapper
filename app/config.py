from functools import lru_cache
from urllib.parse import urlsplit
from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')
    keitaro_base_url: str = 'https://keitaro-for-tests.etolegko.com/admin_api/v1'
    keitaro_admin_url: str = 'https://keitaro-for-tests.etolegko.com/admin/'
    keitaro_api_key: SecretStr = SecretStr('')
    campaign_prefix: str = 'test_gaifullina_'
    database_url: str = 'sqlite:///./keitaro.db'

    @field_validator('keitaro_base_url', 'keitaro_admin_url')
    @classmethod
    def valid_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Нужен HTTP(S)-адрес без логина, пароля и параметров.')
        return value.rstrip('/')

    @field_validator('campaign_prefix')
    @classmethod
    def valid_prefix(cls, value):
        if not value.startswith('test_') or not value.endswith('_') or len(value) > 80:
            raise ValueError('Префикс должен иметь вид test_фамилия_.')
        return value


@lru_cache
def get_settings():
    return Settings()
