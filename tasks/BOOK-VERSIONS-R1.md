# Local book versions R1

Opt-in research implementation. No network publication, no live export replacement, no actual book render. CI baseline 49024000860 PASS.

Stage requires independently owner-reviewed ordered delivery inventory (delivery-audit-v1) with accepted mastered MP3 SHA-256, durations and metadata, plus separate pinned sources JSON (policy book-version-sources-v1, tracks array in same order: chapter {name, tag, ready_sha256}, credits {name}). Chapter tag refers to out/chapter_stage/TAG; exact READY receipt and all three output pins checked; credits require independently accepted exact MP3 bytes. Verify completeness against original manuscript locally including exclusions. Configured chapter/credit order also checked. This consumes pinned historical chapter receipts, not proof that all underlying live sources remain unchanged; chapter_stage.verify_bundle should be run at chapter review before accepting the receipt. No automatic inventory creation or approval.

```bash
.venv/bin/python -B -m audiobook.book_versions stage --tag VERSION --inventory PRIVATE.json --inventory-sha256 PIN --sources PRIVATE-SOURCES.json --sources-sha256 PIN --owner-approved-stage
```

Only after owner approval. Exclusive version directory out/book_versions/VERSION, STARTED, physically copied MP3s, M4B encoded from verified copies, independent full decode and metadata audit, separate contents.tsv per format. Receipt binds exact all files and input bytes; READY written after lock exit. Partial version is never selectable. Existing versions remain unchanged, no automatic cleanup. Full MP3/M4B acoustic equivalence still not proven for real speech. Cover bytes pinned during build but attached image identity not independently checked. Disk estimate advisory.

After actual listening and separate exact-version approval, local selection:

```bash
.venv/bin/python -B -m audiobook.book_versions select --tag VERSION --ready-sha256 PIN --expected-current none --owner-approved-selection
```

For later selection or rollback replace none with previously observed current.json SHA-256. Rehash target package, compare current pin, preserve previous pointer in selection_history, atomic replacement of current.json + directory fsync. Rollback selects retained version by its original READY pin; no audio file move/delete. No consumer integration yet: legacy export and external players do not consult this pointer automatically. Read current.json to identify selected directory. Local pointer is not external publication. Caller verifies exact local checkout, backup, process quiescence. CAS assumes cooperating writers; file permissions not immutable; verification detects changes, not malicious local actors. Crash after atomic replace but before fsync/report requires reading pointer, not retrying blindly. Four synthetic regression cases; actual stage integration still to test. No production authorization.