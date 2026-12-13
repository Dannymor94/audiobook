"""Read-only throughput analysis of a completed, independently reviewed pilot.

No timing invention, model loading, new synthesis, or production authorization.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from audiobook import pilot_recovery as pr, chapter_stage as cs


POLICY="pilot-throughput-v1"
REVIEW_POLICY="pilot-throughput-review-v1"
LABELS={"accepted","rejected","uncertain"}


def positive_int(x):
    return type(x) is int and x>0


def summarize(ready,review):
    """The reviewer supplies exact audio identities and observed total elapsed.

    The latter is external evidence, not reconstructed from per-take timings.
    Accepted here means listener-rated pilot audio, not accepted book cache.
    """
    if (ready.get("policy")!=pr.POLICY or
            any(ready.get(k) is not False for k in (
                "quality_approved","production_authorized","release_authorized")) or
            review.get("policy")!=REVIEW_POLICY):
        raise ValueError("THROUGHPUT_POLICY")
    records=ready["records"]
    ratings=review["ratings"]
    if (not isinstance(records,list) or not 1<=len(records)<=12
            or not isinstance(ratings,list)):
        raise ValueError("THROUGHPUT_RECORDS")
    known={}
    for r in records:
        if (not pr.CID.fullmatch(r["id"]) or r["id"] in known
                or not pr.SHA.fullmatch(r["wav_sha256"])
                or not positive_int(r["duration_ms"]) or r["duration_ms"]>60000
                or not positive_int(r["wall_ms"])):
            raise ValueError("THROUGHPUT_RECORD")
        known[r["id"]]=r
    decisions={}
    for rating in ratings:
        cid=rating["id"]
        if (cid not in known or cid in decisions or
                rating["wav_sha256"]!=known[cid]["wav_sha256"] or
                rating["decision"] not in LABELS):
            raise ValueError("THROUGHPUT_RATING")
        decisions[cid]=rating["decision"]
    if set(decisions)!=set(known):
        raise ValueError("THROUGHPUT_REVIEW_INCOMPLETE")
    audio=sum(r["duration_ms"] for r in records)
    wall=sum(r["wall_ms"] for r in records)
    if audio>180000:
        raise ValueError("THROUGHPUT_AUDIO_LIMIT")
    elapsed=review.get("observed_elapsed_ms")
    if elapsed is not None and (not positive_int(elapsed) or elapsed<wall):
        raise ValueError("THROUGHPUT_ELAPSED")
    accepted=sum(r["duration_ms"] for cid,r in known.items() if decisions[cid]=="accepted")
    # Keep uncertain distinct from rejected. Neither contributes usable audio.
    counts={label:sum(v==label for v in decisions.values()) for label in sorted(LABELS)}
    return dict(policy=POLICY,takes=len(records),review_counts=counts,
                generated_audio_ms=audio,listener_accepted_audio_ms=accepted,
                per_take_wall_ms=wall,observed_elapsed_ms=elapsed,
                generated_take_rtf=round(wall/audio,4),
                accepted_take_rtf=round(wall/accepted,4) if accepted else None,
                end_to_end_accepted_rtf=round(elapsed/accepted,4) if accepted and elapsed else None,
                accepted_audio_seconds_per_hour=round(3600*accepted/elapsed,2)
                    if accepted and elapsed else None,
                elapsed_evidence="operator_observed" if elapsed else "not_supplied",
                remaining_book_eta=None,production_authorized=False)


def thread_options(logical,affinity,available_ram,*,reserve_gib=4):
    """Advisory trial grid; do not mutate BLAS or Torch settings."""
    if (not positive_int(logical) or not positive_int(affinity) or affinity>logical
            or type(available_ram) is not int or available_ram<0
            or type(reserve_gib) is not int or reserve_gib<4):
        raise ValueError("THROUGHPUT_HOST_INPUT")
    options=[]
    for workers in (1,2):
        need=(12*workers+reserve_gib)*1024**3
        if available_ram<need or affinity<workers:
            continue
        threads=max(1,affinity//workers)
        options.append(dict(workers=workers,torch_threads_per_worker=threads,
                            blas_threads_per_worker=threads,
                            estimated_ram_bytes=need,benchmark_required=True))
    return options


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag",required=True)
    parser.add_argument("--ready-sha256",required=True)
    parser.add_argument("--review",required=True,type=Path)
    parser.add_argument("--review-sha256",required=True)
    args=parser.parse_args()
    try:
        from audiobook import paths, gamebox_diagnostic as gd, gamebox_return as gr
        from audiobook.gamebox import require_gamebox
        from audiobook.recovery_audit import queue_audit
        from audiobook.voice_plan import _unique_object
        require_gamebox()
        if not pr.TAG.fullmatch(args.tag):
            raise ValueError("THROUGHPUT_TAG")
        before=gr.service_observation()
        if gr.service_state(before)["blockers"]:
            raise ValueError("THROUGHPUT_SERVICE")
        with gd.diagnostic_lock(paths.OUT) as verify:
            queue=queue_audit(paths.OUT/"queue")
            if any(queue.get(k,0) for k in gd.QUEUE_HOLDS):
                raise ValueError("THROUGHPUT_QUEUE")
            qpin=gd.queue_snapshot(paths.OUT/"queue")
            root=paths.OUT/"control_pilot"
            if root.is_symlink() or not root.is_dir():
                raise ValueError("THROUGHPUT_PATH")
            folder=root/(args.tag+".takes")
            plan=root/(args.tag+".json")
            if folder.is_symlink() or not folder.is_dir():
                raise ValueError("THROUGHPUT_PATH")
            raw=cs.read_pin(folder/"READY.json",args.ready_sha256,1024**2)
            result=pr.attempt_inventory(folder,plan,verify_audio=True)
            if result["complete_attempts"]!=1:
                raise ValueError("THROUGHPUT_PILOT_INCOMPLETE")
            ready=json.loads(raw,object_pairs_hook=_unique_object)
            review_raw=cs.read_pin(args.review,args.review_sha256,1024**2)
            review=json.loads(review_raw,object_pairs_hook=_unique_object)
            if review.get("ready_sha256")!=args.ready_sha256:
                raise ValueError("THROUGHPUT_REVIEW_PIN")
            report=summarize(ready,review)
            verify()
            if (cs.read_pin(folder/"READY.json",args.ready_sha256,1024**2)!=raw
                    or cs.read_pin(args.review,args.review_sha256,1024**2)!=review_raw
                    or gd.queue_snapshot(paths.OUT/"queue")!=qpin
                    or queue_audit(paths.OUT/"queue")!=queue or gr.service_observation()!=before):
                raise ValueError("THROUGHPUT_CHANGED")
        print(json.dumps(report,indent=2))
        return 0
    except (Exception,SystemExit):
        print(json.dumps(dict(state="hold",reason="THROUGHPUT_REVIEW_HOLD",
                              production_authorized=False)))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
