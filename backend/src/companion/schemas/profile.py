"""Схемы профиля Airi (личность и голос)."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    persona: str
    preferences: str
    voice_description: str
    onboarding_completed: bool
    updated_at: datetime


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    persona: str = Field(min_length=1, max_length=4000)
    preferences: str = Field(default="", max_length=2000)
    voice_description: str = Field(min_length=1, max_length=2000)
    onboarding_completed: bool = True
