# CME readiness: MCS Simulation Lab

_Status as of 13 December 2026._

## Bottom line

Software cannot be "CME accredited" on its own. AMA PRA Category 1 Credit™, ANCC contact hours, AAPA credit, IPCE credit and MOC points are awarded by an **accredited provider** (an ACCME-accredited or jointly accredited organisation, such as a hospital or medical school CME office, or a state medical society) that plans the activity with you and approves it.

The lab now contains everything such a provider needs to approve and run all **42 cases** (every case except the sandbox) as online simulation activities: objectives, gaps, disclosures, pre/post tests, evaluation, time tracking, credit claim, certificates and the reports providers file. Until a provider signs off, learners get a **certificate of participation**. When the provider enters its statements on the coordinator page (`/cme/admin`) and switches the activity on, the credit types open automatically.

## What the platform now provides

| Requirement | Source | Where in the lab |
|---|---|---|
| Learning objectives, practice gap and need, competencies | ACCME Criteria 2-4; ABMS/ACGME competencies; IPEC for team cases | Every activity page (`/cme/<activity>`) |
| Disclosure **before** the learner starts: names, ineligible companies, nature of each relationship, "all mitigated", or "nothing to disclose" | Standards for Integrity and Independence, Standard 3 | Activity page, CME hub; learner must tick "I have read" |
| Owners/employees of ineligible companies cannot control content; unmitigated or stale (>12 months) disclosures block credit | Standard 3 | Coordinator → Planners & disclosures; credit stays off |
| No commercial support, no advertising, generic device names, trade-name audit | Standards 1, 4, 5 | Statement on every activity; Coordinator → Content review lists trade names per case |
| Content validity review with reviewer and date; re-review due every 3 years; references per case | Standard 1; enduring-material practice | Coordinator → Content review (Approve per case); 16 guideline/trial references |
| Measure change in learners | ACCME Criterion 11 | 48-item test bank; same 3-5 items before and after the case; simulated-case score from the debrief |
| Feedback to learners and a participation threshold | ACCME CME for MOC Program Guide | Answer key with explanations after the post-test; retake until the MOC threshold (default 70%) |
| Evaluation including a commercial-bias question, commitment to change, barriers | ACCME bias monitoring; Moore levels 3-4 | Evaluation step |
| Practice-change follow-up | Moore level 5 (supports Commendation criteria) | 30-day follow-up on the learner transcript |
| Time on task; claim only what was spent, in quarter hours, with attestation | AMA PRA rules ("commensurate with participation") | Claim step: capped by measured time and the designated maximum |
| Certificates with a verification ID and URL | Provider record keeping (≥6 years) | `/cme/certificate/<id>`; print or save as PDF |
| MOC reporting: name, board ID, month/day of birth (no year), consent before the activity | CME for MOC Program Guide (2026): ABIM, ABA, ABP, ABS, ABTS, ABPath, ABOS, ABOHNS, ABPM, ABPMR | Learner profile; Coordinator → PARS (MOC) CSV |
| Completion and outcome reports | Provider annual reporting (PARS) | Completions CSV; outcomes (pre/post, case score, evaluation, bias reports, commitments, follow-up) |
| Credit type by profession | AMA (physicians), AAPA (PAs), ANCC (RN/NP), IPCE (whole team) | Learner sees only the types the provider offers for their profession |

## What you need to do

1. **Find an accredited provider partner.** Ask your hospital or health system CME office first; if it is jointly accredited it can also award ANCC and IPCE credit. You would be the non-accredited joint provider; the provider keeps final control of content and credit.
2. **Form a planning committee.** At least one physician planner, plus a nurse or APP planner if you want nursing or IPCE credit (interprofessional credit needs planners from the professions it is for). Enter everyone, yourself included, under Planners & disclosures with their 24-month financial relationships.
3. **Hand over the needs assessment.** The gap statements on each activity are proposals drawn from guidelines and trials. The provider will want supporting evidence (literature, local quality data or learner surveys).
4. **Validate the content.** A clinician without relevant conflicts should review each case, its test items and references, and press Approve in Content review. I wrote the 48 test items and gap statements from the cited guidelines and trials; they need this clinical check before credit.
5. **The provider enters** the accreditation and credit statements (write `{credits}` where the per-activity maximum goes), release and expiration dates, MOC boards and the PARS activity ID, and then ticks "approved for credit".
6. **Host it properly before real learners use it.** Run it on a server with HTTPS (not only your PC), set `CME_ADMIN_TOKEN` so only coordinators can open the coordinator page, and back up the `sessions` volume (records must be kept at least 6 years). Learners are currently identified by a key stored in their browser; a provider may ask for proper sign-in or LMS integration.
7. **Generic device names (decided 2026-12-13).** All learner-facing text now uses generic names: percutaneous / surgical / right-sided microaxial pump, durable LVAD, LA-FA VAD. The content audit (Coordinator → Content review) flags any trade name that comes back in a case title, objective, gap or test item, and a test fails if one does. Learners can still say the brand name aloud to the AI teammates.

## Other certifications

- **MOC (ABIM, ABA, ABP, ABS, ABTS and others):** built in. The provider registers the activity for MOC in ACCME PARS and uploads the PARS CSV.
- **Nursing (ANCC contact hours) and NP pharmacology hours:** through a jointly accredited or ANCC-accredited provider, with a nurse planner. The provider decides whether any content counts as pharmacotherapeutic.
- **Physician associates:** NCCPA accepts AMA PRA Category 1 Credit from ACCME-accredited providers; AAPA Category 1 can also be added through AAPA's expedited review of an AMA-designated activity.
- **Perfusionists and respiratory therapists:** their credits (perfusion CEUs, AARC CRCE) need separate applications; the lab issues participation certificates for them now.
- **SSH (Society for Simulation in Healthcare) accreditation:** SSH accredits simulation programmes, not software. A sim centre or programme that uses the lab could apply; the lab supplies objectives, structured debriefing, evaluation data and contact hours it would need. Debriefing and design reference the INACSL Healthcare Simulation Standards of Best Practice.
- **ABA MOCA simulation courses** are in-person courses at ASA-endorsed centres; they are not a fit for a browser lab at present.

## Sources

- AMA-ACCME alignment and simplification FAQ (enduring material, participation, credit calculation): https://www.siumed.edu/sites/default/files/2025-06/ama-accme-alignment-simplification-faqs.pdf
- ACCME Standard 3, Identify, Mitigate and Disclose Relevant Financial Relationships: https://accme.org/rule/identify-mitigate-and-disclose-relevant-financial-relationships/
- ACCME CME for MOC Program Guide (version 4.2, 31 August 2026): https://accme.org/wp-content/uploads/2026/07/840_20260831_cme_for_moc_program_guide.pdf
- ACCME accreditation requirements: https://accme.org/resource/accme-accreditation-requirements
- Joint Accreditation for interprofessional continuing education: https://accme.org/joint-accreditation
- ANCC NCPD accreditation: https://www.nursingworld.org/organizational-programs/accreditation/ncpd/
- AAPA CME accreditation: https://www.aapa.org/education/aapa-cme-accreditation/
- SSH accreditation standards (2021): https://www.ssih.org/sites/default/files/2025-03/2021%20SSH%20Accreditation%20Standards.pdf
