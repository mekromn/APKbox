package com.mekromn.apkbox.data

import android.content.Context
import com.mekromn.apkbox.bridge.BridgeRequest
import com.mekromn.apkbox.model.ApkRecord
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileOutputStream
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.util.UUID

/**
 * Append-only history of every original filename/source label for content-addressed APK records.
 *
 * Files are kept *inside* apkbox-vault so VaultBackupManager includes them in an off-device backup.
 * This protects distinct historical feature/rollback labels even when their APK bytes deduplicate.
 */
class VaultArchiveProvenance(private val vaultRoot: File) {
    constructor(context: Context) : this(File(context.applicationContext.filesDir, "apkbox-vault"))

    companion object {
        private val SHA = Regex("[0-9a-f]{64}")
    }

    @Synchronized
    fun record(request: BridgeRequest, apk: ApkRecord) {
        val digest = apk.sha256.lowercase()
        require(SHA.matches(digest)) { "Invalid APK content hash in vault record." }
        require(request.expectedApkSha256.equals(digest, ignoreCase = true)) {
            "Source hash and APKbox record disagree. Provenance not recorded."
        }

        val directory = File(vaultRoot, "provenance")
        check(directory.isDirectory || directory.mkdirs()) { "Cannot create vault provenance directory." }
        val path = File(directory, "$digest.json")
        val events = if (path.exists()) JSONArray(path.readText(Charsets.UTF_8)) else JSONArray()

        for (index in 0 until events.length()) {
            val existing = events.getJSONObject(index)
            if (existing.optString("requestId") == request.id) {
                check(existing.optString("apkRecordId") == apk.id &&
                    existing.optString("libraryFileId") == request.libraryFileId &&
                    existing.optString("libraryPath") == request.libraryPath &&
                    existing.optString("originalName") == request.displayName &&
                    existing.optString("title") == request.archiveTitle &&
                    existing.optString("description") == request.archiveDescription &&
                    existing.optString("testNotes") == request.testNotes &&
                    existing.optString("rollbackContext") == request.rollbackContext &&
                    existing.optString("sourceRevision") == request.sourceRevision) {
                    "The same request ID already belongs to a different source alias."
                }
                return
            }
        }

        events.put(JSONObject()
            .put("schema", 1)
            .put("requestId", request.id)
            .put("verifiedAtEpochMs", System.currentTimeMillis())
            .put("apkRecordId", apk.id)
            .put("projectId", apk.projectId)
            .put("apkSha256", digest)
            .put("packageName", apk.packageName)
            .put("versionName", apk.versionName)
            .put("versionCode", apk.versionCode)
            .put("signingCertSha256", apk.signingCertSha256 ?: JSONObject.NULL)
            .put("libraryFileId", request.libraryFileId)
            .put("libraryPath", request.libraryPath)
            .put("originalName", request.displayName)
            .put("title", request.archiveTitle)
            .put("description", request.archiveDescription)
            .put("testNotes", request.testNotes)
            .put("rollbackContext", request.rollbackContext)
            .put("sourceRevision", request.sourceRevision))

        val temporary = File(directory, ".$digest.${UUID.randomUUID()}.tmp")
        try {
            FileOutputStream(temporary).use { output ->
                output.write(events.toString(2).toByteArray(Charsets.UTF_8))
                output.fd.sync()
            }
            // Do not delete the live provenance before replacing it. Failure keeps all old data.
            Files.move(
                temporary.toPath(), path.toPath(),
                StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING,
            )
        } finally {
            temporary.delete()
        }
    }
}
