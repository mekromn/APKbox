package com.mekromn.apkbox.data

/**
 * Native cleanup has no authenticated, artifact-bound dependency assessment source yet.
 * A local vault hash match is useful for inspection, but is not independent recovery evidence
 * or permission to recommend removal. Keep this adapter closed until that source is wired.
 *
 * Policy: https://github.com/mekromn/APKbox/issues/8#issuecomment-7635491439
 */
object CleanupDependencyGate {
    enum class Decision { KEEP }

    enum class MissingEvidence {
        FUNCTIONAL_DEPENDENCY_ASSESSMENT,
        INDEPENDENT_RECOVERY_AND_RESTORE,
        HISTORICAL_LINK_IMPACT,
        BYTE_IDENTITY,
    }

    class Review internal constructor(
        val hasExactVaultMatch: Boolean,
        val missingEvidence: Set<MissingEvidence>,
    ) {
        val decision: Decision get() = Decision.KEEP
        val canRecommendRemoval: Boolean get() = false
        val deleteAuthorized: Boolean get() = false
    }

    fun reviewUnassessedCandidate(
        hasExactVaultMatch: Boolean,
        hashReadFailed: Boolean = false,
    ): Review = Review(
        hasExactVaultMatch = hasExactVaultMatch && !hashReadFailed,
        missingEvidence = buildSet {
            add(MissingEvidence.FUNCTIONAL_DEPENDENCY_ASSESSMENT)
            add(MissingEvidence.INDEPENDENT_RECOVERY_AND_RESTORE)
            add(MissingEvidence.HISTORICAL_LINK_IMPACT)
            if (!hasExactVaultMatch || hashReadFailed) add(MissingEvidence.BYTE_IDENTITY)
        },
    )

    /** A list of paths cannot carry the required review or exact-batch authorization. */
    fun blockedPathsForUnreviewedDeletion(paths: Collection<String>): Set<String> = paths.toSet()
}
