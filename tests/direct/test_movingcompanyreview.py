import json

import pytest

MOCK_REVIEW = {
    "verdict": "approved",
    "damage_evidence_score": 90,
    "mover_liability_score": 88,
    "compensation_fairness_score": 85,
    "rationale": "Photos show a cracked TV screen and a scratched table; the damage matches rough handling during the move; the $950 claim matches the declared values.",
}


def _register(contract, claim_id="move-001"):
    return contract.register_claim(
        claim_id,
        "Dhaka Safe Movers",
        "2026-12-05",
        "55-inch Samsung TV, declared $600, screen cracked; wooden dining table, declared $350, deep scratches on the top surface",
        950,
        "Moved household goods from Dhaka to Satkhira on 2026-12-05. On "
        "delivery the 55-inch TV had a cracked screen and the dining table "
        "had deep scratches. Photos taken at delivery show the damage. "
        "Claim $950 for TV replacement and table repair.",
        "",
    )


def _mock_sources(direct_vm):
    direct_vm.mock_llm(
        r".*oving-company damage/loss claim review.*",
        # Deliberately wrapped in prose: direct-mode mocks auto-parse a bare
        # JSON string into a dict, which the v0.6 text decoder rejects; the
        # contract's defensive parser extracts the {...} block either way.
        "Review complete.\n" + json.dumps(MOCK_REVIEW) + "\nEnd of review.",
    )


def test_register_and_get(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice

    _register(contract)
    assert contract.get_claim_count() == 1
    claim = contract.get_claim("move-001")
    assert "Dhaka Safe Movers" in claim["mover_company"]
    assert claim["move_date"] == "2026-12-05"
    assert claim["status"] == "pending"
    assert claim["total_score"] == 0
    assert claim["verdict"] == "unreviewed"
    assert claim["claim_amount_usd"] == 950
    assert contract.get_claim_ids() == ["move-001"] or list(contract.get_claim_ids()) == ["move-001"]


def test_register_duplicate_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice

    _register(contract)
    with direct_vm.expect_revert("already exists"):
        _register(contract)


def test_register_empty_claim_id_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("must not be empty"):
        contract.register_claim(
            "", "Dhaka Safe Movers", "2026-12-05",
            "TV, declared $600", 600, "TV cracked.", "",
        )


def test_register_no_evidence_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Evidence text or evidence URL"):
        contract.register_claim(
            "move-no-ev", "Dhaka Safe Movers", "2026-12-05",
            "TV, declared $600", 600, "", "",
        )


def test_review_with_mocked_llm(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice
    _mock_sources(direct_vm)

    _register(contract)
    result = contract.review_claim("move-001")

    assert result["verdict"] == "approved"
    assert result["damage_evidence_score"] == 90
    assert result["mover_liability_score"] == 88
    assert result["compensation_fairness_score"] == 85
    assert result["total_score"] == 263

    claim = contract.get_claim("move-001")
    assert claim["status"] == "reviewed"
    assert claim["total_score"] == 263
    assert claim["verdict"] == "approved"
    assert "Photos" in claim["rationale"]


def test_review_verdict_band_derived_when_llm_omits_it(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice
    direct_vm.mock_llm(
        r".*oving-company damage/loss claim review.*",
        "Review complete.\n" + json.dumps({
            "damage_evidence_score": 30,
            "mover_liability_score": 40,
            "compensation_fairness_score": 35,
            "rationale": "No photos, no inventory list; scratches look old and pre-existing; the claim is inflated above the items' value.",
        }) + "\nEnd of review.",
    )

    _register(contract)
    result = contract.review_claim("move-001")

    assert result["total_score"] == 105
    assert result["verdict"] == "denied"


def test_review_unknown_reverts(direct_vm, direct_deploy, direct_alice):
    contract = direct_deploy("contracts/movingcompanyreview.py")
    direct_vm.sender = direct_alice

    with direct_vm.expect_revert("Unknown claim"):
        contract.review_claim("move-missing")


def test_close_claim_owner_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/movingcompanyreview.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only owner"):
        contract.close_claim("move-001")

    direct_vm.sender = direct_alice
    contract.close_claim("move-001")
    assert contract.get_claim("move-001")["status"] == "closed"

    with direct_vm.expect_revert("already closed"):
        contract.close_claim("move-001")

    with direct_vm.expect_revert("is closed"):
        contract.review_claim("move-001")


def test_withdraw_claim_submitter_only(direct_vm, direct_deploy, direct_alice, direct_bob):
    direct_vm.sender = direct_alice
    contract = direct_deploy("contracts/movingcompanyreview.py")
    _register(contract)

    direct_vm.sender = direct_bob
    with direct_vm.expect_revert("Only the submitter"):
        contract.withdraw_claim("move-001")

    direct_vm.sender = direct_alice
    contract.withdraw_claim("move-001")
    assert contract.get_claim("move-001")["status"] == "withdrawn"

    with direct_vm.expect_revert("is withdrawn"):
        contract.review_claim("move-001")

    with direct_vm.expect_revert("Only an open claim"):
        contract.withdraw_claim("move-001")
