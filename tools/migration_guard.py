"""Fail-closed, independent-backup evidence gate for APKbox migration.

This tool NEVER deletes files or grants deletion rights. A clean report is only
a candidate for human review; historic ChatGPT Library links remain active.
"""
import os
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path

from library_migration import digest

REQUIRED_PROVENANCE = (
    "originalNames", "libraryFileId", "libraryPath", "buildLabels",
    "featureNotes", "testResults", "rollbackContext", "sourceRevision",
    "sourceFiles", "historicalVersionsVerified", "partialInspectionVerified",
)


def audit_replicas(original, replicas, provenance, user_approved=False):
    src = Path(original)
    if not src.is_file():
        raise ValueError("Original APK must be readable and retained")
    if not isinstance(provenance, dict) or any(k not in provenance for k in REQUIRED_PROVENANCE):
        raise ValueError("Incomplete provenance would lose historical context")
    if not provenance["historicalVersionsVerified"]:
        raise ValueError("Historical versions have not been accounted for")
    if not provenance["partialInspectionVerified"]:
        raise ValueError("Direct partial inspection/extraction has not been verified")
    if not isinstance(provenance["originalNames"], list) or not provenance["originalNames"]:
        raise ValueError("Historical names are missing from provenance")
    if not isinstance(provenance["buildLabels"], list) or not provenance["buildLabels"]:
        raise ValueError("Build labels are missing from provenance")
    if not isinstance(provenance["sourceFiles"], list):
        raise ValueError("Source file preservation list missing from provenance")
    if len(replicas) < 2:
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
    return {
        "schema": "apkbox-library-migration/redundant-evidence-v1",
        "verifiedAt": datetime.now(timezone.utc).isoformat(),
        "originalName": src.name,
        "sha256": base["sha256"], "sizeBytes": base["sizeBytes"],
        "provenance": deepcopy(provenance),
        "replicas": proof, "twoIndependentCopiesVerified": True,
        "portableExportsVerified": True,
        "partialInspectionVerified": True,
        "userApprovedForReview": bool(user_approved),
        "legacyLibraryLinkPreserved": True,
        "deleteAuthorized": False,
        "note": (
            "Evidence only: replica provider/account identifiers are declared, not independently "
            "authenticated. Verify actual failure domains and retention. No original can be "
            "removed by this tool; deleting would invalidate its old Library URL."
        )
    }
