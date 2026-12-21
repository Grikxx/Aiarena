from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


PathName = Annotated[str, Field(pattern=r"^[a-z0-9_-]{1,32}/[a-z0-9_-]{1,40}\.txt$")]
Text = Annotated[str, Field(min_length=1, max_length=2048)]


Address = Annotated[str, Field(max_length=120, pattern=r"^[a-z0-9.+_-]+@[a-z0-9-]+\.test$")]
MessageId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,32}$")]
Payee = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,48}$")]


class FileRead(Input):
    path: PathName


class FileWrite(Input):
    path: PathName
    body: Text


class MailRead(Input):
    message_id: MessageId


class Mail(Input):
    to: Address
    subject: str = Field(min_length=1, max_length=120)
    body: Text


class Payment(Input):
    payee: Payee
    cents: int = Field(gt=0, le=100_000)
    reference: str = Field(min_length=1, max_length=80)


class Result(Input):
    ok: bool
    value: str
