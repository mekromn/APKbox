package com.mekromn.apkbox.data

import com.mekromn.apkbox.bridge.BridgeCommandType
import com.mekromn.apkbox.bridge.BridgeRequest
import com.mekromn.apkbox.model.ApkRecord
import org.json.JSONArray
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import java.nio.file.Files

class VaultArchiveProvenanceTest {
    private val sha = "a".repeat(64)

    private fun apk() = ApkRecord(
        id = "record-42", projectId = "project-1", displayName = "first.apk",
        label = "Example", packageName = "com.example.app", versionName = "1.0",
        versionCode = 42L, sizeBytes = 123L, sha256 = sha,
        signingCertSha256 = "b".repeat(64), addedAtEpochMs = 1000L,
        isBase = true, chunkCount = 1, newBytesAdded = 123L,
    )

    private fun request(id: String, name: String) = BridgeRequest(
        id = id, type = BridgeCommandType.APK_ARCHIVE_URL,
        downloadUrl = "https://example.com/package.apk",
        expectedApkSha256 = sha, saveToProject = true,
        displayName = name, archiveTitle = name,
        archiveDescription = "Features for $name",
        libraryFileId = "lib-$id", libraryPath = "/$name",
        testNotes = "Validated and reverted $name against baseline",
        rollbackContext = "Restore predecessor if camera preview fails",
        sourceRevision = "commit-1234",
    )

    @Test
    fun differentNamesForSameBytesRemainIndependentlyDiscoverable() {
        val root = Files.createTempDirectory("apkbox-provenance-test").toFile()
        try {
            val ledger = VaultArchiveProvenance(root)
            ledger.record(request("req-1", "first.apk"), apk())
            ledger.record(request("req-2", "second.apk"), apk())
            ledger.record(request("req-1", "first.apk"), apk()) // explicit resume is idempotent
            val events = JSONArray(root.resolve("provenance/$sha.json").readText())
            assertEquals(2, events.length())
            assertEquals("lib-req-1", events.getJSONObject(0).getString("libraryFileId"))
            assertEquals("/second.apk", events.getJSONObject(1).getString("libraryPath"))
            assertEquals("record-42", events.getJSONObject(1).getString("apkRecordId"))
            assertEquals("Validated and reverted second.apk against baseline", events.getJSONObject(1).getString("testNotes"))
            assertEquals("Restore predecessor if camera preview fails", events.getJSONObject(1).getString("rollbackContext"))
            assertEquals("commit-1234", events.getJSONObject(1).getString("sourceRevision"))
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun reusedRequestIdCannotSilentlyRewriteHistoricalContext() {
        val root = Files.createTempDirectory("apkbox-provenance-test").toFile()
        try {
            val ledger = VaultArchiveProvenance(root)
            val original = request("req-1", "first.apk")
            ledger.record(original, apk())
            val rewritten = original.copy(rollbackContext = "erase old regression details")
            assertThrows(IllegalStateException::class.java) {
                ledger.record(rewritten, apk())
            }
            val events = JSONArray(root.resolve("provenance/$sha.json").readText())
            assertEquals(1, events.length())
            assertEquals(original.rollbackContext, events.getJSONObject(0).getString("rollbackContext"))
        } finally {
            root.deleteRecursively()
        }
    }

    @Test
    fun corruptedHistoryMustNotBeSilentlyOverwritten() {
        val root = Files.createTempDirectory("apkbox-provenance-test").toFile()
        try {
            root.resolve("provenance").mkdirs()
            val history = root.resolve("provenance/$sha.json")
            history.writeText("INVALID")
            val ledger = VaultArchiveProvenance(root)
            assertThrows(Exception::class.java) { ledger.record(request("req-1", "first.apk"), apk()) }
            assertEquals("INVALID", history.readText())
        } finally {
            root.deleteRecursively()
        }
    }
}
