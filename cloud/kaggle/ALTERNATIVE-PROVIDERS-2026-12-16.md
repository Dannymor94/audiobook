# Alternative compute candidates — 2026-12-16

Research only, no account, token, resource launch or spending. Do not change Kaggle ledger or production paths.

## Candidate priority
1. Lightning AI: eligible promotional credits, free initial 4-CPU Studio, 10 GB free storage. Free signup without card; GPU credit eligibility, regional access, amount and auto-reload must be verified in actual account. First qualify CPU job/Studio start, exact immutable identity, stop, terminal state, then separate bounded GPU test. Prefer a single batch job over persistent GPU Studio; distinguish wait timeout from enforced runtime bound. No private book text or voice. Sources: https://lightning.ai/docs/platform/overview/faq/billing ; https://lightning.ai/docs/platform/build/ai-studio/start-and-stop-studio ; https://lightning.ai/docs/platform/developers/reference/python/job ; https://api.lightning.ai/docs/platform/overview/getting-started/
2. Modal Starter: $30/month eligible compute, usage beyond free amount billed; GPU activation requires valid payment method per provider guidance. Sandbox supports timeout, terminate(wait=True), poll, stable ID; validate real lifecycle and spending limit semantics, no paid activation without owner decision. Sources: https://modal.com/pricing ; https://modal.com/docs/sdk/py/latest/Sandbox ; https://modal.com/docs/guide/budgets ; https://modal.com/resources/best-gpu-clouds-solo-developers
3. Colab: manual fallback, changing free limits, not unattended pipeline. https://research.google.com/colaboratory/faq.html
4. HF ZeroGPU: 5 min/day free user of existing public Spaces, not equivalent to free custom GPU hosting. https://huggingface.co/docs/hub/en/spaces-api-endpoints
5. Kaggle: retain manual public K4 option; autonomous route HOLD.

## Admission for any alternative
Actual account, verified free balance, no auto recharge or unauthorized charges; protected CI credentials (never chat, no repository-level broad secret); provider resource ID and independent stop, server-enforced runtime bound, terminal status and settled usage; one active test, no auto retries, no private material. CPU test first, then public GPU smoke, then one short public Qwen3-TTS sample. No migration of production or release approval. If any gate unverified, HOLD. No exact GPU-hours projection before rate, allocation and overhead measured.
