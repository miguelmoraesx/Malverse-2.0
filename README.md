# MalVerse 2.0

A hybrid framework for analyzing suspicious Linux binaries (ELF). It combines **native execution in an isolated environment**, **symbolic execution with [angr](https://angr.io/)** and a **model of the Linux environment** that is refined at each iteration. An LLM assists at bounded points of the flow: preselecting the decision points that symbolic execution should investigate, and drafting the reports. The LLM does not change the environment or the execution, and all of its output is checked by deterministic components.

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

The MVP **does not yet have** static analysis, real angr, placeholder libraries, an automatic loop, an LLM or a VM. Those are the next steps of the architecture described below.

## Goal

Understand what an ELF binary **needs** in order to run, **how it behaves** and **what it assumes** about the environment it runs in: libraries, files, processes, services and system settings. The findings are documented in a traceable report in which every claim points to the evidence that supports it.

MalVerse 2.0 is neither a malware detector nor a classifier. Deciding whether a sample is malicious is not the goal. The goal is to identify its execution requirements, its assumptions about the environment and its suspicious activities.

## Context

The project starts from the research questions discussed in the [Malware MultiVerse](https://arxiv.org/abs/2109.06127) paper, which describes the original MalVerse. The paper is used only as a scientific reference.

MalVerse 2.0 is an independent implementation, built from scratch with current technologies. The repository and code of the original implementation are not used as a development base, because their dependencies and implementation decisions are outdated.

## Overview

The framework combines three approaches that **exchange information with each other**, instead of working as independent tools:

1. **Native execution:** observes what the program really does in an isolated Linux VM.
2. **Symbolic execution:** uses angr to examine the program's logic, its conditions and its data dependencies.
3. **Environment model:** keeps a representation of the Linux environment the program expects, and records what is known, what is missing and what is uncertain.

Its central property is being **iterative**. The results of native execution guide the symbolic analysis, both update the environment model, and the updated model prepares the next controlled run.

An LLM acts as **support** between these approaches (see [Role of the LLM](#role-of-the-llm)). It prioritizes where symbolic execution should look, which reduces path explosion, and helps draft the reports. The deterministic components always decide and validate.

## Architecture

```
ELF BINARY
    |
    v
1. Sample manager             ID, SHA256, metadata, run history
    |
    v
2. Static analysis            ELF format, symbols, dependencies, sections, strings
    |
    v
3. Environment model  <----------------------------------------------+
    |                                                                |
    v                                                                |
4. Native execution           isolated VM: syscalls, files,          |
    |                         processes, network, errors             |
    v                                                                |
5. Evidence collector         logs, errors, behavior, output,        |
    |                         coverage of the executed code          |
    v                                                                |
6. Symbolic execution (angr)  [LLM] target preselection;             |
    |                         paths, branch conditions,              |
    v                         data dependencies, environment         |
                              checks                                 |
7. Model refinement           compares findings, identifies gaps,    |
    |                         versions the model                     |
    v                                                                |
   Validation  --- more analysis needed? --- YES --------------------+
    |
    NO
    v
8. Behavior analysis          suspicious acts, stages, confidence
    |                         [LLM] synthesis and report drafting
    v
FINAL REPORT
```

The points marked **[LLM]** are the only ones where a language model takes part. It is not a separate component: it works **inside** two existing components, and in both its output is checked by deterministic code.

### Components

1. **Sample manager:** assigns a unique ID, computes the SHA256, records the file metadata and keeps the sample's run history. The original sample is never changed.
2. **Static analysis:** examines the binary without running it, with tools such as LIEF, `readelf`, `objdump` and `strings`. It identifies architecture and format, imported and exported symbols, required shared libraries (`DT_NEEDED`), ELF sections and relevant strings. This stage produces the initial environment model.
3. **Environment model:** a versioned representation of the environment the program expects (detailed in [Environment model](#environment-model)).
4. **Native execution:** runs the binary in a disposable, strongly isolated Linux VM. Monitoring starts from `strace` and may be complemented by eBPF and `auditd`. It records system calls, file access, process creation, network communication attempts, execution errors and termination information. It also records **coverage** (which instructions were executed), which bounds where the decision points can be.
5. **Evidence collector:** organizes what was observed into structured records per run. Example:

   ```
   RUN:     RUN-001
   Sample:  sample_001

   Observed:
     - The executable started.
     - The dynamic loader reported a missing dependency.
     - The process exited with an error.

   Evidence: syscall trace, loader error, exit code
   Status:   incomplete run; missing dependency identified
   ```

   This stage performs the **run diagnosis**. It checks architecture, dependencies, availability of shared libraries (`.so`), incompatibilities with the environment, startup failures and crashes, and it separates limitations of the analysis environment from behavior actually shown by the binary. Incomplete runs and evidence that could not be collected are recorded, without turning the absence of an observation into the absence of a behavior.
6. **Symbolic execution:** uses angr and Claripy on the code related to the dependencies and conditions that native execution did not resolve. It does not walk the whole program, which also limits path explosion. It works in two steps:
   - **Target preselection (LLM-assisted):** a *decision point* is an executed conditional branch that has a non-executed path and that may be hiding behavior (for example, `if (dlopen(...) == NULL) exit(1)`). A deterministic step builds a unified context: disassembled code, executed addresses marked, and each syscall/library call with its arguments and return value next to the instruction that issued it. The LLM returns ranked candidate decision points. A deterministic check discards or corrects invalid ones (details in [Role of the LLM](#role-of-the-llm)).
   - **Analysis with angr:** the verified candidates are analyzed in priority order. angr analyzes relevant functions, branch conditions, data dependencies, use of return values and checks involving files, environment variables and system properties.
   Symbolic findings are **analytical evidence**. They do not prove that a behavior would happen in native execution.
7. **Model refinement and validation:** compares native observations with symbolic findings, identifies what remains unknown, updates the assumptions and produces a new model version. Validation confronts the updated model with new observations. Example:
   - *native execution:* a dependency was reported as missing;
   - *static analysis:* the executable imports functions from that dependency;
   - *symbolic execution:* the calling code uses the return value in a condition;
   - *environment model:* the dependency is missing and its semantics are unknown;
   - *result:* the dependency and its unknown behavior are recorded as an environment requirement.
8. **Behavior analysis:** consolidates the evidence into an understandable analysis. It covers execution behavior, file, process and network activity, environment dependencies, suspicious operations and **differences between observed and predicted behavior**. It assigns a confidence level to each finding. The LLM drafts the synthesis and the report, and a deterministic checker verifies the citations. LLM suggestions on how to trigger behaviors that are still hidden go into the report as **recommendations for the analyst**, without being applied automatically.

## Environment model

The environment model is one of the central components of the research. It represents the Linux environment the program may expect:

```
ENVIRONMENT MODEL
|
+-- Libraries
|     +-- available / missing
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
- what was **assumed**;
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
Static analysis
  |
  v
Create the initial environment model
  |
  v
Start the isolated VM (from the snapshot)
  |
  v
Native execution  <------------------------------------------+
  |                                                          |
  v                                                          |
Collect evidence and diagnose the run                        |
  |                                                          |
  v                                                          |
Did the run end normally?                                    |
  |-- YES --> analyze termination and collected evidence -+  |
  |                                                       |  |
  |-- NO / INCOMPLETE                                     |  |
  v                                                       |  |
Identify unresolved dependencies and conditions           |  |
  |                                                       |  |
  v                                                       |  |
Analyze the relevant code with angr                       |  |
  ([LLM] preselects targets; deterministic                |  |
   check filters and corrects)                            |  |
  |                                                       |  |
  v                                                       |  |
Compare symbolic findings with native observations        |  |
  |                                                       |  |
  v                                                       |  |
Update and validate the environment model                 |  |
  |                                                       |  |
  v                                                       |  |
More analysis needed? -- YES ---------------------------------+
  |                                                       |
  NO                                                      |
  v                                                       |
Consolidate the evidence  <-------------------------------+
  |
  v
Behavior analysis and final report
([LLM] drafts; citations checked)
  |
  v
END
```

## Example: missing library

Consider a hypothetical executable `sample_001` that depends on a fictitious library `libexample.so`.

1. **Static analysis:** the binary requires `libexample.so`, which does not exist in the analysis environment. The missing dependency is recorded.
2. **First run (RUN-001):** the run fails because the dynamic loader cannot find `libexample.so`. Status: library loading failure.
3. **Instrumented placeholder:** the framework generates a minimal library that:
   - offers the required interface (library name and symbols);
   - records which exported functions are invoked and with which arguments;
   - behaves in an **inert and *fail-closed*** way;
   - **does not implement** the functionality of the original library.

   The placeholder is compiled as a test artifact, and its version (and hash) is recorded.
4. **Second run (RUN-002):** the executable reaches the library interface. The instrumentation records the call to `example_init()` and its arguments. The function responds inertly.
5. **Analysis with angr:** the LLM receives the calling code with the executed instructions marked and the call to `example_init()` annotated, and points to the branch that depends on the return value as a candidate decision point. After verification, the framework examines that code with angr. It checks where the function is called, how the arguments are built, where the return value is stored and which branches depend on it. Symbolic finding: *the return value of `example_init()` influences a conditional branch; the real semantics of the function are unknown.* The framework **does not presume** the correct implementation or the intended return value.
6. **Update:** the placeholder and the model are updated with the new interface information. The placeholder stays inert, and the symbolic relation between the return value and the control flow is recorded.
7. **Repetition:** the loop continues in the sequence native execution → evidence collection → symbolic analysis → model update → instrumented placeholder → next controlled run.
8. **Dependency report:**

   ```
   SAMPLE:    sample_001
   LIBRARY:   libexample.so

   DISCOVERED FUNCTIONS:
     1. example_init()
        - invocation observed; arguments recorded
        - return value used by the caller; dependencies on it identified
        - real semantics unknown
     2. environment_check()
        - interface identified; invocation status recorded
        - relations with the caller under analysis

   EVIDENCE SOURCES: static analysis, native execution,
                     instrumented placeholder, symbolic execution

   FINAL STATUS: library interface partially understood;
                 unknown functionality requires further analysis
   ```

### Research contribution

The main contribution is the **iterative discovery process**. At each iteration, the framework progressively learns:

- which libraries the executable requires;
- which functions it expects those libraries to provide;
- which functions are actually invoked and with which arguments;
- how return values influence the program's logic;
- which control-flow conditions depend on the libraries' behavior;
- which parts of the interface remain unknown.

The executable's dependency requirements are learned through repeated observation and symbolic analysis, without assuming that the required Linux environment is known in advance.

## Role of the LLM

The use of the LLM follows [LUMEN](https://fabianmonrose.github.io/papers/Lumen26.pdf) (Valakuzhy et al.) and the earlier study by the same group, [Understanding LLMs Ability to Aid Malware Analysts in Bypassing Evasion Techniques](https://blough.ece.gatech.edu/research/papers/icmi24.pdf) (Yong Wong et al., ICMI 2024). Both works show that:

- used naively, an LLM fails to locate the code that hides behavior. In the LUMEN example there were 83 answers without a hit, several pointing to instructions that are not even branches or that were never executed;
- performance improves greatly when **deterministic tools prepare the context and check the output**, and when the LLM's role is **narrow and non-agentic**;
- the LLM handles loops, data propagation through files or the OS, and values that depend on external knowledge better than angr, which are points where symbolic execution struggles. On the *logic bombs* benchmark by Xu et al., GPT-4o triggered 29 of 56 and angr 20 of 56. On the other hand, the LLM invents assumptions, which is why its answer must be validated by execution.

LUMEN uses the LLM **instead of** path exploration. MalVerse 2.0 uses the LLM **to steer** symbolic execution. The LLM prioritizes the decision points, and angr precisely analyzes only those points.

### Principles

Adapted from LUMEN's five principles:

1. **Domain tools first:** disassembly, traces and coverage come from deterministic tools, and the LLM never analyzes the raw binary.
2. **Curated context:** the LLM receives only what is relevant to the task, with the sources already cross-referenced.
3. **Diverse outputs:** several models and several answers reduce the impact of hallucinations.
4. **Narrow, non-agentic scope:** the flow is fixed. The LLM does not choose tools or decide the next analysis steps.
5. **Layered verification:** first the consistency of the answer with the input, then confirmation by re-execution.

### Where the LLM comes in, phase by phase

| Phase | LLM? | LLM's role | Deterministic control |
|---|---|---|---|
| 1. Sample manager | No | — | Everything |
| 2. Static analysis | No | — | Everything |
| 3. Environment model | No | — | Everything |
| 4. Native execution | No | — | Everything |
| 5. Evidence collector | No | — | Collection, diagnosis and **context synthesis** for component 6 |
| 6. Symbolic execution: preselection | **Yes** | Rank candidate decision points and justify them | Check, correct or discard the candidates |
| 6. Symbolic execution: angr | No | — | Analyzes the verified candidates |
| 7. Refinement and validation | No | — | Model update, placeholder, re-execution and stop criteria |
| 8. Behavior analysis and report | **Yes** | Synthesize, draft and recommend activations to the analyst | Check that every citation exists and matches the finding |

### Component 6: angr target preselection

**Input:** a unified context, in the style of LUMEN's Listing 1, built by the evidence collector:

```
>>0040119a: call   dlopen
    CALL: dlopen("libexample.so", RTLD_NOW)  RETURN: NULL
>>004011a0: test   rax, rax
>>004011a3: je     0x4011c0          <- executed; path not executed
  004011a5: call   example_init       (never executed)
>>004011c0: mov    edi, 1
>>004011c5: call   exit
```

- `>>` marks the instructions that were executed in native execution.
- Each syscall or library call appears with its arguments and return value right after the instruction that issued it. The link is made through the return address on the stack, for example with `strace -k`.
- Functions with no candidate branch (executed and with a non-executed path) are dropped to save tokens. In LUMEN this cut token use by about 90%.
- If the context does not fit, functions are grouped into segments (*first-fit bin packing*), each segment becomes a query, and the results are aggregated by confidence.

**Prompt:** the system prompt holds the fixed instructions, with an analyst persona and step-by-step reasoning. The user message holds the segment's context. Temperature 0.

**Output:** JSON with four fields per candidate:

```json
{ "address": "0x4011a3",
  "purpose": "aborts if libexample.so does not load",
  "confidence": 9,
  "justification": "the return value of dlopen is tested and the false path calls exit" }
```

**Deterministic check:**
- The address must exist in the input.
- If it points to an instruction that is not a branch, it is corrected to the conditional branch at the end of the same basic block.
- The branch must have been **executed** and have a **non-executed** successor.
- Candidates that fail are discarded.
- Those that pass become angr targets, in order of confidence.
- The candidate itself **does not enter the environment model**. Only angr's result does, as "suggested by symbolic execution". This way the model keeps its four provenance categories, and the LLM's guess never mixes with evidence.

### Component 8: synthesis and report

The LLM summarizes the evidence, explains the relations between findings and drafts the partial and final reports. Every finding must point to the evidence that supports it: a log line, a run record, an angr result or a model fact. A deterministic checker verifies that each citation exists.

The report may also contain **activation recommendations for the analyst**: what to change in the environment to reveal a behavior that is still hidden, such as creating an expected file or passing an argument. They appear separately from the findings, marked as LLM hypotheses, and are **never applied automatically**. Environment changes in the loop still come only from deterministic refinement (placeholder and angr findings).

LUMEN reports two risks these recommendations must take into account:
- **Forcing the branch without addressing the cause** makes the run advance and fail soon after. This happens, for example, when the real cause is a missing dependency.
- **Several decision points in sequence** that require independent environment changes make activation hard. That is one more reason for MalVerse's iterative loop, which handles one condition at a time.

### Context control

Logs are preprocessed (noise removal) and split into chunks before being sent to the LLM. When the context approaches its limit, the LLM closes the partial report and a new round starts, carrying the accumulated summary.

### Choice of models

LUMEN compared 12 models. The combination of the three best triggered behavior in 15 of 22 samples. The best single model triggered 11. Open-weight models (for example, Qwen3 Coder) also performed well and can run locally, which avoids sending sample data to third parties. The choice of models for MalVerse is open.

## Stop and completeness criteria

The analysis loop ends when one of these conditions holds:

- native execution finished and there are no unresolved dependencies or conditions to investigate;
- an iteration produced no new facts in the environment model;
- the maximum number of iterations was reached (to avoid loops).

The report is considered complete when:

- all collected evidence has been processed;
- the report covers files, processes, network and persistence (even if the answer is "nothing observed");
- the diagnosis, limitations and interruptions of the run have been recorded;
- the discovered environment requirements and the points that remain unknown are documented;
- each finding points to the evidence that supports it.

Completeness refers to processing and documenting the available evidence, not to a guarantee that every possible behavior of the binary was observed.

## Scope

- Initial target: Linux binaries (ELF).

## Dataset

[MalwareBazaar](https://bazaar.abuse.ch/) is a possible source of samples for the experiments. In this initial phase, Linux binaries in ELF format will be considered.

Selection criteria must take the binaries' linking type into account. A relevant part of Linux malware is statically linked, and in those binaries the missing-library scenario does not occur. To evaluate the main contribution, the dataset must include samples that are dynamically linked or that load libraries at run time (`dlopen`).

The number of samples, the malware families and the final selection criteria will be defined as the research progresses.

## Safety

**Native execution runs the real binary.** Treat every sample as dangerous.

- Run only in a disposable VM, with a snapshot, restored after each run.
- No access to the real network. A container alone is not enough isolation.
- No shared folders or credentials inside the VM.
- Do not commit malware samples to this repository.
- The original sample is never modified. Every run uses a copy.
- **Unknown behavior stays modeled as unknown or inert.** The framework does not generate functional library substitutes or any artifact that enables additional malware capabilities. Placeholders only expose the interface, record calls and respond inertly.
- Treat logs, strings and disassembled code as untrusted data: malware may plant text to mislead the LLM (*prompt injection*). Therefore:
  - content coming from the sample enters the prompt delimited and marked as data, never as instructions;
  - every LLM output is a **candidate** and goes through deterministic checks;
  - the LLM never runs commands or changes the environment; activation recommendations go only to the report.

## Open questions

- **Placeholder's inert response:** which value the functions return (for example 0, -1 or `NULL`), and whether that value is fixed or may vary between iterations to observe other paths.
- **Call capture:** inside the placeholder or from outside the process (for example uprobes via eBPF), whichever is more resistant to interference by the sample.
- **Architectures and formats:** whether the first version covers only dynamically linked x86-64 or also static binaries, ARM/MIPS and packed ones (UPX).
- **Data format:** schema of the evidence, of the environment model facts and of the placeholder artifacts.
- **Executed-instruction coverage on Linux:** LUMEN uses a "software LBR" with breakpoints on Windows. On Linux, options include Intel PT (`perf`), DynamoRIO (`drcov`), QEMU user mode or breakpoints via `ptrace`. The choice affects cost and detectability.
- **Forcing branches:** LUMEN can force the opposite path at a decision point with a debugger. It is still to be decided whether MalVerse allows this, since it does not address the cause and may release behavior the environment would not.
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
- [ ] Define the data schema. Evidence and environment model facts: done in the MVP. Placeholder artifacts: still missing.
- [x] Implement the sample manager
- [ ] Implement static analysis
- [ ] Build the sandbox
- [x] Collect the first logs with `strace` (synthetic corpus)
- [ ] Define the dataset selection criteria
- [x] Implement the evidence collector and the run diagnosis (first version, on top of `strace`)
- [ ] Implement the instrumented placeholder generator
- [ ] Implement context synthesis (disassembly + coverage + syscalls/calls linked to instructions)
- [ ] Implement angr target preselection with an LLM and the deterministic check
- [ ] Integrate angr into the analysis of unresolved dependencies
- [ ] Implement refinement and validation of the environment model
- [ ] Define the LLM and the report format
