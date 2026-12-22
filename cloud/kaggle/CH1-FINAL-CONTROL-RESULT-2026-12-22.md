# CH1 final control — result, 2026-12-22

**RAW_SYNTHESIS_PASS / OWNER_STRESS_PASS / TRIM_REPAIR_REQUIRED**.

The owner confirmed correct stress by listening. This is acceptance of the heard control samples, not acoustic certification for every one of the 238 chapter rows. Voice naturalness/likeness has not been separately reconfirmed for this fully marked configuration. No new GPU experiment is needed to address the carrier-trimming issue.

## Evidence

- Original raw take archive SHA256 `78ecf6482c1a8e99ffe864f45c845e92064763c1d147d383dd1164f8a0b6fb9b`: RAW_COMPLETE, six takes, 62.64 s, two T4 workers, 128.54 s wall-clock worker stage; original control-plan and runtime pins, six receipts, WAV hashes, row and token hashes checked.
- The full result archive embedded in the second owner upload matches the raw archive: six raw WAV, three unchanged noncarrier listen WAV. Three carrier rows (neutral/previous) failed with TypeError, not a wrong-stress finding. Result status TRIM_REVIEW_REQUIRED.
- ASR was Faster-Whisper 1.2.1 / PyAV 19.1.0; the known [PyAV 19 compatibility issue](https://github.com/SYSTRAN/faster-whisper/issues/1589) is a strong explanation of the common TypeError. The original code did not retain the exception detail, so root cause is not yet demonstrated from that log. The repair pins PyAV 18.1.0, preflights actual audio decoding, resamples 24 kHz to 16 kHz, and passes the decoded waveform to Whisper. CPU only.
- [CPU repair notebook](Audiobook-CH1-Final-Control-CPU-Repair.ipynb) reuses the exact raw archive and control plan, including Kaggle's automatically extracted 19-file raw dataset (all 19 original member SHA256 hashes are independently verified). Attach the private raw dataset and the private control JSON dataset; an optional combined private pack also works. No sensitive text or audio is included in this repository. Strict seam checks; failed cuts retain raw and private timing evidence; error messages are now explicit. The three original noncarrier WAV remain byte-identical.
- Local CPU-only synthetic suite 25/25 PASS, and both actual six-row raw archive / plan and extracted 19-member dataset reconciliation PASS. The repaired ASR has not yet been executed in live Kaggle; neither trim success nor production readiness is claimed.

Next: one CPU repair of existing audio (accelerator None), check seam receipts, record voice acceptance. No repeat synthesis of the control. Production requires bounded resumable chapter rendering and assembly of only correctly cut rows; no launch without explicit owner approval.
