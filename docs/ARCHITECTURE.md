# Architecture

## Components

```mermaid
flowchart TB
    user["User"]
    frontend["Frontend<br/>React"]

    subgraph backend["Backend"]
        worker["Worker<br/>+ preprocessing<br/>+ ffmpeg rendering"]
        api["API (FastAPI)<br/>auth + permissions"]
    end

    storage[("Storage<br/>PostgreSQL: data + job queue<br/>Video files")]

    subgraph agentbox["Agent"]
        agent["Agent runtime<br/>(in the worker container)"]
        prompt{{"System prompt<br/>(read-only)"}}
        tools{{"Checked tools:<br/>get_frame,<br/>submit_scenario"}}
    end

    llm{{"LLM provider<br/>(replaceable)<br/>OpenAI-compatible:<br/>Aristote"}}

    user -->|"MP4, context, edits,<br/>comments, approval"| frontend
    frontend -->|"progress, scenario,<br/>preview, final MP4"| user
    frontend <-->|"HTTP /api"| api
    worker -->|"inputs, frames"| agent
    agent -->|"proposed scenario, history"| worker
    worker <-->|"jobs, results, videos"| storage
    api <-->|"data, new jobs, videos"| storage
    agent -->|"reads"| prompt
    agent <--> tools
    agent <--> llm

    classDef human fill:#a5d8ff,stroke:#1971c2,color:#1e1e1e
    classDef runtime fill:#eebefa,stroke:#9c36b5,color:#1e1e1e
    classDef external fill:#b2f2bb,stroke:#1e1e1e,color:#1e1e1e
    classDef data fill:#99e9f2,stroke:#0c8599,color:#1e1e1e
    classDef system fill:#e9ecef,stroke:#495057,color:#1e1e1e
    class user,frontend human
    class agent runtime
    class llm external
    class storage,prompt,tools data
    class api,worker system
```

## Steps

```mermaid
%%{init: {'flowchart': {'subGraphTitleMargin': {'top': 5, 'bottom': 25}, 'wrappingWidth': 500}}}%%
flowchart TB
    user["User<br/>MP4 + context"]
    prep["Preprocessing by code<br/>transcript, screen changes"]

    subgraph propose["Agent"]
        agent["Agent<br/>writes or revises the scenario"]
    end

    scenario[("Scenario vN<br/>checked and saved by code")]

    subgraph approve["Approval"]
        preview["Preview rendering<br/>by code (ffmpeg)"]
        review["Review in the frontend<br/>scenario + preview"]
        final["Final rendering<br/>by code (ffmpeg)"]
        output["Final MP4<br/>watch or download"]
    end

    rules["Read-only while a job is running.<br/>If a job fails: error shown, project unlocked, manual restart."]

    user --> prep --> agent --> scenario --> preview --> review
    review ==>|"vN approved"| final --> output
    output ~~~ rules

    review -.->|"direct edit: vN+1"| scenario
    review -.->|"comment: vN+1"| agent
    output -.->|"changes?"| review

    classDef human fill:#a5d8ff,stroke:#1971c2,color:#1e1e1e
    classDef runtime fill:#eebefa,stroke:#9c36b5,color:#1e1e1e
    classDef data fill:#99e9f2,stroke:#0c8599,color:#1e1e1e
    classDef system fill:#e9ecef,stroke:#495057,color:#1e1e1e
    class user,review,output human
    class agent runtime
    class scenario data
    class prep,preview,final,rules system
```

## Implemented local Terra pilot

The pilot runs on the approved blurred 7-Zip recording, or on any uploaded
recording when `TUTOGEN_PILOT_ACCEPT_ANY_RECORDING` is set (decision 0013). It keeps the
component boundaries above and adds a worker that invokes offline editing
containers. The app polls FastAPI for the persisted state and tool trace.
See the [Excalidraw diagram](architecture.excalidraw).

```mermaid
flowchart LR
    ui["React"]
    api["FastAPI"]
    db[("PostgreSQL · jobs and tool events")]
    worker["Worker"]
    model["OpenAI · Terra, gpt-4o-transcribe"]
    tools["Offline Docker · Pocket TTS, HyperFrames"]

    ui <-->|"run status and tool calls"| api
    api <-->|"check the plan, enqueue and read"| db
    worker <-->|"claim and write events"| db
    worker <-->|"model calls"| model
    worker <-->|"checked tools"| tools
```

The backend owns the plan format (`backend/plan/format.py`, decision 0015). The API
checks a corrected plan when it queues the edit, against the recording's duration
and the still passages that the plan job measured and saved; an invalid plan gets a
422 that names each error, and never reaches the worker. The worker gives the
same still passages to `voice.py`, which checks the plan again without measuring
them a second time. The planning script
imports the same module and generates the model's `submit` tool from it.

An edit opens and closes on intro and conclusion cards that code draws from the
approved plan, renders with HyperFrames and joins to the body with ffmpeg; the
model never writes them (decision 0014).

Compose applies migrations before starting the API and worker. The worker
starts tool containers through the local Docker socket. For each tool call it
stores the name, stage, status and elapsed time in the job's event history.
Tool arguments, command output and credentials stay out of the frontend trace.
