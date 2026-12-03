# Design Notebook: Sahil Thakare

**Project:** StreetSmart · **Course:** CS 5001, Fall 2026 · **Advisor:** Eric Jamison
**Team:** Advait Vagerwal, Raihan Rafeek, Sahil Thakare

> **All 14 entries are reconstructed.** They were written on 2026-12-02 from commit history, the team contract, the peer review notes, the advisor review in the Technical Specification, and the presentation records, not week by week. Week 1 starts Monday, Aug 24, 2026, as in the other notebooks. Hours are estimates made during reconstruction from the Monday meeting slot, commit sizes, and the timed sessions in README §10.4.

## Week 1: Aug 24 to Aug 30 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Formed the team with Advait around automated pothole detection for Cincinnati.

**Decisions:** Build the project around detecting road damage for the City of Cincinnati, starting from the detectors Advait had already trained.

**Hours:** 2

**Blockers:** Project scope not yet settled; no advisor yet.

## Week 2: Aug 31 to Sep 6 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Met Raihan with Advait to discuss him joining the team.

**Decisions:** Grow the team to three members.

**Hours:** 1.5

**Blockers:** No advisor confirmed yet.

## Week 3: Sep 7 to Sep 13 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Sep 7, 5 to 7 PM.

**Decisions:** Schedule a meeting with the advisor to confirm his interest and the resources he could offer.

**Hours:** 2

**Blockers:** Getting hold of the advisor.

## Week 4: Sep 14 to Sep 20 (reconstructed)

**Worked on**

- Sep 17: Signed the team contract (`3667fc7`, committed by Raihan).
- Team meeting slot: Monday Sep 14, 5 to 7 PM.

**Decisions:** In the team contract I took the frontend, UI/UX, and documentation role. The advisor confirmed his participation and the project scope.

**Hours:** 3

**Blockers:** None.

## Week 5: Sep 21 to Sep 27 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Sep 21, 5 to 7 PM: brainstormed architecture from the user stories.

**Decisions:** Agreed with the team on a Go backend running the model through ONNX.

**Hours:** 2

**Blockers:** None.

## Week 6: Sep 28 to Oct 4 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Sep 28, 5 to 7 PM.
- D0 assigned me the Current Infrastructure Map and the GPS side of the Ingestion Pipeline.

**Decisions:** I own the map dashboard city staff use to review potholes, and the step that joins each detection with its GPS position.

**Hours:** 2

**Blockers:** None.

## Week 7: Oct 5 to Oct 11 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Oct 5, 5 to 7 PM ([notes](../StreetSmart_docs/Meetings/10-05-2026.md)): database contents, image storage in Supabase buckets, confidence scoring, and how to tell a repeat pothole from a new one.

**Decisions:** Start repeat detection with a simple coordinate-radius check; keep visual odometry as a later option.

**Hours:** 2

**Blockers:** None.

## Week 8: Oct 12 to Oct 18 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Oct 12, 5 to 7 PM.
- D2 peer review with Teams Znerv and Pulse ([notes](../StreetSmart_docs/SeniorDesign/Peer_Review_Notes.md)).

**Decisions:** Peer review R2 found that I owned only the Map while Raihan owned most of the critical path, and suggested moving Auth and the identity provider decision to me.

**Hours:** 2

**Blockers:** None.

## Week 9: Oct 19 to Oct 25 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Oct 19, 5 to 7 PM.

**Decisions:** Took on authentication and the identity provider decision (T03, T16) after peer review R2, alongside GPS sync and run control. Stepped back from the ONNX work as a team to discuss architecture with the advisor.

**Hours:** 2

**Blockers:** Advisor availability.

## Week 10: Oct 26 to Nov 1 (reconstructed)

**Worked on**

- Oct 30: Advisor review notes in the Technical Specification (`cc45221`)
- Oct 30: Formatted the advisor review notes formally (`00e7333`)
- Team meeting slot: Monday Oct 26, 5 to 7 PM.

**Decisions:** Recorded the Oct 30 review, where stakeholders said they were willing to procure the hardware, as part of the specification.

**Hours:** 4

**Blockers:** Advisor availability to discuss the product roadmap.

## Week 11: Nov 2 to Nov 8 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Nov 2, 5 to 7 PM: options for the advisor covering cloud inference, edge inference, and a hybrid.

**Decisions:** Take all three architecture options to the advisor rather than choosing one ourselves.

**Hours:** 2

**Blockers:** Advisor availability.

## Week 12: Nov 9 to Nov 15 (reconstructed)

**Worked on**

- Nov 11: Assignment 11 Ethics and Responsible-Use Statement and the attribution `NOTICE` for datasets and third-party software (`1a4a21b`)
- Team meeting slot: Monday Nov 9, 5 to 7 PM.

**Decisions:** Credit every dataset and library under its license in one `NOTICE` file, and declare each AI tool the team used, who used it, and how its output was checked.

**Hours:** 5

**Blockers:** None.

## Week 13: Nov 16 to Nov 22 (reconstructed)

**Worked on**

- Nov 16: advisor meeting, 0.5 h ([record](../Presentation/advisor_feedback.md))
- Nov 17 and 18: three timed rehearsals, 1.25 h, 1.25 h, and 1.5 h ([record](../Presentation/Rehearsal_Log.md)). I presented slides 4, 6, and 9 (users, constraints, division of work) and was timekeeper, with cue cards at 4:10 and 8:15.
- Prepared answers for four Q&A questions in the [run sheet](../Presentation/Run_Sheet.md): 311 filing, GPS dropouts, critical-path backups, and the login provider.
- Team meeting slot: Monday Nov 16, 5 to 7 PM.

**Decisions:** Group US-01 to US-05 into driver and inspector personas instead of reading each story, which cut slide 4 from 71 s to 54 s. The team changed to edge inference on an in-vehicle device to match the advisor's vision.

**Hours:** 6.5

**Blockers:** My slides ran 16 s over each in the first rehearsal.

## Week 14: Nov 23 to Nov 29 (reconstructed)

**Worked on**

- Nov 26: BOM items 1 to 8 with procurement links: board, heatsink, microSD, RTC battery, camera, GPS module and antenna, and Wi-Fi antennas (`01a2fa1`)
- Team meeting slot: Monday Nov 23, 5 to 7 PM.

**Decisions:** Picked parts for the Design 1 unit with procurement links, as the advisor asked.

**Hours:** 3

**Blockers:** Low stock on several parts (the camera and GPS module); parts may arrive late.

---

**Total hours:** 40

## Summary

I formed the team with Advait in the first week, and after Raihan joined I took the frontend, UI/UX, and documentation role in the team contract. D0 gave me the map dashboard and the GPS side of the ingestion pipeline, and after peer review pointed out that most of the critical path sat with Raihan, I also took authentication and the identity provider decision. My work in the repository this term was documentation and planning: the advisor review notes in the Technical Specification, the Ethics and Responsible-Use Statement with the attribution `NOTICE`, and the first eight items of the Design 1 bill of materials. For the final presentation I presented three slides, kept time, and prepared answers on GPS dropouts, 311 filing, and login. My most frequent blocker was advisor availability. The map, authentication, and GPS sync are all spring tasks, so that is where my implementation work starts.
