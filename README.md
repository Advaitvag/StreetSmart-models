# StreetSmart: Final Design Report

**Automated Public Infrastructure Damage Detection and Geospatial Reporting System**
CS 5001 Senior Design, University of Cincinnati, Fall 2026

> [!IMPORTANT]
> **Direction change late in the semester.** We pivoted towards **on-device detection** (Design 1: a camera and compute unit in the vehicle) after the Oct 30 advisor review. The requirements, D0 to D2, technical specification, test plan, and traceability matrix describe the earlier **batch, server-side** design and have not been rewritten. See [Design direction](#design-direction-the-on-device-pivot).

## Table of Contents

1. [Team Names and Project Abstract](#1-team-names-and-project-abstract)
2. [Project Description](#2-project-description)
3. [User Stories and Design Diagrams](#3-user-stories-and-design-diagrams)
4. [Project Tasks and Timeline](#4-project-tasks-and-timeline)
5. [ABET Concerns Essay](#5-abet-concerns-essay)
6. [PPT Slideshow](#6-ppt-slideshow)
7. [Self-Assessment Essays](#7-self-assessment-essays)
8. [Professional Biographies](#8-professional-biographies)
9. [Budget](#9-budget)
10. [Appendix](#10-appendix)

---

## 1. Team Names and Project Abstract

**Team StreetSmart**

| Name | Role |
| --- | --- |
| Advait Vagerwal | Model training and testing, architecture |
| Raihan Rafeek | Inference worker, database, backend API, deployment |
| Sahil Thakare | Map frontend, authentication, GPS synchronization |
| **Eric Jamison** | **Advisor**, City of Cincinnati |

### Abstract

StreetSmart finds potholes for Cincinnati from city vehicles. An on-vehicle camera unit runs a YOLO model, tags each detection with GPS, and blurs faces and license plates. A server merges sightings within 5 m in a PostGIS database. Staff review potholes on a web map, and city GIS teams export them as GeoJSON.

---

## 2. Project Description

**Problem.** Cincinnati has no automated way to find and report potholes.

**Goal.** Detect potholes from vehicle-mounted cameras, geotag them, merge repeat sightings, show them on a map, and make them available to city systems.

**Users.** The City of Cincinnati's Digital Transformation Office and Office of Performance and Data Analytics (primary), commuters and drivers (secondary), and privacy officers and GIS analysts (hidden stakeholders). See [Requirements §3](StreetSmart_docs/SeniorDesign/Requirements_Document.md).

**Baseline design (documented).** Recorded 1080p video and an NMEA GPS track go in. A YOLO detector, exported to ONNX and run from Go, finds potholes at a confidence of 0.70 or higher. The Ingestion Pipeline geotags each detection, blurs faces and license plates, and writes to PostgreSQL/PostGIS, where sightings within 5 m are matched. A Go/Gin Backend API serves a React map and an RFC 7946 GeoJSON export. This is a proof of concept, not a work-order system.

### Design direction: the on-device pivot

On Oct 30 the advisor review favored **Design 1**, a dedicated unit in each vehicle with its own camera, compute, and GPS ([Technical Specification §7.1](StreetSmart_docs/SeniorDesign/Technical_Specification.md#71-advisor-review-summary)). We pivoted towards it late in the course. The same review asked for Community Responder vehicles as the first fleet, Wi-Fi and eSIM connectivity, video retention, human review before downstream submission, and cross-referencing with Cincinnati 311 data.

- **Current description of the unit:** [Design 1 Hardware Design and Bill of Materials](StreetSmart_docs/Design_1_Hardware_BOM.md). Cellular is left out of the prototype (decided Nov 28).
- **Redrawn block diagram:** slide 5 of the [final presentation](Presentation/StreetSmart_Presentation_Final.pptx).
- **Options compared:** [System Design Diagrams](StreetSmart_docs/System%20Design%20Diagrams.md).

![Design 1: on-device detection](StreetSmart_docs/SeniorDesign/Design_Diagrams/Design1_On_Device_Detection.svg)

*Design 1 as taken to the Oct 30 review. The [bill of materials](StreetSmart_docs/Design_1_Hardware_BOM.md) is the current version: it adds video retention (a ±5 s clip around each detection, full video on request), human review before any 311 request, and Community Responder vehicles as the first fleet. Cellular is left out of the prototype.*

The baseline documents have **not** been updated for the pivot. These items in them conflict with it:

| Item | What the baseline says | With on-device detection |
| --- | --- | --- |
| W-04 | Live or on-vehicle inference will not be built | Detection runs on the vehicle unit |
| D0 Decision 1 | Batch ingestion chosen over on-vehicle inference | Reversed for detection |
| CON-01, CON-06 | Rule out per-vehicle hardware | One hardware unit per vehicle |
| I6 | Unix socket between inference and ingestion in one container | The boundary moves between vehicle and server |
| NFR-01, test environment | Throughput measured on a team workstation | The vehicle unit's NPU sets the limit |

---

## 3. User Stories and Design Diagrams

**Source documents:** [User Stories and Use Cases](StreetSmart_docs/SeniorDesign/User_Stories.md) · [Requirements Document](StreetSmart_docs/SeniorDesign/Requirements_Document.md) (v0.9) · [Technical Specification](StreetSmart_docs/SeniorDesign/Technical_Specification.md) (v0.9) · [Test Plan](StreetSmart_docs/SeniorDesign/Test_Plan.md) (v1.1) · [D0](StreetSmart_docs/SeniorDesign/D0_High_Level_Design.md) · [D1](StreetSmart_docs/SeniorDesign/D1_Detailed_Design.md) · [D2](StreetSmart_docs/SeniorDesign/D2_Detailed_Design.md) (Draft 1.4)

### 3.1 User stories

| ID | Stakeholder | Wants |
| --- | --- | --- |
| US-01 | DTO Division Manager (primary) | Damage identified and its reports integrated with existing city systems |
| US-02 | OPDA Manager (primary) | Accurate damage data for maintenance decisions |
| US-03 | Commuter and driver (secondary) | Maintenance teams alerted about severe potholes on major routes |
| US-04 | Privacy and compliance officer (hidden) | Faces and license plates redacted before storage |
| US-05 | City GIS analyst (hidden) | Pothole records exported as standard GeoJSON |

UC-01 (process footage) and UC-02 (export to municipal GIS), with acceptance criteria AC-01.1, AC-01.2, AC-02.1, and AC-02.2, are in the [user stories document](StreetSmart_docs/SeniorDesign/User_Stories.md). US-03's automated alerts and US-05's severity field are Won't items in this release (W-01, W-02).

### 3.2 Diagram conventions

| Notation | Meaning |
| --- | --- |
| Blue rectangle | A StreetSmart software component |
| Green cylinder | Saved data or a versioned model file |
| Orange dashed rectangle | Something outside StreetSmart (device, third-party service) |
| Purple parallelogram | A file or data set entering or leaving the system |
| Solid arrow | A direct call or the main data flow |
| Dashed arrow | A call to an outside service, or a batch or background flow |
| Diamond | A yes/no decision |
| Red arrow | An error or failure path |
| `I1` to `I10`, `E-nn` | Interface IDs from D0, edge-case IDs from D2 §3 |

Locations use WGS84 (EPSG:4326). GeoJSON coordinates are longitude first.

### 3.3 D0: high-level design (batch baseline)

![D0 block diagram](StreetSmart_docs/SeniorDesign/Design_Diagrams/D0_Block_Diagram.svg)

*D0 block diagram. "PostgreSQL Database" here is the component D2 and the specification call PostgreSQL/PostGIS Database.*

![D0 data flow diagram](StreetSmart_docs/SeniorDesign/Design_Diagrams/D0_Data_Flow_Diagram.svg)

*D0 data flow. The D0 text mentions FastAPI, `asyncpg`, and NGINX; Go, Gin, and static hosting supersede them (Technical Specification §1).*

### 3.4 D1: data model

![D1 entity-relationship diagram](StreetSmart_docs/SeniorDesign/Design_Diagrams/D1_Data_Model_ERD.svg)

*D1 data model. The specification adds `VIDEO_RUN.last_frame_index` (PR-11), which this diagram does not show ([Technical Specification §3.4](StreetSmart_docs/SeniorDesign/Technical_Specification.md#34-message-payloads-and-database-schema)).*

### 3.5 D2: behavior diagrams

**Figure 2.1: main flow with error paths**

```mermaid
flowchart TD
    VIDEO[/Dashcam video on disk/]
    GPS[/NMEA GPS track/]
    MODEL[(Versioned ONNX model)]
    DEC[Decode video and sample frames]
    INF[Run ONNX inference]
    DET{Confidence at least 0.70?}
    SKIP[Skip candidate, count it]
    TOP[Keep the highest-confidence candidate in the frame, count the rest]
    SEND{Sent to ingestion over local socket?}
    DROP[Drop frame after 3 retries, log it, count a warning]
    VALID{Confidence and timestamp valid, vehicle moving?}
    REJECT[Reject DETECTION_INVALID or skip stationary repeat, log it]
    SYNC[Match detection to GPS by timestamp]
    GPSOK{Valid GPS fix within 2 s?}
    UNRES[Flag LOCATION_UNRESOLVED, log within 3 s, keep metadata only in unresolved list, never sent to database]
    REDACT[Blur faces and license plates in the evidence crop]
    UPLOAD[Upload redacted image]
    OMIT[Withhold image, keep detection, log and notify operator]
    MATCH[Record detection: merge into pothole within 5 m or create new]
    DB[(PostgreSQL / PostGIS)]
    API[Authenticated REST API]
    AUTH{Token or API key valid and permitted?}
    MAP[React map and GeoJSON export]
    HTTPERR[Return 401 or 403]
    RETRY[Retry 3 times with backoff]
    ALERT[Write record to local buffer, alert admin, replay later]
    FAILRUN[Stop at frame boundary, mark run FAILED, keep buffer]

    VIDEO --> DEC
    MODEL --> INF
    DEC --> INF
    INF --> DET
    DET -- No --> SKIP
    DET -- Yes --> TOP
    TOP --> SEND
    SEND -- Failed after 3 retries --> DROP
    SEND -- Yes --> VALID
    VALID -- No --> REJECT
    VALID -- Yes --> SYNC
    GPS --> SYNC
    SYNC --> GPSOK
    GPSOK -- No --> UNRES
    GPSOK -- Yes --> REDACT
    REDACT -- Success --> UPLOAD
    REDACT -- Failed or unsure after 1 retry --> OMIT
    UPLOAD -- Success --> MATCH
    UPLOAD -- Failed after 3 retries --> OMIT
    OMIT --> MATCH
    MATCH --> DB
    DB --> API
    API --> AUTH
    AUTH -- Yes --> MAP
    AUTH -- No --> HTTPERR
    DB -- Write failed --> RETRY
    RETRY -- Still failing --> ALERT
    ALERT -- Buffer full --> FAILRUN

    classDef internal fill:#e7f5ff,stroke:#1971c2,color:#1a1a1a;
    classDef store fill:#ebfbee,stroke:#2b8a3e,color:#1a1a1a;
    classDef artifact fill:#f3f0ff,stroke:#6741d9,color:#1a1a1a;
    class DEC,INF,TOP,DROP,REJECT,SYNC,UNRES,REDACT,UPLOAD,OMIT,MATCH,API,MAP,HTTPERR,RETRY,ALERT,FAILRUN,SKIP internal;
    class MODEL,DB store;
    class VIDEO,GPS artifact;
    linkStyle 7,9,13,16,18,24,25,26,27 stroke:#d32f2f,stroke-width:2px;
```

**Figure 2.2: video run lifecycle**

```mermaid
stateDiagram-v2
    [*] --> QUEUED : run registered
    QUEUED --> RUNNING : worker starts
    RUNNING --> COMPLETED : all frames done, no problems
    RUNNING --> COMPLETED_WITH_WARNINGS : done, but some frames skipped or dropped, images withheld, or locations unresolved
    RUNNING --> PENDING_REPLAY : all frames done, records still waiting in local buffer
    PENDING_REPLAY --> COMPLETED : buffer replayed, no problems
    PENDING_REPLAY --> COMPLETED_WITH_WARNINGS : buffer replayed, with problems
    RUNNING --> FAILED : video unreadable, model failed, or local buffer full
    RUNNING --> CANCELLED : operator stops at a frame boundary
    FAILED --> QUEUED : operator resumes
    CANCELLED --> QUEUED : operator resumes
    COMPLETED --> [*]
    COMPLETED_WITH_WARNINGS --> [*]
```

**Figure 2.3: model version lifecycle**

```mermaid
stateDiagram-v2
    [*] --> TRAINED : export finished
    TRAINED --> REJECTED : mAP gate or load test fails
    TRAINED --> VALIDATED : checksum and smoke test pass
    VALIDATED --> STABLE : stable pointer updated
    STABLE --> RETIRED : newer version promoted
    RETIRED --> STABLE : rollback
    REJECTED --> [*]
```

### 3.6 Components and their purpose

Owners follow the [Task List](StreetSmart_docs/SeniorDesign/Task_List_and_Project_Plan.md).

| Component | Purpose | Owner |
| --- | --- | --- |
| Model Training | Fine-tune the detector and export it only if it passes the release gate | Advait |
| Trained Model Storage | Keep versioned, checksummed models and point to the stable one | Advait |
| Model Inference | Run the model on video frames and emit detections of 0.70 or higher | Raihan |
| Ingestion Pipeline | Geotag detections, redact images, control runs, and write records | Sahil (GPS, run control), Advait (privacy, unresolved list) |
| PostgreSQL/PostGIS Database | Store records, match repeat sightings, and score potholes | Raihan |
| Backend API | Serve authenticated map queries and GeoJSON export | Raihan |
| Current Infrastructure Map | Let city staff view, filter, and inspect potholes | Sahil |
| Authentication and authorization | Check tokens and API keys and enforce roles | Sahil |
| Configuration and secrets | Load and validate settings; keep secrets out of Git | Shared |
| Structured logging and correlation | Write sanitized, traceable logs | Shared |
| Notifications | Alert the operator about failures (design section not yet written) | Raihan (T15) |

### 3.7 Traceability matrix

Built from [Technical Specification §6](StreetSmart_docs/SeniorDesign/Technical_Specification.md#6-traceability-matrix) and the [Test Plan](StreetSmart_docs/SeniorDesign/Test_Plan.md#4-test-cases) v1.1. Every test case has status **Not Run**. REQ-14, REQ-15, and NFR-12 are Could items; their cases run if the component is built this release ([Test Plan §1](StreetSmart_docs/SeniorDesign/Test_Plan.md#1-scope)).

| Check | Result |
| --- | --- |
| Requirements, NFRs, and constraints with a design element | 35 of 35 |
| IDs with at least one test case | 35 of 35 |
| Test cases traced to an ID | 66 of 66 |
| Orphans in either direction | None |

| ID | Requirement | Priority | Design element | Test cases |
| --- | --- | --- | --- | --- |
| REQ-01 | Detect potholes, keep confidence ≥ 0.70 | Must | Model Inference, `DetectionFilter` (D0 I4, I6, D2 §2.5, E-10) | TC-01.1 to TC-01.3 |
| REQ-02 | Interpolate GPS location within 2 s | Must | Ingestion Pipeline, `GpsSynchronizer` (D0 I5, D2 §1.4 #3, §2.6) | TC-02.1 to TC-02.3 |
| REQ-03 | Flag `LOCATION_UNRESOLVED`, log in 3 s, never store | Must | Ingestion Pipeline (D0 I5, D1 §3.2, D2 §2.6, E-17) | TC-03.1 to TC-03.3 |
| REQ-04 | Blur faces and plates before upload | Must | Ingestion Pipeline privacy step (D0 Decision 5, D2 §2.6, E-15, E-20, D1 `EVIDENCE_IMAGE`) | TC-04.1 to TC-04.3 |
| REQ-05 | Merge within 5.0 m, `NEEDS_REVIEW` when ambiguous | Must | PostgreSQL/PostGIS Database, `RecordDetection` (D1 §3.2, D2 §2.8, E-21) | TC-05.1 to TC-05.4 |
| REQ-06 | Aggregated confidence formula | Should | PostgreSQL/PostGIS Database, `internal/scoring` (D1 §3.1, D2 §2.8) | TC-06.1 |
| REQ-07 | Map query endpoint | Must | Backend API (D0 I8, I9, D1 §5.1, D2 §2.9) | TC-07.1 to TC-07.3 |
| REQ-08 | Pothole detail endpoint | Should | Backend API (D1 §5.1, D2 §2.9) | TC-08.1 |
| REQ-09 | GeoJSON export | Must | Backend API (D0 I10, Decision 4, D2 §2.9) | TC-09.1 to TC-09.3 |
| REQ-10 | Reject invalid query with 400 | Must | Backend API, `SpatialQueryValidator`, `ProblemDetails` (D2 §2.9, E-25, E-26) | TC-10.1 to TC-10.3 |
| REQ-11 | Map display, clusters, filters, record panel | Should | Current Infrastructure Map (D0 I9, D2 §2.7) | TC-11.1 |
| REQ-12 | Run lifecycle and resume | Should | Ingestion Pipeline, `RunController` (D2 Fig. 2.2, §2.6, E-12, PR-11) | TC-12.1 |
| REQ-13 | Reject runs whose clocks do not overlap | Should | Ingestion Pipeline clock check (D2 §1.4 #3, PR-03, extends `GpsSynchronizer`) | TC-13.1 |
| REQ-14 | One alert per failed run | Could | Notifications (D2 §1.4 #11, E-46 to E-49, T15) | TC-14.1 |
| REQ-15 | Unresolved list in run summary | Could | Ingestion Pipeline unresolved list (D2 §2.6, PR-09) | TC-15.1 |
| REQ-16 | Log each export | Should | Backend API, Structured logging and correlation (D2 §2.9, §2.12) | TC-16.1 |
| REQ-17 | Signed, expiring image URLs | Should | Backend API, Supabase Storage (D1 §5.3, D2 §2.9) | TC-17.1 |
| NFR-01 | 60 min of video in 1,200 s | Must | Model Inference and Ingestion Pipeline (D0 §5, D2 §2.5, budget in T10) | TC-18.1 to TC-18.3 |
| NFR-02 | Export 500 in 5.0 s, reject in 1.0 s | Must | Backend API, GiST index (D1 §2.4, D2 §2.9) | TC-19.1 to TC-19.3 |
| NFR-03 | Viewport query in 2.0 s | Should | Backend API and Current Infrastructure Map, request-sequence control (D0 §5, D2 §2.7, E-35) | TC-20.1 |
| NFR-04 | Held-out mAP@0.5 > 0.75 | Must | Model Training and Trained Model Storage (D2 §2.3, §2.4, E-51) | TC-21.1 to TC-21.3 |
| NFR-05 | Median location error ≤ 5 m | Should | Ingestion Pipeline, `GpsSynchronizer`, forward projection (D2 §6 PR-02, T14) | TC-22.1 |
| NFR-06 | Authenticated, role-checked endpoints | Must | Authentication and authorization, `AuthenticateAndAuthorize` (D2 §2.10, E-30 to E-33) | TC-23.1 to TC-23.5 |
| NFR-07 | Redaction ≥ 95% find rate, none skipped | Must | Ingestion Pipeline privacy step, Structured logging and correlation log sanitizer (D2 §2.6, §2.12, E-44) | TC-24.1 to TC-24.3 |
| NFR-08 | 4 of 5 users complete task in 60 s | Should | Current Infrastructure Map (D2 §2.7) | TC-25.1 |
| NFR-09 | WCAG 2.1 AA, keyboard, not color alone | Should | Current Infrastructure Map (D0 §6, D2 §2.7 steps 7, 8) | TC-26.1 |
| NFR-10 | No duplicate detections or potholes | Must | PostgreSQL/PostGIS Database: unique key, area lock, transaction (D1 §3.1, D2 §2.8, E-18, E-19, E-22) | TC-27.1 to TC-27.3 |
| NFR-11 | No record lost in a database outage | Should | Ingestion Pipeline local buffer and replay (D0 I7, D2 §2.6 step 8, E-24) | TC-28.1 |
| NFR-12 | Versioned API paths | Could | Backend API, `/api/v1` prefix (D1 §5.4, D2 §2.13) | TC-29.1 |
| CON-01 | Economic | Constraint | Model Inference sampling setting, batch design (D0 Decision 1, D2 §2.11) | TC-30.1 |
| CON-02 | Security | Constraint | Authentication and authorization, Ingestion Pipeline privacy step (D0 Decision 5, D2 §2.10, §2.6) | TC-31.1 |
| CON-03 | Ethical | Constraint | PostgreSQL/PostGIS Database, confidence and matching (D1 §3.1, §3.2) | TC-32.1 |
| CON-04 | Professional | Constraint | All components, build-versus-reuse table (D1 §4) | TC-33.1 |
| CON-05 | Coverage/cost trade-off | Constraint | Model Inference, Configuration and secrets: sampling rate setting (D2 §2.5, §2.11, T10) | TC-34.1 |
| CON-06 | Hosting | Constraint | Backend API, Model Inference, and PostgreSQL/PostGIS Database on Docker and Supabase (D1 §6.5, D0 §6) | TC-35.1 |

#### Reverse check: component to requirements

| Component | Requirements and constraints |
| --- | --- |
| Model Training | NFR-04 |
| Trained Model Storage | NFR-04 |
| Model Inference | REQ-01, NFR-01, CON-01, CON-05, CON-06 |
| Ingestion Pipeline | REQ-02, REQ-03, REQ-04, REQ-12, REQ-13, REQ-15, NFR-01, NFR-05, NFR-07, NFR-11, CON-02 |
| PostgreSQL/PostGIS Database | REQ-05, REQ-06, NFR-10, CON-03, CON-06 |
| Backend API | REQ-07, REQ-08, REQ-09, REQ-10, REQ-16, REQ-17, NFR-02, NFR-03, NFR-12, CON-06 |
| Current Infrastructure Map | REQ-11, NFR-03, NFR-08, NFR-09 |
| Authentication and authorization | NFR-06, CON-02 |
| Configuration and secrets | CON-05 |
| Structured logging and correlation | REQ-16, NFR-07 |
| Notifications | REQ-14 |

Every component traces to at least one ID. CON-04 applies to all components.

---

## 4. Project Tasks and Timeline

**Full plan:** [Task List, Milestones, Timeline, and Effort Matrix](StreetSmart_docs/SeniorDesign/Task_List_and_Project_Plan.md). The plan was written for the batch baseline, before the pivot was folded in.

### 4.1 Tasks

| Owner | Tasks | Planned hours |
| --- | --- | --- |
| Advait | T01 model release gate, T06 privacy filter, T10 throughput benchmark, T11 field-drive data, T14 geolocation, T18 retraining, T21 unresolved list, T24 end-to-end validation | 128 (32.7%) |
| Raihan | T02 database schema, T05 inference worker, T08 `RecordDetection`, T12 API, T15 notifications, T17 deployment, T19 performance tests, T22 matching rules | 139 (35.5%) |
| Sahil | T03 identity provider, T04 GPS sync, T07 clock check, T09 run control, T13 map, T16 authentication, T20 accessibility and usability, T23 documentation | 125 (31.9%) |

Planned hours are each member's share of task effort across all tasks, from the effort matrix. They are estimates for Oct 2026 to Apr 2027, not hours worked.

### 4.2 Milestones

| ID | Date | Outcome |
| --- | --- | --- |
| M1 | Nov 6, 2026 | Release-gated model, database schema, identity provider |
| M2 | Nov 20, 2026 | Detections are geotagged |
| **M3** | **Dec 4, 2026** | **Fall vertical slice** |
| M4 | Dec 18, 2026 | Throughput budget published |
| M5 | Jan 8, 2027 | Ingestion complete |
| M6 | Jan 22, 2027 | API serves real data |
| **M7** | **Feb 5, 2027** | **Alpha: video to map** |
| M8 | Feb 19, 2027 | Secured staging deployment |
| **M9** | **Mar 12, 2027** | **Beta: feature complete** |
| M10 | Apr 2, 2027 | Release candidate |
| **M11** | **Apr 16, 2027** | **Final system frozen** |

![Gantt chart of the task timeline](StreetSmart_docs/SeniorDesign/Design_Diagrams/Plan_Gantt.svg)

### 4.3 Status

- **Done** (Nov 18 presentation): design documents, requirements, and test plan; data set; trained detectors; Go inference on a still image; capture app; hardware design chosen.
- **Not done** (Nov 18 presentation): Go worker on video (T05), database schema and identity provider (T02, T03), GPS synchronization, clock check, and privacy blur (T04, T06, T07).

### 4.4 Readiness for spring

**Least certain design element: geolocation accuracy** (R1; NFR-05, REQ-05). The location recorded is derived from the vehicle's GPS, and GPS error, timing error, and camera-clock offset can push it past the 5 m match radius. R1 is the only risk in the [risk register](StreetSmart_docs/SeniorDesign/Task_List_and_Project_Plan.md#6-risk-register) rated High likelihood and High impact.

| Step to resolve it | Planned |
| --- | --- |
| T07: video and GPS clock-offset check | Nov 16 to 23 (completion not recorded) |
| T11: field drive with surveyed pothole locations | Jan 4 to 15 |
| T14: project locations forward and set matching thresholds from measured spread | Jan 19 to 29 |
| Trigger to act: repeat sightings of one pothole spread more than 5 m in the median | At T11 |

**Other open items**

| Item | State | Next step |
| --- | --- | --- |
| Detector accuracy (NFR-04, R4) | Best model scores **0.81 mAP@0.5** (YOLO26m, 1,548 held-out images, no Cincinnati photos), above the gate of greater than 0.75. It is an upper bound: 54% of those images have a near copy or same-clip frame in training, and a newer model tested on a leak-checked split with corrected labels scored lower ([Models and Accuracy](StreetSmart_docs/Code/Models_and_Accuracy.md)). | Confirm the gate on the leak-checked split, then retrain with field data (T18) |
| On-device pivot | Baseline documents not updated | Record each change with its section and new version number ([Technical Specification §7](StreetSmart_docs/SeniorDesign/Technical_Specification.md#7-advisor-review)) |
| Identity provider (A-02) | [Test Plan §5](StreetSmart_docs/SeniorDesign/Test_Plan.md#5-test-environment) records Supabase Auth; Technical Specification §4 and the Nov 18 slides show it as not chosen | Confirm and record it in one place (T03) |

---

## 5. ABET Concerns Essay

**Full essay:** [Constraints Essay](StreetSmart_docs/SeniorDesign/Constraints_Essay.md)

| Concern | Summary | Constraint |
| --- | --- | --- |
| Economic | Cloud computing and storage are the expected recurring costs, so unnecessary inference and storage should be avoided. The team has access to a camera and can borrow a vehicle. | CON-01 |
| Security | Imagery, coordinates, credentials, and detections need JWT-based authentication and protected endpoints, without retaining unnecessary personal information. | CON-02 |
| Ethical | The model can produce false positives and negatives, so confidence and repeat sightings are stored to let users judge reliability. | CON-03 |
| Professional | Machine learning, backend, database, and deployment work must fit two semesters, so proven technologies are preferred. | CON-04 |
| Trade-off | Processing more frames improves coverage but raises compute and storage cost. | CON-05 |

**Related:** [Ethics and Responsible-Use Statement](Ethics_Statement.md), including each member's use of generative AI ([§5 AI-Use Disclosure](Ethics_Statement.md#5-ai-use-disclosure)).

---

## 6. PPT Slideshow

- [Final presentation](Presentation/StreetSmart_Presentation_Final.pptx) (10 main slides, 7 backup slides)
- [Draft presentation](Presentation/StreetSmart_Presentation_Draft.pptx) and [advisor feedback](Presentation/advisor_feedback.md)
- [Run sheet](Presentation/Run_Sheet.md) and [rehearsal log](Presentation/Rehearsal_Log.md)

Main slides: title and goal; team and advisor; abstract; users; system design (D0 redrawn for Design 1); constraints; progress and risks; end-of-term milestones; division of work; Expo demo.

The deck reports a best score of 0.81 mAP@0.5 (see [§4.4](#44-readiness-for-spring) for its limits). Its $369 per vehicle unit predates current prices (see [§9](#9-budget)).

---

## 7. Self-Assessment Essays

| Member | Essay |
| --- | --- |
| Advait Vagerwal | [Self-assessment essay](StreetSmart_docs/SeniorDesign/vagerwal_self_assessment.md) |
| Raihan Rafeek | [Self-assessment essay](StreetSmart_docs/SeniorDesign/rafeek_self_assessment.md) |
| Sahil Thakare | [Self-assessment essay](StreetSmart_docs/SeniorDesign/thakare_self_assessment.md) |

---

## 8. Professional Biographies

| Member | Summary | Biography |
| --- | --- | --- |
| Advait Vagerwal | Senior Computer Science student who leads model training and testing, the dataset pipeline, and the Design 1 hardware design for StreetSmart. | [Advait Vagerwal](vagerwal_professional_bio.md) |
| Raihan Rafeek | Senior Computer Science student interested in software engineering, AI and machine learning, and systems design, with internships at Benchmark Gensuite, Exelixi AI, and Idaho National Laboratory. | [Raihan Rafeek](raihan_professional_bio.md) |
| Sahil Thakare | Senior Computer Science student who owns the map dashboard, authentication, and GPS synchronization for StreetSmart, with internships at Flamel.ai and Bendix Commercial Vehicle Systems. | [Sahil Thakare](thakare_professional_bio.md) |

---

## 9. Budget

**Expenses to date: $0.** No money has been spent. Work so far was model training and cloud operations.

**Donated items:** none are recorded. The constraints essay notes that the team has access to a camera and can borrow a vehicle for testing.

**Planned, not ordered** ([bill of materials](StreetSmart_docs/Design_1_Hardware_BOM.md), prices checked Nov 28):

| Configuration | Estimated cost, first unit |
| --- | --- |
| Core unit, Wi-Fi only (prototype) | $494.62, including a $15 estimate for the printed housing |
| Core unit plus cellular (later pilot) | About $575; cellular parts are estimates |

At the Oct 30 review, stakeholders said they were willing to procure the needed hardware. The $369 figure in the final slides used earlier Nov 10 prices.

---

## 10. Appendix

### 10.1 References

- Datasets and third-party software, with licenses: [NOTICE](NOTICE)
  - Arya et al., *Crowdsensing-based Road Damage Detection Challenge 2022*, IEEE Big Data, 2022 ([source](https://github.com/sekilab/RoadDamageDetector))
  - Yurdakul and Taşdemir, *An Enhanced YOLOv8 Model for Real-Time and Accurate Pothole Detection and Measurement*, arXiv:2505.04207, 2025
  - [Ultralytics YOLO](https://github.com/ultralytics/ultralytics), [ONNX Runtime](https://github.com/microsoft/onnxruntime), [Gin](https://github.com/gin-gonic/gin)
- Hardware price and specification sources: [bill of materials](StreetSmart_docs/Design_1_Hardware_BOM.md#price-sources-checked-2026-11-10)
- Standards: [RFC 7946 GeoJSON](https://www.rfc-editor.org/rfc/rfc7946), [RFC 7807 Problem Details](https://www.rfc-editor.org/rfc/rfc7807)

### 10.2 Repository links

- [github.com/Advaitvag/StreetSmart-models](https://github.com/Advaitvag/StreetSmart-models)
- [Training code, models, and setup](StreetSmart_docs/Code/Training_Repository_README.md) (the previous root README)
- [Go backend](backend/), [training CLI](train.py), [scripts](scripts/)
- Android capture app: local branch `android-capture-app`, not pushed to GitHub ([notes](StreetSmart_docs/Code/Android_Capture_App.md))

### 10.3 Meeting notes and reviews

The team met every Monday from September, in a 5 to 7 PM slot. The team contract lists Wednesdays; Mondays were the practice. Written minutes exist only for Oct 5.

| Date | Record |
| --- | --- |
| Oct 5 | [Team meeting notes](StreetSmart_docs/Meetings/10-05-2026.md) |
| Oct 2026 | [D2 peer review notes](StreetSmart_docs/SeniorDesign/Peer_Review_Notes.md) (Teams Znerv and Pulse) |
| Oct 30 | [Advisor review](StreetSmart_docs/SeniorDesign/Technical_Specification.md#7-advisor-review) |
| Nov 16 | [Advisor feedback on the presentation](Presentation/advisor_feedback.md) |
| Nov 17 and 18 | [Three timed rehearsals](Presentation/Rehearsal_Log.md) |

### 10.4 Evidence of effort

Commits on `main` up to `ab9a0a8` (Nov 28), excluding merges:

| Member | Commits | First to last | Timed sessions on record | Design notebook |
| --- | --- | --- | --- | --- |
| Advait Vagerwal | 35 | Sep 2 to Nov 28 | 4.5 h | [vagerwal_notebook.md](notebooks/vagerwal_notebook.md): 81 h, Weeks 1 to 14, reconstructed |
| Raihan Rafeek | 29 | Sep 16 to Nov 25 | 4.5 h | [rafeek_notebook.md](notebooks/rafeek_notebook.md): 45 h, Weeks 1 to 14, reconstructed |
| Sahil Thakare | 4 | Oct 30 to Nov 26 | 4.5 h | [thakare_notebook.md](notebooks/thakare_notebook.md): 40 h, Weeks 1 to 14, reconstructed |

Timed sessions, all three members present: Nov 16 advisor meeting (0.5 h) and rehearsals on Nov 17 (1.25 h) and Nov 18 (1.25 h and 1.5 h). Monday meetings are not included because attendance and length were not recorded.
