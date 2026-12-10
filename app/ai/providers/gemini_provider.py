import logging
import re

import httpx

from app.ai.providers.base_provider import BaseProvider, ProviderError

logger = logging.getLogger(__name__)


class GeminiProvider(BaseProvider):
    def __init__(self, api_key: str, model: str, timeout_seconds: float = 8.0):
        normalized_model = (model or "").strip().lower().replace(" ", "-")
        if not api_key or not re.fullmatch(r"[a-zA-Z0-9._-]+", normalized_model):
            raise ProviderError("Configura GEMINI_API_KEY y GEMINI_MODEL.")
        self.api_key = api_key.strip()
        self.model = normalized_model
        self.timeout_seconds = timeout_seconds

    def _uses_thinking_level(self) -> bool:
        return self.model.startswith(("gemini-3.5", "gemini-3.6", "gemini-4"))

    def _base_generation_config(self, *, is_text: bool) -> dict:
        if self._uses_thinking_level():
            return {
                "maxOutputTokens": 4096,
                "thinkingConfig": {"thinkingLevel": "low"},
            }
        config: dict = {
            "maxOutputTokens": 2048 if not is_text else 4096,
            "thinkingConfig": {"thinkingBudget": 0},
        }
        if is_text:
            config["temperature"] = 0.7
        return config

    async def _generate(self, system: str, message: str, generation_config: dict) -> str:
        """Ejecuta una llamada asíncrona unificada a Gemini generateContent."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        headers = {"x-goog-api-key": self.api_key}
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": message}]}],
            "generationConfig": generation_config,
        }
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(url, headers=headers, json=payload)
                if response.status_code == 400 and (
                    "thinkingConfig" in generation_config or "temperature" in generation_config
                ):
                    fallback_config = {
                        k: v for k, v in generation_config.items()
                        if k not in {"thinkingConfig", "temperature"}
                    }
                    payload = {**payload, "generationConfig": fallback_config}
                    response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            candidate = response.json()["candidates"][0]
            finish_reason = candidate.get("finishReason")
            if finish_reason != "STOP":
                logger.warning("Gemini (%s) no terminó con STOP: finishReason=%s", self.model, finish_reason)
                raise ProviderError("Gemini no completó la respuesta.")
            text = "".join(
                part.get("text", "")
                for part in candidate["content"]["parts"]
                if not part.get("thought")
            )
            if not text:
                raise ProviderError("Gemini devolvió una respuesta vacía.")
            return text
        except httpx.HTTPStatusError as exc:
            err_detail = ""
            try:
                err_detail = exc.response.json().get("error", {}).get("message", "")
            except Exception:
                err_detail = exc.response.text[:200]
            logger.warning(
                "Gemini API respondió HTTP %s para modelo %s: %s",
                exc.response.status_code,
                self.model,
                err_detail,
            )
            raise ProviderError("No se pudo obtener una respuesta válida de Gemini.") from None
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            logger.warning("Error llamando a Gemini API (%s): %s", self.model, type(exc).__name__)
            raise ProviderError("No se pudo obtener una respuesta válida de Gemini.") from None

    async def generate_json(self, system: str, message: str, schema: dict) -> str:
        """Llama a la API de Gemini de forma asíncrona solicitando formato JSON."""
        config = self._base_generation_config(is_text=False)
        config["responseMimeType"] = "application/json"
        config["responseJsonSchema"] = schema
        return await self._generate(system=system, message=message, generation_config=config)

    async def generate_text(self, system: str, message: str) -> str:
        """Llama a la API de Gemini de forma asíncrona para generar texto libre conversacional."""
        config = self._base_generation_config(is_text=True)
        text = await self._generate(system=system, message=message, generation_config=config)
        return text.strip()
