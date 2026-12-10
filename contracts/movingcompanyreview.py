# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }

"""MovingCompanyReview - moving-company damage/loss claim review by GenLayer consensus.

A customer who hired a moving company wants to know whether their damage or
loss claim is justified before pressing the mover for compensation. Anyone
registers a claim with the mover company name, the move date, the list of
damaged or lost items with declared values, the claim amount (whole USD),
and the evidence text and/or a URL to the evidence (photos, inventory list,
condition report). Anyone triggers a review. The leader fetches the evidence
(stored text, plus the linked page when a URL is given) and an LLM reviews
the claim, returning strict JSON with a verdict (approved / partial /
denied), scores 0-100 for damage-evidence strength, mover liability and
compensation fairness, and a short rationale; the total is the deterministic
sum of the three scores (0-300). Every validator independently re-fetches
the same evidence and re-runs the review; consensus accepts only when the
verdict matches exactly AND the total scores agree within +/-10 points, so
no single leader can set a verdict alone. The owner can close a claim; the
submitter can withdraw their own open claim. No money moves in this
contract - no GEN transfers, no payments.

Written for the GenLayer v0.6 SDK (py-genlayer:kzybg95x...): storage types and
the storage decorator come from genlayer.storage, the sender is
gl.message.sender_address, and consensus uses gl.vm.run_nondet.
"""

import json
import re
from dataclasses import dataclass

import genlayer as gl
from genlayer import Address, u256
from genlayer.storage import DynArray, TreeMap, allow as allow_storage

ERROR_EXPECTED = "[EXPECTED]"
ERROR_EXTERNAL = "[EXTERNAL]"
ERROR_TRANSIENT = "[TRANSIENT]"
ERROR_LLM = "[LLM_ERROR]"

MAX_EVIDENCE_CHARS = 6000
PAGE_CHARS = 6000

VERDICTS = ("approved", "partial", "denied")


def _verdict_band(total: int) -> str:
    if total >= 240:
        return "approved"
    if total >= 150:
        return "partial"
    return "denied"


def _clamp_score(value: int) -> int:
    if value < 0:
        return 0
    if value > 100:
        return 100
    return value


def _parse_score(analysis: dict, key: str, alts: tuple) -> int:
    """Extract one 0-100 score from an LLM response, defensively."""
    raw = analysis.get(key)
    if raw is None:
        for alt in alts:
            if alt in analysis:
                raw = analysis[alt]
                break
    if raw is None:
        raise gl.vm.UserError(f"{ERROR_LLM} Missing '{key}'. Keys: {list(analysis.keys())}")
    try:
        return _clamp_score(int(round(float(str(raw).strip()))))
    except (ValueError, TypeError):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-numeric '{key}': {raw}")


def _parse_review(analysis) -> dict:
    """Parse verdict, three scores and rationale from an LLM response."""
    if isinstance(analysis, str):
        first = analysis.find("{")
        last = analysis.rfind("}")
        if first < 0 or last < 0 or last <= first:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM returned no JSON object")
        text = analysis[first : last + 1]
        text = re.sub(r",(?!\s*?[\{\[\"\'\w])", "", text)
        try:
            analysis = json.loads(text)
        except Exception as e:
            raise gl.vm.UserError(f"{ERROR_LLM} LLM JSON unparseable: {e}")
    if not isinstance(analysis, dict):
        raise gl.vm.UserError(f"{ERROR_LLM} Non-dict LLM response: {type(analysis)}")
    evidence_score = _parse_score(analysis, "damage_evidence_score", ("evidence_strength", "damage_evidence", "evidence"))
    liability_score = _parse_score(analysis, "mover_liability_score", ("liability", "mover_liability"))
    fairness_score = _parse_score(analysis, "compensation_fairness_score", ("compensation_fairness", "fairness", "compensation"))
    total = evidence_score + liability_score + fairness_score
    verdict = analysis.get("verdict", "")
    if verdict is None:
        verdict = ""
    verdict = str(verdict).strip().lower()
    if verdict not in VERDICTS:
        verdict = _verdict_band(total)
    rationale = analysis.get("rationale", "")
    if rationale is None:
        rationale = ""
    rationale = str(rationale)[:500]
    return {
        "verdict": verdict,
        "damage_evidence_score": evidence_score,
        "mover_liability_score": liability_score,
        "compensation_fairness_score": fairness_score,
        "total_score": total,
        "rationale": rationale,
    }


def _result_message(res) -> str:
    """Message text of a leader Result (UserError carries .data, VMError .message)."""
    if hasattr(res, "data"):
        return str(res.data)
    if hasattr(res, "message"):
        return str(res.message)
    return str(res)


