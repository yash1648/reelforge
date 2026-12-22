# Natural-media import and human evaluation

Status (Phase 10.1): user confirmed no rights-cleared natural recordings are available. Existing corpus is synthetic and cannot establish natural-media editorial quality. No human labels, acceptance rates or quality scores are fabricated.

When ready, supply 3–5 recordings you own or have explicit processing permission for: a monologue, two-person conversation, and a tutorial/slides recording. Prefer 5–30 minutes, with representative accents, scene changes and background noise. Record provenance and consent; exclude private or sensitive information you do not want stored locally.

Launch `reelforge --root /disk/path/reelforge studio`, create a project, and import the local recording. Generate two or more reels with the baseline provider first. Use Studio's Review/QA workspace to review the actual video and its source context; QA automation is not human editorial approval.

For each reel, a human should record accept/reject, whether the thought is complete, whether context/meaning is preserved, whether framing hides important content, subtitle accuracy/readability, audio quality and boundary timing. Record specific timestamps and corrections. Use the real feedback controls/CLI; leave unanswered criteria missing. Never convert absence of feedback into a positive score.

Export a review queue and feedback only after authorized recordings exist. Compare baseline and Director output using blinded ordering where practical. Stable v1.0 requires genuine reviewed examples and calibrated acceptance criteria; the synthetic corpus alone is insufficient.
