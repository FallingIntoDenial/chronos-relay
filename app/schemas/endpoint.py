from datetime import datetime 
import uuid 

from pydantic import BaseModel, ConfigDict, Field, HttpUrl

class EndpointCreate(BaseModel):
    name: str =  Field(min_length=1, max_length=100, examples=["Production Billing Webhook"])
    target_url: HttpUrl = Field(examples=["https://api.example.com/webhooks/billing"])
    description: str | None = Field(default=None, max_length=255)

class EndpointUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    target_url: HttpUrl | None = None
    description: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None     

class EndpointResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    name: str
    target_url: str
    description: str | None 
    signing_secret: str
    is_active: bool
    created_at: datetime 

    model_config = ConfigDict(from_attributes=True)