# Design Notebook: Advait Vagerwal

**Project:** StreetSmart · **Course:** CS 5001, Fall 2026 · **Advisor:** Eric Jamison
**Team:** Advait Vagerwal, Raihan Rafeek, Sahil Thakare

> **All 14 entries are reconstructed.** They were written on 2026-12-02 from commit history (`main` and the local `android-capture-app` branch), training logs in `runs/`, and the meeting and review records in the repository, not week by week. Week 1 starts Monday, Aug 24, 2026, as in the other notebooks. Hours are estimates made during reconstruction from commit times and sizes, the Monday meeting slot, and the timed sessions in README §10.4. Overnight training time is not counted, only my own time.

## Week 1: Aug 24 to Aug 30 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Formed the team with Sahil around automated pothole detection for Cincinnati. The detectors I had trained before the semester (now in `models/trained/`) were the starting point.

**Decisions:** Build the project around a pothole detector trained on public road-damage datasets.

**Hours:** 2

**Blockers:** Project scope not yet settled; no advisor yet.

## Week 2: Aug 31 to Sep 6 (reconstructed)

**Worked on**

- Sep 2: Turned the ad-hoc training workspace into a reproducible repository: standalone training and dataset tooling, organized models (`86a7e06`), design note `docs/superpowers/specs/2026-09-02-pothole-training-project-design.md`
- Sep 2: `build_dataset.py` writes a portable `data.yaml` (`0124a44`)
- Sep 2: Listed each dataset source under its actual license (`808912f`)
- Sep 2: Overnight training window with systemd user timers (`938e654`) and a sequential 4-model benchmark sweep (`80e8609`)
- Met Raihan, who asked to join the team.

**Decisions:** Keep weights in Git LFS and rebuild the combined dataset from its 8 public sources with one script. Cincinnati 311 images are opt-in only and are never uploaded. Compare YOLO11 and YOLO26 at small and medium sizes in one unattended overnight sweep instead of picking a model up front.

**Hours:** 5

**Blockers:** The sources have different licenses, so each one had to be checked and credited before anything could be published.

## Week 3: Sep 7 to Sep 13 (reconstructed)

**Worked on**

- Sep 9: YOLO11s and YOLO26s finished 300 epochs in the overnight sweep (`28dd4b6`)
- Sep 9: Reordered the sweep to train YOLO26m before YOLO11m (`2e1d93d`)
- Sep 9: Repository cleanup (`c17aae4`, `f60a80a`)
- Team meeting slot: Monday Sep 7, 5 to 7 PM.

**Decisions:** Moved YOLO26m ahead of YOLO11m in the sweep.

**Hours:** 3.5

**Blockers:** Each 300-epoch model needs several nights on one laptop GPU, so the sweep took about two weeks.

## Week 4: Sep 14 to Sep 20 (reconstructed)

**Worked on**

- Sep 16: Inference script and a further training script (`00bd445`)
- Sep 16: YOLO11m and YOLO26m finished in the sweep (`54f0b22`)
- Sep 16 to 17: Fine-tuned YOLO26s and YOLO26m on data without Cincinnati images (`scripts/train_nocincinnati.sh`)
- Sep 17: Individual responsibilities and approval in the team contract (`0fe0037`)
- Team meeting slot: Monday Sep 14, 5 to 7 PM.

**Decisions:** Leave Cincinnati 311 images out of training and evaluation, because their labels were made by a model, not by people. In the team contract I took model training and testing.

**Hours:** 4.5

**Blockers:** The fine-tune validation score peaked at epoch 1 and then fell, which later turned out to be validation images that were also in the training set.

## Week 5: Sep 21 to Sep 27 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Worked on the user stories with Raihan, who started the document on Sep 24. I finished it in Week 6.
- Team meeting slot: Monday Sep 21, 5 to 7 PM.

**Decisions:** Agreed with the team to export the trained model to ONNX so the Go backend can run it.

**Hours:** 4

**Blockers:** No held-out test set yet, so the trained models could not be compared fairly.

## Week 6: Sep 28 to Oct 4 (reconstructed)

**Worked on**

- Sep 28: Completed the user stories and renamed the senior design documents (`d62c64d`)
- Oct 2: Completed D0 with the block diagram and data flow diagram (`7448dbd`, `65d9fc3`, `80d72d3`), after Raihan's draft
- Oct 2: Markdown and PDF export fixes (`03bf46b`, `63f0ad6`)
- Team meeting slot: Monday Sep 28, 5 to 7 PM.

**Decisions:** User stories cover the city's two primary users (DTO and OPDA), drivers, and two hidden stakeholders (privacy officer and GIS analyst). D0 records the five design decisions, among them batch ingestion over on-vehicle inference and blurring faces and plates before anything is stored.

**Hours:** 6

**Blockers:** The draw.io diagrams and the Markdown did not export cleanly to PDF.

