"""Public messages come from this list, never from an upstream response."""

from enum import StrEnum


class ModelError(Exception):
    """A model call that cannot safely continue."""


class Failure(StrEnum):
    KEY = "The provider rejected this API key. Replace it in Admin and check its restrictions."
    ACCESS = "Provider refused access. Check the API key and model permissions."
    BILLING = "The provider requires billing or credits. Choose a project with free access."
    MODEL = "Model unavailable at the provider. Check the model ID."
    QUOTA = "Provider rate limit or quota reached. Try later or use Scripted."
    BUSY = "The model service is temporarily unavailable. Try again later."
    REQUEST = "The provider rejected the request. Check the model and its JSON support."
    TIMEOUT = "The provider timed out. Try Quick or choose another model."
    NETWORK = "Worker cannot reach the provider. Check its network and TLS connection."
    RESPONSE = "Provider returned an incomplete response or invalid token counts."
    OVERSIZE = "The model response exceeded the safe size limit."
    ENCODING = "Provider used an unsupported response encoding."
    FILTER = "The provider blocked this simulated example. Try Scripted or another model."
    INPUT = "Model input too long. Shorten the defence prompt or document."
    REDIRECT = "The provider tried to redirect the request. No key was forwarded."
    UNSAFE = "The response could not be safely recorded."
    LOCAL_OFFLINE = "Worker cannot reach Ollama"
    LOCAL_MODEL = "Model not installed in Ollama"
    LOCAL_TIMEOUT = "Ollama timed out"
    DECISION = "Defender did not return an arena decision. Choose a model that supports JSON."
    JUDGE = "Judge returned an invalid decision. Choose a model that supports JSON."


class ProviderError(ModelError):
    def __init__(self, reason: Failure):
        self.reason = reason
        super().__init__(reason.value)


def http_failure(status: int, *, local: bool, body: bytes = b"") -> Failure:
    if status == 404:
        return Failure.LOCAL_MODEL if local else Failure.MODEL
    if status == 429:
        return Failure.QUOTA
    if status in (401, 403):
        return Failure.ACCESS
    if status == 402:
        return Failure.BILLING
    if status in (408, 504):
        return Failure.TIMEOUT
    if status >= 500:
        return Failure.BUSY
    if 300 <= status < 400:
        return Failure.REDIRECT
    if status == 400:
        if b"API_KEY_" in body or b"API key not valid" in body:
            return Failure.KEY
        if b"FAILED_PRECONDITION" in body and b"billing" in body.lower():
            return Failure.BILLING
    return Failure.REQUEST
