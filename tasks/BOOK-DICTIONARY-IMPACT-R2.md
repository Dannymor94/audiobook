# Whole-book dictionary impact R2

Use existing voice_plan (exact baseline manifest, padded input, source ordinals and carrier hash-gap detection). The new read-only module compares all independently enumerated sections, including configured skips rather than assuming they are irrelevant. It requires the existing canonical lock and a quiescent queue on Gamebox. It distinguishes changed existing audio, changed missing audio, locked change, hash gaps, unchanged technical WAV candidates, missing/manual audio and transaction context review. No automatic reuse authorization. Global dictionary identity may invalidate a transaction context even where chunk hash is unchanged. Reports only aggregate counts and section indices. No text, WAV writes, model load, or application.

```sh
uv run --offline --no-sync python -m audiobook.book_dictionary_impact --expected-sections-file PRIVATE.json --expected-sections-sha256 TRUSTED_PIN --rules-file CANDIDATE.json
```

All inputs local; use independently verified expected section IDs. Five synthetic test scenarios. Limitations: dictionary additions/overrides only, not arbitrary source edits or removal of dictionary rules. All sections require valid current manifests, including short/excluded ones; unknown coverage is held, not treated as zero impact. Enum splits remain unsupported by voice_plan. File snapshots are not an atomic filesystem view; actual model context, audio quality and replacement protocol remain open. No automatic authorization, even when impact_complete is true. Existing source/cache untouched.