## Week 7: Oct 5 to Oct 11 (reconstructed)

**Worked on**

- Oct 5: Team meeting on D1: Supabase storage, the confidence formula, and how to tell a repeat sighting ([notes](../StreetSmart_docs/Meetings/10-05-2026.md))
- Oct 7: Android capture app for test drives, 15 commits on the local branch `android-capture-app` (`95cee59` to `9e37be1`): video and GPS recording with sensor timestamps, a recording format with a frame-to-GPS resolver, a route map, and unit tests
- Oct 8: Scored every trained model on a 1,548-image held-out set and found that 954 validation images were also in training ([Models and Accuracy](../StreetSmart_docs/Code/Models_and_Accuracy.md))
- Oct 8: Completed D1 with the data model diagram (`bbf0cf3`, `c50356e`, `80a4bd1`, `2adba9f`)
- Oct 8: Moved the documents into an Obsidian vault (`b85d457`) and wrote 9 code documentation pages (`9d8e221`)
- Oct 11: Device-test fix for OxygenOS phones (`810b79c`), training docs update (`f840459`)
- Team meeting slot: Monday Oct 5, 5 to 7 PM.

**Decisions:** The capture app records video and GPS against one clock so each frame can be matched to a location later. Report model accuracy only on images with no copy in training. The 300-epoch YOLO26m became the reported model.

**Hours:** 8

**Blockers:** Device tests failed on the OxygenOS test phone until permissions were granted at install. The leak meant every validation score logged so far was inflated.

## Week 8: Oct 12 to Oct 18 (reconstructed)

**Worked on**

- Oct 15: Revised D2 to Draft 1.4 after Raihan's Oct 13 draft, and wrote up the peer reviews from Teams Znerv and Pulse (`ba4266e`, [Peer Review Notes](../StreetSmart_docs/SeniorDesign/Peer_Review_Notes.md))
- Team meeting slot: Monday Oct 12, 5 to 7 PM.

**Decisions:** Kept only the review comments not already fixed and gave each an owner and due date in D2 §6.

**Hours:** 5

**Blockers:** The reviewers raised clock skew between video and GPS (R2), which stayed open until the Design 1 hardware put both on one clock.

## Week 9: Oct 19 to Oct 25 (reconstructed)

**Worked on**

- Oct 19: Drew three architecture options (on-device detection, existing truck cameras, on-device with no servers) and wrote questions for the advisor (`e42e828`, [System Design Diagrams](../StreetSmart_docs/System%20Design%20Diagrams.md))
- Oct 19: Exported the model to ONNX for the Go backend and matched its output layout to the Go inference code
- Oct 19 to 21: Built a leak-free split without Cincinnati images (`scripts/build_clean_split.py`) and trained a fresh YOLO26m on it for 200 epochs (`clean200-yolo26m`)
- Team meeting slot: Monday Oct 19, 5 to 7 PM.

**Decisions:** Let the advisor choose between the three architectures instead of committing to the batch design. Train the clean model from COCO weights, not from the earlier checkpoints that had seen the test images.

**Hours:** 6

**Blockers:** The Obsidian diagrams plugin crashed on one diagram and saved a blank file over it, so the diagram had to be regenerated. The exporter's default output layout did not match what the Go code expected.

## Week 10: Oct 26 to Nov 1 (reconstructed)

**Worked on**

