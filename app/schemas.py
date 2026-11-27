from pydantic import BaseModel, Field, field_validator


class CreateCampaign(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    country: str = Field(pattern=r'^[A-Za-z]{2}$')
    offer_id: int = Field(gt=0)
    domain_id: int = Field(gt=0)
    group_id: int = Field(gt=0)
    traffic_source_id: int = Field(gt=0)

    @field_validator('name')
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Введите название кампании')
        return value

    @field_validator('country')
    @classmethod
    def clean_country(cls, value):
        return value.upper()


class DraftOffer(BaseModel):
    offer_id: int = Field(gt=0)
    share: int = Field(ge=0, le=100)
    pinned: bool = False
    removed: bool = False
    state: str = 'active'

    @field_validator('state')
    @classmethod
    def valid_state(cls, value):
        if value not in ('active', 'disabled'):
            raise ValueError('Неизвестное состояние оффера')
        return value


class Draft(BaseModel):
    offers: list[DraftOffer] = Field(max_length=500)


class SaveDraft(Draft):
    revision: str = Field(min_length=1)
