package com.mekromn.apkbox.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CleanupDependencyGateTest {
    @Test
    fun exactVaultMatchCannotRecommendCleanupWithoutDependencyAndRecoveryEvidence() {
        val result = CleanupDependencyGate.reviewUnassessedCandidate(hasExactVaultMatch = true)
        assertTrue(result.hasExactVaultMatch)
        assertEquals(CleanupDependencyGate.Decision.KEEP, result.decision)
        assertFalse(result.canRecommendRemoval)
        assertFalse(result.deleteAuthorized)
        assertTrue(result.missingEvidence.containsAll(setOf(
            CleanupDependencyGate.MissingEvidence.FUNCTIONAL_DEPENDENCY_ASSESSMENT,
            CleanupDependencyGate.MissingEvidence.INDEPENDENT_RECOVERY_AND_RESTORE,
            CleanupDependencyGate.MissingEvidence.HISTORICAL_LINK_IMPACT,
        )))
    }

    @Test
    fun unknownVaultIdentityIsKept() {
        val result = CleanupDependencyGate.reviewUnassessedCandidate(hasExactVaultMatch = false)
        assertEquals(CleanupDependencyGate.Decision.KEEP, result.decision)
        assertTrue(result.missingEvidence.contains(CleanupDependencyGate.MissingEvidence.BYTE_IDENTITY))
        assertFalse(result.canRecommendRemoval)
        assertFalse(result.deleteAuthorized)
    }

    @Test
    fun conflictingHashReadAndVaultMatchCannotBecomeEvidence() {
        val result = CleanupDependencyGate.reviewUnassessedCandidate(
            hasExactVaultMatch = true,
            hashReadFailed = true,
        )
        assertFalse(result.hasExactVaultMatch)
        assertEquals(CleanupDependencyGate.Decision.KEEP, result.decision)
        assertTrue(result.missingEvidence.contains(CleanupDependencyGate.MissingEvidence.BYTE_IDENTITY))
        assertFalse(result.canRecommendRemoval)
        assertFalse(result.deleteAuthorized)
    }

    @Test
    fun pathOnlyCallsCannotExemptProtectedOrRedundantArtifacts() {
        val paths = listOf(
            "/android-ndk-r28c-linux(1).z01",
            "/android-ndk-r28c-linux(1).z02",
            "/android-ndk-r28c-linux(1).zip",
            "/models/birefnet.onnx",
            "/source/native-source.zip",
            "/rollback/known-working.apk",
            "/duplicate/already-in-vault.apk",
        )
        assertEquals(paths.toSet(), CleanupDependencyGate.blockedPathsForUnreviewedDeletion(paths))
    }
}
