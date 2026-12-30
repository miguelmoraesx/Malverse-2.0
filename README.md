# MalVerse 2.0

A hybrid framework for analyzing suspicious Linux binaries (ELF). It combines **native execution in an isolated environment**, **symbolic execution with [angr](https://angr.io/)** and a **model of the Linux environment** that is refined at each iteration. An LLM drives the loop at bounded points: it proposes what the environment lacks (files, libraries implementing the API the binary expects) so the binary runs further, writes the angr scripts that explore its paths, and drafts the reports. The LLM never acts directly: deterministic components check, build, run and verify everything it proposes. The framework must be safe in two senses: safe to run, and reliable, revealing only behavior that is already in the binary.

> **Status:** the MVP is implemented: `strace` execution without network, SQLite storage, evidence and an environment model with provenance and versions, a CLI and a web interface. It runs **only a benign synthetic corpus**. The full architecture, described from [Goal](#goal) onwards, is the research proposal and may still change.

## Current MVP: how it works and how to run it

The MVP proves the essential loop: **run, observe, record with provenance, and watch the knowledge about the environment grow with each run**. At the start we know almost nothing about the binary; each run reveals a bit more.

```
build corpus → register sample → run → collect evidence → update the model
                                  ↑                              │
                                  └──── you change the environment ←┘
```

The full guide (concepts, commands, interface, database, safety, tests and troubleshooting) is in **[`docs/mvp-guia.md`](docs/mvp-guia.md)** (in Portuguese).

### Comparing runs and following what was learned

You can try the loop without building or running an ELF. The two JSON files below create a simulated scenario kept apart from the native samples.

```bash
uv run malverse import-run corpus/traces/ausente.json
uv run malverse import-run corpus/traces/presente.json
uv run malverse metrics sim-config
uv run malverse history sim-config '<env>/config.conf' --attribute existence
uv run malverse compare sim-config RUN-001 RUN-002
```

The [learning guide](docs/aprendizado.md) (in Portuguese) explains the metrics, the contradictions between assumptions and observations, the trace format and the JSON export.

### What it does

1. **Registers** an ELF: SHA256 and a read-only copy. Registering does not run it.
2. **Runs** it under `strace`, without network (`unshare -Un`), with a timeout. The whole process tree is killed at the end, in every situation. Only what is in the **allowlist** runs, that is, the corpus compiled by the tool itself.
3. **Stores** the run (RUN-001, RUN-002…) and every trace line in SQLite, with the exact command, the executed hash and the tool versions.
4. **Collects evidence** from the trace: files looked for, read and written; libraries; processes; connections; system queries. Each piece of evidence points to the trace lines it came from.
5. **Updates the environment model** with facts and the provenance of each one: *observed*, *assumed*, *suggested by symbolic execution* (simulated for now) and *unknown*. A new **model version** is created only when something is learned.
6. **Diagnoses** each run without confusing a failure of the environment with behavior of the binary.
7. **Shows everything** in the CLI or in a local web interface (`malverse serve`, in English or Portuguese), on top of the same database.

### Example: the binary that "teaches" us about the environment

| Step | What happens | Model |
|---|---|---|
| — | Nothing has run yet | **v0**: empty |
| RUN-001 | `config_check` looks for `config_check.conf`, does not find it and exits with 2 | **v1**: file *absent* (observed), content *unknown* |
| `env set` | The analyst creates the file | **v2**: file *present* (assumed) |
| RUN-002 | The binary reads the file, writes `output.txt` and exits with 0 | **v3**: *present* and *read* (observed), `output.txt` written |
| RUN-003 | Same behavior | No new version (one of the stop signals) |

### Requirements

| Dependency | Used for | Tested with |
|---|---|---|
| Linux x86_64 | | Ubuntu, kernel 7.0 |
| Python ≥ 3.12 | MalVerse itself | 3.14 |
| [`uv`](https://docs.astral.sh/uv/) | Python environment and dependencies | 0.14 |
| `strace` with `--kill-on-exit` | recording the syscalls | 6.19 |
| `unshare` (util-linux) with unprivileged *user namespaces* | running without network | 2.41 |
| `cc` (gcc or clang) and `make` | building the corpus | gcc 15, make 4.4 |

- **No runtime Python dependencies:** only the standard library.
- **Development:** `pytest` and `ruff`, installed by `uv sync`.
- **The web interface** is plain HTML, CSS and JavaScript, with no build step.

### Installation

```bash
sudo apt install strace util-linux build-essential python3   # Ubuntu/Debian
pipx install uv                                               # or: curl -LsSf https://astral.sh/uv/install.sh | sh
git clone git@github.com:miguelmoraesx/Malverse-2.0.git && cd Malverse-2.0
uv sync
unshare -Un true && echo "network isolation OK"
```

### How to run

```bash
uv run malverse corpus build                                   # build the corpus and allow its hashes
ID=$(uv run malverse submit data/corpus/config_check | cut -d' ' -f1)
uv run malverse run $ID                                        # RUN-001  completed  exit=2
uv run malverse show $ID RUN-001                               # diagnosis and model version
uv run malverse model $ID                                      # what we know so far (v1)
uv run malverse env set config_check.conf --text "mode=test"   # change the environment (v2)
uv run malverse run $ID                                        # RUN-002  completed  exit=0  (v3)
uv run malverse model $ID --version 1                          # old versions remain available
uv run malverse simulate $ID                                   # simulated symbolic-execution facts
uv run malverse serve                                          # web interface at http://127.0.0.1:8765
uv run pytest -q                                               # 126 tests
```

Data goes to `./data/` (or to `$MALVERSE_HOME`), outside Git.

### Commands

| Command | What it does |
|---|---|
| `malverse corpus build` | builds `corpus/*.c` and replaces the allowlist |
| `malverse submit <file>` | registers a sample (does not run it) |
| `malverse run <id> [--timeout S]` | runs it, collects evidence and updates the model |
| `malverse show <id> [RUN-NNN]` | shows the sample and its runs, or the details of one run |
| `malverse model <id> [--version N] [--noise] [--real]` | shows the environment model and what is new in each version |
| `malverse env set/rm/ls` | manages the simulated environment (`data/env/`) |
| `malverse import-run <file.json>` | imports a virtual run, without running an ELF |
| `malverse metrics <id> [RUN-NNN]` | counts new facts, confirmations, changes, contradictions, gaps and evidence |
| `malverse history <id> <subject>` | shows every assertion about a subject and the trace lines behind it |
| `malverse compare <id> RUN-A RUN-B` | compares the evidence of two runs of the same sample |
| `malverse simulate <id>` | loads the simulated facts from `corpus/simulado/` |
| `malverse serve [--port N]` | opens the local web interface |

### Language

- The CLI, the core and the database vocabulary are in **English**.
- The web interface starts in English and has an **English/Português** button in the top bar. The choice is saved in the browser. In Portuguese, the server also translates what comes from the core (diagnoses, facts, errors) through `src/malverse/i18n.py`.
- Internal identifiers stored in the database stay as they are (for example the provenance values `observado`, `assumido`), so that existing databases keep working; they are shown with labels in the chosen language.

### Safety

> **The local executor is not a sandbox.** `unshare -Un` only cuts the network; the binary runs as your user and sees your files.

That is why only the benign synthetic corpus runs, and **no real sample runs before the VM exists**. An ELF uploaded through the interface is registered, but running it is refused.

The web interface listens only on `127.0.0.1`, requires a per-session token and shows the binaries' output as text, never as HTML.

### MVP documentation (in Portuguese)

| Document | Contents |
|---|---|
| [`docs/mvp-guia.md`](docs/mvp-guia.md) | full guide: installation, concepts, commands, interface, database, tests, troubleshooting |
| [`docs/mvp0-arquitetura.md`](docs/mvp0-arquitetura.md) | architecture and pipeline of the execution, with diagrams |
| [`docs/mvp1-modelo.md`](docs/mvp1-modelo.md) | evidence, facts, provenance and versions, with diagrams |
| [`docs/aprendizado.md`](docs/aprendizado.md) | learning across runs: metrics, history, contradictions, comparison, imported traces |
| [`docs/mvp.md`](docs/mvp.md) | decisions, threat model, reviews and known limits |
| [`docs/modulos.md`](docs/modulos.md) | plan of every module of the full framework |

The MVP **does not yet have** static analysis, real angr, generated libraries, the automatic completion loop, attribution of operations to modules, an LLM or a VM. Those are the next steps of the architecture described below.

## Goal

Understand what an ELF binary **needs** in order to run, **how it behaves** and **what it assumes** about the environment it runs in: libraries, files, processes, services and system settings. Then, with that environment completed, **reveal the paths the binary can take**, including the ones it does not take by default.

The working hypothesis is: **if the binary contains a reachable malicious path, the binary is malicious.** Finding that path, even if it is not the default one, is enough to condemn the binary. The verdict is not a signature or a classifier: it is the path itself, with the evidence that it exists in the binary's own code.

The findings are documented in a traceable report in which every claim points to the evidence that supports it.

## Context

The project starts from the research questions discussed in the [Malware MultiVerse](https://arxiv.org/abs/2109.06127) paper, which describes the original MalVerse. The paper is used only as a scientific reference.

MalVerse 2.0 is an independent implementation, built from scratch with current technologies. The repository and code of the original implementation are not used as a development base, because their dependencies and implementation decisions are outdated.

## Overview

The framework combines three approaches that **exchange information with each other**, instead of working as independent tools:

1. **Native execution:** observes what the program really does in an isolated Linux VM.
2. **Symbolic execution:** uses angr to explore the program's paths, its conditions and its data dependencies.
3. **Environment model:** keeps a representation of the Linux environment the program expects, and records what is known, what is missing and what is uncertain.

The analysis happens in **two phases**:

- **Phase A, make it run.** Each run stops at something the environment lacks: a library, a file, a system condition. The LLM proposes what is missing (for example, an implementation of the library API the binary imports), deterministic checks validate it, the framework builds and injects it into the sandbox and runs again. Nothing in this loop is manual. It repeats until the run is no longer blocked by the environment.
- **Phase B, explore.** Only after the execution has been "fixed", the LLM writes the angr script that says how to explore the binary: which decision points to target and which conditions to solve. angr's findings may point to a new environment condition that triggers a hidden path; that condition goes back through phase A.

The LLM is an **active part** of the loop, but it never acts directly: it **proposes artifacts and scripts**, and the deterministic components decide whether they are applied, run them in isolation and verify the result (see [Role of the LLM](#role-of-the-llm)). Nothing the LLM produces counts as evidence by itself.

## Safety in two senses

The framework must be safe in **both** senses at all times:

1. **Safe to run.** The real binary runs, together with libraries that make it work. That can enable real capabilities of the malware, so execution happens only in a disposable VM with no real network (see [Safety](#safety)).
2. **Reliable result.** Every behavior attributed to the binary must already be in the binary. **We reveal behavior; we never inject it.** The libraries we create only complete the implementation of what the binary already wanted to do: the binary brings the arguments, we only finish the API it calls.

The second sense is enforced by rules, not by trust in the LLM:

- a generated artifact implements **only** the symbols the binary imports, and only the contract of that API;
- a generated artifact passes a **deterministic policy** before being built (for example, no network, no process creation, no writes outside an allowed area, unless the API contract itself requires it, in which case the operation only runs with arguments passed by the binary);
- every observed operation is **attributed to the module that issued it** (the binary, a system library or a generated artifact), through the call stack of each syscall;
- an operation issued from inside a generated artifact on its own initiative **never counts** as behavior of the binary, and invalidates the artifact;
- a verdict requires the malicious operation to be issued by the binary's code, or by a library call whose arguments the binary built;
- every artifact is recorded with its hash, source, prompt and model, and enters the environment model as **assumed**, with the origin "generated".

## Architecture

```
ELF BINARY
    |
    v
1. Sample manager             ID, SHA256, metadata, run history
    |
    v
2. Static analysis            ELF format, DT_NEEDED, imported symbols and versions,
    |                         sections, strings
    v
3. Environment model  <------------------------------------------------+
    |                                                                  |
    v                                                                  |
4. Native execution           isolated VM: syscalls with call stack,   |
    |                         files, processes, network, errors        |
    v                                                                  |
5. Evidence collector         evidence, diagnosis, attribution of      |
    |                         each operation to its module, coverage   |
    v                                                                  |
   Blocked by the environment? -- YES --> 6. Environment completion    |
    |                                     [LLM] proposes the missing   |
    NO                                    file or library (API);       |
    |                                     policy check, build,         |
    |                                     inject, record --------------+
    v                                                                  |
7. Path exploration (angr)    [LLM] writes the exploration script;     |
    |                         restricted runner; findings verified     |
    v                                                                  |
8. Refinement and validation  compares findings, versions the model;   |
    |                         new condition to trigger? -- YES --------+
    NO
    v
9. Behavior analysis          reachable malicious paths, attribution,
    |                         verdict, confidence
    |                         [LLM] synthesis and report drafting
    v
FINAL REPORT
```

The points marked **[LLM]** are where a language model takes part. In all of them the LLM only produces a candidate (an artifact, a script or a text), and deterministic code checks it before it has any effect.

### Components

1. **Sample manager:** assigns a unique ID, computes the SHA256, records the file metadata and keeps the sample's run history. The original sample is never changed.
2. **Static analysis:** examines the binary without running it, with tools such as LIEF, `readelf`, `objdump` and `strings`. It identifies architecture and format, imported and exported symbols with their versions, required shared libraries (`DT_NEEDED`), ELF sections and relevant strings. This stage produces the initial environment model and gives the LLM the interface it must complete.
3. **Environment model:** a versioned representation of the environment the program expects (detailed in [Environment model](#environment-model)).
4. **Native execution:** runs the binary in a disposable, strongly isolated Linux VM. Monitoring starts from `strace` (with the call stack of each syscall, `strace -k`) and may be complemented by eBPF and `auditd`. It records system calls, file access, process creation, network communication attempts, execution errors and termination information. It also records **coverage** (which instructions were executed), which bounds where the decision points can be.
5. **Evidence collector:** organizes what was observed into structured records per run. Example:

   ```
   RUN:     RUN-001
   Sample:  sample_001

   Observed:
     - The executable started.
     - The dynamic loader reported a missing dependency.
     - The process exited with an error.

   Evidence: syscall trace, loader error, exit code
   Status:   blocked by the environment; missing dependency identified
   ```

   This stage performs the **run diagnosis**: it checks architecture, dependencies, availability of shared libraries (`.so`), incompatibilities with the environment, startup failures and crashes, and separates limitations of the analysis environment from behavior actually shown by the binary. It also **attributes each operation to the module that issued it** (binary, system library or generated artifact). Incomplete runs and evidence that could not be collected are recorded, without turning the absence of an observation into the absence of a behavior.
6. **Environment completion (LLM-driven):** when the diagnosis says the run is blocked by the environment, the LLM receives the gap (for example, `libexample.so` is missing), the interface the binary expects (imported symbols and versions) and the calling code, and proposes what is missing: a file with the expected content, an environment variable, or the source of a library that implements the API. The proposal passes the [two-sense rules](#safety-in-two-senses), is built in an isolated toolchain, injected into the sandbox, and the binary runs again. The framework checks whether the run advanced (a new diagnosis, new facts). Failed proposals are recorded and fed back to the LLM, up to an attempt budget.
7. **Path exploration (angr):** runs only once the execution is no longer blocked by the environment. The LLM writes the angr exploration script for this binary: which decision points to target, which functions to model and which conditions to solve. A *decision point* is an executed conditional branch with a non-executed path that may hide behavior (for example, `if (check_env() != 0) exit(1)`). The script runs in a restricted runner with a time and state budget, and the targets it names must exist and have been executed (see [Role of the LLM](#role-of-the-llm)). Symbolic findings are **analytical evidence**: they do not prove that a behavior would happen in native execution until a run confirms it.
8. **Refinement and validation:** compares native observations with symbolic findings, identifies what remains unknown, updates the assumptions and produces a new model version. When angr shows that a hidden path depends on an environment condition (a file content, a return value), that condition becomes a new completion request for component 6, and the next run validates it. Example:
   - *native execution:* a dependency was reported as missing;
   - *static analysis:* the executable imports `example_init` and `environment_check` from it;
   - *environment completion:* the LLM implements both; the next run advances;
   - *path exploration:* the return value of `environment_check()` decides whether a hidden function runs;
   - *result:* the condition is recorded, completed in the environment and confirmed by a run.
9. **Behavior analysis and verdict:** consolidates the evidence into an understandable analysis. It covers execution behavior, file, process and network activity, environment dependencies, suspicious operations and **differences between observed and predicted behavior**. It reports every **reachable malicious path**, with the condition that enables it and the evidence that the operation was issued by the binary's code, and from that the verdict. It assigns a confidence level to each finding. The LLM drafts the synthesis and the report, and a deterministic checker verifies the citations.

## Environment model

The environment model is one of the central components of the research. It represents the Linux environment the program may expect:

```
ENVIRONMENT MODEL
|
+-- Libraries
|     +-- available / missing / generated
|     +-- imported functions
|     +-- unknown function semantics
|
+-- Filesystem
|     +-- existing / expected files
|     +-- configuration files
|
+-- Processes
|     +-- running / expected conditions
|
+-- Services
|     +-- available / expected
|
+-- System properties
      +-- environment variables
      +-- kernel information
      +-- system configuration
```

Each fact in the model records its **provenance**, distinguishing:

- what was **observed** in native execution;
- what **symbolic execution suggests**;
- what was **assumed** (prepared by the analyst or generated by the framework, with the origin recorded);
- what remains **unknown**.

The model is versioned. Each run records the model version it used.

## Flow

```
START
  |
  v
Compute the hash and register the sample
  |
  v
Static analysis, initial environment model
  |
  v
Start the isolated VM (from the snapshot)
  |
  v
Native execution  <-------------------------------------------------+
  |                                                                 |
  v                                                                 |
Collect evidence, diagnose and attribute each operation             |
  |                                                                 |
  v                                                                 |
Blocked by the environment?                                         |
  |-- YES --> [LLM] propose the missing file or library             |
  |           policy check (two-sense rules) -- rejected? --> retry |
  |           build, inject, record as assumed (generated) ---------+
  |                                                                 |
  NO (phase A done)                                                 |
  v                                                                 |
[LLM] write the angr exploration script                             |
  |                                                                 |
  v                                                                 |
Run it in the restricted runner; verify the targets and findings    |
  |                                                                 |
  v                                                                 |
Update and validate the environment model                           |
  |                                                                 |
  v                                                                 |
Hidden path depends on a new condition? -- YES ---------------------+
  |
  NO
  v
Consolidate the evidence; reachable malicious paths; verdict
  |
  v
Final report ([LLM] drafts; citations checked)
  |
  v
END
```

## Example: missing library

Consider a hypothetical executable `sample_001` that depends on a fictitious library `libexample.so`.

1. **Static analysis:** the binary requires `libexample.so`, which does not exist in the analysis environment. It imports `example_init()` and `environment_check()` from it. The missing dependency is recorded.
2. **First run (RUN-001):** the run fails because the dynamic loader cannot find `libexample.so`. Diagnosis: blocked by the environment, library missing.
3. **Environment completion:** the LLM receives the gap, the imported symbols and the calling code, and proposes the source of a `libexample.so` that implements both functions according to what the binary expects (for example, `example_init()` returns a valid handle). The policy checks that the library exports only these symbols and performs no operation of its own. It is built, its hash and the prompt are recorded, and it enters the model as *assumed (generated)*.
4. **Second run (RUN-002):** the executable gets past initialization. The trace shows every call to the library with its arguments, and every syscall with the module that issued it.
5. **Path exploration:** the execution is no longer blocked, so the LLM writes an angr script targeting the branch that depends on `environment_check()`. angr shows that, when the function returns 1, the binary reaches a function that was never executed.
6. **Refinement:** "`environment_check()` returns 1" becomes a new completion request. The LLM adjusts the generated library, the policy checks it again and RUN-003 runs.
7. **Validation:** in RUN-003 the binary reaches the hidden function and, for example, opens a connection to an address it built itself. The attribution shows that `connect` was issued by the binary's code, with arguments the binary built. If the library had made that call on its own, the result would be discarded and the artifact rejected.
8. **Report:**

   ```
   SAMPLE:    sample_001
   LIBRARY:   libexample.so (generated, hash ..., prompt ...)

   REACHABLE PATHS:
     1. default path: exits after the environment check
     2. hidden path: requires environment_check() == 1
        - reached in RUN-003
        - connect(<address built by the binary>) issued by sample_001+0x4011f0
        - arguments built by the binary; no operation issued by the library

   EVIDENCE SOURCES: static analysis, native execution,
                     generated library (with attribution), symbolic execution

   VERDICT: malicious path reachable; behavior originates in the binary
   ```

### Research contribution

The main contribution is the **iterative discovery process**. At each iteration, the framework progressively learns:

- which libraries the executable requires;
- which functions it expects those libraries to provide, and with which semantics;
- which functions are actually invoked and with which arguments;
- how return values and the environment influence the program's logic;
- which paths stay hidden by default and which conditions reveal them;
- which parts of the interface remain unknown.

The executable's requirements are learned through repeated observation, environment completion and symbolic analysis, without assuming that the required Linux environment is known in advance, and without injecting behavior that is not in the binary.

## Role of the LLM

The use of the LLM builds on [LUMEN](https://fabianmonrose.github.io/papers/Lumen26.pdf) (Valakuzhy et al.) and the earlier study by the same group, [Understanding LLMs Ability to Aid Malware Analysts in Bypassing Evasion Techniques](https://blough.ece.gatech.edu/research/papers/icmi24.pdf) (Yong Wong et al., ICMI 2024). Both works show that:

- used naively, an LLM fails to locate the code that hides behavior. In the LUMEN example there were 83 answers without a hit, several pointing to instructions that are not even branches or that were never executed;
- performance improves greatly when **deterministic tools prepare the context and check the output**;
- the LLM handles loops, data propagation through files or the OS, and values that depend on external knowledge better than angr, which are points where symbolic execution struggles. On the *logic bombs* benchmark by Xu et al., GPT-4o triggered 29 of 56 and angr 20 of 56. On the other hand, the LLM invents assumptions, which is why its output must be validated by execution.

In MalVerse 2.0 the LLM has three roles:

1. **Completing the environment** (component 6): proposing the files and libraries the binary needs, so that it runs further.
2. **Steering symbolic execution** (component 7): writing the angr script that says how to explore the binary.
3. **Drafting the report** (component 9).

### Principles

Adapted from LUMEN's five principles:

1. **Domain tools first:** disassembly, traces, coverage and attribution come from deterministic tools, and the LLM never analyzes the raw binary.
2. **Curated context:** the LLM receives only what is relevant to the task, with the sources already cross-referenced.
3. **Diverse outputs:** several models and several answers reduce the impact of hallucinations.
4. **The LLM proposes, the framework acts:** the LLM never runs commands or touches the sandbox. It returns artifacts, scripts or text; the framework checks, builds, runs and records them.
5. **Layered verification:** first the policy and the consistency of the output with the input, then confirmation by re-execution, with attribution.

### Where the LLM comes in, phase by phase

| Phase | LLM? | LLM's role | Deterministic control |
|---|---|---|---|
| 1. Sample manager | No | — | Everything |
| 2. Static analysis | No | — | Everything |
| 3. Environment model | No | — | Everything |
| 4. Native execution | No | — | Everything |
| 5. Evidence collector | No | — | Collection, diagnosis, attribution and **context synthesis** for components 6 and 7 |
| 6. Environment completion | **Yes** | Propose the missing file or library (API implementation) | Policy (two-sense rules), isolated build, injection, attribution in the next run, attempt budget |
| 7. Path exploration | **Yes** | Write the angr exploration script | Targets must exist and have been executed; restricted runner with budget; findings validated by a run |
| 8. Refinement and validation | No | — | Model update, completion requests, re-execution and stop criteria |
| 9. Behavior analysis and report | **Yes** | Synthesize and draft | Verdict computed from attributed evidence; every citation must exist and match the finding |

### Component 6: environment completion

**Input:** the diagnosis of the run (what blocked it), the interface the binary expects (imported symbols, versions, `SONAME`), the calling code with the executed instructions marked, and the previous failed proposals, if any.

**Output:** a structured proposal, for example:

```json
{ "kind": "library",
  "soname": "libexample.so",
  "exports": ["example_init", "environment_check"],
  "source": "...C source...",
  "rationale": "the caller stores the return value of example_init and dereferences it" }
```

**Deterministic check before building:**
- the library exports exactly the symbols the binary imports from it, with the expected versions;
- the source passes the policy: no network, no process creation, no writes outside an allowed area and no other operation that the API contract does not require; operations the contract requires (for example, a wrapper that writes a buffer to a descriptor) may only use arguments passed by the binary;
- it builds in an isolated toolchain, without network;
- its hash, source, prompt and model are recorded.

**Check after running:** attribution in the next run confirms that no operation was issued by the library on its own initiative. Otherwise, the artifact is rejected and the run does not count as behavior of the binary.

### Component 7: angr exploration script

**Input:** a unified context, in the style of LUMEN's Listing 1, built by the evidence collector:

```
>>0040119a: call   environment_check
    CALL: environment_check()  RETURN: 0
>>004011a0: test   eax, eax
>>004011a2: je     0x4011c0          <- executed; path not executed
  004011a4: call   hidden_function    (never executed)
>>004011c0: mov    edi, 1
>>004011c5: call   exit
```

- `>>` marks the instructions that were executed in native execution.
- Each syscall or library call appears with its arguments and return value right after the instruction that issued it, linked through the call stack (for example, `strace -k`).
- Functions with no candidate branch (executed and with a non-executed path) are dropped to save tokens. In LUMEN this cut token use by about 90%.
- If the context does not fit, functions are grouped into segments (*first-fit bin packing*).

**Output:** an angr script written against a small, fixed API offered by the framework (load the binary with the current environment, choose targets, hook functions, set a budget, report the conditions found).

**Deterministic check:**
- the script runs in a restricted runner, with a time and state budget and no access outside its workspace;
- every target address it names must exist, be a conditional branch, have been **executed** and have a **non-executed** successor; invalid targets are discarded;
- the script's guesses do not enter the environment model; only angr's results do, as "suggested by symbolic execution", and they only become observations after a run confirms them.

### Component 9: synthesis and report

The LLM summarizes the evidence, explains the relations between findings and drafts the partial and final reports. Every finding must point to the evidence that supports it: a log line, a run record, an angr result, a generated artifact or a model fact. A deterministic checker verifies that each citation exists. The verdict is computed from the attributed evidence, not written by the LLM.

LUMEN reports two risks this loop must take into account:
- **Forcing a branch without addressing the cause** makes the run advance and fail soon after, for example when the real cause is a missing dependency. That is why phase A comes before phase B.
- **Several decision points in sequence** that require independent environment changes make activation hard. That is one more reason for MalVerse's iterative loop, which handles one condition at a time.

### Context control

Logs are preprocessed (noise removal) and split into chunks before being sent to the LLM. When the context approaches its limit, the LLM closes the partial report and a new round starts, carrying the accumulated summary.

### Choice of models

LUMEN compared 12 models. The combination of the three best triggered behavior in 15 of 22 samples. The best single model triggered 11. Open-weight models (for example, Qwen3 Coder) also performed well and can run locally, which avoids sending sample data to third parties. The choice of models for MalVerse is open.

## Stop and completeness criteria

The analysis loop ends when one of these conditions holds:

- the run is no longer blocked by the environment and there are no unresolved conditions or hidden paths left to investigate;
- an iteration produced no new facts in the environment model;
- the attempt budget for completing a given gap was exhausted (the gap is recorded as unresolved);
- the maximum number of iterations was reached (to avoid loops).

The report is considered complete when:

- all collected evidence has been processed;
- the report covers files, processes, network and persistence (even if the answer is "nothing observed");
- the diagnosis, limitations and interruptions of the runs have been recorded;
- every generated artifact used in a run is listed with its hash and provenance;
- the discovered environment requirements, the reachable paths and the points that remain unknown are documented;
- each finding points to the evidence that supports it.

Completeness refers to processing and documenting the available evidence, not to a guarantee that every possible behavior of the binary was observed.

## Scope

- Initial target: Linux binaries (ELF).

## Dataset

[MalwareBazaar](https://bazaar.abuse.ch/) is a possible source of samples for the experiments. In this initial phase, Linux binaries in ELF format will be considered.

Selection criteria must take the binaries' linking type into account. A relevant part of Linux malware is statically linked, and in those binaries the missing-library scenario does not occur. To evaluate the main contribution, the dataset must include samples that are dynamically linked or that load libraries at run time (`dlopen`).

The number of samples, the malware families and the final selection criteria will be defined as the research progresses.

## Safety

**Native execution runs the real binary, and the environment completion makes it run further.** Treat every sample, and every run with generated artifacts, as dangerous. See also [Safety in two senses](#safety-in-two-senses).

- Run only in a disposable VM, with a snapshot, restored after each run.
- No access to the real network. A container alone is not enough isolation.
- No shared folders or credentials inside the VM.
- Do not commit malware samples to this repository.
- The original sample is never modified. Every run uses a copy.
- **We reveal behavior; we never inject it.** Generated artifacts only complete the API the binary calls, pass a deterministic policy before being built, and every operation they issue on their own initiative invalidates them.
- Generated artifacts are built in an isolated toolchain, without network, and are recorded with their hash and provenance.
- Treat logs, strings and disassembled code as untrusted data: malware may plant text to mislead the LLM (*prompt injection*). Therefore:
  - content coming from the sample enters the prompt delimited and marked as data, never as instructions;
  - every LLM output is a **candidate** and goes through deterministic checks;
  - the LLM never runs commands; the framework applies its proposals only after the checks.

## Open questions

- **Source of the API contract:** how the LLM learns what a missing library is supposed to do (symbol names, versions, headers of known libraries, the calling code), and how much semantics it may assume.
- **Policy for generated artifacts:** which operations an API contract may legitimately require, and how the policy expresses that (allowlist per artifact, per symbol or per library family).
- **Attribution technique:** `strace -k` call stacks, eBPF stack traces or uprobes on the generated library; which one is more robust against interference by the sample.
- **What counts as malicious:** the list of operations that, once reached and attributed to the binary, condemn it (for example, connecting to a remote host, persistence, privilege escalation, destroying files).
- **Architectures and formats:** whether the first version covers only dynamically linked x86-64 or also static binaries, ARM/MIPS and packed ones (UPX).
- **Executed-instruction coverage on Linux:** LUMEN uses a "software LBR" with breakpoints on Windows. On Linux, options include Intel PT (`perf`), DynamoRIO (`drcov`), QEMU user mode or breakpoints via `ptrace`. The choice affects cost and detectability.
- **Forcing branches:** LUMEN can force the opposite path at a decision point with a debugger. MalVerse prefers to complete the environment so the binary takes the path by itself; it is still to be decided whether forcing is ever allowed, and how such a run would be marked.
- **Models and ensemble:** which LLMs to use, how many to combine and whether there will be open-weight models running locally.
- **Disassembly for the context:** angr, Ghidra or another tool, and whether the context will include decompiled code, which helped the LLM in the ICMI'24 study.
- **Report format.**

## References for study

### Malware analysis

- [Malware MultiVerse](https://arxiv.org/abs/2109.06127) (Botacin and Grégio, 2021): the original MalVerse paper and the scientific reference for this project.
- [A Survey on Automated Dynamic Malware-Analysis Techniques and Tools](https://sites.cs.ucsb.edu/~chris/research/doc/acmsurvey12_dynamic.pdf) (Egele et al., 2012): overview of dynamic analysis.
- [Understanding Linux Malware](https://www.s3.eurecom.fr/docs/oakland18_cozzi.pdf) (Cozzi et al., 2018): a large-scale study of Linux malware. **Suggested first read.**

### Syscalls and strace

- [A Sense of Self for Unix Processes](https://people.scs.carleton.ca/~soma/pubs/forrest-ieeesp96.pdf) (Forrest et al., 1996): syscall sequences as a behavior signature.
- [System Calls for Malware Detection and Classification](https://arxiv.org/abs/2506.01412) (Gond and Mohapatra, 2025): a review of the use of syscalls in malware detection.

### Sandboxes and evasion

- [Malware Dynamic Analysis Evasion Techniques: A Survey](https://arxiv.org/pdf/1811.01190) (Afianian et al., 2018): techniques for evading dynamic analysis.
- [Comparing Malware Evasion Theory with Practice](https://usenix.org/system/files/soups2024-yong-wong.pdf) (Yong Wong et al., 2024): research on evasion compared with analysts' practice.

### Symbolic execution and angr

- [A Survey of Symbolic Execution Techniques](https://arxiv.org/pdf/1610.00502) (Baldoni et al., 2018): concepts and limitations.
- [(State of) The Art of War: Offensive Techniques in Binary Analysis](https://sites.cs.ucsb.edu/%7Evigna/publications/2016_SP_angrSoK.pdf) (Shoshitaishvili et al., 2016): the paper that introduces angr.

### Applied LLMs

- [LUMEN: A Systems Approach to LLM-Guided Activation of Hidden Behaviors in Malware](https://fabianmonrose.github.io/papers/Lumen26.pdf) (Valakuzhy et al.): an LLM with curated context and layered verification to locate decision points and trigger hidden behavior. **Basis for the LLM's role in this project.** Code: [lumen-sandbox](https://github.com/kvalakuzhy-gatech/lumen-sandbox).
- [Understanding LLMs Ability to Aid Malware Analysts in Bypassing Evasion Techniques](https://blough.ece.gatech.edu/research/papers/icmi24.pdf) (Yong Wong et al., ICMI 2024): the first comparison between an LLM and angr for bypassing evasions.

- [MaLAware](https://arxiv.org/html/2504.01145v1) (2025): LLMs to explain malware behavior from Cuckoo Sandbox reports.
- [Context Contamination in LLM Analysis of Network Security Logs](https://arxiv.org/pdf/2607.14493) (2026, preprint): *prompt injection* in LLM-based log analysis.

## Next steps

The plan for the code modules, their dependencies and the development order is in [`docs/modulos.md`](docs/modulos.md) (in Portuguese).

- [ ] Study the papers that form the basis of the research (in parallel with setting up the environment):
  - malware analysis, static and dynamic;
  - Linux system calls and `strace`;
  - sandboxes and malware evasion techniques;
  - symbolic execution and angr, including limitations such as path explosion;
  - dynamic linking on Linux (loader, `DT_NEEDED`, symbol versioning, `dlopen`);
  - use of LLMs in malware and log analysis, including hallucination and *prompt injection*.
- [x] MVP: `strace` execution without network, SQLite, evidence and an environment model with provenance and versions, CLI and web interface (see [Current MVP](#current-mvp-how-it-works-and-how-to-run-it))
- [ ] Define the data schema. Evidence and environment model facts: done in the MVP. Generated artifacts: still missing.
- [x] Implement the sample manager
- [ ] Implement static analysis (#2)
- [ ] Build the sandbox: disposable VM executor (#12)
- [x] Collect the first logs with `strace` (synthetic corpus)
- [ ] Define the dataset selection criteria
- [x] Implement the evidence collector and the run diagnosis (first version, on top of `strace`)
- [x] Revise the specification with the advisor's decisions: LLM-driven environment completion, phases A and B, safety in two senses, verdict by reachable path
- [ ] Benign corpus for missing libraries, hidden paths and rejected artifacts (#1)
- [ ] Attribute each observed operation to the module that issued it (#3)
- [ ] Implement the policy and the isolated build for generated artifacts (#4, #5)
- [ ] Implement the automatic completion loop (first with a deterministic proposer, then with the LLM) (#6, #8)
- [ ] Implement the LLM client (providers, versioned prompts, sample content as data, audit log) (#7)
- [ ] Implement context synthesis (disassembly + coverage + syscalls/calls linked to instructions) (#9)
- [ ] Implement LLM-written angr exploration scripts with the restricted runner and target verification (#10)
- [ ] Implement refinement and validation of the environment model
- [ ] Define what counts as malicious and compute the verdict from attributed evidence (#11)
- [ ] Define the report format
