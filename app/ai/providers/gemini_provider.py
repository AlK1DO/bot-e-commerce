import logging
import re

import httpx

from app.ai.providers.base_provider import BaseProvider, ProviderError

logger = logging.getLogger(__name__)


class GeminiProvider(BaseProvider):
    def __init__(self, api_key: str, model: str, timeout_seconds: float = 8.0):
        if not api_key or not re.fullmatch(r"[a-zA-Z0-9._-]+", model):
            raise ProviderError("Configura GEMINI_API_KEY y GEMINI_MODEL.")
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds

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
                if response.status_code == 400 and "thinkingConfig" in generation_config:
                    fallback_config = {k: v for k, v in generation_config.items() if k != "thinkingConfig"}
                    payload = {**payload, "generationConfig": fallback_config}
                    response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            candidate = response.json()["candidates"][0]
            if candidate.get("finishReason") != "STOP":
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
            logger.warning("Gemini API respondió HTTP %s para modelo %s.", exc.response.status_code, self.model)
            raise ProviderError("No se pudo obtener una respuesta válida de Gemini.") from None
        except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
            logger.warning("Error llamando a Gemini API (%s): %s", self.model, type(exc).__name__)
            raise ProviderError("No se pudo obtener una respuesta válida de Gemini.") from None

    async def generate_json(self, system: str, message: str, schema: dict) -> str:
        """Llama a la API de Gemini de forma asíncrona solicitando formato JSON."""
        return await self._generate(
            system=system,
            message=message,
            generation_config={
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
                "maxOutputTokens": 2048,
                "thinkingConfig": {"thinkingBudget": 0},
            },
        )

    async def generate_text(self, system: str, message: str) -> str:
        """Llama a la API de Gemini de forma asíncrona para generar texto libre conversacional."""
        text = await self._generate(
            system=system,
            message=message,
            generation_config={
                "temperature": 0.7,
                "maxOutputTokens": 1024,
                "thinkingConfig": {"thinkingBudget": 0},
            },
        )
        return text.strip()
