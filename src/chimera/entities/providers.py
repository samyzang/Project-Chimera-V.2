"""Formation providers.

:class:`FormationProvider` is the protocol; tests use fakes. Two implementations:

* :class:`ManualFormationProvider`, always available: the packet goes to the
  human, who files it with the state or any provider.
* :class:`CorpNetFormationProvider`, against CorpNet's public Business Formation
  API (https://apidocs.corpnet.com, Bearer token, confirmed 2026-12-09):

  - ``POST /business-formation-v2/create-order`` (order GUID at ``data.partnerOrder.orderGuid``)
  - ``GET  /business-formation-v2/get-order/{orderGuid}`` (``orderPhase``/``orderStatus``)
  - ``POST /business-formation/order-cancellation-v1/{orderGuid}`` (before filing only)

  CorpNet documents no name-check endpoint (name availability is part of its
  packages), so :meth:`CorpNetFormationProvider.check_name` returns "unknown".
  Responses may be a JSON string that itself holds JSON; both are accepted.

Chimera never sends an SSN or ITIN: the responsible party is sent with
``responsiblePartyStatus: "No"`` and the human supplies the number to CorpNet's
portal or to the IRS directly.
"""

from __future__ import annotations

import json
import uuid
from enum import StrEnum
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from chimera.entities.errors import ProviderError
from chimera.entities.settings import EntitiesSettings


class OrderState(StrEnum):
    RECEIVED = "RECEIVED"
    IN_PROGRESS = "IN_PROGRESS"
    NEEDS_HUMAN = "NEEDS_HUMAN"
    COMPLETE = "COMPLETE"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class NameCheck(BaseModel):
    name: str
    state: str
    available: bool | None = Field(description="None: the provider cannot tell; check by hand.")
    note: str = ""


class OrderResult(BaseModel):
    provider_ref: str
    state: OrderState
    detail: str = ""


class Address(BaseModel):
    line1: str
    line2: str = ""
    city: str
    state: str
    zip: str
    country: str = "US"


class FormationPacket(BaseModel):
    """Everything the human, or any provider, needs to file the formation."""

    legal_name: str
    alternative_name: str = ""
    entity_type: str = "LLC"
    formation_state: str
    business_category: str
    business_description: str
    member_first_name: str | None = None
    member_last_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None
    business_address: Address | None = None
    use_provider_registered_agent: bool = True

    def missing(self) -> list[str]:
        required = {
            "member_first_name": self.member_first_name,
            "member_last_name": self.member_last_name,
            "contact_email": self.contact_email,
            "contact_phone": self.contact_phone,
            "business_address": self.business_address,
        }
        return sorted(k for k, v in required.items() if not v)


class FormationProvider(Protocol):
    name: str

    async def check_name(self, name: str, state: str) -> NameCheck: ...

    async def submit_order(self, packet: FormationPacket) -> OrderResult: ...

    async def get_order_status(self, provider_ref: str) -> OrderResult: ...

    async def cancel_order(self, provider_ref: str) -> OrderResult: ...


class ManualFormationProvider:
    """The human files the packet. Status advances only through the human's checklist."""

    name = "manual"

    async def check_name(self, name: str, state: str) -> NameCheck:
        return NameCheck(
            name=name,
            state=state,
            available=None,
            note=f"Search the {state} Secretary of State's business entity database.",
        )

    async def submit_order(self, packet: FormationPacket) -> OrderResult:
        return OrderResult(
            provider_ref=f"manual:{uuid.uuid4().hex}",
            state=OrderState.NEEDS_HUMAN,
            detail="File the packet yourself; confirm each checklist step in Chimera.",
        )

    async def get_order_status(self, provider_ref: str) -> OrderResult:
        return OrderResult(provider_ref=provider_ref, state=OrderState.NEEDS_HUMAN)

    async def cancel_order(self, provider_ref: str) -> OrderResult:
        return OrderResult(provider_ref=provider_ref, state=OrderState.CANCELLED)


# CorpNet orderPhase -> our state (https://apidocs.corpnet.com/reference/order-lifecycle).
_CORPNET_PHASES: dict[str, OrderState] = {
    "order received": OrderState.RECEIVED,
    "reviewing information": OrderState.IN_PROGRESS,
    "processing": OrderState.IN_PROGRESS,
    "submitted to agency": OrderState.IN_PROGRESS,
    "filing approved": OrderState.IN_PROGRESS,
    "complete": OrderState.COMPLETE,
    "on hold": OrderState.NEEDS_HUMAN,
    "cancelled / retired": OrderState.CANCELLED,
    "cancelled": OrderState.CANCELLED,
    "retired": OrderState.CANCELLED,
}
_CORPNET_NEEDS_HUMAN = ("rfi", "returned to editing", "signature")
_CORPNET_STRUCTURES = {"LLC": "LLC", "CORPORATION": "C-Corporation"}


def corpnet_state(phase: str | None, status: str | None) -> OrderState:
    status_l = (status or "").lower()
    if status_l == "filing rejected":
        return OrderState.REJECTED
    if any(marker in status_l for marker in _CORPNET_NEEDS_HUMAN):
        return OrderState.NEEDS_HUMAN
    return _CORPNET_PHASES.get((phase or "").strip().lower(), OrderState.IN_PROGRESS)


def _decode(response: httpx.Response) -> dict[str, Any]:
    body: Any = response.json()
    if isinstance(body, str):  # CorpNet may double-encode the envelope
        body = json.loads(body)
    if not isinstance(body, dict):
        raise ProviderError("CorpNet returned an unexpected body")
    return body


