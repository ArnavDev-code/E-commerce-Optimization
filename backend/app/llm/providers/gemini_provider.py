"""Gemini LLM Provider using the official google-genai Python SDK with structured JSON output."""

from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types
from pydantic import BaseModel, ConfigDict, Field

from app.config import get_settings
from app.llm.base import (
    BaseLLMProvider,
    ConfirmedObservation,
    DiagnosisOutput,
    RecommendationItem,
)
from app.llm.providers.fallback import FallbackLLMProvider

logger = logging.getLogger(__name__)

PROMPT_VERSION = "cro_v2_phase6"


class _RecommendationListEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommendations: List[RecommendationItem] = Field(min_length=1, max_length=3)


def _gemini_schema(model: type[BaseModel]) -> Dict[str, Any]:
    """Convert a Pydantic model into the schema subset the Gemini API accepts.

    Gemini rejects ``default`` and ``additionalProperties`` and has no ``$ref``.
    The strict rules are still enforced when the reply is validated by Pydantic.
    """
    root = model.model_json_schema()
    definitions = root.get("$defs", {})

    def convert(node: Dict[str, Any]) -> Dict[str, Any]:
        if "$ref" in node:
            node = definitions[node["$ref"].rsplit("/", 1)[-1]]
        schema: Dict[str, Any] = {"type": node.get("type", "string").upper()}
        if "enum" in node:
            schema["enum"] = node["enum"]
        if "items" in node:
            schema["items"] = convert(node["items"])
        if "properties" in node:
            schema["properties"] = {k: convert(v) for k, v in node["properties"].items()}
            # Ask for every field so optional sections are not silently skipped.
            schema["required"] = list(node["properties"])
        return schema

    return convert(root)


