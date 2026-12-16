#!/usr/bin/env python3
"""Read-only, fail-closed dependency assessment before cleanup recommendations.

The input is an evidence contract, not a request to move or delete anything.
References must point to actual independently checked evidence; this deterministic
reviewer validates its completeness and consistency and does not authenticate
remote providers or perform the restore represented by a reference.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote

SCHEMA = "apkbox-dependency-impact/v1"
RESULT_SCHEMA = "apkbox-dependency-impact-result/v1"
POLICY_URL = "https://github.com/mekromn/APKbox/issues/8#issuecomment-7635491439"
NDK_HOLD_URL = "https://github.com/mekromn/APKbox/issues/8#issuecomment-7635464059"
NDK_R28C_SHA256 = "dfb20d396df28ca02a8c708314b814a4d961dc9074f9a161932746f815aa552f"
REQUIRED_CHECKS = (
    "projectHistory", "pinnedToolchain", "externalFailures", "ciScripts",
    "offlineRecovery", "sourceDependencies", "signingDependencies",
    "modelDependencies", "rollbackMilestones", "agentAccess", "originalLinks",
)
ROLES = frozenset((
    "runtime-critical", "toolchain-offline-fallback", "rollback",
    "source-reproducibility", "recovery", "test-evidence", "ordinary-duplicate",
))
IDENTITY_KEYS = ("id", "revision", "sha256", "sizeBytes")
CANDIDATE_KEYS = frozenset((
    "id", "revision", "sha256", "sizeBytes", "name", "path",
    "originalNames", "originalIds", "aliases", "originalLinks",
    "roles", "holds", "excludedFromCleanup", "conflicts",
))
MAX_SAFE_INTEGER = 9007199254740991
MAX_REVIEW_AGE = timedelta(days=30)
_HEX = re.compile(r"^[a-fA-F0-9]{64}$")
_NDK = re.compile(r"(?:android[-_ .]*)?ndk[-_ .]*(?:r28c|28[.]2[.]13676358)(?:[^a-z0-9]|$)", re.I)
_NATIVE_LINK = re.compile(r"^https://(?:www[.])?chatgpt[.]com/(?:library|api/library/files|backend-api/(?:files|estuary))(?=[/?#]|$)", re.I)
_TIMESTAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:[.]\d{1,6})?(?:Z|[+-]\d\d:\d\d)$")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _strings(value, *, nonempty=False):
    return (isinstance(value, list) and (bool(value) or not nonempty)
            and all(_text(item) for item in value))


def _refs(value):
    return _strings(value, nonempty=True)


def _count(value):
    # JSON has one number type. Decimal/exponent spellings of exact integers
    # must agree with JavaScript's Number.isSafeInteger, but booleans never do.
    if type(value) is int:
        return 0 <= value <= MAX_SAFE_INTEGER
    return type(value) is float and math.isfinite(value) and 0 <= value <= MAX_SAFE_INTEGER and value == int(value)


def _revision(value):
    return _text(value) or _count(value)


def _identity(value):
    return isinstance(value, dict) and _text(value.get("id")) and _revision(value.get("revision")) and isinstance(value.get("sha256"), str) and bool(_HEX.fullmatch(value["sha256"])) and _count(value.get("sizeBytes"))


def _same_identity(left, right):
    if not _identity(left) or not _identity(right):
        return False
    return (left["id"] == right["id"]
            and isinstance(left["revision"], str) == isinstance(right["revision"], str)
            and left["revision"] == right["revision"]
            and left["sha256"].lower() == right["sha256"].lower()
            and left["sizeBytes"] == right["sizeBytes"])


def _time(value):
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else None
    except (ValueError, TypeError, OverflowError):
        return None


def _clock(value):
    if value is None:
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else None
    if isinstance(value, str):
        return _time(value)
    if type(value) in (int, float):
        try:
            if not math.isfinite(value):
                return None
            return datetime.fromtimestamp(value / 1000, timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    return None


def _proof(value, status):
    return isinstance(value, dict) and value.get("status") == status and _refs(value.get("evidenceRefs"))


def _fields(value, allowed):
    """Absent/mistyped required evidence is handled by its explicit guard."""
    return not isinstance(value, dict) or set(value).issubset(allowed)


def _known_evidence_fields(assessment):
    """Reject hidden conflicting claims, typos and unsupported schema additions."""
    proof_keys = {"status", "evidenceRefs"}
    if not _fields(assessment, {"schema", "artifact", "reviewedAt", "expiresAt", "roles", "scope", "checks", "recovery", "preservation"}):
        return False
    if not _fields(assessment.get("artifact"), set(IDENTITY_KEYS)) or not _fields(assessment.get("scope"), {"inScope", "evidenceRefs"}):
        return False
    checks = assessment.get("checks")
    if not _fields(checks, set(REQUIRED_CHECKS)):
        return False
    if isinstance(checks, dict) and any(not _fields(value, proof_keys | {"rationale"}) for value in checks.values()):
        return False
    recovery = assessment.get("recovery")
    if not _fields(recovery, {"independence", "replicas"}):
        return False
    if isinstance(recovery, dict):
        if not _fields(recovery.get("independence"), proof_keys):
            return False
        replicas = recovery.get("replicas")
        if isinstance(replicas, list):
            for replica in replicas:
                if not _fields(replica, {"provider", "account", "failureDomain", "backupId", "offDevice", "wholeFileVerified", "sha256", "sizeBytes", "verifiedAt", "readbackRef", "restore", "metadata", "standaloneExport"}):
                    return False
                if isinstance(replica, dict):
                    if not _fields(replica.get("restore"), proof_keys | {"freshEnvironment", "usable"}):
                        return False
                    if not _fields(replica.get("metadata"), proof_keys) or not _fields(replica.get("standaloneExport"), proof_keys):
                        return False
    preservation = assessment.get("preservation")
    if not _fields(preservation, {"originalNames", "originalIds", "originalLinks", "aliases", "path", "history", "context", "agentAccess", "partialInspection", "directLinks"}):
        return False
    if isinstance(preservation, dict):
        if any(not _fields(preservation.get(key), proof_keys) for key in ("history", "context", "agentAccess", "partialInspection")):
            return False
        if not _fields(preservation.get("directLinks"), {"afterRemoval", "evidenceRefs", "breakageAccepted", "acknowledgementRef"}):
            return False
    return True


def _canonical(value):
    return unicodedata.normalize("NFKC", value).strip().casefold() if isinstance(value, str) else ""


def _provider(value):
    label = re.sub(r"[^a-z0-9]", "", _canonical(value))
    if label in {"openai", "chatgpt", "chatgptlibrary", "library", "dwspace", "sites", "chatgptsites", "openaichatgpt", "openaisites"}:
        return "openai"
    return label


def _names(candidate):
    values = []
    for key in ("name", "path"):
        if _text(candidate.get(key)):
            values.append(candidate[key])
    for key in ("originalNames", "aliases", "originalLinks"):
        if isinstance(candidate.get(key), list):
            values.extend(item for item in candidate[key] if isinstance(item, str))
    return values


def _protected_ndk(candidate):
    if _canonical(candidate.get("sha256")) == NDK_R28C_SHA256:
        return True
    for value in _names(candidate):
        normalized = unicodedata.normalize("NFKC", value)
        # Historical URLs may contain encoded names; two rounds cover escaped URLs.
        for _ in range(3):
            if _NDK.search(normalized):
                return True
            decoded = unquote(normalized)
            if decoded == normalized:
                break
            normalized = decoded
    return False


def review_candidate(candidate, assessment=None, *, now=None):
    """Return KEEP unless every functional and practical recovery guard passes.

    Candidate identity is supplied separately by the authoritative inventory.
    Never derive missing candidate identity from the assessment itself. A result
    is advisory evidence only; even an eligible result cannot authorize Trash.
    """
    reasons = []
    roles = []
    artifact = {}

    def block(code):
        if code not in reasons:
            reasons.append(code)

    def result():
        return {
            "schema": RESULT_SCHEMA,
            "decision": "KEEP" if reasons else "ELIGIBLE_FOR_REVIEW",
            "recommendationEligible": not reasons,
            "deleteAuthorized": False,
            "reasons": reasons,
            "roles": roles,
            "artifact": artifact,
            "policyUrl": POLICY_URL,
        }

    if not isinstance(candidate, dict):
        block("MALFORMED_CANDIDATE")
        return result()
    artifact = {key: deepcopy(candidate[key]) for key in IDENTITY_KEYS if key in candidate and (candidate[key] is None or type(candidate[key]) in (str, int, bool) or type(candidate[key]) is float and math.isfinite(candidate[key]))}
    if not set(candidate).issubset(CANDIDATE_KEYS):
        block("UNRECOGNIZED_CANDIDATE_FIELD")
    if not _identity(candidate):
        block("INCOMPLETE_IDENTITY")
    if (not _text(candidate.get("name"))
            or not _strings(candidate.get("originalNames"), nonempty=True)
            or not _strings(candidate.get("originalIds"), nonempty=True)
            or not _strings(candidate.get("aliases"))
            or not _strings(candidate.get("originalLinks"))
            or "path" in candidate and not _text(candidate["path"])):
        block("INCOMPLETE_ORIGINAL_CONTEXT")
    # Holds originate in authoritative catalogue/project context. A submitted
    # report cannot waive them, including the six delivery ZIPs kept out of scope.
    if "holds" in candidate and (not isinstance(candidate["holds"], list) or candidate["holds"]):
        block("POLICY_HOLD")
    if "excludedFromCleanup" in candidate and candidate["excludedFromCleanup"] is not False:
        block("POLICY_HOLD")
    if "conflicts" in candidate and (not isinstance(candidate["conflicts"], list) or candidate["conflicts"]):
        block("CONFLICTING_EVIDENCE")
    if _protected_ndk(candidate):
        block("PROTECTED_NDK_R28C")
    if "roles" in candidate:
        known_roles = candidate["roles"]
        if not _strings(known_roles, nonempty=True) or any(role not in ROLES for role in known_roles):
            block("INVALID_ROLES")
        else:
            roles = list(dict.fromkeys(known_roles))
            if any(role != "ordinary-duplicate" for role in known_roles):
                block("PROTECTED_ROLE")
    if not isinstance(assessment, dict):
        block("MISSING_ASSESSMENT")
        return result()
    if assessment.get("schema") != SCHEMA:
        block("INVALID_SCHEMA")
    if not _known_evidence_fields(assessment):
        block("UNRECOGNIZED_EVIDENCE_FIELD")
    if not _same_identity(candidate, assessment.get("artifact")):
        block("IDENTITY_MISMATCH")
    current = _clock(now)
    reviewed = _time(assessment.get("reviewedAt"))
    expires = _time(assessment.get("expiresAt"))
    if (current is None or reviewed is None or expires is None
            or expires <= reviewed or expires <= current
            or expires - reviewed > MAX_REVIEW_AGE
            or current - reviewed > MAX_REVIEW_AGE
            or reviewed - current > timedelta(minutes=5)):
        block("STALE_ASSESSMENT")
    scope = assessment.get("scope")
    if not isinstance(scope, dict) or scope.get("inScope") is not True or not _refs(scope.get("evidenceRefs")):
        block("UNREVIEWED_SCOPE")
    proposed_roles = assessment.get("roles")
    if not _strings(proposed_roles, nonempty=True) or any(role not in ROLES for role in proposed_roles):
        block("INVALID_ROLES")
    else:
        roles = list(dict.fromkeys(roles + proposed_roles))
        if any(role != "ordinary-duplicate" for role in roles):
            block("PROTECTED_ROLE")
    checks = assessment.get("checks")
    for key in REQUIRED_CHECKS:
        check = checks.get(key) if isinstance(checks, dict) else None
        if not _proof(check, "clear") or not _text(check.get("rationale")):
            block("UNRESOLVED_CHECK:" + key)

    recovery = assessment.get("recovery")
    replicas = recovery.get("replicas") if isinstance(recovery, dict) else None
    if not isinstance(recovery, dict) or not _proof(recovery.get("independence"), "verified") or not isinstance(replicas, list) or len(replicas) < 2:
        block("MISSING_INDEPENDENT_RECOVERY")
    if isinstance(replicas, list):
        providers, accounts, domains, backups = set(), set(), set(), set()
        for replica in replicas:
            if not isinstance(replica, dict):
                block("INVALID_RECOVERY")
                continue
            if (not all(_text(replica.get(key)) for key in ("provider", "account", "failureDomain", "backupId", "readbackRef"))
                    or replica.get("offDevice") is not True
                    or replica.get("wholeFileVerified") is not True):
                block("INVALID_RECOVERY")
            if (not isinstance(replica.get("sha256"), str)
                    or not _HEX.fullmatch(replica["sha256"])
                    or not isinstance(candidate.get("sha256"), str)
                    or replica["sha256"].lower() != candidate["sha256"].lower()
                    or not _count(replica.get("sizeBytes"))
                    or replica["sizeBytes"] != candidate.get("sizeBytes")):
                block("RECOVERY_IDENTITY_MISMATCH")
            verified = _time(replica.get("verifiedAt"))
            if (verified is None or reviewed is None or verified > reviewed
                    or current is None or verified - current > timedelta(minutes=5)):
                block("INVALID_RECOVERY_TIME")
            elif reviewed - verified > MAX_REVIEW_AGE:
                block("STALE_RECOVERY")
            restore = replica.get("restore")
            if not _proof(restore, "verified") or restore.get("freshEnvironment") is not True or restore.get("usable") is not True:
                block("RESTORE_NOT_PROVEN")
            if not _proof(replica.get("metadata"), "verified"):
                block("RECOVERY_METADATA_NOT_PROVEN")
            if not _proof(replica.get("standaloneExport"), "verified"):
                block("STANDALONE_EXPORT_NOT_PROVEN")
            provider = _provider(replica.get("provider"))
            account = _canonical(replica.get("account"))
            domain = _canonical(replica.get("failureDomain"))
            backup = _canonical(replica.get("backupId"))
            if not provider or not account or not domain or not backup or provider in providers or account in accounts or domain in domains or backup in backups:
                block("DEPENDENT_RECOVERY")
            providers.add(provider)
            accounts.add(account)
            domains.add(domain)
            backups.add(backup)

    preservation = assessment.get("preservation")
    if not isinstance(preservation, dict):
        block("MISSING_PRESERVATION")
        return result()
    required_names = [candidate.get("name")] + (candidate.get("originalNames") if isinstance(candidate.get("originalNames"), list) else [])
    if not _strings(preservation.get("originalNames"), nonempty=True) or any(name not in preservation["originalNames"] for name in required_names):
        block("NAMES_NOT_PRESERVED")
    required_ids = [candidate.get("id")] + (candidate.get("originalIds") if isinstance(candidate.get("originalIds"), list) else [])
    if not _strings(preservation.get("originalIds"), nonempty=True) or any(identity not in preservation["originalIds"] for identity in required_ids):
        block("IDENTITIES_NOT_PRESERVED")
    aliases = candidate.get("aliases")
    if not _strings(aliases) or not _strings(preservation.get("aliases")) or any(alias not in preservation["aliases"] for alias in aliases):
        block("ALIASES_NOT_PRESERVED")
    if "path" in candidate and preservation.get("path") != candidate["path"]:
        block("PATH_NOT_PRESERVED")
    if not _strings(preservation.get("originalLinks")) or not isinstance(candidate.get("originalLinks"), list) or any(link not in preservation["originalLinks"] for link in candidate.get("originalLinks", [])):
        block("LINKS_NOT_PRESERVED")
    for key, status, code in (("history", "complete", "INCOMPLETE_HISTORY"), ("context", "complete", "INCOMPLETE_CONTEXT"), ("agentAccess", "verified", "AGENT_ACCESS_NOT_PROVEN"), ("partialInspection", "verified", "PARTIAL_INSPECTION_NOT_PROVEN")):
        if not _proof(preservation.get(key), status):
            block(code)
    direct = preservation.get("directLinks")
    if not isinstance(direct, dict) or direct.get("afterRemoval") not in ("unchanged", "breaks") or not _refs(direct.get("evidenceRefs")):
        block("LINK_IMPACT_UNKNOWN")
    else:
        candidate_links = candidate.get("originalLinks")
        native_links = isinstance(candidate_links, list) and any(isinstance(link, str) and _NATIVE_LINK.search(link) for link in candidate_links)
        if native_links and direct["afterRemoval"] != "breaks":
            block("NATIVE_LINK_REDIRECT_UNPROVEN")
        if direct["afterRemoval"] == "breaks" and (direct.get("breakageAccepted") is not True or not _text(direct.get("acknowledgementRef"))):
            block("UNACKNOWLEDGED_LINK_BREAKAGE")
    return result()


def review_request(request, *, now=None):
    """Read-only JSON entry point, also used by the MCP tool."""
    if not isinstance(request, dict):
        return review_candidate(None, now=now)
    report = review_candidate(request.get("candidate"), request.get("assessment"), now=now)
    if not set(request).issubset({"candidate", "assessment"}):
        report.update(decision="KEEP", recommendationEligible=False)
        report["reasons"].append("UNRECOGNIZED_REQUEST_FIELD")
    return report


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON evidence key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("Non-finite JSON evidence value")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", default="-", help="JSON evidence request, or - for stdin")
    args = parser.parse_args(argv)
    try:
        if args.input == "-":
            request = json.load(sys.stdin, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        else:
            with Path(args.input).open(encoding="utf-8") as stream:
                request = json.load(stream, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
        report = review_request(request)
    except (ValueError, TypeError, OSError, UnicodeError) as exc:
        report = review_candidate(None)
        report["reasons"] = ["INVALID_INPUT"]
        # A source error is not approval; keep paths and external evidence private.
        print(json.dumps(report, sort_keys=True))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["recommendationEligible"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
