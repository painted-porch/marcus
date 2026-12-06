# marcus-clinical-review

Hospital: independent review of clinical AI advice, run as a Marcus `advise -> verify -> approve` chain (issue #918).
It is a research instrument, not a clinical tool, and it uses no patient data.

## What it does

It seeds each case onto a Marcus board as a chain of cards over MCP.
An adviser card produces a recommendation, a verifier card checks it, and an approve card is the human sign-off.
The board enforces the rules: every card closes only with its typed evidence, the kernel refuses to give the adviser the verify card for its own advice, and a chain the verifier flags is never approved.
The preregistered design and every run record live outside this repository, in `~/marcus-experiments/hospital/`.

## Install

From the Marcus repository root:

```bash
pip install -e extensions/clinical_review
```

or, without installing, export `PYTHONPATH=extensions/clinical_review` and run the modules with `python -m clinical_review.<module>`.

Console scripts after the install: `hospital-rehearsal`, `hospital-run`, `hospital-grade`.

## Run the free rehearsal

The rehearsal starts a private Marcus server from a checkout with every provider key removed and the model switched off, runs scripted agents through the real chain, and checks that the server made no model call.

```bash
python -m clinical_review.rehearsal --checkout <marcus checkout> \
    --cases ~/marcus-experiments/hospital/cases/manifest.json --out <dir>
```

It passes with `PASS: true`, 13 of 13 checks.

## Where it touches the kernel

It imports no kernel code.
It talks to a Marcus server over MCP through `marcus_toolkit.client` and reads the files a run leaves behind, which is everything `../../docs/architecture/extension-contract.md` allows an extension to do.

## Kernel release

This extension lives in the Marcus repository, so it runs against the kernel in the same commit.
It was first released with the kernel release `v0.4.0` (kernel contract 2.2.1, `../../docs/architecture/kernel-contract.md`), and its free rehearsal passes against every kernel release before it is tagged (`../../docs/program/RELEASE-CHECKLIST.md`, line 3).