class GeminiLLMProvider(BaseLLMProvider):
    """Integrates Google Gemini API via google-genai SDK with strict schema validation and fallback."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: Optional[int] = None,
        max_retries: int = 2,
    ):
        settings = get_settings()
        self.api_key = api_key if api_key is not None else settings.GEMINI_API_KEY
        self.model = model or settings.GEMINI_MODEL or settings.LLM_MODEL
        self.timeout_seconds = timeout_seconds or settings.GEMINI_TIMEOUT_SECONDS or 30
        self.max_retries = max_retries
        self._fallback = FallbackLLMProvider()

    @property
    def provider_name(self) -> str:
        return "gemini"

    def is_available(self) -> bool:
        return bool(self.api_key and self.api_key.strip() and self.model and self.model.strip())

    @staticmethod
    def _prompt_evidence(context: Dict[str, Any]) -> Dict[str, Any]:
        """Minimize merchant identifiers and raw product details in the Gemini prompt."""
        safe_context = dict(context)
        for key in ("leak_id", "store_id", "merchant_id", "product_id"):
            safe_context.pop(key, None)
        safe_context["product_title"] = (
            "Storewide aggregate"
            if safe_context.get("affected_scope") == "store"
            else "Affected product"
        )
        for key in ("product_type", "price", "unit_cost"):
            safe_context.pop(key, None)
        safe_context.pop("reason", None)
        package = safe_context.get("evidence_package")
        if isinstance(package, dict):
            safe_package = dict(package)
            for key in ("store_id", "leak_id", "merchant_id"):
                safe_package.pop(key, None)
            safe_items = []
            for item in safe_package.get("items", []):
                if isinstance(item, dict):
                    safe_item = dict(item)
                    safe_item.pop("entity_id", None)
                    if safe_item.get("source_provider") == "shopify":
                        safe_item["entity_label"] = "Affected product"
                    safe_items.append(safe_item)
            safe_package["items"] = safe_items
            safe_context["evidence_package"] = safe_package
        return safe_context

    def _generate_structured(self, prompt: str, response_schema: type[BaseModel]) -> Any:
        client = genai.Client(
            api_key=self.api_key.strip(),
            http_options={"timeout": self.timeout_seconds * 1000},
        )
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_gemini_schema(response_schema),
            temperature=0.2,
        )

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                response = client.models.generate_content(
                    model=self.model,
                    contents=prompt,
                    config=config,
                )
                if isinstance(getattr(response, "parsed", None), response_schema):
                    return response.parsed
                raw_text = getattr(response, "text", None)
                if not raw_text:
                    raise ValueError("Empty response text from Gemini")
                return response_schema.model_validate_json(raw_text)
            except Exception as exc:
                last_exc = exc
                err_str = str(exc).lower()
                is_transient = any(
                    tok in err_str for tok in ("429", "rate", "quota", "timeout", "503", "unavailable")
                )
                if is_transient and attempt < self.max_retries:
                    time.sleep(min(1.0 * (attempt + 1), 2.0))
                    continue
                break

        assert last_exc is not None
        raise last_exc

    def diagnose_leak(self, context: Dict[str, Any]) -> DiagnosisOutput:
        if not self.is_available():
            return self._fallback.diagnose_leak(context)

        prompt = (
            "You are an expert Shopify CRO and e-commerce analytics diagnostician.\n"
            "Analyze the aggregated, anonymized evidence package below and generate a structured diagnosis.\n\n"
            "CRITICAL CONSTRAINTS:\n"
            "1. NEVER invent or fabricate metrics, conversion rates, spend, margins, or uplift.\n"
            "2. STRICTLY separate verified facts ('observations') from speculative hypotheses ('hypotheses').\n"
            "3. Reference available evidence IDs (e.g. EV-LEAK-001, EV-SHP-MARGIN) in supporting signals.\n"
            "4. If insufficient evidence exists, state what is missing in 'missing_information'.\n\n"
            "5. Do not infer campaign-to-product or campaign-to-landing-page relationships unless an explicit mapping is present.\n"
            "6. Write no digits except values copied exactly from the evidence.\n\n"
            f"AGGREGATED EVIDENCE CONTEXT:\n{json.dumps(self._prompt_evidence(context), indent=2, default=str)}"
        )

        try:
            output = self._generate_structured(prompt, DiagnosisOutput)
            trusted_context = self._prompt_evidence(context)
            trusted_numbers = set(
                re.findall(
                    r"(?<![A-Za-z])\d+(?:\.\d+)?",
                    json.dumps(trusted_context, sort_keys=True, default=str),
                )
            )
            generated_text = json.dumps(output.model_dump(), sort_keys=True)
            generated_numbers = set(
                re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?", generated_text)
            )
            if not generated_numbers.issubset(trusted_numbers):
                raise ValueError("Gemini diagnosis included an unsupported numeric claim")

            evidence_package = context.get("evidence_package")
            raw_items = evidence_package.get("items", []) if isinstance(evidence_package, dict) else []
            leak_evidence = next(
                (
                    item
                    for item in raw_items
                    if isinstance(item, dict) and item.get("evidence_id") == "EV-LEAK-001"
                ),
                None,
            )
            if not leak_evidence:
                raise ValueError("No verified leak evidence is available for Gemini diagnosis")
            output.observations = [
                ConfirmedObservation(
                    metric=str(leak_evidence.get("metric_name") or context.get("metric_affected")),
                    observed_value=str(leak_evidence.get("observed_value")),
                    baseline_value=str(leak_evidence.get("baseline_value") or "Unavailable"),
                    sample_size=int(leak_evidence.get("sample_size") or context.get("sample_size") or 0),
                    context=f"Verified by backend analytics; evidence reference EV-LEAK-001.",
                )
            ]
            return output
        except Exception as exc:
            # Never log prompt contents or API keys
            logger.warning("Gemini diagnosis failed (%s); falling back to deterministic engine.", type(exc).__name__)
            return self._fallback.diagnose_leak(context)

    def generate_recommendations(self, context: Dict[str, Any]) -> List[RecommendationItem]:
        if not self.is_available():
            return self._fallback.generate_recommendations(context)

        prompt = (
            "You are an expert Shopify conversion rate optimization (CRO) engineer.\n"
            "Generate 1 to 3 evidence-backed CRO recommendations for the aggregated store evidence below.\n\n"
            "CRITICAL CONSTRAINTS:\n"
            "1. NEVER invent metrics, revenue gains, conversion uplift percentages, or statistical significance.\n"
            "2. Reference exact evidence IDs from the evidence package in 'evidence_refs'.\n"
            "3. Strictly separate verified observations from potential explanations.\n"
            "4. Include concrete implementation steps, control vs treatment experience, primary & secondary KPIs, and missing data.\n"
            "5. Do not recommend modifying Shopify prices or ad budgets automatically.\n\n"
            "6. Do not claim paid-campaign/landing-page relationships without an explicit mapping in the evidence.\n"
            "7. Write no digits except values copied exactly from the evidence: no numbered lists, durations, "
            "sample-size targets or percentages of your own.\n\n"
            f"AGGREGATED EVIDENCE CONTEXT:\n{json.dumps(self._prompt_evidence(context), indent=2, default=str)}"
        )

        try:
            envelope = self._generate_structured(prompt, _RecommendationListEnvelope)
            if not envelope.recommendations:
                raise ValueError("Gemini returned empty recommendations list")
            evidence_package = context.get("evidence_package")
            raw_items = evidence_package.get("items", []) if isinstance(evidence_package, dict) else []
            evidence_by_id = {
                item["evidence_id"]: item
                for item in raw_items
                if isinstance(item, dict) and isinstance(item.get("evidence_id"), str)
            }
            if not evidence_by_id:
                raise ValueError("No verifiable evidence is available for Gemini recommendations")

            trusted_text = json.dumps(self._prompt_evidence(context), sort_keys=True, default=str)
            trusted_numbers = set(re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?", trusted_text))
            for recommendation in envelope.recommendations:
                valid_refs = [
                    ref for ref in recommendation.evidence_refs if ref in evidence_by_id
                ]
                if not valid_refs or len(valid_refs) != len(recommendation.evidence_refs):
                    raise ValueError("Gemini recommendation referenced unavailable evidence")
                generated_text = json.dumps(
                    recommendation.model_dump(exclude={"evidence_refs"}),
                    sort_keys=True,
                )
                generated_numbers = set(
                    re.findall(r"(?<![A-Za-z])\d+(?:\.\d+)?", generated_text)
                )
                if not generated_numbers.issubset(trusted_numbers):
                    raise ValueError("Gemini recommendation included an unsupported numeric claim")

                recommendation.evidence_refs = valid_refs
                recommendation.verified_observations = [
                    (
                        f"{evidence_by_id[ref].get('metric_name')}: "
                        f"{evidence_by_id[ref].get('observed_value')} "
                        f"(source: {evidence_by_id[ref].get('source_provider')}; "
                        f"evidence: {ref})"
                    )
                    for ref in valid_refs
                ]
            return envelope.recommendations
        except Exception as exc:
            logger.warning("Gemini recommendation generation failed (%s); falling back to deterministic engine.", type(exc).__name__)
            return self._fallback.generate_recommendations(context)
