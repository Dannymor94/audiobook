# Delivery audit R1

Existing export checks chapter MP3 timestamp against manifest, not exact assembly provenance; assembly index has truncated chunk hash and seed, not WAV identity. Existing MP3/M4B publishing moves older outputs before final promotion; contents.tsv is shared by formats. No automatic release. Added independent read-only verifier, leaving existing export untouched.

Use owner-local, independently verified ordered inventory (policy delivery-audit-v1, title, author, cover bool, sample_rate, channels, tracks array with name, title, duration_ms, sha256 of accepted mastered MP3). Include configured credits if applicable. This inventory is not generated from the exported files; it must reflect independently verified original book scope and reviewed source audio. No missing/extra tracks, no preview as full track. SHA-256 pin supplied separately.

```bash
.venv/bin/python -B -m audiobook.delivery_audit --inventory PRIVATE.json --inventory-sha256 TRUSTED_PIN --mp3 out/export/mp3 --m4b out/export/BOOK.m4b
```

Checks: MP3 exact names, exact playlist, exact bytes and tags, container duration, audio format and cover presence, full decode. M4B exact chapter count/order/title/timeline, metadata, AAC format, cover presence, full decode, byte stability during verification. Timing tolerance 3ms per boundary, 250ms+50ms/track total codec/container allowance (conservative proposed limits; verify on real outputs). It does not prove M4B content equivalence, cover identity, source assembly provenance, quality or release approval. Shared contents.tsv not checked because overwritten by either export; requires format-specific receipt. No partial export promotion or resume changes. Six synthetic cases with mocked probe/decode, actual FFmpeg integration still required. CLI Gamebox-only with canonical lock; stop all writers manually before audit. No source/cache writes and no real export generated.