# Design Notebook: Raihan Rafeek

**Project:** StreetSmart · **Course:** CS 5001, Fall 2026 · **Advisor:** Eric Jamison
**Team:** Advait Vagerwal, Raihan Rafeek, Sahil Thakare

> **All 14 entries are reconstructed.** They were set up on 2026-11-30 from commit history and repository records, not written week by week. Week 1 is taken to start Monday, Aug 24, 2026.

## Week 1: Aug 24 to Aug 30 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.

This week, I was still looking for a team.

**Decisions:** Finding team to be part of.

**Hours:** 2

**Blockers:** Indecisive on potential senior design project.

## Week 2: Aug 31 to Sep 6 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.

**Decisions:** Still searching for team, met up with Sahil Thakare and Advait Vagerwal to discuss possibility of joining team.

**Hours:** 1

**Blockers:** Waiting on approval to join team

## Week 3: Sep 7 to Sep 13 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Sep 7, 5 to 7 PM. 

**Decisions:** Met with team to schedule meeting with Advisor and confirm advisor's interest, participation and potential resources into the project.

**Hours:** 3

**Blockers:** Getting hold of advisor 

## Week 4: Sep 14 to Sep 20 (reconstructed)

**Worked on**

- Sep 16: Adding senior design documents (`f6c34fa`)
- Sep 17: Sahil's signature in the team contract (`3667fc7`)
- Sep 17: Updated team contract (`8eb82e9`)
- Team meeting slot: Monday Sep 14, 5 to 7 PM. 

**Decisions:** Worked on team contract together, met with advisor to confirm participation in project and discuss scope, and take feedback from experts in City of Cincinnati

**Hours:** 2.5

**Blockers:** None

## Week 5: Sep 21 to Sep 27 (reconstructed)

**Worked on**

- Sep 24: Starting the user stories document (`ec405f9`)
- Team meeting slot: Monday Sep 21, 5 to 7 PM. 
- Met with team to brainstorm architecture choices based on user stories. 

**Decisions:** Chose to go with Go based backend, and onnx based model 

**Hours:** 2.5

**Blockers:** None 

## Week 6: Sep 28 to Oct 4 (reconstructed)

**Worked on**

- Sep 28: script to convert pt files to onnx format (`27cb2b5`)
- Sep 28: Setting up basic go + gin backend server (`4e225a3`)
- Sep 29: WIP: High level design doc (`66a5e53`)
- Sep 29: High level design doc completed (`f2125d3`)
- Oct 2: Updates in formatting (`f8c2dd6`)
- Team meeting slot: Monday Sep 28, 5 to 7 PM.

**Decisions:** Decided to make a quick script converting existing pt files to onnx for future development and using Gin as the framework for server-side logic.

**Hours:** 3.5

**Blockers:** onnx compatibility on windows and linux - for testing.

## Week 7: Oct 5 to Oct 11 (reconstructed)

**Worked on**

- Oct 6: First draft of D1 design document (`91357f6`)
- Oct 8: WIP: runtime set up for Go and onnx on windows (`0c417ea`)
- Oct 8: Adding support for onnx linux runtime if not installed native (`b3c5cfc`)
- Oct 8: WIP: scaffold Detector and model loader constructor (`eac8f1e`)
- Team meeting slot: Monday Oct 5, 5 to 7 PM ([notes](../StreetSmart_docs/Meetings/10-05-2026.md)). 

**Decisions:** Decided the initial structure for system design and basic schema and api routes.

**Hours:** 3.5

**Blockers:** None.

## Week 8: Oct 12 to Oct 18 (reconstructed)

**Worked on**

