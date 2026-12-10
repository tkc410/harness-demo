# Architecture

One job = one listing. The supervisor runs a plain asyncio state machine. Workers only talk to
the supervisor, over the bus. Workers only touch the world through their mounted tool surface,
and every tool call passes `policy_check` first.

```mermaid
flowchart LR
    L[Listing] --> S

    subgraph Harness
        S[Supervisor<br/>state machine<br/>no tools]
        BUS((bus<br/>job_id · principal ·<br/>step · budget_remaining))
        S <--> BUS

        subgraph Workers
            EC[Evidence Collector<br/>item.get · seller.get ·<br/>price.history · image.describe<br/>max 6 calls]
            PA[Policy Analyst<br/>policy.search]
            PF[Precedent Finder<br/>precedent.search kNN]
            CA[[Context assembler<br/>scoped context + token budget<br/>PII masked]]
            D[Decider<br/>no tools<br/>verdict.json]
            V[Verifier<br/>independent review<br/>policy.search<br/>evidence only]
        end

        BUS --> EC & PA & PF
        EC & PA & PF --> CA --> D
        EC -->|evidence only| V

        PC{{policy_check<br/>allow / deny /<br/>require_human}}
        EC & PA & PF & V -.->|every tool call| PC

        D --> SE
        V --> SE
        SE[Scoring engine<br/>confidence · reversibility ·<br/>exposure · blast radius · novelty]
        AL[Action-rate alarm] -.->|disables auto lane| SE
        SE -->|auto| ACT[Actor<br/>listing.takedown · case.open ·<br/>audit.log]
        SE -->|human| ACT
        SE -->|halt| Q
        ACT -.->|write| PC
        ACT -->|require_human| Q[(human/queue.jsonl)]
        Q -->|make approve| ACT
    end

    S --> R[(receipts/job_id.json)]
    ACT --> R
```

## States

| State | What happens | Who |
|---|---|---|
| `intake` | job id, input hash, principals, mounted tools, models, prompt versions recorded | supervisor |
| `collect` | `item.get`, then the model plans further read calls; refused calls and injection attempts recorded | evidence_collector |
| `analyze` | policy lookup and precedent kNN, concurrently (`asyncio.gather`) | policy_analyst, precedent_finder |
| `decide` | context assembled (policy slice + top-5 precedents + item facts), verdict validated against `schemas/verdict.json`, reject and retry | decider |
| `verify` | own policy lookup, own prompt, evidence only (never the decider's output) | verifier |
| `score` | `score = confidence - weighted penalties`, lane chosen | supervisor |
| `route` | halt goes straight to the queue; auto and human go to the actor | supervisor |
| `act` | actor attempts the write; `policy_check` allows it in the auto lane, returns `require_human` otherwise | actor |
| `queue` | job appended to `human/queue.jsonl` | supervisor |
| `receipt` | `receipts/<job_id>.json` written with a one-line summary | supervisor |

## Where each guarantee lives

| Guarantee | Enforced in | Not enforced by |
|---|---|---|
| An agent cannot call a tool outside its principal | `tools/registry.py` (`MountedSurface`) | the prompt |
| A write needs the auto lane or a human approval | `tools/policy_check.py` | the actor |
| A write only touches this job's listing | `tools/policy_check.py` (`scope: job_listing`) | the model |
| Bad model output never gets used | `agents/base.py` (`ask`: validate, retry, never patch) | the model |
| Disagreement halts | `harness/scoring.py` | the decider |
| Drift across many jobs stops automation | `harness/alarm.py` | any single job |
