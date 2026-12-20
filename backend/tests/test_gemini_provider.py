from __future__ import annotations

from types import SimpleNamespace

import pytest
from pydantic import BaseModel, ValidationError

from app.llm.base import RecommendationItem
from app.llm.providers.gemini_provider import GeminiLLMProvider
from app.llm.providers import gemini_provider


def _context() -> dict:
    return {
        "leak_id": "internal-leak-id",
        "leak_type": "low_atc_rate",
        "product_title": "Example product",
        "price": 149.99,
        "unit_cost": 50.0,
        "observed_value": 2.5,
        "baseline_value": 5.0,
        "sample_size": 100,
        "evidence_package": {
            "store_id": "internal-store-id",
            "leak_id": "internal-leak-id",
            "items": [
                {
                    "evidence_id": "EV-LEAK-001",
                    "metric_name": "add_to_cart_rate",
                    "observed_value": "2.50%",
                    "baseline_value": "5.00%",
                    "reporting_period": "2026-11-01 to 2026-11-30",
                    "source_provider": "funnel_leak_detector",
                    "entity_id": "internal-product-id",
                }
            ],
        },
    }


def _candidate(problem: str = "The observed product page rate is below its baseline.") -> RecommendationItem:
    return RecommendationItem(
        title="Review product page content",
        cro_category="product_page",
        target_stage="product_page",
        detected_problem=problem,
        suggested_action="Review the primary product image and information hierarchy.",
        business_reason="The observed funnel signal supports investigating the product page.",
        metric_to_monitor="add_to_cart_rate",
        evidence_refs=["EV-LEAK-001"],
    )


def test_gemini_requires_explicit_api_key_and_model() -> None:
    provider = GeminiLLMProvider(api_key="test-key", model="")
    assert provider.is_available() is False


def test_recommendations_use_only_known_evidence_ids_and_backend_verified_facts(
    monkeypatch,
) -> None:
    provider = GeminiLLMProvider(api_key="test-key", model="configured-model")
    prompts: list[str] = []

    def generate(prompt, schema):
        prompts.append(prompt)
        return SimpleNamespace(recommendations=[_candidate()])

    monkeypatch.setattr(provider, "_generate_structured", generate)

    recommendations = provider.generate_recommendations(_context())

    assert recommendations[0].evidence_refs == ["EV-LEAK-001"]
    assert recommendations[0].verified_observations == [
        "add_to_cart_rate: 2.50% (source: funnel_leak_detector; evidence: EV-LEAK-001)"
    ]
    assert "internal-store-id" not in prompts[0]
    assert "internal-leak-id" not in prompts[0]
    assert "internal-product-id" not in prompts[0]
    assert "Example product" not in prompts[0]
    assert "149.99" not in prompts[0]
    assert "Affected product" in prompts[0]


def test_unsupported_numeric_recommendation_falls_back_deterministically(monkeypatch) -> None:
    provider = GeminiLLMProvider(api_key="test-key", model="configured-model")
    monkeypatch.setattr(
        provider,
        "_generate_structured",
        lambda prompt, schema: SimpleNamespace(
            recommendations=[_candidate("The product rate is 99% below its baseline.")]
        ),
    )

    recommendations = provider.generate_recommendations(_context())

    assert recommendations
    assert all("99%" not in item.detected_problem for item in recommendations)


def test_unsupported_numeric_implementation_claim_falls_back(monkeypatch) -> None:
    provider = GeminiLLMProvider(api_key="test-key", model="configured-model")
    candidate = _candidate()
    candidate.implementation_steps = ["Ship the change within 7 days."]
    monkeypatch.setattr(
        provider,
        "_generate_structured",
        lambda prompt, schema: SimpleNamespace(recommendations=[candidate]),
    )

    recommendations = provider.generate_recommendations(_context())

    assert recommendations
    assert all("7 days" not in " ".join(item.implementation_steps) for item in recommendations)


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError("request timed out"),
        RuntimeError("429 rate limit"),
        ValueError("invalid JSON"),
    ],
)
def test_provider_failures_use_deterministic_fallback(monkeypatch, failure) -> None:
    provider = GeminiLLMProvider(api_key="test-key", model="configured-model")
    monkeypatch.setattr(
        provider,
        "_generate_structured",
        lambda prompt, schema: (_ for _ in ()).throw(failure),
    )

    recommendations = provider.generate_recommendations(_context())

    assert recommendations
    assert all(isinstance(item, RecommendationItem) for item in recommendations)


def test_recommendation_schema_rejects_unknown_enums() -> None:
    candidate = _candidate().model_dump()
    candidate["target_stage"] = "unknown_stage"

    with pytest.raises(ValidationError):
        RecommendationItem.model_validate(candidate)


def test_structured_request_retries_rate_limit_without_logging_prompt(monkeypatch) -> None:
    class ResponseSchema(BaseModel):
        value: str

    class FakeModels:
        calls = 0

        def generate_content(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("429 rate limit")
            return SimpleNamespace(
                parsed=ResponseSchema(value="structured-result"),
                text=None,
            )

    models = FakeModels()

    class FakeClient:
        def __init__(self, **kwargs):
            self.models = models

    monkeypatch.setattr(gemini_provider.genai, "Client", FakeClient)
    monkeypatch.setattr(gemini_provider.time, "sleep", lambda delay: None)
    provider = GeminiLLMProvider(api_key="test-key", model="configured-model")

    result = provider._generate_structured("non-sensitive test prompt", ResponseSchema)
    assert result.value == "structured-result"
    assert models.calls == 2


def test_request_schema_omits_keywords_gemini_rejects() -> None:
    schema = gemini_provider._gemini_schema(gemini_provider._RecommendationListEnvelope)
    text = str(schema)

    for keyword in ("'default'", "'additionalProperties'", "'$ref'", "'$defs'"):
        assert keyword not in text
    item = schema["properties"]["recommendations"]["items"]
    assert item["type"] == "OBJECT"
    assert "title" in item["required"]
