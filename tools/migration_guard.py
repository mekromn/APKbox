"""Fail-closed, independent-backup evidence gate for APKbox migration.

This tool NEVER deletes files or grants deletion rights. A clean report is only
a candidate for human review; historic ChatGPT Library links remain active.
"""
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from library_migration import digest
from dependency_review import review_candidate

REQUIRED_PROVENANCE = (
    "originalNames", "libraryFileId", "libraryPath", "buildLabels",
    "featureNotes", "testResults", "rollbackContext", "sourceRevision",
    "sourceFiles", "historicalVersionsVerified", "partialInspectionVerified",
)
OPTIONAL_PROVENANCE = (
    "libraryVersionId", "libraryRevision", "originalIds", "originalLinks",
    "aliases", "roles", "holds", "excludedFromCleanup", "conflicts",
)


def audit_replicas(original, replicas, provenance, user_approved=False, *, dependency_assessment=None):
    src = Path(original)
    if not src.is_file():
        raise ValueError("Original APK must be readable and retained")
    if not isinstance(provenance, dict) or any(k not in provenance for k in REQUIRED_PROVENANCE):
        raise ValueError("Incomplete provenance would lose historical context")
    if provenance["historicalVersionsVerified"] is not True:
        raise ValueError("Historical versions have not been accounted for")
    if provenance["partialInspectionVerified"] is not True:
        raise ValueError("Direct partial inspection/extraction has not been verified")
    def text(value):
        return isinstance(value, str) and bool(value.strip())
    if not isinstance(provenance["originalNames"], list) or not provenance["originalNames"] or not all(text(value) for value in provenance["originalNames"]):
        raise ValueError("Historical names are missing from provenance")
    if not isinstance(provenance["buildLabels"], list) or not provenance["buildLabels"] or not all(text(value) for value in provenance["buildLabels"]):
        raise ValueError("Build labels are missing from provenance")
    if not isinstance(provenance["sourceFiles"], list) or not all(text(value) for value in provenance["sourceFiles"]):
        raise ValueError("Source file preservation list missing from provenance")
    for key in ("libraryFileId", "libraryPath", "featureNotes", "testResults", "rollbackContext", "sourceRevision"):
        if not text(provenance[key]):
            raise ValueError("Incomplete provenance would lose historical context: " + key)
    if not isinstance(replicas, (list, tuple)) or len(replicas) < 2:
        raise ValueError("At least two independently stored, tested recovery copies are required")

    base = digest(src)
    seen_providers = set()
    seen_accounts = set()
    checked = [src]
    proof = []
    for replica in replicas:
        if not isinstance(replica, dict):
            raise ValueError("Invalid replica evidence")
        try:
            path = Path(replica["path"])
            provider = replica["provider"].strip()
            account = replica["account"].strip()
            backup = replica["backupId"].strip()
            retrieval = replica["retrievalProof"].strip()
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError("Replica lacks independent provider/account/readback evidence") from exc
        if not provider or not account or not backup or not retrieval:
            raise ValueError("Replica lacks independent provider/account/readback evidence")
        if provider in seen_providers or account in seen_accounts:
            raise ValueError("Recovery copies must use independent providers and accounts")
        if not path.is_file() or path.suffix.lower() != ".apk":
            raise ValueError("Missing ordinary standalone APK export")
        if any(os.path.samefile(path, other) for other in checked):
            raise ValueError("Same file/inode cannot qualify as an independent copy")
        actual = digest(path)
        if actual != base:
            raise ValueError("SHA-256/size mismatch in external recovery copy; original stays active")
        seen_providers.add(provider)
        seen_accounts.add(account)
        checked.append(path)
        proof.append({
            "provider": provider, "account": account, "backupId": backup,
            "retrievalProof": retrieval, "sha256": actual["sha256"],
            "sizeBytes": actual["sizeBytes"], "standaloneExportVerified": True
        })
    # A byte-valid recovery receipt is not a dependency assessment. The current
    # Library revision must come from source metadata, never from the submitted
    # assessment or a source-code revision that identifies a different object.
    candidate = {
        "id": provenance["libraryFileId"],
        "revision": provenance.get("libraryVersionId", provenance.get("libraryRevision")),
        "sha256": base["sha256"], "sizeBytes": base["sizeBytes"],
        "name": src.name, "path": provenance["libraryPath"],
        "originalNames": deepcopy(provenance["originalNames"]),
        "originalIds": deepcopy(provenance.get("originalIds")),
        "originalLinks": deepcopy(provenance.get("originalLinks")),
        "aliases": deepcopy(provenance.get("aliases")),
    }
    for key in ("roles", "holds", "excludedFromCleanup", "conflicts"):
        if key in provenance:
            candidate[key] = deepcopy(provenance[key])
    # Selecting the supported candidate fields must not erase authoritative
    # restrictions carried by an older or newer provenance producer. Retain the
    # complete original provenance in the receipt and attach an explicit hold.
    adapter_reasons = []
    if set(provenance) - set(REQUIRED_PROVENANCE) - set(OPTIONAL_PROVENANCE):
        adapter_reasons.append("UNRECOGNIZED_PROVENANCE_FIELD")
    if "libraryVersionId" in provenance and "libraryRevision" in provenance:
        left, right = provenance["libraryVersionId"], provenance["libraryRevision"]
        same_type = type(left) is type(right) or type(left) in (int, float) and type(right) in (int, float)
        if not same_type or left != right:
            adapter_reasons.append("CONFLICTING_LIBRARY_REVISION")
    if adapter_reasons:
        original_holds = candidate.get("holds", [])
        candidate["holds"] = (deepcopy(original_holds) if isinstance(original_holds, list)
                              else ["MALFORMED_PROVENANCE_HOLDS"])
        candidate["holds"].extend(adapter_reasons)
    dependency_review = review_candidate(candidate, dependency_assessment)
    dependency_review["reasons"].extend(adapter_reasons)
    if dependency_review["recommendationEligible"]:
        # Do not let an otherwise complete report substitute untested copies
        # for the exact exports read back above. Provider/account declarations
        # still need the report's separate failure-domain evidence.
        verified_replicas = {
            (item["provider"], item["account"], item["backupId"], item["retrievalProof"], item["sha256"], item["sizeBytes"])
            for item in proof
        }
        assessed_replicas = dependency_assessment["recovery"]["replicas"]
        if any((item["provider"], item["account"], item["backupId"], item["readbackRef"], item["sha256"].lower(), item["sizeBytes"]) not in verified_replicas for item in assessed_replicas):
            dependency_review.update(decision="KEEP", recommendationEligible=False)
            dependency_review["reasons"].append("RECOVERY_EVIDENCE_MISMATCH")
    return {
        "schema": "apkbox-library-migration/redundant-evidence-v1",
        "verifiedAt": datetime.now(timezone.utc).isoformat(),
        "originalName": src.name,
        "sha256": base["sha256"], "sizeBytes": base["sizeBytes"],
        "provenance": deepcopy(provenance),
        "replicas": proof, "twoIndependentCopiesVerified": True,
        "portableExportsVerified": True,
        "partialInspectionVerified": True,
        "userApprovedForReview": user_approved is True,
        "legacyLibraryLinkPreserved": True,
        "dependencyReview": dependency_review,
        "recommendationEligible": dependency_review["recommendationEligible"],
        "cleanupDecision": dependency_review["decision"],
        "deleteAuthorized": False,
        "note": (
            "Evidence only: replica provider/account identifiers are declared, not independently "
            "authenticated. Verify actual failure domains and retention. No original can be "
            "removed by this tool; deleting would invalidate its old Library URL."
        )
    }