- Oct 12: Meeting notes from previous team meet (`f75ee57`)
- Oct 12: WIP: Skeleton class for loading onnx model tensors and allocating output heads (`c6cae21`)
- Oct 12: Successfully initializing ONNX runtime and load model (`6ea3490`)
- Oct 12: WIP: Working inference on dummy input. Model runs (`978fc86`)
- Oct 12: Image pre-processing pipeline and testing with an image input (`3b82ace`)
- Oct 12: End to end inference in sandbox environment. Needs work to generalize (`8610a34`)
- Oct 12: Adapting to consider top 10 most confident bounding boxes. (`30cbe7a`)
- Oct 13: Initial draft for D2 design doc (`e093656`)
- Oct 13: WIP: D2 Design doc proofread w minor fixes (`a33f349`)
- Team meeting slot: Monday Oct 12, 5 to 7 PM. 

**Decisions:** D2 design decisions with specifics like db provider, mAP gates, storag infrastructure.

**Hours:** 4 

**Blockers:** None

## Week 9: Oct 19 to Oct 25 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Oct 19, 5 to 7 PM. 

**Decisions:** Decided to take a step back from onnx models to discuss further architecture and product ideas with advisor.

**Hours:** 3.5

**Blockers:** Advisor availability

## Week 10: Oct 26 to Nov 1 (reconstructed)

**Worked on**

- Oct 26: WIP: First draft of task list and project plan (`cd525f7`)
- Oct 27: Adding course deliverables and few changes based on scoring criteria (`7a1eac9`)
- Oct 29: Draft 1 of documents for assignment 9 - pending advisor approval (`26fa45a`)
- Oct 29: Minor fixes to documentation (`f615cd7`)
- Team meeting slot: Monday Oct 26, 5 to 7 PM.

**Decisions:** Delegated tasks among team members. 

**Hours:** 3.5 

**Blockers:** Advisor availability to discuss product design roadmap.

## Week 11: Nov 2 to Nov 8 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Team meeting slot: Monday Nov 2, 5 to 7 PM.

**Decisions:** Created options to show advisor, covering on-cloud inference, edge inference and hybrid model.

**Hours:** 3.5

**Blockers:** Advisor availability

## Week 12: Nov 9 to Nov 15 (reconstructed)

**Worked on**

- Nov 10: Test plan assignment md (`77ab04b`)
- Team meeting slot: Monday Nov 9, 5 to 7 PM. 

**Decisions:** Built tests around D2 for now to meet course deadlines.  

**Hours:** 3.5 

**Blockers:** Advisor availability

## Week 13: Nov 16 to Nov 22 (reconstructed)

**Worked on**

- Nov 17: Advisor feedback doc from our meeting (`5912e29`)
- Nov 16: advisor meeting, 0.5 h ([record](../Presentation/advisor_feedback.md))
- Nov 17 and 18: three timed rehearsals, 1.25 h, 1.25 h, and 1.5 h ([record](../Presentation/Rehearsal_Log.md))
- Team meeting slot: Monday Nov 16, 5 to 7 PM. 

**Decisions:** Late change to architecture, decided to pursue edge inference and hardware device to align with advisor's vision.

**Hours:** 5

**Blockers:** Working around existing code and ideas

## Week 14: Nov 23 to Nov 29 (reconstructed)

**Worked on**

- Nov 25: Adding BOM items with procurement link (`4cfb768`)
- Team meeting slot: Monday Nov 23, 5 to 7 PM. 

**Decisions:** Locked in hardware path, made parts list for each hardware component necessary for device and found procurement links as per advisor request.

**Hours:** 4

**Blockers:** None, potentially parts arriving late for us to build on time.

---

**Total hours:** 45

## Summary

I spent the first weeks finding a team and getting hold of our advisor, then moved on to the team contract, user stories, and our early choice of a Go backend with an ONNX model. From late September to mid October I drafted the D0, D1, and D2 design documents and built the backend prototype, from the Gin server and model export script to end-to-end ONNX inference on a test image. My focus then shifted to planning and course deliverables, including the task list, requirements, technical specification, and test plan, along with architecture options to show our advisor. Late in the term we changed direction to edge inference on a hardware device to match our advisor's vision, and I worked on the parts list and procurement links. My most frequent blocker was advisor availability, followed by one-off issues such as ONNX compatibility between Windows and Linux and working around existing code and ideas after the change. Looking ahead, a possible blocker is parts arriving too late for us to build on time.
