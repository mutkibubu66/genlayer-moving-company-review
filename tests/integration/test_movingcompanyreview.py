"""Integration tests for MovingCompanyReview against GLSim (localnet).

Full consensus: leader + validators run the real review flow.
"""

import json

from gltest import get_contract_factory
from gltest.assertions import tx_execution_succeeded

# GLSim has no real LLM key in this environment (no OPENAI/ANTHROPIC key), so
# the consensus review test drives the LLM through GLSim's per-transaction
# mock (validators[0].plugin_config.mock_response.response). The response is
# prose-wrapped JSON, as in the direct tests: GLSim's mock auto-parses a bare
# JSON string into a dict, which the v0.6 text decoder rejects.
MOCK_REVIEW_TEXT = "Review complete.\n" + json.dumps(
    {
        "verdict": "approved",
        "damage_evidence_score": 90,
        "mover_liability_score": 88,
        "compensation_fairness_score": 85,
        "rationale": "Photos show a cracked TV screen and a scratched table; the damage matches rough handling during the move; the $950 claim matches the declared values.",
    }
) + "\nEnd of review."

MOCK_LLM_CONTEXT = {
    "validators": [
        {
            "provider": "glsim",
            "model": "direct",
            "config": {},
            "plugin": "glsim",
            "plugin_config": {
                "mock_response": {
                    "response": {
                        ".*oving-company damage/loss claim review.*": MOCK_REVIEW_TEXT,
                    }
                }
            },
        }
    ]
}

CLAIM_ID = "move-int-001"
CLAIM_ARGS = [
    CLAIM_ID,
    "Dhaka Safe Movers",
    "2026-12-05",
    "55-inch Samsung TV, declared $600, screen cracked; wooden dining table, declared $350, deep scratches on the top surface",
    950,
    "Moved household goods from Dhaka to Satkhira on 2026-12-05. On "
    "delivery the 55-inch TV had a cracked screen and the dining table "
    "had deep scratches. Photos taken at delivery show the damage. "
    "Claim $950 for TV replacement and table repair.",
    "",
]


def test_register_and_count():
    factory = get_contract_factory("MovingCompanyReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    count = contract.get_claim_count(args=[]).call()
    assert int(count) == 1

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert "Dhaka Safe Movers" in claim["mover_company"]
    assert claim["status"] == "pending"
    assert int(claim["total_score"]) == 0


def test_review_reaches_consensus():
    factory = get_contract_factory("MovingCompanyReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.review_claim(args=[CLAIM_ID]).transact(
        transaction_context=MOCK_LLM_CONTEXT
    )
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "reviewed"
    assert int(claim["total_score"]) == 263
    assert claim["verdict"] == "approved"
    assert "Photos" in claim["rationale"]


def test_duplicate_register_fails():
    factory = get_contract_factory("MovingCompanyReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert not tx_execution_succeeded(receipt)


def test_withdraw_claim_flow():
    factory = get_contract_factory("MovingCompanyReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.withdraw_claim(args=[CLAIM_ID]).transact()
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "withdrawn"

    receipt = contract.review_claim(args=[CLAIM_ID]).transact()
    assert not tx_execution_succeeded(receipt)


def test_close_claim_flow():
    factory = get_contract_factory("MovingCompanyReview")
    contract = factory.deploy(args=[])

    receipt = contract.register_claim(args=CLAIM_ARGS).transact()
    assert tx_execution_succeeded(receipt)

    receipt = contract.close_claim(args=[CLAIM_ID]).transact()
    assert tx_execution_succeeded(receipt)

    claim = contract.get_claim(args=[CLAIM_ID]).call()
    assert claim["status"] == "closed"

    receipt = contract.review_claim(args=[CLAIM_ID]).transact()
    assert not tx_execution_succeeded(receipt)
