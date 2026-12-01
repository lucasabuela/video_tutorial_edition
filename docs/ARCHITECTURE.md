# Architecture

## Components

```mermaid
flowchart TB
    user["User"]
    frontend["Frontend<br/>React"]

    subgraph backend["Backend"]
        worker["Worker<br/>+ ffmpeg rendering"]
        api["API (FastAPI)<br/>auth + permissions"]
    end

    storage[("Storage<br/>PostgreSQL: data + job queue<br/>Video files")]

    subgraph agentbox["Agent"]
        agent["Agent runtime + preprocessing<br/>(in the worker container)"]
        skills{{"Skills<br/>(read-only)"}}
        mcp{{"Allowed<br/>MCP tools"}}
    end

    llm{{"LLM provider<br/>(replaceable)"}}

    user -->|"MP4, context, edits,<br/>comments, approval"| frontend
    frontend -->|"progress, scenario,<br/>preview, final MP4"| user
    frontend <-->|"HTTP /api"| api
    worker <-->|"input, proposed scenario"| agent
    worker <-->|"jobs, results, videos"| storage
    api <-->|"data, new jobs, videos"| storage
    agent -->|"reads"| skills
    agent <--> mcp
    agent <--> llm

    classDef human fill:#a5d8ff,stroke:#1971c2,color:#1e1e1e
    classDef runtime fill:#eebefa,stroke:#9c36b5,color:#1e1e1e
    classDef external fill:#b2f2bb,stroke:#1e1e1e,color:#1e1e1e
    classDef data fill:#99e9f2,stroke:#0c8599,color:#1e1e1e
    classDef system fill:#e9ecef,stroke:#495057,color:#1e1e1e
    class user,frontend human
    class agent runtime
    class llm external
    class storage,skills,mcp data
    class api,worker system
```

## Steps

```mermaid
%%{init: {'flowchart': {'subGraphTitleMargin': {'top': 5, 'bottom': 25}, 'wrappingWidth': 500}}}%%
flowchart TB
    user["User<br/>MP4 + context"]

    subgraph propose["Agent"]
        prep["Preprocessing<br/>transcript, audio, images"]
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
