# Chapter assembly provenance R1

New opt-in isolated path; existing assemble/master/export unchanged. One complete chapter, explicitly approved input manifest pin plus ordered per-chunk WAV pins and settings pin. Input JSON schema:
policy: chapter-approved-input-v1; section: actual section ID; manifest_sha256: exact raw manifest bytes; settings_sha256: chapter_stage.settings(section_config, book_tags, cover_path); chunks: ordered array of {id,wav_sha256}. Independent local review required: do not generate approval from whatever happens to be in the cache. Helper settings() computes a digest, not permission. Input inventory preparation is manual; no automatic adoption. Use on final reviewed Gamebox checkout, stopped processes and verified backup, after explicit chapter approval.

```bash
.venv/bin/python -B -m audiobook.chapter_stage --input PRIVATE.json --input-sha256 TRUSTED_PIN --tag chapter01 --owner-approved-chapter
```

Actual source/manifest baseline checked using voice_plan, full decode of every WAV, approval pins for locked chunks, legacy-only boundary, source order; no previews. Existing join_chunks + master_wav, distinct private out/chapter_stage/TAG, no overwrite of live section. STARTED, output WAV/index/MP3 fsync, input checks again, full MP3 decode, READY after lock exits. Receipt binds inputs, settings, ordered chunk hashes, WAV/index/MP3 bytes, durations. verify_bundle detects changes. No effect or music addition; existing mastering config preserved. No new dependencies. Five regression scenarios including actual assembly + FFmpeg encoding on synthetic tones (not full loudnorm master test).

Limits: not independent proof of human quality, original source completeness or actual model provenance of legacy WAV; no automatic migration/promotion; private receipt is local evidence, not signature. No strict native-process containment or ABA protection; caller stops all writers. Disk estimate not quota reservation. No real chapter executed. Output stage interruption retains evidence; no resume/overwrite same tag. Final release must consume verified chapter receipts, not current timestamp-based export.