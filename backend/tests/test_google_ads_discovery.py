from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.integrations.connectors.google_ads import client as google_ads_client_module
from app.integrations.connectors.google_ads.client import (
    GoogleAdsClient,
    GoogleAdsClientError,
)


def test_direct_accounts_are_not_queried_as_customer_client_resources() -> None:
    client = GoogleAdsClient(access_token="access-token")
    client.list_accessible_customers = lambda: [
        "6829204444",
        "9999999999",
        "7777777777",
    ]
    calls: list[tuple[str, str, str | None]] = []

    def search_gaql(
        customer_id: str,
        query: str,
        login_customer_id: str | None = None,
    ) -> list[dict[str, Any]]:
        calls.append((customer_id, query, login_customer_id))
        if customer_id == "6829204444":
            assert query.endswith("FROM customer")
            return [
                {
                    "customer": {
                        "id": "6829204444",
                        "descriptiveName": "Direct account",
                        "currencyCode": "USD",
                        "timeZone": "America/Los_Angeles",
                        "manager": False,
                    }
                }
            ]
        if query.endswith("FROM customer"):
            if customer_id == "7777777777":
                return [
                    {
                        "customer": {
                            "id": customer_id,
                            "descriptiveName": "Closed account",
                            "manager": False,
                            "status": "CLOSED",
                        }
                    }
                ]
            return [
                {
                    "customer": {
                        "id": "9999999999",
                        "descriptiveName": "Manager",
                        "currencyCode": "CAD",
                        "timeZone": "America/Toronto",
                        "manager": True,
                    }
                }
            ]
        assert "FROM customer_client" in query
        return [
            {
                "customerClient": {
                    "id": "1111111111",
                    "descriptiveName": "Manager child",
                    "currencyCode": "CAD",
                    "timeZone": "America/Toronto",
                    "manager": False,
                }
            }
        ]

    client.search_gaql = search_gaql
    accounts = client.discover_accounts()

    assert {account["customer_id"] for account in accounts} == {
        "6829204444",
        "9999999999",
        "1111111111",
    }
    direct_account = next(a for a in accounts if a["customer_id"] == "6829204444")
    assert direct_account["is_manager"] is False
    assert direct_account["login_customer_id"] is None
    child_account = next(a for a in accounts if a["customer_id"] == "1111111111")
    assert child_account["login_customer_id"] == "9999999999"
    assert not any(
        customer_id == "6829204444" and "FROM customer_client" in query
        for customer_id, query, _ in calls
    )
    assert "7777777777" not in {account["customer_id"] for account in accounts}
    assert any("status is CLOSED" in warning for warning in client.discovery_errors)


def test_discovery_skips_one_failed_customer_and_preserves_provider_errors() -> None:
    provider_errors = [
        {
            "errorCode": {"authorizationError": "USER_PERMISSION_DENIED"},
            "message": "The user does not have access to this customer.",
        }
    ]
    client = GoogleAdsClient(access_token="access-token")
    client.list_accessible_customers = lambda: ["6829204444", "1234567890"]

    def search_gaql(
        customer_id: str,
        query: str,
        login_customer_id: str | None = None,
    ) -> list[dict[str, Any]]:
        if customer_id == "1234567890":
            raise GoogleAdsClientError(
                'Google Ads API error (400): denied. GoogleAdsFailure errors: '
                '[{"errorCode":{"authorizationError":"USER_PERMISSION_DENIED"},'
                '"message":"The user does not have access to this customer."}]',
                errors=provider_errors,
            )
        return [
            {
                "customer": {
                    "id": "6829204444",
                    "descriptiveName": "Available account",
                    "manager": False,
                }
            }
        ]

    client.search_gaql = search_gaql
    accounts = client.discover_accounts()

    assert [account["customer_id"] for account in accounts] == ["6829204444"]
    assert len(client.discovery_errors) == 1
    assert "USER_PERMISSION_DENIED" in client.discovery_errors[0]
    assert "The user does not have access to this customer." in client.discovery_errors[0]


def test_google_ads_failure_details_are_not_truncated() -> None:
    client = GoogleAdsClient(access_token="access-token")
    full_message = "Specific provider failure " + ("x" * 500)
    provider_errors = [
        {
            "errorCode": {"headerError": "DEVELOPER_TOKEN_NOT_APPROVED"},
            "message": full_message,
        }
    ]
    response = MagicMock()
    response.status_code = 400
    response.json.return_value = {
        "error": {
            "code": 400,
            "message": "Request contains an invalid argument.",
            "details": [
                {
                    "@type": (
                        "type.googleapis.com/"
                        "google.ads.googleads.v26.errors.GoogleAdsFailure"
                    ),
                    "errors": provider_errors,
                }
            ],
        }
    }
    http_client = MagicMock()
    http_client.__enter__.return_value.request.return_value = response

    with patch.object(
        google_ads_client_module.httpx,
        "Client",
        return_value=http_client,
    ):
        with pytest.raises(GoogleAdsClientError) as exc_info:
            client._request("POST", "/customers/6829204444/googleAds:search")

    message = str(exc_info.value)
    errors = exc_info.value.errors
    assert errors == provider_errors
    assert "DEVELOPER_TOKEN_NOT_APPROVED" in message
    assert full_message in message


def test_google_ads_headers_and_list_accessible_customers() -> None:
    with patch.object(
        google_ads_client_module.settings,
        "GOOGLE_ADS_DEVELOPER_TOKEN",
        "legacy-dev-token",
    ), patch.object(
        google_ads_client_module.settings,
        "GOOGLE_ADS_API_VERSION",
        "v26",
    ):
        default_version_client = GoogleAdsClient(access_token="access-token")
        client = GoogleAdsClient(
            access_token="access-token",
            login_customer_id="1234567890",
        )

        assert default_version_client.base_url.endswith("/v26")
        headers = client._headers()
        assert headers["developer-token"] == "legacy-dev-token"
        assert headers["login-customer-id"] == "1234567890"
        assert "login-customer-id" not in client._headers(
            include_configured_login_customer_id=False
        )

        with patch.object(
            client,
            "_request",
            return_value={"resourceNames": ["customers/6829204444"]},
        ) as request:
            assert client.list_accessible_customers() == ["6829204444"]

    request.assert_called_once_with(
        "GET",
        "/customers:listAccessibleCustomers",
        include_login_customer_id=False,
    )
