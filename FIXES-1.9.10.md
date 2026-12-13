# AniVault 1.9.10 — Update shutdown hotfix

The supplied 1.9.8 logs show completed database/worker shutdown followed by the
external updater's process-exit timeout. The installer had not started. A real
subprocess reproduction also saves and closes the profile but stays alive with
a secondary window when relying solely on implicit last-window shutdown.

The production entry point now explicitly quits Qt after graceful shutdown.
Shutdown also waits for the shared background work queue, including profile
writers, before closing the main database. An atomic acknowledgement is written
only after that work and database closure complete.

The external helper waits for exit and can recover a leftover windowless origin
process only with the matching one-time acknowledgement, PID, executable path and
process start time. Unconfirmed shutdown, an active window, another installation,
a reused PID or a wrong acknowledgement cannot trigger this timeout recovery.
Installer checksum validation and existing installer-exit-code recovery remain.

Failures keep the verified installer for retry and identify the actual helper
log, rather than pointing to an installer log that may never have been created.
No original media or library schema changes are part of this hotfix.

The already-installed updater cannot acquire its own shutdown fix before the
first successful installation. An affected 1.9.8 installation therefore needs a
one-time external installer after the old process has fully exited. Subsequent
updates use the corrected automatic handoff. Do not end an active scan/player
process before allowing normal shutdown and state saving.

This hotfix is prepared locally; publication requires separate authorization.