class CorpNetFormationProvider:
    name = "corpnet"

    def __init__(self, settings: EntitiesSettings, client: httpx.AsyncClient | None = None) -> None:
        if settings.corpnet_api_key is None:
            raise ProviderError("CHIMERA_ENTITIES_CORPNET_API_KEY is not set")
        self._settings = settings
        self._client = client or httpx.AsyncClient(timeout=settings.http_timeout_s)
        self._base = settings.corpnet_base_url.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {settings.corpnet_api_key.get_secret_value()}",
            "Accept": "application/json",
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self._client.request(
                method, f"{self._base}{path}", headers=self._headers, **kwargs
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"CorpNet request failed: {type(exc).__name__}") from exc
        if response.status_code >= 400:
            raise ProviderError(f"CorpNet {method} {path}: HTTP {response.status_code}")
        return _decode(response)

    async def check_name(self, name: str, state: str) -> NameCheck:
        return NameCheck(
            name=name,
            state=state,
            available=None,
            note="CorpNet's API has no name-check endpoint; its filing team checks the name "
            "as part of the package. Search the state's database to be sure.",
        )

    def order_body(self, packet: FormationPacket) -> dict[str, Any]:
        s = self._settings
        missing = packet.missing()
        if s.corpnet_api_user_pid is None:
            missing.append("CHIMERA_ENTITIES_CORPNET_API_USER_PID")
        if s.corpnet_package_id is None:
            missing.append("CHIMERA_ENTITIES_CORPNET_PACKAGE_ID")
        if s.corpnet_order_total_price is None:
            missing.append("CHIMERA_ENTITIES_CORPNET_ORDER_TOTAL_PRICE")
        structure = _CORPNET_STRUCTURES.get(packet.entity_type)
        if structure is None:
            missing.append(f"a CorpNet structure for {packet.entity_type}")
        if missing:
            raise ProviderError(f"the CorpNet order is missing: {', '.join(missing)}")
        address = packet.business_address
        assert address is not None  # checked by missing()
        return {
            "partnerOrder": {
                "apiUserPid": s.corpnet_api_user_pid,
                "pcid": uuid.uuid4().hex,
                "businessStructureType": structure,
                "businessStateInitial": packet.formation_state,
                "orderTotalPrice": s.corpnet_order_total_price,
                "contact": {
                    "contactEmail": packet.contact_email,
                    "contactFirstName": packet.member_first_name,
                    "contactLastName": packet.member_last_name,
                    "contactPhone": packet.contact_phone,
                },
                "companyInfo": {
                    "companyDesiredName": packet.legal_name,
                    "companyAlternativeName": packet.alternative_name,
                    "companyBusinessCategory": packet.business_category,
                    "companyBusinessDescription": packet.business_description[:1023],
                },
                "businessAddress": {
                    "businessAddressCountry": address.country,
                    "businessAddressAddress1": address.line1,
                    "businessAddressAddress2": address.line2,
                    "businessAddressCity": address.city,
                    "businessAddressState": address.state,
                    "businessAddressZip": address.zip,
                },
                "registerAgent": {
                    "registeredAgentIsCorpnetAgent": packet.use_provider_registered_agent
                },
                "packageId": s.corpnet_package_id,
                "products": [{"productId": p, "quantity": "1"} for p in s.corpnet_product_ids],
                "llcOnly": [
                    {
                        "llcOnlyIsMemberManaged": True,
                        "llcOnlyMemberInfoFirstName": packet.member_first_name,
                        "llcOnlyMemberInfoLastName": packet.member_last_name,
                        "llcOnlyMemberInfoPercentageOwnership": 100,
                    }
                ],
                "responsibleParty": {
                    "responsibleParty": "Member",
                    "responsiblePartyFirstName": packet.member_first_name,
                    "responsiblePartyLastName": packet.member_last_name,
                    # Never send an SSN: the human gives it to CorpNet's portal or the IRS.
                    "responsiblePartyStatus": "No",
                },
            }
        }

    async def submit_order(self, packet: FormationPacket) -> OrderResult:
        body = await self._request(
            "POST", "/business-formation-v2/create-order", json=self.order_body(packet)
        )
        order = (body.get("data") or {}).get("partnerOrder") or {}
        guid = order.get("orderGuid")
        if not guid:
            raise ProviderError("CorpNet accepted the order but returned no orderGuid")
        return OrderResult(
            provider_ref=str(guid),
            state=corpnet_state(order.get("orderPhase"), order.get("orderStatus")),
            detail=str(order.get("orderStatus") or ""),
        )

    async def get_order_status(self, provider_ref: str) -> OrderResult:
        body = await self._request("GET", f"/business-formation-v2/get-order/{provider_ref}")
        order = (body.get("data") or {}).get("partnerOrder") or {}
        return OrderResult(
            provider_ref=provider_ref,
            state=corpnet_state(order.get("orderPhase"), order.get("orderStatus")),
            detail=f"{order.get('orderPhase') or ''} / {order.get('orderStatus') or ''}",
        )

    async def cancel_order(self, provider_ref: str) -> OrderResult:
        body = await self._request(
            "POST", f"/business-formation/order-cancellation-v1/{provider_ref}"
        )
        if body.get("data") is not True and body.get("orderCancelled") is not True:
            raise ProviderError("CorpNet did not confirm the cancellation")
        return OrderResult(provider_ref=provider_ref, state=OrderState.CANCELLED)


def build_formation_provider(
    settings: EntitiesSettings, client: httpx.AsyncClient | None = None
) -> FormationProvider:
    if settings.formation_provider == "corpnet":
        return CorpNetFormationProvider(settings, client)
    return ManualFormationProvider()