- Oct 27: Updated training and dataset docs with the clean run, and the system diagrams (`fdab856`)
- Oct 27: Task list, milestones, and Gantt chart for Assignment 8, after Raihan's draft (`e990f8a`, `3a1ceb0`)
- Oct 30: Advisor review, which favored Design 1 ([Technical Specification §7](../StreetSmart_docs/SeniorDesign/Technical_Specification.md#7-advisor-review))
- Team meeting slot: Monday Oct 26, 5 to 7 PM.

**Decisions:** My tasks in the plan: the model release gate, privacy filter, throughput benchmark, field-drive data, geolocation, retraining, unresolved list, and end-to-end validation. After the review we moved towards on-device detection (Design 1).

**Hours:** 6

**Blockers:** The clean run's validation score stopped improving near epoch 40 while training loss kept falling, so the model was memorising the training set.

## Week 11: Nov 2 to Nov 8 (reconstructed)

**Worked on**

- No commits of mine on `main` this week.
- Started hardware research for Design 1: compute boards with an NPU and a hardware video encoder, cameras, and GPS. The results went into the Week 12 bill of materials.
- Team meeting slot: Monday Nov 2, 5 to 7 PM.

**Decisions:** Look only at boards that can run the detector and record video at the same time.

**Hours:** 4

**Blockers:** Network connectivity on Community Responder vehicles was unconfirmed, which affects whether the unit needs cellular.

## Week 12: Nov 9 to Nov 15 (reconstructed)

**Worked on**

- Nov 10 to 11: First Design 1 hardware design and bill of materials, prices checked Nov 10 (`925e972`, [Design 1 Hardware BOM](../StreetSmart_docs/Design_1_Hardware_BOM.md))
- Nov 11: Technical Specification table formatting and a link from the system design page to the BOM (`925e972`)
- Team meeting slot: Monday Nov 9, 5 to 7 PM.

**Decisions:** Chose the Radxa ROCK 4D (RK3576) as the compute board: it has an NPU and a hardware H.264/H.265 encoder on one chip and was the cheapest NPU board found. Rejected a CPU-only Raspberry Pi 5 and the Pi 5 with a Hailo NPU.

**Hours:** 5

**Blockers:** None.

## Week 13: Nov 16 to Nov 22 (reconstructed)

**Worked on**

- Nov 16: Advisor meeting on the draft presentation, 0.5 h. I made both requested changes: a "Checked by" line on each constraint card and a reworded progress slide ([record](../Presentation/advisor_feedback.md))
- Nov 17: Presentation materials and run sheet (`625fe1d`, `285998c`)
- Nov 17 and 18: three timed rehearsals, 1.25 h, 1.25 h, and 1.5 h, and the rehearsal log (`315d2ed`, [record](../Presentation/Rehearsal_Log.md))
- Team meeting slot: Monday Nov 16, 5 to 7 PM.

**Decisions:** Speaking times within 10 s of each other; I present slides 1, 2, 3, and 7 and upload the deck. After the first run, cut the detail on the system design and progress slides.

**Hours:** 9

**Blockers:** The first rehearsal ran 10:38, over the 10-minute limit.

## Week 14: Nov 23 to Nov 29 (reconstructed)

**Worked on**

- Nov 25: Presentation slot (slides 1, 2, 3, and 7).
- Nov 26 to 28: Reworked the BOM for the parts actually in stock and compared NPU and Jetson speeds for YOLO26 (`ab9a0a8`).
- Nov 27: Found that RDD class 3, which we had used as "pothole", is really lane markings, crosswalks, and manholes: 27.5% of our pothole boxes. Rebuilt the dataset with the right class, removed near-duplicate images across splits, and trained `clean_v2-yolo26m` on it ([Models and Accuracy](../StreetSmart_docs/Code/Models_and_Accuracy.md), [Dataset Builder](../StreetSmart_docs/Code/Dataset_Builder.md)).
- Nov 27: Leave-one-source-out runs; found and removed a second leak in the Stellenbosch images.
- Nov 28: Tests on a camera the model never saw, a label audit, a written [labelling rule](../StreetSmart_docs/Code/Labelling_Rule.md), and fine-tunes with pothole-free images (`ab9a0a8`).
- Nov 29: Tried merging the weights of the fine-tuned models.
- Team meeting slot: Monday Nov 23, 5 to 7 PM.

**Decisions:**

- Hardware: ROCK 4D 6 GB, the only one in stock. Leave cellular out of the prototype (Nov 28).
- Accuracy: keep reporting **0.81 mAP@0.5** (YOLO26m on the 1,548-image held-out set), the measurement the team and the slides use. Keep all 7 sources, since removing any one changed the others by no more than 0.01.
- Training data: frames from our own camera must be labelled and added to training. Neither image normalisation nor heavy camera augmentation recovered accuracy on an unseen camera.
- Pothole-free images: they cut false alarms on pothole-free test frames from 14.2% to 2.4%, but lowered mAP@0.5 by about 0.06. Merging weights gave a point between the two, not a better model.

**Hours:** 13

**Blockers:** The source closest to a dashcam scores worst of the seven. Training runs were killed several times when the laptop ran out of memory, so they now run as capped systemd units. Only the 6 GB board was in stock.

---

**Total hours:** 81

## Summary

I set up the training side of StreetSmart: a reproducible repository that rebuilds the dataset from eight public sources with their licenses, an overnight sweep that compared YOLO11 and YOLO26 models, and the scripts to fine-tune, evaluate, and export them to ONNX for the Go backend. On the design side I finished the user stories, D0, and D1, revised D2 after peer review, built the Android capture app for test drives, drew the three architecture options we took to the advisor, built the task plan and Gantt chart, and designed the Design 1 hardware unit and its bill of materials after the Oct 30 review moved us to on-device detection. In Weeks 13 and 14 I prepared and rehearsed the presentation and made the advisor's changes. Our best detector scores 0.81 mAP@0.5 on the 1,548-image held-out set. In Week 14 I found that the RDD class we had used as "pothole" was really lane markings and manholes, rebuilt the dataset with the right class, and retrained. My recurring blockers were leaks and label errors in public data, long training times on one laptop GPU, and hardware cost and stock. The next step is to label frames from our own camera so the model is trained and tested on the camera it will run on (T11 and T18).
