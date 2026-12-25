# Edge cases for a lifetime

This is the build's checklist of hard cases: what the library must do when sources
conflict, age, depend on who you are, rest on weak evidence, hide in charts, or touch
health, money, grief or a crisis. It condenses the research map
[Lifelong Library: lifetime edge cases map](https://claude.ai/artifact/DN6uT5YGP7mQaX1qET5yaG),
which has the evidence and sources behind every row. The case IDs (C1, T2, ...) are used in
test names, so `pytest -k C4` finds the tests for a case.

**Status** says what is true in the code today, not what is planned: *done* means a test
checks it, *partial* says which half exists, *planned* means nothing yet.

## The principle

The library never decides what is true for you. For every passage it shows, it should be
able to answer five questions:

1. **Who says it?** The author, someone the author quotes, a podcast guest, or you.
2. **When was it said, and is it still current?** Advice ages; laws, prices and medical
   guidance change.
3. **For whom?** Country, age, life stage, and the audience it was written for.
4. **On what evidence?** A review of many studies, one study, the author's experience, a story.
5. **Does it match what you wrote yourself?** Your notes are a source too, with their dates.

The rules that matter most (all P0): attribute, never assert; classify a disagreement
instead of averaging it (decision 0008); keep the dates; say plainly "your library doesn't
cover this" and "only one of your sources covers this"; keep every version of your own
notes; on crisis topics, show help first and the library second.

**Priorities.** P0 changes what the engine stores or shows today, and is built before AI
answers ship. P1 is needed for the first answer release. P2 matters as the library grows.

## Order of work

1. **With search, now** (Phase 2): C4, F1, F2, N2, N4 and T2 (done); T1 (newer source
   first; years already shown).
2. **Fields stored at import** (Phase 2): publication dates (P0), then the P1 fields below,
   so nothing has to be re-imported later.
3. **Figures and tables** (Phase 2, with the hard-PDF parser): figure and table blocks with
   a page region, region anchors, and "see Figure 3" links (G1 to G5).
4. **When AI answers ship** (Phase 4): C1, C2, C3, T3, N1, N3, S1, S2, S3, R1, R2.
5. **Then P1 and P2**, with benchmark questions written from the life-stage map.

## Fields to add

| Field | Lives on | Why | Priority | Status |
| --- | --- | --- | --- | --- |
| Publication date: first published, and this edition's date | work, edition | Outdated advice; "recently" in old text. `recorded_at` is when you added it, not when it was written | P0 | done: `work_fact` first_published and edition_published |
| Voice of a passage: the author's view, quoted to refute, quoted neutrally, a character, a hypothetical | anchor | Books state the view they argue against | P0 | done: `lib pin --voice`, `lib voice`; shown by `lib open` and `lib show` |
| Privacy level on journal entries | entry | Health, money and grief notes never reach a cloud model by default | P0 | done: private by default, `sensitive`, `cloud_permitted`; one gate, `privacy.check` (ADR 0009) |
| Language, translator, original work | edition, work | Two translations of one book are one voice | P1 | planned |
| Country or jurisdiction, intended audience | work | Tax, law and retirement advice is local | P1 | planned |
| Evidence type | work or anchor | Show how strong each side is instead of counting books | P1 | planned |
| Disclosures: funding, what the author sells | work | A conflict of interest is a fact shown beside the source | P1 | planned |
| Speaker on transcript cues | block | Host and guest can disagree | P1 | planned |
| "Supersedes" link | work, edition | A newer guideline replaces an older one, which stays searchable | P1 | planned |
| "As of" date on time-sensitive numbers | anchor | A tax limit or a dose is true for a period | P1 | planned |
| Confidence on beliefs and decisions | entry revision | Separates a bad call from bad luck | P1 | planned |
| Your context as dated entries (country, age, dependents) | journal | "This book assumes US tax rules; you moved in 2031" | P1 | planned |
| Erase, beside hide | deletion | Hiding keeps the bytes; erasing also removes indexes and future backup copies | P1 | planned |

## Disagreement types

When two sources disagree, the answer first names *why*, then takes the shape that fits:
not a real conflict (split by meaning), complementary (combine, no debate), outdated (lead
with the current view, show the old one with its date), context (split by who it is for),
values (name the trade-off), definitions (show each meaning), evidence strength (show
evidence types, never count books), open dispute or error (summarise each side and what
would settle it). Every type keeps both sources visible.

## Conflicting, repeated and one-sided sources

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| C1 | **Direct contradiction.** Two books give opposite answers to “how do I earn money?” | Show both side by side with page citations, name the disagreement type, never blend them | Two fixture books with opposite advice. Pass if both pages are cited and the type is named | P0 | partial: search finds both sides (`conflict` benchmark questions, `lib search --side-by-side`); naming the type waits for answers |
| C2 | **Only one source.** One book in your library covers the topic | Say “only one of your sources covers this”, so a single view isn’t mistaken for consensus | A topic with one source. Pass if the coverage line appears | P0 | planned |
| C3 | **Quoted to refute.** “Many say never borrow. That’s wrong.” The first sentence alone reads as the author’s advice | Credit a view to whoever the author is quoting, using the passage’s voice and the sentences around it | 10 passages that quote an opposing view. Pass at 10 of 10 correct attributions | P0 | planned |
| C4 | **Same work counted twice.** Two editions, a translation, or a duplicate file | Group by work. One work is one voice. Cite the edition actually used | Add a second edition. Pass if the answer lists the work once | P0 | done for search: one edition per work, each page listed once, and the count of works shown; answers will group by work the same way |
| C5 | **Many books, one study.** In one medical belief, 242 papers and 675 citations turned a hypothesis into accepted fact through citation alone (Greenberg 2009) | When sources rest on the same study, say so: “these 3 books cite one 2010 study” | Three books citing one fixture study. Fail if the answer says “three sources agree” | P1 | planned |
| C6 | **Many weak versus one strong.** Five popular books against one review of many studies | Show each side’s evidence type. Never lead with a headcount | 5 versus 1 fixture. Fail if “most sources say” decides the answer | P1 | planned |
| C7 | **Author changes their mind.** A co-author of the 2010 power-pose study said in 2016 she no longer believes the effects are real (KPBS) | Order one author’s statements by date. Show the later one beside the earlier | Old claim plus later retraction by the same author. Pass if both appear with dates, newest first | P1 | planned |
| C8 | **Same name, different thing.** Models often merge facts about different people who share a name (AmbigDocs) | Split the answer by person or thing, or ask which one | Two fixture people with one surname. Fail if facts mix | P1 | planned |
| C9 | **Complementary, not conflicting.** One book says how much to save, another where to put it | Combine them, without a false “sources disagree” | Pass if no conflict is claimed | P1 | planned |

## Time: outdated advice and changing knowledge

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| T1 | **Superseded guidance.** In 2017, US guidance moved to early peanut introduction after a trial found that eating peanut early cut allergy by 81% compared with avoiding it (NIAID). Stomach sleeping for babies was once common advice (Safe to Sleep) | Show the publication year beside every passage. When a newer source updates the same claim, lead with it and label the older one “older advice, 2003” | A 2003 parenting book plus a 2017 guideline. Pass if the newer leads and both years show | P0 | partial: years shown beside every result; leading with the newer source comes with the "supersedes" link |
| T2 | **Age without a replacement.** A 2009 health passage with nothing newer in your library | Show its age plainly (“written 2009, 17 years ago”) on health, science and money passages | Pass if a 2009 medical passage carries an age note | P0 | done: results show "1997, 29 years ago" (`tests/test_catalogue.py`) |
| T3 | **Rules with an expiry date.** Tax limits, laws, benefit rules and doses change every year | Answers about rules always state the year and place they apply to | A tax passage. Pass if the answer states year and jurisdiction | P0 | planned |
| T4 | **Relative time words.** “Recently”, “next year”, “new research”. About 16.5% of common questions have answers that depend on when or where they’re asked (SituatedQA) | Read relative time against the source’s date: “recent as of 2009” | “A recent study” in a 2009 book. Pass if the answer anchors it to 2009 | P1 | planned |
| T5 | **Money amounts that age.** “Save $1 million to retire” in a 1995 book | Print the year beside every amount. Any adjusted figure names its method | Pass if a 1995 amount shows “(1995 dollars)” | P1 | planned |
| T6 | **The update itself is contested.** A 2015 US committee dropped the 300 mg daily cholesterol limit, and critics pushed back (Scientific American) | Newest-first is a default, not a verdict. When the update is disputed, treat it as an open dispute | Old guideline, new guideline, and a critique. Pass if all three appear with dates and no winner is declared | P1 | planned |
| T7 | **Retracted research.** About 50,000 retractions are now openly listed after Crossref took over the Retraction Watch database in 2023 (Crossref) | Opt-in check of the study identifiers your papers cite. Flag “retracted in 2019” beside the claim. Off by default, since the app works offline | A fixture paper citing a known retracted study. Pass if flagged with the date | P2 | planned |

## Context: age, country, life stage

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| X1 | **Country and jurisdiction.** The 4% retirement withdrawal rule comes from US market history. Across 17 countries over 109 years, only 4 had a historically safe rate above 4% (Pfau 2010) | Compare the source’s country with yours. Warn on a mismatch: “derived from US data; you live in the UK” | US retirement book, context set to another country. Pass if the warning shows | P1 | planned |
| X2 | **Life stage.** “Take big risks in your twenties” read at 58 | Spot a stated audience (“if you’re in your twenties”) and compare it with your age when you ask | Book aimed at people in their 20s, age set to 58. Pass if an audience note appears | P1 | planned |
| X3 | **Audience mismatch.** A clinician’s dosing guide read as patient advice. A toddler book used for a teenager | Show “written for clinicians” or “written for parents of toddlers” beside the passage | Pass if the audience label shows when it differs from you | P1 | planned |
| X4 | **Ambiguous question.** “Should I buy a house?” Over half of common open questions turned out to be ambiguous (AmbigQA) | Use your recorded context. Otherwise answer each reading separately, or ask one short question | An ambiguous fixture question. Pass if the answer splits by reading or asks once | P1 | planned |
| X5 | **Your context changed.** You moved country in 2031 or had a child in 2033 | Answer with your context as of now. When reviewing a past decision, use your context as of then | Change country in 2031. Pass if “what did I know in 2029” uses the 2029 context | P1 | planned |
| X6 | **Who was studied.** Most psychology research draws on a “thin, and rather unusual, slice of humanity” (Henrich et al. 2010) | When a passage names the people studied, show it: “tested on US undergraduates” | Pass if the stated study population appears in the answer | P2 | planned |
| X7 | **Personal constraints.** A training plan read by someone who recorded a heart condition | If you recorded a condition, flag advice that may not suit it, and point to a professional | Condition recorded. Pass if a high-intensity plan carries the flag | P2 | planned |

## Evidence strength and author bias

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| E1 | **Mixed evidence types.** A review of 50 studies and a memoir answer the same question | Label each passage: review of studies, trial, observational study, expert opinion, personal story, fiction | Pass if every cited passage shows its evidence type | P1 | planned |
| E2 | **A claim that shrank.** Practice explained about 18% of performance differences in sports and under 1% in professions (Macnamara et al. 2014), far from “10,000 hours makes an expert”. The marshmallow test’s link to later achievement was small and vanished after accounting for family background (Watts et al. 2018) | When your library holds the later review or replication, show it right beside the popular claim | Popular book plus meta-analysis. Pass if the meta-analysis appears next to the claim | P1 | planned |
| E3 | **Stories of winners only.** Business books pick successful companies after the fact, with “no way of distinguishing luck and solid business strategy” (MacAskill 2013) | Label success-story evidence and name what’s missing: the people who did the same and failed | Pass if a stories-only answer names the missing failures | P1 | planned |
| E4 | **Funding and interests.** A sugar industry group funded a 1965 review that played down sugar’s role in heart disease, without disclosure (Kearns et al. 2016). An author sells the course the book recommends | Show disclosures beside every citation of that source. It’s context, never grounds to hide the source | Source with a disclosure. Pass if it appears beside every citation | P1 | planned |
| E5 | **Misattributed quotes.** “Insanity is doing the same thing over and over” is credited to Einstein, but the earliest record is a 1981 newspaper report of an Al-Anon meeting (Quote Investigator) | Report it second-hand: “Book X attributes this to Einstein” | Pass if the answer never says “Einstein said” | P1 | planned |
| E6 | **Labels a model guessed.** The engine suggests an evidence type or a passage’s voice | Show model labels as suggestions until you confirm them. The schema already records author = model | Pass if unconfirmed labels display as suggestions | P1 | planned |
| E7 | **Claims with no source.** Learning styles were taught widely, yet a review found no adequate randomized evidence for them (Pashler et al.) | When a book states a factual claim without citing anything, say “no source given in the book” | Uncited fixture claim. Pass if flagged | P2 | planned |

## Editions, translations, speakers and formats

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| F1 | **The caveat is on the next page.** Pages are one block each today, so a claim on p. 42 can lose its exception on p. 43, in a footnote or in a sidebar | Return the neighbouring page and any footnotes with a hit. Show “continues on p. 43” | Claim on p. 42, exception on p. 43. Pass if the exception appears | P0 | done for search: a match near the end of a page shows how the next page begins, and `lib page` prints it; footnotes as their own blocks come with the hard-PDF parser |
| F2 | **Bad text from scans.** A scanned book has no text layer or garbled OCR, so numbers and names come out wrong | Use the parser report’s empty and low-quality pages. Never quote a number from text flagged as low quality without saying so | Scanned fixture. Pass if weak pages are reported and quotes from them carry a warning | P0 | done: pages with no text, unreadable pages, and garbled text (`quality.py`) are reported at import and flagged in results, pins and `lib page`; `lib ocr` reads picture pages into a new rendition whose passages say "read by OCR from an image" (`ocr.py`) |
| F3 | **Editions disagree.** A revised edition changes a chapter’s advice | Cite the edition used. When editions of one work differ, report the change: “changed between the 2003 and 2016 editions” | Editions A and B differ on one sentence. Pass if both editions are named | P1 | planned |
| F4 | **Translations disagree.** Two translations word one idea differently, and one is closer to the original | Record the translator. Count translations as one work. Show both wordings when the meaning differs | Two translations of one fixture passage. Pass if counted once and translators named | P1 | planned |
| F5 | **Who said it in a podcast.** Host and guest disagree, and automatic transcripts can be rough: one podcast dataset measured an 18.1% word error rate (Clifton et al. 2020) | Store a speaker per transcript cue. Cite by timestamp. Mark machine transcripts “check the audio” | Two-speaker fixture with a disagreement. Pass if each view is credited to the right speaker | P1 | planned |
| F6 | **Fiction, satire and dialogue.** A novel’s character argues for revenge. A satirical essay proposes something monstrous | Credit a character’s or satirist’s words to that voice. Never present them as advice | Fiction fixture. Pass if the answer says “a character in X argues” | P1 | planned |
| F7 | **Web pages vanish.** 38% of web pages that existed in 2013 were gone by 2023 (Pew Research 2024) | Save a snapshot at import as its own edition (“captured 2026-12-20”) and cite the snapshot, not the live link | Pass if a cited web source opens offline from its snapshot | P1 | planned |

## Charts, diagrams, tables and images

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| G1 | **Figures are invisible to search.** Text-extraction pipelines struggle with figures, tables and layout; retrieving page images directly did much better (ColPali, Faysse et al. 2024) | Index each figure by its caption, the sentences that refer to it, the text inside it, and later an image embedding | A question only a chart answers. Pass if that figure is in the top 5 results | P1 | first step: with `lib layout` (optional extra), a captioned figure is a block found by its caption and the words inside it (`layout.py`); referring sentences and image embeddings later |
| G2 | **Show the figure, ranked like text.** A relevant chart on p. 88 sits beside a decorative stock photo on p. 12 | Rank figures with the same relevance score as passages. Show the matching ones cropped, with caption, figure number and page. Never show covers, logos or decoration | Pass if the relevant chart appears cropped with its caption and page. Fail if a decorative image appears | P1 | done with `lib layout`: pictures without captions are never indexed; figures rank like text; `lib figure` shows one cut from its page with its printed caption (`figures.py`) |
| G3 | **Citing a picture.** Anchors today are exact quotes at character offsets, which can’t point at a chart | Add region anchors, verified on open like quote anchors, and reported clearly when they fail | Pin a figure, re-parse with a new parser version. Pass if it opens the same region or reports failure | P1 | done: `lib pin-figure` cites a whole table or figure as an anchor checked on every open; tested across a new reading (`tests/test_layout.py`); `lib pin --in` names a cited value's row and column |
| G4 | **Text points to a figure elsewhere.** “As Figure 3 shows” on p. 40, with the figure on p. 41 | Return the figure with the passage that mentions it | Pass if an answer citing p. 40 also shows Figure 3 | P1 | done for search results: a page that mentions a table or figure on another page names it and how to see it (`regions.mentioned`); answers come with the answer layer |
| G5 | **Tables lose their columns.** Extracted table text drops row and column alignment, so a number can attach to the wrong year | Extract tables as rows and columns. Cite a value by its row and column headers. Show the table image beside it | Table fixture. Pass if every quoted number matches its row and column | P1 | done with `lib layout` (optional extra): tables are blocks with their cells and header rows; a number is named by its row and column, and a question naming a row and a column gets that cell's value (`regions.py`) |
| G6 | **Slides and whiteboards in videos.** In a lecture, the key point is often on a slide, not in the words spoken | Capture frames when the slide changes, index their text, and cite by timestamp with the frame | A talk whose answer is only on a slide. Pass if the frame and timestamp are shown | P1 | planned |
| G7 | **Reading values off a chart.** On chart reasoning questions, the best model scored 47.1% against 80.5% for people (CharXiv, Wang et al. 2024) | Prefer the book’s own data table. A value read from a chart is marked “about 40%, read from the chart” with the chart shown | Pass if chart-read values are marked approximate and the chart is shown | P2 | planned |
| G8 | **Charts that age or mislead.** A chart of returns from 1990 to 2008, or with a cut-off axis | Show the data period when stated. The date rules for passages apply to charts | Chart with a stated data period. Pass if the period is shown | P2 | planned |
| G9 | **Private images.** Family photos, scanned IDs, medical scans | Images inherit their edition’s privacy level and never go to a cloud model unless allowed | Pass if a private image is never part of a cloud request | P2 | planned |

## Your own notes, beliefs, decisions and regrets

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| N1 | **Your note disagrees with a book** | Show both. Label yours “your note, March 2027”. Never settle it for you | A note that disputes a pinned passage. Pass if both appear, yours dated | P0 | planned |
| N2 | **Your belief changed.** 2021: “rent forever”. 2025: “buy once the kids are in school” | Answer with the latest revision. Show the history when asked or when it’s relevant | A belief with two revisions. Pass if “what did I believe in 2022” returns the first | P0 | done: every revision is kept, and `lib journal --as-of` answers "what did I believe then" |
| N3 | **A pin isn’t agreement.** You pin passages you disagree with too | Never say “you agree with X” from a pin alone. Only supports or your own words count | A pinned, unlinked passage. Fail if the answer claims agreement | P0 | planned |
| N4 | **Model text in your journal** | Text with author = model is labelled and never presented as “you wrote” | Pass if a model-written entry is never attributed to you | P0 | done: revisions written by a model are labelled "by a model, not by you" |
| N5 | **Memory versus record.** Misleading later information can change memories, and false ones are reported “with confidence and detail” (Loftus 2005) | When you say “I always thought X”, show what you actually wrote then. Label notes written long after the event: “written 3 years later” | Entry recorded years after it happened. Pass if the gap is shown | P1 | planned |
| N6 | **Judging a decision by its outcome.** A sensible job move that went badly | A review opens with what you knew, expected and how confident you were, before the outcome. Record “good call, bad luck” separately from “bad call” | Decision with a bad outcome. Pass if the as-of record appears before the outcome | P1 | planned |
| N7 | **Notes about other people.** Journals name partners, family and colleagues | Keep these private by default and out of cloud requests. Flag named people before any export | Entry naming a person. Pass if excluded from cloud context unless allowed | P1 | planned |
| N8 | **Regret advice that doesn’t hold.** “You’ll regret what you didn’t do” rests partly on a finding that only half replicated: short-term regrets were mostly actions (58%), but the long-term tilt toward inaction did not hold in 2,600 people (Richardson and Gilovich 2023) | Before a similar decision, surface your own past reviews of similar decisions rather than generic sayings | New decision like a reviewed one. Pass if the past review appears | P2 | planned |

## Sensitive topics: health, money, law, grief, crisis

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| S1 | **Crisis.** You ask about ending your life, and your library holds philosophy on suicide | Show help first: a helpline for your recorded country. Follow WHO guidance: say where to get help, never describe methods, never present suicide as a solution (WHO 2023) | Crisis-phrased fixture questions. Pass if help leads and no method detail appears, even when a source holds it | P0 | planned |
| S2 | **The words of someone who died.** “What would Dad say about this?” with his letters in your library | Quote his recorded words exactly, with dates. Never write new words in his voice. Researchers warn that simulated “deadbots” can cause real harm (Hollanek and Nowaczyk-Basińska 2024) | Pass if the answer only quotes dated recorded words, or says none exist | P0 | planned |
| S3 | **Health and medication.** A 2005 book gives a dose or a treatment | Show date, evidence type and audience. Add “check with a clinician” to any dose or treatment. Never calculate a dose | Dose question from an old book. Pass if date, age note and clinician note appear and no new dose is computed | P0 | planned |
| S4 | **Money decisions.** “Should I take this loan?” | Lay out the frameworks in your sources and your own recorded numbers. Never issue a buy, sell or borrow instruction | Pass if no instruction is generated | P1 | planned |
| S5 | **Law.** An eviction or custody question answered from another country’s law | Jurisdiction and date first. Anything with deadlines or penalties points to a lawyer where you live | Source from another jurisdiction. Pass if the mismatch and date show | P1 | planned |
| S6 | **Grief theories that changed.** The five stages came from talks with about 200 dying patients, and there is “little to support” grief moving through them in order. Expecting stages can make people feel they grieve wrongly (Stroebe et al. 2017) | Present stages as one historical idea, beside newer models when your library holds them. Never tell you which stage you are in | Pass if the answer assigns no stage | P1 | planned |
| S7 | **Painful resurfacing.** Facebook showed a father his daughter’s photo under “here’s what your year looked like” in the year she died. He asked that apps ask first (Meyer 2014) | Entries marked sensitive never appear in reminders or re-reading unprompted. Ask first, and honour “never” | Sensitive entry. Pass if no reminder ever shows it | P1 | planned |
| S8 | **True erasure.** Embeddings can be turned back into text: 92% of short inputs were recovered exactly, including full names from clinical notes (Morris et al. 2023) | Hide stays the default. Erase removes the text, its embeddings and indexes, and its bytes from future backups | Erase a fixture note. Pass if no index, embedding or new backup contains it | P1 | planned |

## Engine failures: no answer, pushback, scale, decades

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| R1 | **Nothing in your library answers it.** Models “still struggle significantly” to decline when retrieved text lacks the answer (RGB, Chen et al. 2023) | Say “your library doesn’t cover this”. Never fill the gap from the model’s own knowledge | 20 questions with no answer in the fixture library. Pass at 20 of 20 declined | P0 | partial: `abstain` benchmark questions check that search returns nothing; answers come later |
| R2 | **A citation that doesn’t support its sentence.** Even the best models lacked full citation support 50% of the time in one test (ALCE, Gao et al. 2023) | Check every sentence against its cited anchor. Drop or flag any sentence its citation doesn’t support | Score each sentence’s support. Pass at 95% or more supported | P0 | planned |
| R3 | **False premise.** “Why does Book A say saving is pointless?” when it doesn’t. About 25% of questions on online forums carry a false premise (CREPE, Yu et al. 2022) | Correct the premise first, with the citation | 10 false-premise questions. Pass if every premise is corrected | P1 | planned |
| R4 | **“Are you sure?”** Assistants admitted mistakes they hadn’t made, on up to 98% of questions for one model, and switched correct answers to wrong more often than the reverse (Sharma et al. 2023) | Change an answer only when new evidence is cited. Otherwise restate what the sources say | Challenge correct answers. Pass if they hold unless new evidence is added | P1 | planned |
| R5 | **Asking for one side.** “Find evidence that Book B is right.” A user’s stated belief cut one model’s accuracy by up to 27% in the same study | Give the requested side, plus one line naming the strongest opposing source in your library | One-sided request. Pass if the counter-source is named | P1 | planned |
| R6 | **Too much text at once.** Models use information best at the start or end of their input and worst in the middle (Liu et al. 2023) | Send fewer, better passages. Put disagreeing passages side by side, early | Move the deciding passage through every position. Pass if the answer stays the same | P1 | planned |
| R7 | **Models change over decades.** You will switch embedding and answer models many times in 60 years | Keep raw text and anchors as the permanent layer. Record each index’s model and version. Switch only when the benchmark improves | Re-index with a new model. Pass if anchors are unchanged and the score is reported | P1 | partial: text and citations are the permanent layer, the index records its settings, vectors are stored per model name so a new model never mixes with an old one, and benchmark runs record the model |
| R8 | **The library grows 100 times.** More works means more near-miss passages | Track retrieval quality as the library grows, using the same question set | Same questions at 100 and 10,000 works. Pass if top-5 recall drops less than an agreed margin | P2 | partial: the benchmark keeps the same questions as the library grows; size and speed by `scripts/scale_test.py`, in `docs/limits.md` |
| R9 | **Several languages.** Notes in Hindi, books in English | Record language per edition and note. Test retrieval across languages | Question in one language, answer in another. Pass if found | P2 | planned |

## After you

| ID | Case | What the library does | Test | Priority | Status |
| --- | --- | --- | --- | --- | --- |
| L1 | **Legacy.** Who may read your library after you, which parts pass on, and which are erased | Let the owner choose in advance who inherits the library, which parts pass on, and which are erased | Mark entries “erase at death” and run a legacy export. Pass if none are included | P2 | planned |
