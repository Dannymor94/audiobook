# CH1 R6 — bounded dual T4 pilot

R5 owner accepted voice likeness. R6 uses the same pinned model, author ICL reference, FP16/SDPA and temperature. Two processes each see one T4. No automatic provider submission or production writes.

## Local preparation

Use the existing independently prepared private plan from `prepare_chapter_plan.py` for `08_glava_1_zver_vnutri_nas_instinkty_eto_ne`. If it does not exist, run the existing preparation command on the verified local checkout with the private source, manifest, dictionary, reference, transcript and latents.

```sh
python cloud/kaggle/r6_plan.py PATH_TO_CHAPTER_PLAN.json ch1-r6-pilot.json
```

This exports ordered eligible rows using the exact existing model input and seed, with no change to pronunciation or source. Up to 12 items, 1200 input characters, aggregate cap ≤2160 tokens (180 s at 12 Hz), at least two rows. Rows with a carrier or a locked take are skipped. The pilot is therefore a technical and listening sample of eligible chunks, which may be noncontiguous. Carrier trimming remains a separate required step before a complete chapter render. Keep the private plan local until the owner authorizes transfer.

## Kaggle manual pilot

Use the provided notebook. Attach the same private reference and verified model datasets used in R5, and the private R6 pilot JSON after authorization. Supply the SHA printed by the exporter in the notebook. Use GPU T4 x2 and Internet during dependency setup only. Check available quota and attended stop before starting. The notebook verifies input before installation, preserves Kaggle's existing GPU packages, avoids apt/ensurepip, and uses the R5-tested dependency versions. The inference path uses verified local model weights in offline mode.

The deadline is 900 s, excluding the operator's manual provider shutdown. Stop the Kaggle session after downloading outputs, including on failure. The deadline does not release provider GPU allocation.

## Outputs and resume

Download the entire ch1-r6/chunks folder and report.json if present. A completed chunk directory has a WAV, SHA receipt and metrics. The identity binds the pilot digest, prepared row, model/reference/runtime/code profile. On a new session attach the extracted prior chunk directories as a private input dataset. Valid completed chunks are copied and reused, including when a previous run stopped before report creation. Corrupt/incomplete or ambiguous input raises an error. A new run with changed code/runtime uses a different identity. No provider storage is assumed durable until downloaded or otherwise separately preserved. No automatic upload.

Review audio and timings before allowing chapter render. Production cache stays separate. No real GPU execution or audio quality verification was performed for this candidate.
