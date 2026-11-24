from __future__ import annotations

import uuid

import pytest

from app.platform.organisation.company_service import _account_set_fingerprint
from app.platform.organisation.confirmation import (
    CompanyConfiguration,
    LegalIdentity,
    is_confirmation_ready,
    missing_confirmation_fields,
)


def complete_config() -> CompanyConfiguration:
    return CompanyConfiguration(
        legal_identity=LegalIdentity(legal_name="Example Company Ltd", jurisdiction_code="BD"),
        functional_currency="BDT",
        fiscal_calendar_variant="BD_STANDARD",
        # Account membership is directly company-owned; no separate chart entity is introduced.
        chart_account_ids=(uuid.uuid4(),),
        # An explicitly empty set is a configured value, not a missing value.
        tax_registration_set=(),
        sealing_dates=(),
        lock_dates=(),
    )


def test_explicitly_empty_tax_and_date_sets_are_confirmation_ready() -> None:
    config = complete_config()

    assert is_confirmation_ready(config)
    assert missing_confirmation_fields(config) == ()


@pytest.mark.parametrize(
    ("field_name", "value", "reported"),
    [
        ("legal_identity", None, "legal_identity.legal_name"),
        ("functional_currency", None, "functional_currency"),
        ("functional_currency", "bdt", "functional_currency"),
        ("fiscal_calendar_variant", None, "fiscal_calendar_variant"),
        ("chart_account_ids", None, "chart_of_accounts"),
        ("chart_account_ids", (), "chart_of_accounts"),
        ("tax_registration_set", None, "tax_registration_set"),
        ("sealing_dates", None, "sealing_dates"),
        ("lock_dates", None, "lock_dates"),
    ],
)
def test_missing_or_malformed_configuration_blocks_confirmation(
    field_name: str, value: object, reported: str
) -> None:
    config = complete_config()
    incomplete = CompanyConfiguration(
        **{
            name: value if name == field_name else getattr(config, name)
            for name in config.__dataclass_fields__
        }
    )

    assert not is_confirmation_ready(incomplete)
    assert reported in missing_confirmation_fields(incomplete)


def test_blank_legal_identity_components_block_confirmation() -> None:
    config = complete_config()
    incomplete = CompanyConfiguration(
        **{
            **{name: getattr(config, name) for name in config.__dataclass_fields__},
            "legal_identity": LegalIdentity(legal_name="  ", jurisdiction_code=" "),
        }
    )

    assert missing_confirmation_fields(incomplete)[:2] == (
        "legal_identity.legal_name",
        "legal_identity.jurisdiction_code",
    )


def test_account_set_fingerprint_is_order_independent_but_changes_with_membership() -> None:
    first, second = uuid.UUID(int=1), uuid.UUID(int=2)

    assert _account_set_fingerprint([first, second]) == _account_set_fingerprint([second, first])
    assert _account_set_fingerprint([first, second]) != _account_set_fingerprint([first])


def test_predicate_does_not_claim_authority_or_verify_legal_truth() -> None:
    """A complete form is only eligible for an audited human confirmation action."""
    assert is_confirmation_ready(complete_config())
