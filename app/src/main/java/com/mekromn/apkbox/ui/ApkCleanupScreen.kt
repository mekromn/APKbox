package com.mekromn.apkbox.ui

import android.os.Environment
import android.text.format.DateUtils
import android.text.format.Formatter
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Android
import androidx.compose.material.icons.rounded.ArrowBack
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Storage
import androidx.compose.material.icons.rounded.WarningAmber
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.mekromn.apkbox.data.ApkDiskCleanupScanner
import com.mekromn.apkbox.model.ApkProject
import com.mekromn.apkbox.model.ApkRecord
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

enum class CleanupFilter(val label: String) {
    ALL("All"),
    STORED("Vault match"),
    NOT_STORED("No match"),
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ApkCleanupScreen(
    projects: List<ApkProject>,
    records: List<ApkRecord>,
    hasDirectFileAccess: Boolean,
    onRequestFileAccess: () -> Unit,
    onDismiss: () -> Unit,
) {
    BackHandler(onBack = onDismiss)

    val context = LocalContext.current
    val root = remember { Environment.getExternalStorageDirectory() }
    val projectsById = remember(projects) { projects.associateBy { it.id } }

    var candidates by remember { mutableStateOf<List<ApkDiskCleanupScanner.Candidate>>(emptyList()) }
    var filter by remember { mutableStateOf(CleanupFilter.ALL) }
    var query by remember { mutableStateOf("") }
    var scanning by remember { mutableStateOf(false) }
    var scanError by remember { mutableStateOf<String?>(null) }
    var unreadableDirectories by remember { mutableIntStateOf(0) }
    var unreadableFiles by remember { mutableIntStateOf(0) }
    var directoriesVisited by remember { mutableIntStateOf(0) }
    var refreshKey by remember { mutableIntStateOf(0) }

    LaunchedEffect(hasDirectFileAccess, refreshKey, records) {
        if (!hasDirectFileAccess) {
            candidates = emptyList()
            return@LaunchedEffect
        }
        scanning = true
        scanError = null
        try {
            val result = withContext(Dispatchers.IO) {
                ApkDiskCleanupScanner.scan(context, root, records)
            }
            candidates = result.candidates
            directoriesVisited = result.directoriesVisited
            unreadableDirectories = result.unreadableDirectories
            unreadableFiles = result.unreadableFiles
        } catch (t: Throwable) {
            scanError = t.message ?: "APK scan failed."
        } finally {
            scanning = false
        }
    }

    val storedCandidates = remember(candidates) { candidates.filter { it.hasExactVaultMatch } }
    val matchingBytes = remember(storedCandidates) { storedCandidates.sumOf { it.sizeBytes } }

    val visible = remember(candidates, filter, query) {
        candidates.filter { candidate ->
            val filterMatch = when (filter) {
                CleanupFilter.ALL -> true
                CleanupFilter.STORED -> candidate.hasExactVaultMatch
                CleanupFilter.NOT_STORED -> !candidate.hasExactVaultMatch
            }
            filterMatch && (query.isBlank() || candidate.name.contains(query, ignoreCase = true) ||
                candidate.path.contains(query, ignoreCase = true))
        }
    }

    Scaffold(
        containerColor = MaterialTheme.colorScheme.surface,
        topBar = {
            Column {
                TopAppBar(
                    navigationIcon = {
                        IconButton(onClick = onDismiss) {
                            Icon(Icons.Rounded.ArrowBack, contentDescription = "Back")
                        }
                    },
                    title = {
                        Column {
                            Text("APK cleanup", fontWeight = FontWeight.Bold)
                            Text(
                                "Inspect vault matches · originals kept",
                                style = MaterialTheme.typography.labelSmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    },
                    actions = {
                        IconButton(
                            enabled = !scanning && hasDirectFileAccess,
                            onClick = { refreshKey++ },
                        ) {
                            Icon(Icons.Rounded.Refresh, contentDescription = "Rescan")
                        }
                    },
                    colors = TopAppBarDefaults.topAppBarColors(containerColor = MaterialTheme.colorScheme.surface),
                )
                if (scanning) LinearProgressIndicator(Modifier.fillMaxWidth())
            }
        },
    ) { padding ->
        when {
            !hasDirectFileAccess -> {
                CleanupAccessGate(
                    modifier = Modifier.fillMaxSize().padding(padding),
                    onRequestFileAccess = onRequestFileAccess,
                )
            }
            else -> {
                LazyColumn(
                    modifier = Modifier.fillMaxSize(),
                    contentPadding = PaddingValues(
                        start = 14.dp,
                        end = 14.dp,
                        top = padding.calculateTopPadding() + 10.dp,
                        bottom = padding.calculateBottomPadding() + 24.dp,
                    ),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    item {
                        CleanupSummaryCard(
                            totalCount = candidates.size,
                            storedCount = storedCandidates.size,
                            matchingBytes = matchingBytes,
                            directoriesVisited = directoriesVisited,
                            unreadableDirectories = unreadableDirectories,
                            unreadableFiles = unreadableFiles,
                        )
                    }
                    item {
                        OutlinedTextField(
                            value = query,
                            onValueChange = { query = it },
                            modifier = Modifier.fillMaxWidth(),
                            singleLine = true,
                            shape = RoundedCornerShape(22.dp),
                            placeholder = { Text("Search filename or path") },
                            leadingIcon = { Icon(Icons.Rounded.Search, null) },
                        )
                    }
                    item {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            CleanupFilter.entries.forEach { option ->
                                FilterChip(
                                    selected = filter == option,
                                    onClick = { filter = option },
                                    label = { Text(option.label) },
                                )
                            }
                        }
                    }
                    item {
                        Text(
                            "Keep originals. Cleanup requires a dependency assessment, tested recovery " +
                                "with two independent providers/accounts, and a review of historical links. " +
                                "Those checks are not available in this scanner.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }

                    scanError?.let { error ->
                        item {
                            Card(
                                colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.errorContainer),
                            ) {
                                Text(
                                    error,
                                    Modifier.padding(16.dp),
                                    color = MaterialTheme.colorScheme.onErrorContainer,
                                )
                            }
                        }
                    }

                    when {
                        scanning && candidates.isEmpty() -> item {
                            CleanupEmptyMessage("Scanning shared storage…", "APKbox is finding .apk files and checking exact vault matches.")
                        }
                        !scanning && visible.isEmpty() -> item {
                            CleanupEmptyMessage(
                                if (candidates.isEmpty()) "No APK files found" else "No matching APKs",
                                if (candidates.isEmpty()) {
                                    if (unreadableDirectories > 0 || unreadableFiles > 0) {
                                        "No readable .apk files were found. Some storage entries could not be inspected."
                                    } else {
                                        "No .apk files were found in accessible shared storage."
                                    }
                                } else "Try another filter or search.",
                            )
                        }
                        else -> items(visible, key = { it.path }) { candidate ->
                            val stored = candidate.storedRecord
                            val projectName = stored?.let { projectsById[it.projectId]?.name }
                            CleanupCandidateRow(
                                candidate = candidate,
                                projectName = projectName,
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun CleanupAccessGate(modifier: Modifier, onRequestFileAccess: () -> Unit) {
    Box(modifier.padding(24.dp), contentAlignment = Alignment.Center) {
        Card(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(28.dp),
            colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer),
        ) {
            Column(Modifier.padding(24.dp)) {
                Icon(Icons.Rounded.Storage, null, Modifier.size(38.dp))
                Spacer(Modifier.size(14.dp))
                Text("Shared-storage access required", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                Spacer(Modifier.size(8.dp))
                Text(
                    "APK inspection needs the same All files access used by APKbox's custom file browser so it can find and hash shared-storage APKs.",
                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                )
                Spacer(Modifier.size(18.dp))
                Button(onClick = onRequestFileAccess) {
                    Icon(Icons.Rounded.Settings, null)
                    Spacer(Modifier.size(8.dp))
                    Text("Enable file access")
                }
            }
        }
    }
}

@Composable
private fun CleanupSummaryCard(
    totalCount: Int,
    storedCount: Int,
    matchingBytes: Long,
    directoriesVisited: Int,
    unreadableDirectories: Int,
    unreadableFiles: Int,
) {
    val context = LocalContext.current
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(26.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.primaryContainer),
    ) {
        Column(Modifier.padding(18.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text("Exact vault matches · kept", style = MaterialTheme.typography.labelLarge)
                    Text(
                        Formatter.formatFileSize(context, matchingBytes),
                        style = MaterialTheme.typography.headlineMedium,
                        fontWeight = FontWeight.Bold,
                    )
                }
                Surface(shape = CircleShape, color = MaterialTheme.colorScheme.surface.copy(alpha = 0.82f)) {
                    Text(
                        "$storedCount matches",
                        Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
                        style = MaterialTheme.typography.labelLarge,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            Spacer(Modifier.size(12.dp))
            Text(
                buildString {
                    append("$totalCount APK file${if (totalCount == 1) "" else "s"} found · $directoriesVisited folders scanned")
                    val unreadableFolderOnly = (unreadableDirectories - unreadableFiles).coerceAtLeast(0)
                    if (unreadableFolderOnly > 0) append(" · $unreadableFolderOnly inaccessible folder${if (unreadableFolderOnly == 1) "" else "s"}")
                    if (unreadableFiles > 0) append(" · $unreadableFiles APK read issue${if (unreadableFiles == 1) "" else "s"}")
                },
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onPrimaryContainer,
            )
        }
    }
}

@Composable
private fun CleanupCandidateRow(
    candidate: ApkDiskCleanupScanner.Candidate,
    projectName: String?,
) {
    val context = LocalContext.current
    val stored = candidate.storedRecord
    Card(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(20.dp),
        colors = CardDefaults.cardColors(
            containerColor = MaterialTheme.colorScheme.surfaceContainerLow,
        ),
    ) {
        Column(Modifier.fillMaxWidth().padding(14.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Surface(
                    shape = RoundedCornerShape(14.dp),
                    color = when {
                        candidate.hasExactVaultMatch -> MaterialTheme.colorScheme.primaryContainer
                        candidate.hashReadFailed -> MaterialTheme.colorScheme.tertiaryContainer
                        else -> MaterialTheme.colorScheme.errorContainer
                    },
                ) {
                    Icon(
                        Icons.Rounded.Android,
                        null,
                        Modifier.padding(10.dp).size(26.dp),
                    )
                }
                Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                    Text(candidate.name, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis)
                    Text(
                        "${Formatter.formatFileSize(context, candidate.sizeBytes)} · ${DateUtils.getRelativeTimeSpanString(candidate.modifiedAtEpochMs)}",
                        style = MaterialTheme.typography.labelMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            Spacer(Modifier.size(10.dp))
            HorizontalDivider()
            Spacer(Modifier.size(10.dp))
            Text(
                candidate.path,
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
            )
            Spacer(Modifier.size(7.dp))
            when {
                stored != null && candidate.hasExactVaultMatch -> {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.CheckCircle, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.primary)
                        Spacer(Modifier.size(6.dp))
                        Text(
                            buildString {
                                append("Exact vault match")
                                if (!projectName.isNullOrBlank()) append(" · $projectName")
                                append(" · ${stored.displayName}")
                            },
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.primary,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                candidate.hashReadFailed -> {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.WarningAmber, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.tertiary)
                        Spacer(Modifier.size(6.dp))
                        Text(
                            "SHA-256 read issue · vault match unknown",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.tertiary,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                else -> {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.WarningAmber, null, Modifier.size(16.dp), tint = MaterialTheme.colorScheme.error)
                        Spacer(Modifier.size(6.dp))
                        Text(
                            "No exact match in the scanned vault records",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.error,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
            }
            Spacer(Modifier.size(7.dp))
            Text(
                "${candidate.cleanupReview.decision} · dependency and recovery review required",
                style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                fontWeight = FontWeight.SemiBold,
            )
        }
    }
}

@Composable
private fun CleanupEmptyMessage(title: String, body: String) {
    Card(
        modifier = Modifier.fillMaxWidth(),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surfaceContainerLow),
    ) {
        Column(Modifier.fillMaxWidth().padding(24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Icon(Icons.Rounded.Storage, null, Modifier.size(34.dp), tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.size(8.dp))
            Text(title, fontWeight = FontWeight.Bold)
            Text(body, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

