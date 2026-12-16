"""Fail-closed functional dependency and practical-recovery regression tests."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest

from dependency_review import REQUIRED_CHECKS, ROLES, review_candidate, review_request
from library_migration import receipt
from migration_guard import audit_replicas

HERE = Path(__file__).resolve().parent
VECTORS = json.loads((HERE / "fixtures/dependency-review-v1.json").read_text())["cases"]
NOW = "2026-12-15T21:00:00Z"


def valid():
    return deepcopy(json.loads((HERE / "fixtures/redundant-apk-review.json").read_text()))


def assert_keep(candidate, assessment, reason=None):
    report = review_candidate(candidate, assessment, now=NOW)
    assert report["decision"] == "KEEP", report
    assert report["recommendationEligible"] is False
    assert report["deleteAuthorized"] is False
    if reason:
        assert reason in report["reasons"], report
    return report


@pytest.mark.parametrize("case", VECTORS, ids=lambda case: case["name"])
def test_shared_cross_language_regression_vectors(case):
    before = deepcopy(case)
    report = review_candidate(case["candidate"], case["assessment"], now=case["now"])
    assert report["decision"] == case["expectedDecision"]
    assert report["recommendationEligible"] is (case["expectedDecision"] == "ELIGIBLE_FOR_REVIEW")
    assert report["deleteAuthorized"] is False
    assert all(reason in report["reasons"] for reason in case["reasonIncludes"])
    assert case == before


def test_complete_redundant_apk_is_review_only_and_does_not_modify_evidence():
    request = valid()
    original = deepcopy(request)
    report = review_request(request, now=NOW)
    assert report["decision"] == "ELIGIBLE_FOR_REVIEW"
    assert report["reasons"] == []
    assert report["deleteAuthorized"] is False
    assert request == original
    report["artifact"]["id"] = "changed-result"
    assert request == original


def test_raw_round_trip_receipt_cannot_be_treated_as_cleanup_recommendation(tmp_path):
    original, recovered = tmp_path / "original.apk", tmp_path / "recovered.apk"
    original.write_bytes(b"byte-identical fixture")
    recovered.write_bytes(original.read_bytes())
    result = receipt(original, recovered, "library-fixture", "record-fixture", "readback-fixture")
    assert result["roundTripVerified"] is True
    assert result["cleanupDecision"] == "KEEP"
    assert result["recommendationEligible"] is False
    assert result["dependencyReviewRequired"] is True
    assert result["deleteAuthorized"] is False
    assert original.read_bytes() == recovered.read_bytes()


@pytest.mark.parametrize("check", REQUIRED_CHECKS)
@pytest.mark.parametrize("status", [None, True, False, "unknown", "conflict", "required", "not-applicable", "verified"])
def test_every_functional_check_must_be_explicitly_clear(check, status):
    request = valid()
    request["assessment"]["checks"][check]["status"] = status
    assert_keep(**request, reason="UNRESOLVED_CHECK:" + check)


@pytest.mark.parametrize("check", REQUIRED_CHECKS)
@pytest.mark.parametrize("field", ["status", "rationale", "evidenceRefs"])
def test_functional_check_cannot_omit_evidence_or_rationale(check, field):
    request = valid()
    del request["assessment"]["checks"][check][field]
    assert_keep(**request, reason="UNRESOLVED_CHECK:" + check)


@pytest.mark.parametrize("role", sorted(ROLES - {"ordinary-duplicate"}))
@pytest.mark.parametrize("source", ["candidate", "assessment"])
def test_every_protected_role_keeps_original_even_with_complete_recovery(role, source):
    request = valid()
    request[source]["roles"] = [role, "ordinary-duplicate"]
    report = assert_keep(**request, reason="PROTECTED_ROLE")
    assert role in report["roles"]


@pytest.mark.parametrize("roles", [None, True, [], ["unknown"], ["ordinary-duplicate", "model"], [None], [[]]])
def test_unknown_or_malformed_role_is_not_an_ordinary_duplicate(roles):
    request = valid()
    request["assessment"]["roles"] = roles
    assert_keep(**request, reason="INVALID_ROLES")


@pytest.mark.parametrize("field", ["name", "path", "originalNames", "aliases", "originalLinks"])
@pytest.mark.parametrize("label", ["ANDROID-NDK-R28C-LINUX(1).Z01", "https://example.invalid/android-ndk-r28c-linux%281%29.zip", "toolchains/ndk-28.2.13676358.zip"])
def test_ndk_protection_survives_renames_case_and_encoded_aliases(field, label):
    request = valid()
    request["candidate"][field] = label if field in ("name", "path") else [label]
    assert_keep(**request, reason="PROTECTED_NDK_R28C")


@pytest.mark.parametrize("field", ["provider", "account", "failureDomain", "backupId"])
def test_two_replicas_in_same_failure_domain_never_qualify(field):
    request = valid()
    copies = request["assessment"]["recovery"]["replicas"]
    copies[1][field] = "  " + copies[0][field].upper() + " "
    assert_keep(**request, reason="DEPENDENT_RECOVERY")


@pytest.mark.parametrize("provider", ["OpenAI", "ChatGPT", "ChatGPT Library", "Library", "DW Space", "Sites", "ChatGPT Sites", "OpenAI Sites"])
def test_same_owner_library_and_site_are_not_independent_providers(provider):
    request = valid()
    request["assessment"]["recovery"]["replicas"][0]["provider"] = "OpenAI"
    request["assessment"]["recovery"]["replicas"][1]["provider"] = provider
    assert_keep(**request, reason="DEPENDENT_RECOVERY")


@pytest.mark.parametrize("field", ["offDevice", "wholeFileVerified"])
@pytest.mark.parametrize("value", [False, "true", 1, None])
def test_recovery_booleans_cannot_be_truthy_assertions(field, value):
    request = valid()
    request["assessment"]["recovery"]["replicas"][0][field] = value
    assert_keep(**request, reason="INVALID_RECOVERY")


@pytest.mark.parametrize("field", ["freshEnvironment", "usable"])
def test_restore_must_work_in_a_fresh_environment(field):
    request = valid()
    request["assessment"]["recovery"]["replicas"][0]["restore"][field] = False
    assert_keep(**request, reason="RESTORE_NOT_PROVEN")


@pytest.mark.parametrize("field,reason", [("metadata", "RECOVERY_METADATA_NOT_PROVEN"), ("standaloneExport", "STANDALONE_EXPORT_NOT_PROVEN")])
def test_artifact_relative_metadata_and_ordinary_export_are_required(field, reason):
    request = valid()
    request["assessment"]["recovery"]["replicas"][0][field] = {"status": "verified", "evidenceRefs": []}
    assert_keep(**request, reason=reason)


@pytest.mark.parametrize("field", ["id", "revision", "sha256", "sizeBytes"])
def test_exact_candidate_identity_cannot_be_replayed_for_another_artifact(field):
    request = valid()
    request["candidate"][field] = {"id": "another", "revision": 1, "sha256": "a" * 64, "sizeBytes": 99}[field]
    assert_keep(**request, reason="IDENTITY_MISMATCH")


def test_numeric_revision_zero_is_valid_but_boolean_or_string_is_not_equivalent():
    request = valid()
    assert review_request(request, now=NOW)["recommendationEligible"] is True
    for revision in (False, "0"):
        request["assessment"]["artifact"]["revision"] = revision
        assert_keep(**request, reason="IDENTITY_MISMATCH")


def test_json_integer_decimal_spelling_matches_javascript_number_semantics():
    request = valid()
    request["assessment"]["artifact"]["revision"] = 0.0
    request["assessment"]["artifact"]["sizeBytes"] = float(request["candidate"]["sizeBytes"])
    assert review_request(request, now=NOW)["recommendationEligible"] is True


@pytest.mark.parametrize("field,value", [("conflicts", ["active model"]), ("deleteAuthorized", True), ("decision", "ELIGIBLE_FOR_REVIEW"), ("now", NOW)])
def test_request_boundary_rejects_unknown_or_conflicting_top_level_fields(field, value):
    request = valid()
    request[field] = value
    report = review_request(request, now=NOW)
    assert report["decision"] == "KEEP"
    assert report["recommendationEligible"] is False
    assert report["deleteAuthorized"] is False
    assert "UNRECOGNIZED_REQUEST_FIELD" in report["reasons"]


@pytest.mark.parametrize("field,value", [("protected", True), ("dependencyState", "required"), ("cleanupDecision", "KEEP"), ("deleteAuthorized", True), ("ordinaryDuplicate", True)])
def test_candidate_boundary_rejects_unsupported_or_conflicting_restrictions(field, value):
    request = valid()
    request["candidate"][field] = value
    assert_keep(**request, reason="UNRECOGNIZED_CANDIDATE_FIELD")


@pytest.mark.parametrize("date", [None, "2026-12-15", "2026-12-15Z", "2026-02-30T12:00:00Z", "2026-12-15T24:00:00Z", "2026-12-15T20:00:00", "2026-12-15T20:00:00+24:00", "2099-12-15T20:00:00Z"])
def test_missing_impossible_or_future_dates_cannot_pass(date):
    request = valid()
    request["assessment"]["reviewedAt"] = date
    assert_keep(**request, reason="STALE_ASSESSMENT")


def test_old_readbacks_do_not_prove_present_recovery_usability():
    request = valid()
    request["assessment"]["recovery"]["replicas"][0]["verifiedAt"] = "2020-12-15T19:00:00Z"
    assert_keep(**request, reason="STALE_RECOVERY")


def test_extreme_json_numbers_and_calendar_values_cannot_crash_review():
    request = valid()
    request["candidate"]["sizeBytes"] = 10 ** 400
    assert_keep(**request, reason="INCOMPLETE_IDENTITY")
    request = valid()
    request["assessment"].update(reviewedAt="9999-12-30T20:00:00Z", expiresAt="9999-12-31T20:00:00Z")
    assert_keep(**request, reason="STALE_ASSESSMENT")
    assert review_request(valid(), now=10 ** 400)["decision"] == "KEEP"


@pytest.mark.parametrize("field,reason", [("originalNames", "NAMES_NOT_PRESERVED"), ("originalIds", "IDENTITIES_NOT_PRESERVED"), ("aliases", "ALIASES_NOT_PRESERVED"), ("originalLinks", "LINKS_NOT_PRESERVED"), ("path", "PATH_NOT_PRESERVED")])
def test_history_cannot_silently_drop_names_ids_aliases_links_or_path(field, reason):
    request = valid()
    del request["assessment"]["preservation"][field]
    assert_keep(**request, reason=reason)


@pytest.mark.parametrize("url", ["https://chatgpt.com/library?file_id=old", "https://chatgpt.com/api/library/files/old/download", "https://chatgpt.com/backend-api/files/old", "https://chatgpt.com/backend-api/estuary/content?id=old"])
def test_original_native_direct_links_cannot_claim_transparent_redirection(url):
    request = valid()
    request["candidate"]["originalLinks"] = [url]
    request["assessment"]["preservation"]["originalLinks"] = [url]
    request["assessment"]["preservation"]["directLinks"]["afterRemoval"] = "unchanged"
    assert_keep(**request, reason="NATIVE_LINK_REDIRECT_UNPROVEN")


@pytest.mark.parametrize("path", [(), ("artifact",), ("scope",), ("checks",), ("checks", "modelDependencies"), ("recovery",), ("recovery", "independence"), ("recovery", "replicas", 0), ("recovery", "replicas", 0, "restore"), ("recovery", "replicas", 0, "metadata"), ("recovery", "replicas", 0, "standaloneExport"), ("preservation",), ("preservation", "history"), ("preservation", "directLinks")])
def test_unknown_or_conflicting_evidence_fields_are_not_ignored(path):
    request = valid()
    node = request["assessment"]
    for part in path:
        node = node[part]
    node["conflicts"] = ["Required by a current model/build"]
    assert_keep(**request, reason="UNRECOGNIZED_EVIDENCE_FIELD")


@pytest.mark.parametrize("value", [None, False, True, 0, 1, "", [], {}])
def test_malformed_top_level_input_is_a_keep_report_not_an_exception(value):
    if isinstance(value, dict):
        assert review_request(value, now=NOW)["decision"] == "KEEP"
    else:
        assert review_request(value, now=NOW)["decision"] == "KEEP"
    assert review_candidate(value, valid()["assessment"], now=NOW)["decision"] == "KEEP"


@pytest.mark.parametrize("field", ["name", "originalNames", "originalIds", "aliases", "originalLinks", "path", "roles", "holds", "excludedFromCleanup", "conflicts"])
@pytest.mark.parametrize("value", [None, True, 0, "", {}, [None], [[]]])
def test_malformed_candidate_fields_fail_closed_without_throwing(field, value):
    request = valid()
    request["candidate"][field] = value
    assert_keep(**request)


def test_malformed_nested_evidence_fields_never_throw():
    request = valid()
    paths = []
    def collect(value, prefix):
        if isinstance(value, dict):
            for key, item in value.items():
                paths.append(prefix + [key])
                collect(item, prefix + [key])
        elif isinstance(value, list):
            for index, item in enumerate(value):
                paths.append(prefix + [index])
                collect(item, prefix + [index])
    collect(request["assessment"], [])
    for path in paths:
        for bad in (None, False, {}, [], 1):
            mutated = deepcopy(request)
            node = mutated["assessment"]
            for part in path[:-1]:
                node = node[part]
            node[path[-1]] = bad
            report = review_request(mutated, now=NOW)
            assert report["decision"] == "KEEP", (path, bad, report)
            assert report["deleteAuthorized"] is False


@pytest.mark.parametrize("payload", ['{}', '{"candidate":{},"candidate":{}}', '{"candidate":{"sizeBytes":NaN}}', 'not-json'])
def test_cli_is_read_only_and_returns_nonzero_for_keep_or_invalid_json(payload, tmp_path):
    original = tmp_path / "original.apk"
    original.write_bytes(b"do not modify")
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    completed = subprocess.run([sys.executable, str(HERE / "dependency_review.py")], input=payload, text=True, capture_output=True)
    assert completed.returncode == 2
    report = json.loads(completed.stdout)
    assert report["decision"] == "KEEP"
    assert report["deleteAuthorized"] is False
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before


def migration_inputs(tmp_path):
    request = valid()
    candidate, assessment = request["candidate"], request["assessment"]
    original = tmp_path / candidate["name"]
    payload = b"fixture signed APK bytes"
    original.write_bytes(payload)
    now = datetime.now(timezone.utc)
    candidate.update(sha256=hashlib.sha256(payload).hexdigest(), sizeBytes=len(payload))
    assessment["artifact"] = {key: candidate[key] for key in ("id", "revision", "sha256", "sizeBytes")}
    assessment.update(reviewedAt=now.isoformat(), expiresAt=(now + timedelta(days=1)).isoformat())
    replicas = []
    for index, copy in enumerate(assessment["recovery"]["replicas"]):
        path = tmp_path / f"copy-{index}.apk"
        path.write_bytes(payload)
        copy.update(sha256=candidate["sha256"], sizeBytes=candidate["sizeBytes"], verifiedAt=(now - timedelta(minutes=1)).isoformat())
        replicas.append({"path": str(path), "provider": copy["provider"], "account": copy["account"], "backupId": copy["backupId"], "retrievalProof": copy["readbackRef"]})
    provenance = {"originalNames": candidate["originalNames"], "libraryFileId": candidate["id"], "libraryPath": candidate["path"], "libraryRevision": candidate["revision"], "originalIds": candidate["originalIds"], "originalLinks": candidate["originalLinks"], "aliases": candidate["aliases"], "buildLabels": ["ordinary duplicate"], "featureNotes": "fixture", "testResults": "fixture", "rollbackContext": "none", "sourceRevision": "fixture source", "sourceFiles": [], "historicalVersionsVerified": True, "partialInspectionVerified": True}
    return original, replicas, provenance, assessment


def test_pr7_recovery_and_provenance_without_dependency_assessment_stays_keep(tmp_path):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    result = audit_replicas(original, replicas, provenance, user_approved=True)
    assert result["twoIndependentCopiesVerified"] is True
    assert result["cleanupDecision"] == "KEEP"
    assert result["recommendationEligible"] is False
    assert result["deleteAuthorized"] is False
    assert "MISSING_ASSESSMENT" in result["dependencyReview"]["reasons"]
    assert original.is_file()


def test_pr7_integrated_complete_review_is_eligible_but_never_authorized(tmp_path):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["cleanupDecision"] == "ELIGIBLE_FOR_REVIEW", result["dependencyReview"]
    assert result["recommendationEligible"] is True
    assert result["deleteAuthorized"] is False
    assert original.is_file()


def test_pr7_cannot_use_a_complete_report_for_untested_replicas(tmp_path):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    assessment["recovery"]["replicas"][1]["backupId"] = "untested-other-backup"
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["cleanupDecision"] == "KEEP"
    assert "RECOVERY_EVIDENCE_MISMATCH" in result["dependencyReview"]["reasons"]


def test_pr7_source_code_ref_is_not_a_library_file_revision(tmp_path):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    del provenance["libraryRevision"]
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["cleanupDecision"] == "KEEP"
    assert "INCOMPLETE_IDENTITY" in result["dependencyReview"]["reasons"]


@pytest.mark.parametrize("field", ["historicalVersionsVerified", "partialInspectionVerified"])
@pytest.mark.parametrize("value", [False, "false", "true", 1, [], [True], None])
def test_pr7_evidence_flags_require_literal_true_even_with_a_valid_review(tmp_path, field, value):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance[field] = value
    with pytest.raises(ValueError):
        audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert original.is_file()


@pytest.mark.parametrize("field", ["libraryFileId", "libraryPath", "featureNotes", "testResults", "rollbackContext", "sourceRevision"])
@pytest.mark.parametrize("value", [None, "", [], True])
def test_pr7_provenance_strings_cannot_be_empty_or_mistyped(tmp_path, field, value):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance[field] = value
    with pytest.raises(ValueError):
        audit_replicas(original, replicas, provenance, dependency_assessment=assessment)


@pytest.mark.parametrize("field", ["originalNames", "buildLabels", "sourceFiles"])
@pytest.mark.parametrize("value", [[None], [""], [True], ["good", {}]])
def test_pr7_provenance_lists_require_nonempty_string_members(tmp_path, field, value):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance[field] = value
    with pytest.raises(ValueError):
        audit_replicas(original, replicas, provenance, dependency_assessment=assessment)


@pytest.mark.parametrize("field,value", [
    ("protected", True), ("dependencyState", "required"),
    ("cleanupDecision", "KEEP"), ("deleteAuthorized", True),
    ("deleteAuthorized", False), ("deletionAllowed", True),
    ("unknownContext", "retain this context"),
])
def test_pr7_adapter_cannot_drop_unknown_provenance_restrictions(tmp_path, field, value):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance[field] = value
    original_provenance = deepcopy(provenance)
    original_bytes = original.read_bytes()
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["twoIndependentCopiesVerified"] is True
    assert result["cleanupDecision"] == "KEEP"
    assert result["recommendationEligible"] is False
    assert result["deleteAuthorized"] is False
    assert "POLICY_HOLD" in result["dependencyReview"]["reasons"]
    assert "UNRECOGNIZED_PROVENANCE_FIELD" in result["dependencyReview"]["reasons"]
    assert result["provenance"] == original_provenance == provenance
    assert original.read_bytes() == original_bytes


@pytest.mark.parametrize("secondary_revision", [1, "0", False, None])
def test_pr7_adapter_cannot_prefer_one_of_two_conflicting_library_revisions(tmp_path, secondary_revision):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance["libraryVersionId"] = assessment["artifact"]["revision"]
    provenance["libraryRevision"] = secondary_revision
    original_provenance = deepcopy(provenance)
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["twoIndependentCopiesVerified"] is True
    assert result["cleanupDecision"] == "KEEP"
    assert result["recommendationEligible"] is False
    assert result["deleteAuthorized"] is False
    assert "POLICY_HOLD" in result["dependencyReview"]["reasons"]
    assert "CONFLICTING_LIBRARY_REVISION" in result["dependencyReview"]["reasons"]
    assert result["provenance"] == original_provenance == provenance


def test_pr7_adapter_allows_matching_explicit_library_revisions(tmp_path):
    original, replicas, provenance, assessment = migration_inputs(tmp_path)
    provenance["libraryVersionId"] = float(provenance["libraryRevision"])
    result = audit_replicas(original, replicas, provenance, dependency_assessment=assessment)
    assert result["cleanupDecision"] == "ELIGIBLE_FOR_REVIEW"
    assert result["recommendationEligible"] is True
    assert result["deleteAuthorized"] is False