def _handle_leader_error(leaders_res, leader_fn) -> bool:
    leader_msg = _result_message(leaders_res)
    try:
        leader_fn()
        return False
    except gl.vm.UserError as e:
        validator_msg = str(e.data) if hasattr(e, "data") else str(e)
        if validator_msg.startswith(ERROR_EXPECTED) or validator_msg.startswith(ERROR_EXTERNAL):
            return validator_msg == leader_msg
        if validator_msg.startswith(ERROR_TRANSIENT) and leader_msg.startswith(ERROR_TRANSIENT):
            return True
        return False
    except Exception:
        return False


@allow_storage
@dataclass
class MovingCompanyClaim:
    submitter: Address
    mover_company: str
    move_date: str
    items_list: str
    claim_amount_usd: u256
    evidence_text: str
    evidence_url: str
    status: str
    verdict: str
    damage_evidence_score: u256
    mover_liability_score: u256
    compensation_fairness_score: u256
    total_score: u256
    rationale: str


class MovingCompanyReview(gl.contract.Contract):
    owner: Address
    claims: TreeMap[str, MovingCompanyClaim]
    claim_ids: DynArray[str]
    claim_count: u256

    def __init__(self):
        self.owner = gl.message.sender_address
        self.claim_count = u256(0)

    def _fetch_page(self, url: str) -> str:
        """Fetch one URL, classifying failures for consensus."""
        res = gl.nondet.web.get(url)
        if res.status == 200:
            pass
        elif 400 <= res.status < 500:
            raise gl.vm.UserError(f"{ERROR_EXTERNAL} URL returned {res.status}: {url}")
        else:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} URL returned {res.status}: {url}")
        try:
            return res.body.decode("utf-8", errors="ignore")[:PAGE_CHARS]
        except Exception:
            raise gl.vm.UserError(f"{ERROR_TRANSIENT} Page undecodable: {url}")

    @gl.public.write
    def register_claim(
        self,
        claim_id: str,
        mover_company: str,
        move_date: str,
        items_list: str,
        claim_amount_usd: u256,
        evidence_text: str,
        evidence_url: str,
    ) -> str:
        if claim_id is None or claim_id.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} claim_id must not be empty")
        if mover_company is None or mover_company.strip() == "":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} mover_company must not be empty")
        if claim_id in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim already exists: {claim_id}")
        has_evidence = evidence_text.strip() != "" or evidence_url.strip() != ""
        if not has_evidence:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Evidence text or evidence URL is required")
        claim = MovingCompanyClaim(
            submitter=gl.message.sender_address,
            mover_company=mover_company,
            move_date=move_date,
            items_list=items_list,
            claim_amount_usd=claim_amount_usd,
            evidence_text=evidence_text,
            evidence_url=evidence_url,
            status="pending",
            verdict="unreviewed",
            damage_evidence_score=u256(0),
            mover_liability_score=u256(0),
            compensation_fairness_score=u256(0),
            total_score=u256(0),
            rationale="",
        )
        self.claims[claim_id] = claim
        self.claim_ids.append(claim_id)
        self.claim_count = self.claim_count + u256(1)
        return claim_id

    @gl.public.write
    def review_claim(self, claim_id: str) -> dict:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if claim.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim is closed: {claim_id}")
        if claim.status == "withdrawn":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim is withdrawn: {claim_id}")
        # Copy plain values out of storage: the nondet closures must only
        # capture plain data, never a storage-backed object.
        mover_company = claim.mover_company
        move_date = claim.move_date
        items_list = claim.items_list
        claim_amount_usd = claim.claim_amount_usd
        evidence_text = claim.evidence_text
        evidence_url = claim.evidence_url

        def leader_fn():
            evidence_parts = []
            evidence_parts.append("MOVER COMPANY:\n" + mover_company[:MAX_EVIDENCE_CHARS])
            if move_date.strip() != "":
                evidence_parts.append("MOVE DATE:\n" + move_date[:MAX_EVIDENCE_CHARS])
            if items_list.strip() != "":
                evidence_parts.append("DAMAGED OR LOST ITEMS WITH DECLARED VALUES:\n" + items_list[:MAX_EVIDENCE_CHARS])
            evidence_parts.append("CLAIM AMOUNT (USD):\n" + str(int(claim_amount_usd)))
            if evidence_text.strip() != "":
                evidence_parts.append("EVIDENCE TEXT:\n" + evidence_text[:MAX_EVIDENCE_CHARS])
            if evidence_url.strip() != "":
                page = self._fetch_page(evidence_url)
                evidence_parts.append("EVIDENCE FETCHED FROM URL:\n" + page)
            if len(evidence_parts) == 0:
                raise gl.vm.UserError(f"{ERROR_EXPECTED} No evidence could be retrieved for {claim_id}")
            evidence = "\n\n".join(evidence_parts)
            prompt = (
                "Moving-company damage/loss claim review. Judge whether "
                "this claim against a moving company is justified, using "
                "only the evidence below. Score each area 0-100. "
                "Damage-evidence strength: a high score when the damage or "
                "loss is well documented (photos, inventory list, condition "
                "report, before/after descriptions); a low score when the "
                "evidence is vague, missing, or does not show the claimed "
                "damage. Mover liability: a high score when the damage was "
                "clearly caused by the mover's handling (drops, rough "
                "loading, missing boxes, water exposure in the mover's "
                "truck); a low score when the damage looks pre-existing, "
                "caused by the customer, or by events outside the mover's "
                "control. Compensation fairness: a high score when the "
                "claim amount matches the declared values and typical "
                "repair or replacement cost of the items; a low score when "
                "the claim is inflated far above the items' value. "
                "Verdict: approved if the total is >= 240, partial if "
                ">= 150, otherwise denied. Return ONLY strict JSON with "
                "the verdict, the three scores and a short rationale: "
                '{"verdict": "approved", "damage_evidence_score": 0, '
                '"mover_liability_score": 0, "compensation_fairness_score": 0, '
                '"rationale": "..."}.\n\n'
                f"EVIDENCE:\n{evidence}"
            )
            analysis = gl.nondet.exec_prompt(prompt, response_format="text")
            # NOTE: response_format="text" (not "json") on purpose. The v0.6
            # SDK decodes a "json" response by json.loads-ing text, while the
            # direct-test mocks auto-parse JSON strings into dicts, so the two
            # disagree; _parse_review defensively handles both str and dict,
            # and works identically against the live LLM either way.
            return _parse_review(analysis)

        def validator_fn(leaders_res: gl.vm.Result) -> bool:
            if not isinstance(leaders_res, gl.vm.Return):
                return _handle_leader_error(leaders_res, leader_fn)
            validator_result = leader_fn()
            leader_total = leaders_res.calldata["total_score"]
            validator_total = validator_result["total_score"]
            if leader_total > validator_total + 10 or leader_total < validator_total - 10:
                return False
            if leaders_res.calldata["verdict"] != validator_result["verdict"]:
                return False
            return True

        result = gl.vm.run_nondet(leader_fn, validator_fn)
        claim = self.claims[claim_id]
        claim.verdict = result["verdict"]
        claim.damage_evidence_score = u256(result["damage_evidence_score"])
        claim.mover_liability_score = u256(result["mover_liability_score"])
        claim.compensation_fairness_score = u256(result["compensation_fairness_score"])
        claim.total_score = u256(result["total_score"])
        claim.rationale = result["rationale"]
        claim.status = "reviewed"
        self.claims[claim_id] = claim
        return result

    @gl.public.write
    def close_claim(self, claim_id: str) -> None:
        if gl.message.sender_address != self.owner:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only owner can close claims")
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if claim.status == "closed":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Claim already closed: {claim_id}")
        claim.status = "closed"
        self.claims[claim_id] = claim

    @gl.public.write
    def withdraw_claim(self, claim_id: str) -> None:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        if gl.message.sender_address != claim.submitter:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only the submitter can withdraw a claim")
        if claim.status != "pending":
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Only an open claim can be withdrawn: {claim_id}")
        claim.status = "withdrawn"
        self.claims[claim_id] = claim

    @gl.public.view
    def get_claim(self, claim_id: str) -> dict:
        if claim_id not in self.claims:
            raise gl.vm.UserError(f"{ERROR_EXPECTED} Unknown claim: {claim_id}")
        claim = self.claims[claim_id]
        return {
            "claim_id": claim_id,
            "submitter": claim.submitter.as_hex,
            "mover_company": claim.mover_company,
            "move_date": claim.move_date,
            "items_list": claim.items_list,
            "claim_amount_usd": int(claim.claim_amount_usd),
            "evidence_text": claim.evidence_text,
            "evidence_url": claim.evidence_url,
            "status": claim.status,
            "verdict": claim.verdict,
            "damage_evidence_score": int(claim.damage_evidence_score),
            "mover_liability_score": int(claim.mover_liability_score),
            "compensation_fairness_score": int(claim.compensation_fairness_score),
            "total_score": int(claim.total_score),
            "rationale": claim.rationale,
        }

    @gl.public.view
    def get_claim_count(self) -> u256:
        return self.claim_count

    @gl.public.view
    def get_claim_ids(self) -> DynArray[str]:
        return self.claim_ids
