# Technical literature review

This review distinguishes localization, end-to-end remediation, benchmark design,
and safety control. Publication status matters: a peer-reviewed result and an
arXiv preprint are not treated as equivalent evidence.

## Localization and proposal generation

ThinkFL uses a lightweight model, tool-guided Recursion-of-Thought, progressive
GRPO reinforcement fine-tuning, and a multi-factor localization grader. Its role
in VeriMLOps is historical root-cause ranking. Its training-time reward/grader is
not an operational recovery verifier and does not establish that a deployment is
healthy after an action.

RCAgent demonstrates autonomous, tool-augmented evidence collection for cloud root
cause analysis, including mechanisms for tool trajectories and stabilization. We
reuse the principle of bounded typed tools but place execution authorization and
success judgment outside the agent. mABC uses specialized agents, a fixed
workflow, and blockchain-inspired voting for microservice RCA. It motivates the
collaborative proposal arm, not a claim that voting makes an action safe.

Flow-of-Action and COCA are relevant proposal-layer approaches described in the
project brief. The former emphasizes SOP-guided workflows; the latter emphasizes
code and execution-path context. They remain proposal/evidence mechanisms in this
architecture and receive no privileged controller authority.

## End-to-end remediation

MicroRemed/ThinkRemed and E2E-REME are direct prior work because they study
execution and feedback rather than localization alone. Therefore VeriMLOps does
not claim to invent autonomous remediation, iterative repair, or verification
loops. The narrower hypothesis is whether an external deterministic verifier,
ML-regression-quality gate, immutable state reconciliation, and independently
verified compensation change false acceptance and verified recovery in the same
matched MLOps scenarios.

GuardedAct and VeriOps-Agent, as identified in the supplied research brief, are
also close safety/evidence work. Their final bibliographic metadata and detailed
feature comparison must be imported from their primary papers before paper
submission. Until that review is complete, this repository does not claim those
features as absent from prior work.

## Evaluation foundations

The autonomous-cloud design-principles paper motivates modular agent/cloud
interfaces, controlled fault injection, and reproducible evaluation. AIOpsLab
operationalizes those ideas as a framework for designing and evaluating cloud
agents. ITBench supplies a broader real-world IT automation benchmark and outcome-
oriented evaluation. These works motivate frozen scenarios and actual outcome
measurement rather than judging natural-language plausibility.

OpenRCA and RCAEval are useful historical RCA resources, but they cannot replace
Track B's live remediation evidence. Their entity vocabularies and telemetry must
be mapped explicitly if used by Member 2.

## Resulting research gap

The defensible contribution under evaluation is not “the first self-healing LLM.”
It is an implemented combination for an ML serving system: the proposer cannot
authorize or score its own action; state identities are immutable; missing quality
evidence fails closed; infrastructure and regression quality are jointly checked;
and a fallback is not called recovered until independently verified. Whether this
combination improves outcomes is an empirical question for the frozen arm design.

## Metadata status

Primary metadata was verified for ThinkFL from the supplied v2 paper, for mABC
from ACL Anthology, for ITBench from PMLR, and for RCAgent and the autonomous-cloud
design paper from their arXiv records. Other brief-specified works are retained in
the matrix as preprints or pending primary-source review rather than receiving
invented BibTeX fields.

