"""OpenAI 兼容接口适配器：任何提供 /chat/completions 的服务都可以接入。

对应课程：第 06 课（模型 API）、第 12 课（错误处理）、第 23 课（异常归一化）。
SDK 自带重试被关闭，重试统一由模型网关控制，否则预算会失真。
"""

import openai

from opsagent.model.client import Message, ModelError, ModelResponse, Usage


class OpenAICompatClient:
    def __init__(self, *, model: str, api_key: str, base_url: str | None, json_mode: bool):
        self.model = model
        self._json_mode = json_mode
        self._client = openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=0)

    def generate(self, messages: list[Message], timeout: float) -> ModelResponse:
        extra = {"response_format": {"type": "json_object"}} if self._json_mode else {}
        try:
            response = self._client.chat.completions.create(
                model=self.model,
                messages=[{"role": m.role, "content": m.content} for m in messages],
                timeout=timeout,
                **extra,
            )
        except openai.AuthenticationError as exc:
            raise ModelError("AUTHENTICATION") from exc
        except openai.RateLimitError as exc:
            raise ModelError("RATE_LIMIT") from exc
        except openai.APITimeoutError as exc:
            raise ModelError("TIMEOUT") from exc
        except openai.APIConnectionError as exc:
            raise ModelError("CONNECTION") from exc
        except openai.InternalServerError as exc:
            raise ModelError("PROVIDER_ERROR") from exc
        except openai.APIError as exc:
            raise ModelError("INVALID_REQUEST") from exc

        choice = response.choices[0] if response.choices else None
        if choice is None or choice.finish_reason != "stop" or not choice.message.content:
            raise ModelError("INCOMPLETE_RESPONSE")
        usage = response.usage
        return ModelResponse(
            text=choice.message.content,
            model=response.model or self.model,
            usage=Usage(
                usage.prompt_tokens if usage else None,
                usage.completion_tokens if usage else None,
            ),
        )
