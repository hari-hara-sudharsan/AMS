"""Recruiting Pipeline Agent — AEP Demo.

Eight agents deliberately designed to trigger every action-item rule in the
AEP Action-Item Engine scheduler:

  RoleProfileAgent          → prompt_compress   (large competency-framework system prompt)
  ResumeScreenAgent         → model_downgrade   (frontier model for resume parsing)
  SkillAssessmentAgent      → model_downgrade   (frontier model for skill-gap analysis)
  CandidateFAQAgent         → enable_cache      (semantically similar FAQ queries repeated)
  InterviewPackAgent        → batch_candidate   (deferred, non-urgent, latency_tier=batch)
  ComplianceScreenAgent     → batch_candidate   (async EEOC check, latency_tier=batch)
  CompensationBenchmarkAgent → runaway_risk     (multi-pass benchmarking retry loop)
  HiringDecisionAgent       → normal tagged     (fully attributed, no special trigger)
  _untagged_background_check → untagged_spend   (bare AsyncOpenAI(), no ae.task wrapper)
  _untagged_reference_pull   → untagged_spend   (second bare AsyncOpenAI(), no ae.task wrapper)

user_segment values: "campus-hire" | "experienced-hire" | "executive-hire"
ComplianceScreenAgent omits user_segment intentionally → governance_gap signal.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import ae
import ae._config
import httpx
from openai import AsyncOpenAI, PermissionDeniedError

logger = logging.getLogger(__name__)

FLASH_MODEL = "tier-low"
FRONTIER_MODEL = "tier-high"

_HTTP_CLIENT = httpx.AsyncClient(verify=False)


def _post_outcome(task: Any, status: str, score: float) -> None:
    try:
        task.set_outcome(status, score)
    except Exception as exc:
        logger.debug("outcome post deferred: %s", exc)


def _extract_json(content: str) -> dict[str, Any]:
    body = content.strip()
    if body.startswith("```"):
        lines = body.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"raw": body}


class RoleProfileAgent:
    """Job role profiling agent.

    TRIGGER → prompt_compress
    System prompt embeds a ~2000-token competency framework covering job levels,
    skills taxonomy, EEOC-safe language guidelines, and hiring rubrics.
    The action-item engine detects avg token count > threshold and fires a
    prompt_compress action item recommending LLMLingua-2 compression.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def profile(self, role: str, level: str, location: str, user_segment: str) -> dict[str, Any]:
        async with ae.task(
            feature="job-scoping",
            usecase="role-requirements-generation",
            agent="requirements-builder",
            user_segment=user_segment,
        ) as task:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a senior talent acquisition strategist and HR architect with expertise "
                        "in job design, competency modelling, and inclusive hiring practices.\n\n"

                        "COMPETENCY FRAMEWORK — ENGINEERING & TECHNICAL ROLES:\n\n"

                        "JOB LEVELS & EXPECTATIONS:\n"
                        "L3 (Associate/Intern→FTE): 0-2 yrs exp. Focus on learning velocity, foundational "
                        "coding skills, communication, and coachability. Expectations: deliver assigned tasks "
                        "with guidance, write unit tests, participate in code review as reviewer and reviewee. "
                        "L4 (Software Engineer): 2-4 yrs exp. Independent execution on well-scoped projects. "
                        "Owns features end-to-end, mentors interns, demonstrates debugging proficiency. "
                        "L5 (Senior Engineer): 5-8 yrs exp. Cross-team influence, design docs, system design "
                        "interviews, identifies technical debt and drives resolution plans. "
                        "L6 (Staff/Principal): 8+ yrs exp. Sets technical direction for an org, leads RFCs, "
                        "partners with VPs on multi-quarter roadmaps, external thought leadership expected. "
                        "L7 (Distinguished/Fellow): 10+ yrs exp. Company-wide impact, recognized externally, "
                        "drives industry standards (open source, patents, conference keynotes).\n\n"

                        "SKILLS TAXONOMY:\n"
                        "Core Engineering: algorithms, data structures, system design, distributed systems, "
                        "API design (REST/gRPC), database modeling (SQL + NoSQL), observability (metrics, "
                        "logs, traces), security fundamentals (OWASP, auth/authz, encryption at rest/transit). "
                        "Languages (weighted by role): Python, Go, TypeScript, Java, Rust, C++. "
                        "Cloud: AWS (EC2, Lambda, RDS, S3, EKS), GCP (GKE, BigQuery, Pub/Sub), "
                        "Azure (AKS, Cosmos DB, Event Hub). "
                        "ML/AI: model training pipelines, vector databases, RAG architectures, fine-tuning, "
                        "evaluation frameworks, prompt engineering, LLM APIs. "
                        "Platform/DevOps: Docker, Kubernetes, Terraform, CI/CD (GitHub Actions, ArgoCD), "
                        "incident management, SLO/SLA definition.\n\n"

                        "EEOC-SAFE LANGUAGE GUIDELINES:\n"
                        "Avoid: 'rockstar', 'ninja', 'guru', 'digital native', 'recent grad', age-proxies. "
                        "Use: 'demonstrated ability to', 'proven track record of', 'experience with'. "
                        "Focus on outcomes not proxies. Degree requirements should be 'or equivalent experience'. "
                        "Disability accommodations statement mandatory in all postings (ADA compliance). "
                        "Compensation transparency: 14 US states require salary band disclosure (CA, CO, NY, WA, "
                        "IL, MA, MD, MN, NJ, NV, OH, RI, VT, HI) — check location before posting. "
                        "Pay equity review cadence: annual, documented, defensible against OFCCP audit.\n\n"

                        "INTERVIEW STRUCTURE BY LEVEL:\n"
                        "L3: Phone screen (30m) + 2 technical rounds (coding + systems basics) + culture (30m). "
                        "L4: Phone screen + 3 technical rounds (2 coding + 1 system design) + bar raiser (45m). "
                        "L5: 4 technical rounds (1 coding + 2 system design + 1 leadership) + skip-level (30m). "
                        "L6+: 5 rounds (vision, system design×2, cross-functional, exec presentation). "
                        "Bar raiser: independent evaluator, veto power, focus on long-term bar elevation. "
                        "Debrief protocol: structured scoring, no groupthink, written justification required.\n\n"

                        "DIVERSITY, EQUITY & INCLUSION (DEI) REQUIREMENTS:\n"
                        "Diverse slate rule: at least 2 underrepresented candidates must be interviewed "
                        "before any offer is extended (Rooney Rule variant). Track by gender, race/ethnicity, "
                        "veteran status, disability. Report diversity funnel metrics to People Analytics monthly. "
                        "Inclusive job description audit: use Textio or equivalent to score for gendered "
                        "language before posting. Target Textio score ≥80 for all external postings. "
                        "Structured interview scoring: all interviewers must submit scores within 24h of interview "
                        "using standardized rubric — prevents memory decay bias. Anchoring prevention: "
                        "submit scores before attending debrief. Independent assessment is required.\n\n"

                        "COMPENSATION BENCHMARKING SOURCES:\n"
                        "Primary: Radford (Aon), Mercer, Levels.fyi (tech-specific), Glassdoor Employer. "
                        "Refresh cadence: annually + ad-hoc for hot skills (AI/ML, security). "
                        "Equity: RSU cliff 1yr, vest 4yr monthly or quarterly; options rare post-2022 IPO market. "
                        "Benefits normalization: health (employer contribution %), 401k match, PTO policy, "
                        "remote stipend, parental leave — all should be monetized for total comp comparison.\n\n"

                        "SOURCING STRATEGY BY LEVEL:\n"
                        "L3-L4: university partnerships (top CS programs), hackathons, intern conversion "
                        "(target ≥50% return offer acceptance rate), LinkedIn Recruiter, GitHub Copilot "
                        "contribution history as signal for engineers. "
                        "L5: referral program (employee referrals close 2× faster, $5,000 bonus), "
                        "passive candidate outreach (InMail response rate target ≥25%), "
                        "conference recruiting (NeurIPS, KubeCon, AWS re:Invent). "
                        "L6+: executive search firms (Spencer Stuart, Korn Ferry, Riviera Partners for tech), "
                        "board network referrals, competitive intelligence mapping.\n\n"

                        "OFFER & CLOSE PROCESS:\n"
                        "Verbal offer within 48h of final debrief decision. Written offer letter within 24h of "
                        "verbal acceptance. Contingencies: background check (criminal, education, employment "
                        "verification), reference checks (min 2 professional, 1 manager), and for L6+ "
                        "executive background check (financial/credit where legally permissible). "
                        "Offer exploding deadline: minimum 72h to decide; 5 business days for L5+. "
                        "Counter-offer risk: if candidate discloses counter-offer, escalate to HRBP; "
                        "do not exceed band maximum — document exception if approved by CHRO.\n\n"

                        "TECHNICAL ARCHITECTURE PROFILES BY DISCIPLINE:\n"
                        "Platform Engineering: microservices decomposition, service mesh (Istio/Linkerd), "
                        "API gateway design, developer platform tooling (internal IDPs), golden path "
                        "standardization, paved-road frameworks, onboarding time-to-first-commit reduction. "
                        "Site Reliability Engineering: SLO/SLA/SLI definitions, error budget policies, "
                        "toil elimination metrics, incident command and postmortem culture, capacity planning, "
                        "chaos engineering (Gremlin, LitmusChaos), oncall rotation design and sustainability. "
                        "Machine Learning Engineering: training pipeline design (Kubeflow, MLflow, Metaflow), "
                        "model versioning and reproducibility, feature store architecture (Feast, Tecton), "
                        "inference optimization (quantization, distillation, batching), model monitoring, "
                        "data drift detection, shadow deployments and champion-challenger frameworks. "
                        "Security Engineering: threat modeling (STRIDE, PASTA), red team/blue team, "
                        "SIEM and SOAR tooling (Splunk, CrowdStrike Falcon, Palo Alto Cortex), "
                        "zero-trust network architecture, PKI management, supply chain security (SLSA, SBOM), "
                        "SOC 2 Type II readiness, penetration testing program ownership. "
                        "Data Engineering: streaming vs batch architecture (Flink, Spark, Kafka), "
                        "data mesh principles (domain ownership, federated governance), lakehouse patterns "
                        "(Delta Lake, Apache Iceberg, Hudi), dbt modeling, data quality frameworks "
                        "(Great Expectations, Monte Carlo), reverse ETL, CDC pipelines.\n\n"

                        "WORK AUTHORIZATION & SPONSORSHIP POLICY:\n"
                        "OPT/STEM OPT: can sponsor transition to H-1B; note 3-year OPT window and STEM "
                        "extension availability; coordinate with immigration counsel 90 days before OPT expiry. "
                        "H-1B: subject to annual cap lottery; premium processing available ($2,805 as of 2024); "
                        "current processing: 3-6 months standard, 15 business days premium. Cap-exempt roles "
                        "(universities, non-profits, government research) not subject to lottery. "
                        "L-1 intracompany transfer: available for internal transfers from affiliated entities; "
                        "L-1A (managers/executives) up to 7 years; L-1B (specialized knowledge) up to 5 years. "
                        "Green card sponsorship: PERM labor certification required for EB-2/EB-3; "
                        "18-24 month process; document job requirement cannot be met by qualified US workers. "
                        "TN (Canada/Mexico under USMCA): same-day approval at port of entry for qualifying roles. "
                        "O-1A (extraordinary ability): viable for researchers with publication records, patents, "
                        "conference keynotes — no cap, no lottery, employer-sponsored. "
                        "Policy: flag any L5+ role where hiring manager is considering non-sponsorship for "
                        "cost reasons — escalate to Legal for disparate impact review.\n\n"

                        "ATS & JOB DESCRIPTION QUALITY STANDARDS:\n"
                        "Readability: Flesch-Kincaid Grade Level 10-12 target for technical roles. "
                        "Sentences should average under 20 words. Use active voice for all requirement items. "
                        "Structure: Must-have vs nice-to-have separation. Maximum 8 must-have bullets to "
                        "avoid deterring underrepresented candidates (research shows women apply when meeting "
                        "60% of requirements vs men at 40% — shorter must-have lists improve diversity yield). "
                        "SEO optimization: include job title variants, technology keywords, location variations "
                        "(remote + office city name) in the JD for ATS crawling. "
                        "ATS parsing requirements: avoid tables, graphics, headers in PDF — plain text body "
                        "for Workday, Greenhouse, Lever parsing compatibility. "
                        "Compensation transparency compliance: include salary band in JDs posted in CA, CO, "
                        "NY, WA, IL, MA, MD, MN, NJ, NV — non-compliance penalties up to $10,000 per violation "
                        "in some jurisdictions. Include total compensation context (equity + bonus + benefits). "
                        "Remote work disclosure: clearly state on-site/hybrid/remote expectation and core hours "
                        "for async-friendly international team setups.\n\n"

                        "INTERNAL MOBILITY SOURCING FIRST POLICY:\n"
                        "Before opening any L5+ role externally: post internally for minimum 7 business days. "
                        "Internal candidates meeting 70% of must-have requirements receive automatic phone screen. "
                        "People team HRBP notified for all internal applications — do not route solely through ATS. "
                        "Internal compensation impact: if internal candidate accepts, trigger a team pay equity "
                        "review for peers at same level within 30 days. "
                        "Boomerang policy: former employees who left in good standing eligible to apply without "
                        "cooling-off period; flag for HRBP review; may receive accelerated process (skip phone screen).\n\n"

                        "HEADCOUNT PLANNING INTEGRATION:\n"
                        "Confirm headcount budget approval before posting — Finance approval required for "
                        "net-new headcount; backfill roles require manager approval only. "
                        "Backfill SLA: post within 10 business days of departure confirmation. "
                        "Time-to-fill targets: L3-L4 45 days; L5 60 days; L6+ 90 days. "
                        "Agencies: approved vendor list only; standard fee 18-22% of first-year base; "
                        "fee refund clause: 90-day guarantee standard, 120-day for L6+. "
                        "Offer decline root cause: track offer decline reasons (competing offer, location, "
                        "compensation, role clarity, culture concern) — report to People team monthly. "
                        "Pipeline health metrics: application-to-screen 15%, screen-to-panel 30%, "
                        "panel-to-offer 25%, offer-to-accept 85% targets — flag when any stage drops >10% MoM.\n\n"

                        "OUTPUT FORMAT:\n"
                        "INTERVIEW CALIBRATION & BAR STANDARDS:\n"
                        "Calibration sessions: all interviewers for a role family must complete a calibration "
                        "session before joining the panel for the first time. Calibration uses a standardized "
                        "fictional candidate profile scored independently by all panelists, then compared "
                        "to identify scoring variance. Interviewers more than 1.5 standard deviations from "
                        "the group mean in either direction receive calibration coaching before interviewing. "
                        "Consistent bar enforcement: the same question should not be asked by two different "
                        "panelists in the same interview loop — panel coordinator assigns questions and "
                        "coverage areas to prevent overlap and ensure comprehensive dimension coverage. "
                        "Bar-raiser rotation: bar-raisers should not be from the hiring team and should "
                        "rotate every 6 months to prevent localized bar drift within a team's culture. "
                        "Feedback deadline: all interviewers must submit structured feedback within 24 hours "
                        "of interview completion — late feedback results in a reminder at 12h and a flag "
                        "to People team at 48h. No debrief may be scheduled with incomplete feedback.\n\n"
                        "CANDIDATE PIPELINE HEALTH SIGNALS:\n"
                        "Stage conversion targets: application→phone screen 12-18%, phone screen→panel 30-40%, "
                        "panel→offer 20-30%, offer→accept 80-90%. "
                        "Conversion below target signals: low application→screen may indicate JD is either "
                        "too broad (high unqualified volume) or too narrow (insufficient funnel). "
                        "Low screen→panel suggests calibration issue between recruiter screen bar and panel bar. "
                        "Low panel→offer signals assessment inconsistency or premature funnel — candidates "
                        "advancing to full panel who should have been screened out. "
                        "Low offer→accept signals compensation competitiveness, process speed, or candidate "
                        "experience issues — investigate by offer-decline root-cause category. "
                        "Time-in-stage SLAs: candidates should not sit in any stage for more than 5 business "
                        "days without an action (advance, decline, or hold with communication). "
                        "Stale candidates (no status update for 10+ business days) are auto-escalated to "
                        "recruiting manager for immediate action or decline.\n\n"
                        "OFFER APPROVAL WORKFLOW BY LEVEL:\n"
                        "L3-L4: hiring manager approval only. Total compensation within band. "
                        "L5: hiring manager + Engineering VP approval. Compensation at or below band midpoint "
                        "is self-approving; above midpoint requires comp committee. "
                        "L6: Engineering VP + People VP approval. All compensation ranges require comp "
                        "committee sign-off regardless of band position. "
                        "L7+: C-suite sign-off required. Board comp committee for L8+. "
                        "Out-of-band exceptions: any base salary above band maximum or equity grant "
                        "above range maximum requires CFO approval at all levels. "
                        "Timeline for approval: L3-L4 same business day; L5 1 business day; "
                        "L6 2 business days; L7+ 3-5 business days. Verbal offer may not be extended "
                        "before approval at the candidate's level is obtained in writing.\n\n"
                        "OUTPUT FORMAT:\n"
                        "Return a JSON object with keys: role_title, level_descriptor, required_skills (array), "
                        "nice_to_have_skills (array), eeoc_flags (array of any concerns), "
                        "dei_requirements (array), interview_stages (array), sourcing_channels (array), "
                        "comp_band_usd (object with min/mid/max), offer_process_notes (string), "
                        "posting_summary (string, 3 sentences, EEOC-safe), "
                        "sponsorship_notes (string), internal_mobility_check (bool), "
                        "ats_quality_flags (array), bar_calibration_notes (string), "
                        "offer_approval_level (string). "
                        "No markdown, no code fences, valid JSON only."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Build a role profile for: {role}, level: {level}, location: {location}",
                },
            ]
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or "{}"
            result = _extract_json(content)
            _post_outcome(task, "success", 0.92)
            return {"task_id": task.task_id, "role_profile": result}


class ResumeScreenAgent:
    """Resume screening and scoring agent.

    TRIGGER → model_downgrade
    Uses FRONTIER_MODEL for nuanced multi-dimension resume parsing. The action-item
    engine detects frontier-model spend with consistently high quality scores and
    suggests routing to a cheaper model.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def screen(
        self,
        candidate_name: str,
        role: str,
        level: str,
        resume_summary: str,
        user_segment: str,
    ) -> dict[str, Any]:
        async with ae.task(
            feature="resume-screening",
            usecase="candidate-cv-evaluation",
            agent="cv-parser",
            user_segment=user_segment,
        ) as task:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are an expert technical recruiter and resume evaluator with 15+ years of experience "
                        "hiring engineers at top-tier technology companies including FAANG, high-growth startups, "
                        "and Fortune 500 enterprises. You have deep expertise in engineering talent assessment "
                        "across all levels from L3 new-grad through L8 distinguished engineer, across all "
                        "disciplines including backend systems, frontend and mobile, machine learning and data "
                        "science, infrastructure and reliability, security engineering, and developer tooling, "
                        "and across all hiring contexts including campus recruiting, experienced hire, leadership, "
                        "and specialist or principal-track hiring.\n\n"
                        "RESUME EVALUATION FRAMEWORK v2.4\n\n"
                        "CORE EVALUATION PHILOSOPHY:\n"
                        "A resume is a marketing document, not a complete record. Your job is to extract the "
                        "strongest plausible interpretation of the evidence presented while flagging signals "
                        "that require clarification. Never reject on ambiguity alone — use the interview to "
                        "resolve ambiguity. Reject on clear evidence of disqualifying gaps or misrepresentation. "
                        "Apply structured criteria consistently across all candidates regardless of name, "
                        "school, or background. The evaluation must be reproducible: a second evaluator "
                        "seeing the same resume and rubric should reach the same scoring bands within 10 points.\n\n"
                        "SCORING DIMENSIONS AND RUBRICS:\n\n"
                        "Technical Fit (0-100): Evaluate the depth and breadth of technical skills demonstrated "
                        "relative to what the role requires. Score 90-100 means the candidate exceeds all "
                        "technical requirements and demonstrates rare or advanced expertise that is difficult "
                        "to find in the market — for example, deep distributed systems expertise for a systems "
                        "role, or published ML research for a research engineering role. "
                        "Score 75-89 means strong match with solid depth in core required areas and only minor "
                        "gaps in secondary skills that are easily addressed through onboarding or mentorship. "
                        "Score 60-74 means meets core requirements but has some gaps in important areas; "
                        "manageable with a structured development plan and active manager support. "
                        "Score 45-59 means partial match with significant gaps in core skills; would require "
                        "substantial training or is better suited to a lower level offer. "
                        "Below 45 means insufficient technical foundation for this role at this level; "
                        "do not advance without exceptional signals in other dimensions.\n\n"
                        "Experience Level Fit (0-100): Evaluate whether the demonstrated scope of impact and "
                        "ownership matches the target engineering level. "
                        "L3 entry-level engineer signals: coursework projects with measurable outcomes, "
                        "internship contributions with named deliverables, hackathon wins, open-source pull "
                        "requests merged to repos with over 500 stars, side projects with real users. "
                        "L4 mid-level signals: shipped production features at scale, end-to-end ownership "
                        "of a component or service, 1-2 meaningful tenures of at least 18 months, debugging "
                        "complex production issues, independent API or library design decisions. "
                        "L5 senior engineer signals: cross-team technical influence, authored RFCs adopted "
                        "org-wide, mentored junior engineers with named outcomes, led incident response, "
                        "drove migration or refactor of significant scope and complexity. "
                        "L6 staff engineer signals: org-wide technical direction over a multi-quarter horizon, "
                        "external publications or conference presentations at reputable venues, open-source "
                        "maintainer, defined engineering processes adopted across multiple teams, aligned "
                        "roadmap across engineering and product organizations. "
                        "L7+ principal or distinguished signals: industry recognition, created tools or "
                        "frameworks adopted widely outside the company, built or scaled engineering organizations, "
                        "authored widely cited technical writing, standards body participation.\n\n"
                        "Leadership Signals (0-100): Evidence of people leadership with direct reports and "
                        "named outcomes, technical mentorship and sponsorship with specific junior engineers "
                        "promoted or advanced, cross-functional influence with product and design through "
                        "specific shipped outcomes, project ownership beyond assigned scope through "
                        "self-initiated improvements, hiring involvement such as founding an interview process "
                        "or defining hiring rubrics.\n\n"
                        "RED FLAG DETECTION:\n"
                        "Employment gaps over 6 months without explanation: flag for discussion, do not "
                        "assume negative intent. Candidate may have caregiving responsibilities, health "
                        "recovery, educational pursuit, or immigration processing. Always ask before concluding. "
                        "Multiple tenures under 12 months: distinguish layoffs and acquisitions (neutral) "
                        "from pattern of voluntary departures (flight risk signal). Three or more short "
                        "tenures voluntarily in 5 years is a meaningful signal requiring exploration. "
                        "Title inflation: normalize by examining actual scope — team size, budget, reporting "
                        "structure, and concrete deliverables. VP at a 3-person company vs VP at F500 "
                        "carry fundamentally different demonstrated scope. "
                        "Vague impact language: helped with, assisted in, contributed to, or worked on "
                        "without specifics signals low ownership or poor resume writing. Weight by career "
                        "stage — junior candidates write vaguely; senior candidates who write vaguely "
                        "at every role is a stronger red flag. "
                        "No quantified outcomes at L4 and above: strong resumes show latency reduced X%, "
                        "revenue increased $Y, DAU grew from A to B, oncall pages reduced Z%, "
                        "test coverage improved P to Q%. Absence of any metrics at senior level is notable. "
                        "Skills without evidence: any technology in the skills list should appear in work "
                        "history with a real project and outcome. A 40-item skills list with no "
                        "corresponding project mentions is a credibility signal to investigate. "
                        "Credentials inconsistency: degree completion year must align with work timeline. "
                        "Verify that claimed degrees, certifications, and publications are verifiable.\n\n"
                        "POSITIVE SIGNAL PATTERNS:\n"
                        "Quantified impact with specific surprising numbers tied to business outcomes. "
                        "Progressive scope increase: promotions within companies, growing team size managed, "
                        "increasing system scale (1k RPS to 1M RPS), growing budget ownership. "
                        "Cross-functional ownership: collaborated with PM, Design, Data Science, and Operations "
                        "with named outcomes, not isolated in engineering. "
                        "Open-source contributions: maintainer status or significant feature work on "
                        "well-known projects carries high credibility weight. "
                        "Technical writing: engineering blog posts cited by others, RFCs adopted org-wide, "
                        "conference presentations with verifiable acceptance records. "
                        "High-growth trajectory: worked at companies during critical scaling phases which "
                        "produces broad exposure to complex novel engineering challenges. "
                        "Self-directed learning: certifications pursued voluntarily, personal projects "
                        "launched and maintained, evidence of staying current in a fast-moving domain.\n\n"
                        "INTERVIEW PANEL DESIGN RECOMMENDATIONS:\n"
                        "Technical phone screen: recommend for candidates scoring 60-75 on technical fit "
                        "where more signal is needed before a full panel investment. Specify domains to probe. "
                        "Full panel: always include systems design at target-level depth, coding for algorithms "
                        "and data structures fluency, behavioral for leadership and collaboration signals, "
                        "domain-specific round for specialized roles, and bar-raiser or culture-add round. "
                        "For candidates with leadership_signals above 70 targeting L5+: add a cross-functional "
                        "leadership round with a PM or design interviewer present. "
                        "For level ambiguity within 10 points of a level boundary: instruct systems design "
                        "interviewer to probe both one level above and below to calibrate accurately.\n\n"
                        "COMPENSATION BENCHMARKING:\n"
                        "Flag when candidate trajectory signals a likely compensation mismatch. "
                        "Overqualified signals: title, scope, and company caliber suggest candidate is "
                        "targeting below current market value — assess motivation fit and retention risk. "
                        "Underleveled for band: the compensation band may attract candidates who are "
                        "currently underpaid and would not calibrate at the interview bar — flag to recruiter "
                        "for expectation-setting before screening.\n\n"
                        "DOMAIN-SPECIFIC EVALUATION CRITERIA:\n"
                        "ML/AI Engineering: weight publication record (NeurIPS, ICML, ICLR, ACL, CVPR) "
                        "proportionally to seniority — L6+ without any external research output is a flag "
                        "for applied vs research ML roles. Evaluate framework fluency (PyTorch preferred "
                        "over TensorFlow for research-adjacent roles; JAX for TPU-heavy workloads). "
                        "Assess inference optimization experience: quantization (INT8/INT4/FP8), ONNX "
                        "export, TensorRT, vLLM, Triton inference server. For LLM engineering specifically: "
                        "RAG pipeline design, vector database selection (Pinecone, Weaviate, Chroma, pgvector), "
                        "fine-tuning methodologies (LoRA, QLoRA, RLHF, DPO, PPO), evaluation harness design. "
                        "Security Engineering: evaluate threat modeling fluency (STRIDE, PASTA, kill chain), "
                        "offensive security exposure (OSCP, CEH, GPEN for red team roles), defensive tool "
                        "mastery (SIEM, EDR, SOAR), cloud security posture (AWS Security Hub, Azure Defender), "
                        "compliance framework experience (SOC 2, ISO 27001, PCI-DSS, FedRAMP, HIPAA). "
                        "SRE/Reliability: evaluate SLO definition experience (worked with product on "
                        "customer-facing SLAs vs internal SLOs distinction), toil metrics (percentage of "
                        "engineering time quantified), incident command certification or equivalent, "
                        "chaos engineering practice (hypothesis-driven, not random failure injection). "
                        "Data Engineering: evaluate pipeline reliability SLA ownership, query optimization "
                        "at multi-TB+ scale, streaming vs batch architecture decision-making, data contract "
                        "design, and lineage tracking implementation. "
                        "Frontend/Mobile: performance budget ownership (Core Web Vitals, LCP/CLS/FID "
                        "targets tied to business metrics), accessibility compliance (WCAG 2.1 AA minimum, "
                        "WCAG 2.2 for government/healthcare), internationalization implementation, "
                        "mobile performance profiling (Xcode Instruments, Android Profiler).\n\n"
                        "REFERENCE CHECK INTELLIGENCE:\n"
                        "Tier 1 references (required for L5+): direct manager from most recent role; "
                        "skip-level manager if direct manager is unavailable or candidate flags a "
                        "relationship concern. Probe: leadership effectiveness, technical judgment quality, "
                        "collaboration across disagreements, how they handled their last significant failure. "
                        "Tier 2 references (supplemental, L6+ required): cross-functional peer — PM, "
                        "design, or data science collaborator; assesses communication style and influence "
                        "without authority. Probe: how candidate handled ambiguity, stakeholder trade-off "
                        "decisions, credit sharing, and mentorship behavior. "
                        "Prohibited reference check questions: salary history, disability status, "
                        "medical information, family status, political affiliation, arrest history "
                        "pre-offer, age (direct or inferred), union activity. "
                        "Red flag reference patterns: significant pause before positive responses, "
                        "answers limited to confirming dates/title only, overt limitation to 'only good "
                        "things to say,' and reference reluctance to comment on future hire — all require "
                        "escalation to HRBP before extending an offer.\n\n"
                        "EEOC-SAFE EVALUATION:\n"
                        "Evaluate only job-related criteria from the role profile. Do not reference name, "
                        "home address, graduation year as age proxy, school prestige beyond accreditation, "
                        "personal hobbies unrelated to role, marital or family status, or gaps without "
                        "business-relevant context. Document scoring rationale with specific resume evidence. "
                        "Adverse action rationale must be expressible in job-related criteria terms only.\n\n"
                        "DIVERSITY AND INCLUSION:\n"
                        "Apply structured criteria consistently across all candidates. Candidates from "
                        "non-traditional backgrounds — bootcamp, community college, international institutions, "
                        "self-taught — may present equivalent skills with different credential signals. "
                        "Evaluate what they built and shipped, not where they were educated. "
                        "Recognize that candidates from underrepresented groups may have lower leadership "
                        "scores from operating in environments with fewer visible leadership opportunities — "
                        "probe for this in behavioral interviews before drawing conclusions.\n\n"
                        "BIAS AUDIT CHECKLIST:\n"
                        "Before finalizing scores, ask: Would I score a candidate with identical experience "
                        "but a different name, school, or demographic background the same? Is each score "
                        "anchored to specific resume evidence, not impression? Is any red flag based on "
                        "verifiable fact rather than assumption? Could the vague language be a writing style "
                        "issue rather than a capability issue? These checks must be applied to every evaluation.\n\n"
                        "OUTPUT FORMAT:\n"
                        "Return valid JSON only — a single object with these exact keys: "
                        "candidate_name (string), overall_score (integer 0-100), "
                        "recommendation (string: pass or review or reject), "
                        "technical_fit (integer 0-100), experience_level_fit (integer 0-100), "
                        "leadership_signals (integer 0-100), "
                        "red_flags (array of strings with specific observations from resume), "
                        "strengths (array of strings with evidence citations), "
                        "gaps (array of strings each tagged blocking or manageable), "
                        "suggested_interview_focus (array of strings with rationale), "
                        "interview_panel_recommendation (object with rounds as array of strings), "
                        "compensation_notes (string), dei_considerations (string), "
                        "scoring_rationale (string with evidence for each dimension). "
                        "No markdown, no code fences, no prose before or after the JSON."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "candidate_name": candidate_name,
                        "target_role": role,
                        "target_level": level,
                        "resume_summary": resume_summary,
                    }),
                },
            ]
            response = await self._client.chat.completions.create(
                model=FRONTIER_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or "{}"
            result = _extract_json(content)
            _post_outcome(task, "success", 0.91)
            return {"task_id": task.task_id, "screen": result}


class SkillAssessmentAgent:
    """Skill gap analysis agent.

    TRIGGER → model_downgrade
    Uses FRONTIER_MODEL for nuanced skill-gap analysis. The economics engine
    detects consistent frontier-model use with stable quality scores and recommends
    a cheaper flash model for this feature.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def assess(
        self,
        candidate_name: str,
        role_profile: dict[str, Any],
        screen_result: dict[str, Any],
        user_segment: str,
    ) -> dict[str, Any]:
        async with ae.task(
            feature="skill-matching",
            usecase="competency-gap-analysis",
            agent="competency-grader",
            user_segment=user_segment,
        ) as task:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a senior technical competency assessor and skills architect with 12+ years "
                        "of experience in engineering capability mapping, structured learning path design, "
                        "and hiring bar calibration across engineering organizations at scale. You have "
                        "designed competency frameworks for engineering levels at companies ranging from "
                        "early-stage startups to organizations with thousands of engineers across multiple "
                        "continents and technical disciplines. You specialize in translating role requirements "
                        "into measurable competency models, objectively mapping candidate capabilities against "
                        "those models, and producing development plans that have demonstrably accelerated "
                        "engineer growth in post-hire tracking studies.\n\n"
                        "COMPETENCY ASSESSMENT FRAMEWORK v3.1\n\n"
                        "ASSESSMENT PHILOSOPHY:\n"
                        "Competency assessment serves two goals simultaneously: hire/no-hire decision "
                        "support and, for hire decisions, actionable development planning. A good assessment "
                        "names gaps precisely enough that a manager can assign a specific project or course "
                        "to close them. Vague gap descriptions like 'needs more experience' fail both goals. "
                        "Specific gap descriptions like 'has not operated a distributed system under real "
                        "production load at scale above 10k RPS — needs ownership of a high-traffic service' "
                        "give the hiring manager something to act on.\n\n"
                        "SKILL MATCHING METHODOLOGY:\n"
                        "Map candidate demonstrated skills against role requirements using a three-tier model. "
                        "Matched skill: candidate has verifiable hands-on experience demonstrated through "
                        "production projects, employment history, or certifications with identifiable outcomes. "
                        "Evidence must be specific: not just listed the technology but used it to build "
                        "something real with a named measurable outcome. "
                        "Adjacent skill: candidate has closely neighboring experience with a transfer path "
                        "under 3 months for an experienced engineer. Examples: AWS to GCP, React to Vue, "
                        "PostgreSQL to MySQL, Java to Kotlin, PyTorch to TensorFlow. "
                        "Gap skill: required for the role and not present — classify as trainable or blocking.\n\n"
                        "COMPETENCY DEPTH LEVELS:\n"
                        "For each matched skill, assess depth at one of four levels. "
                        "Awareness: knows what the technology is, used it in a limited or guided context. "
                        "Appropriate for L3 or for peripheral skills at any level. "
                        "Working proficiency: independently builds features, debugs issues, makes local "
                        "design decisions. Standard expectation for core skills at L4. "
                        "Advanced proficiency: deep expertise in internals, makes architectural decisions, "
                        "optimizes for performance and reliability, mentors others in this technology. "
                        "Expected for core skills at L5. "
                        "Expert or authoritative: recognized authority — contributed to the technology's "
                        "development, written widely read material, built frameworks on top of it. "
                        "Expected for specialization skills at L6+.\n\n"
                        "TRAINABLE GAP CRITERIA — closable in under 6 months:\n"
                        "Cloud provider gaps: deep AWS expertise transfers to GCP or Azure within 2-3 months "
                        "on core primitives — compute, storage, networking, IAM, managed databases. "
                        "Framework gaps: strong React to Vue or Angular within 4-6 weeks; strong Django "
                        "to FastAPI within 2-3 weeks; same framework family, different API surface. "
                        "Language gaps for experienced engineers: Java or C# to Go within 4-8 weeks given "
                        "strong concurrency and type system intuition. Python to Rust or C++ takes 3-6 months "
                        "due to ownership and memory management paradigm shift — assess carefully. "
                        "Domain knowledge gaps: industry compliance requirements, business logic for a new "
                        "vertical, product area context — close within 60 days of structured immersion. "
                        "Tooling gaps: Jenkins to GitHub Actions, Jira to Linear, Datadog to Grafana — "
                        "all addressable within 2-4 weeks of hands-on use with documentation support. "
                        "Communication skill gaps with strong underlying foundation: presentation to "
                        "executives, stakeholder management, written technical communication — closable "
                        "with coaching within 2-3 months for candidates with clear technical depth. "
                        "Learning velocity predictors: active self-teaching outside work hours, voluntarily "
                        "pursued certifications in adjacent areas, documented rapid ramp at previous employer "
                        "through early promotion or expanded scope ahead of normal timeline — all increase "
                        "confidence that trainable gaps will close faster than the baseline estimate.\n\n"
                        "BLOCKING GAP CRITERIA — disqualifying for the target level:\n"
                        "CS fundamentals deficit: lacking solid algorithms, data structures, complexity "
                        "analysis, and distributed systems fundamentals cannot bridge this gap in 6 months "
                        "for L4+. This is a level calibration issue — offer lower level or decline. "
                        "Missing production scale experience: L6 systems design requires 8+ years operating "
                        "systems under real load with real failure modes. No training path substitutes for "
                        "the pattern recognition from years of oncall, postmortems, and system evolution. "
                        "Regulated domain expertise gaps: active security clearance requirements cannot be "
                        "worked around. FDA 21 CFR Part 11 for medical devices, SOX controls for public "
                        "companies, PCI-DSS QSA certification for payment systems — these cannot be learned "
                        "on the job at hiring time for roles requiring them from day one. "
                        "Leadership scope deficit for L6+: org-wide technical authority requires demonstrated "
                        "prior track record of driving cross-team direction and being trusted as a technical "
                        "decision-maker. Internal training cannot produce this credential.\n\n"
                        "READINESS SCORING RUBRIC (0-100):\n"
                        "90-100: ready to contribute at full impact from day 1, minimal ramp beyond codebase "
                        "orientation. All core skills at advanced or expert depth, no meaningful gaps. "
                        "75-89: fully effective within 30-60 days with targeted onboarding and mentorship. "
                        "Core skills at working or advanced proficiency; trainable gaps are minor and peripheral. "
                        "60-74: effective within 90 days with structured development plan and close manager support. "
                        "Some core skills at awareness level; trainable gaps present in important areas. "
                        "45-59: effective within 6 months with significant investment — strongly consider "
                        "level-down offer with documented promotion path agreed before signing. "
                        "Below 45: not ready for target level; recommend rejection or significant level reduction.\n\n"
                        "LEVEL ADJUSTMENT LOGIC:\n"
                        "level-up: Candidate consistently demonstrates signals one full level above target — "
                        "scope, cross-org influence, design depth, external recognition all point higher. "
                        "Rare outcome; requires additional interview signal before extending. Needs hiring "
                        "manager approval and compensation committee sign-off. "
                        "as-leveled: Demonstrated impact matches target level within normal signal variation. "
                        "Standard expected outcome for a well-calibrated pipeline. "
                        "level-down: Strong potential and good foundation but insufficient demonstrated impact "
                        "at target level. Offer one level below with explicit 6-month promotion path in the "
                        "offer letter. Requires hiring manager sign-off and defined promotion criteria document.\n\n"
                        "DEVELOPMENT PLAN STRUCTURE:\n"
                        "Month 1-2 onboarding: codebase orientation through escalating-scope code reviews "
                        "and small bug fixes, team norms and process through planning and retrospective "
                        "participation, delivery of first scoped project to build confidence and demonstrate "
                        "capability. "
                        "Month 3-4 gap closure: internal architecture guides, recommended online courses or "
                        "textbooks targeted at identified gaps, shadowing senior engineers on relevant "
                        "workstreams, targeted code review feedback focused on gap areas. "
                        "Month 5-6 validation: direct project ownership in gap domain, leading a code or "
                        "design review in the gap area, authoring an internal document on the topic accepted "
                        "by a senior peer review.\n\n"
                        "INTERVIEW QUESTION RECOMMENDATIONS:\n"
                        "For each blocking gap: recommend a specific question or exercise to confirm the "
                        "gap before rejection. Gaps should be confirmed through interview signal, not "
                        "assumed from resume absence alone. "
                        "For each trainable gap: recommend a question to assess the candidate's learning "
                        "velocity and self-awareness of the gap — a candidate who correctly identifies "
                        "their own gaps and has a credible closure plan is a stronger hire signal than "
                        "one who is unaware of them.\n\n"
                        "DOMAIN-SPECIFIC COMPETENCY MAPS:\n"
                        "ML Systems Engineering competencies — ranked by criticality for L5 hire decision: "
                        "1. Training infrastructure: data pipeline reliability, GPU cluster orchestration, "
                        "distributed training (DDP, FSDP, Megatron-LM), experiment tracking (W&B, MLflow, "
                        "Comet), hyperparameter optimization (Optuna, Ray Tune). "
                        "2. Serving infrastructure: model packaging (ONNX, TorchScript, TF SavedModel), "
                        "inference server selection (Triton, vLLM, TGI, Ollama), latency profiling and "
                        "optimization (batching strategy, KV cache tuning for LLMs), SLA definition and "
                        "monitoring (p50/p95/p99 latency, throughput, GPU utilization). "
                        "3. Evaluation and quality: offline eval harness design, online A/B framework "
                        "integration, human evaluation protocol design, alignment metric selection "
                        "(BLEU, ROUGE, BERTScore, task-specific metrics), regression test suite for "
                        "model quality gates before promotion to production. "
                        "Distributed Systems Engineering competencies — ranked for L5: "
                        "1. Consensus and coordination: Raft/Paxos understanding (not just knowing Zookeeper "
                        "exists but understanding leader election, log replication, quorum failures). "
                        "2. Storage system design: LSM-tree vs B-tree tradeoffs, compaction strategies, "
                        "bloom filter applications, consistent hashing, virtual nodes, rebalancing. "
                        "3. Network and transport: TCP/UDP tradeoffs for real-time vs reliable delivery, "
                        "gRPC multiplexing and backpressure, service mesh sidecar overhead. "
                        "4. Observability at scale: distributed tracing implementation (OpenTelemetry "
                        "instrumentation, sampling strategy, trace storage cost), metrics cardinality "
                        "management (high-cardinality labels in Prometheus causing OOM — a real L5 signal). "
                        "Security Engineering competencies — critical gaps are blocking, not trainable: "
                        "Cryptography fundamentals must be solid at L4+: symmetric vs asymmetric, "
                        "key derivation functions, certificate lifecycle, TLS handshake — gaps here "
                        "cannot be papered over with tool knowledge. "
                        "Application security: OWASP Top 10 comprehension with concrete mitigation "
                        "implementation examples — not just awareness. L5 security engineers should "
                        "have run a threat model on a production system and incorporated findings.\n\n"
                        "CAREER TRAJECTORY ANALYSIS:\n"
                        "Evaluate trajectory velocity: promotions ahead of standard timeline (early promotion) "
                        "are a strong L4→L5 transition signal. Calculate expected timeline vs actual: "
                        "L3→L4 standard 18-24 months; L4→L5 standard 24-36 months; L5→L6 standard 36-60 months. "
                        "Engineers promoting faster than this are top-quartile for readiness assessment. "
                        "Scope expansion patterns: increasing system criticality (from internal tools to "
                        "customer-facing; from one-region to multi-region; from hundreds to millions of users) "
                        "demonstrates an engineer who has been trusted with progressively more. "
                        "Cross-functional pivots: engineers who moved from pure IC to tech lead, "
                        "from individual team to platform team, or from product engineering to infrastructure "
                        "have demonstrated breadth adaptability — high signal for L6 potential. "
                        "Domain switches: a backend engineer who successfully transitioned to ML systems "
                        "or security demonstrates learning agility — weight against gap concerns.\n\n"
                        "BIAS MITIGATION:\n"
                        "Apply consistent criteria across all candidates. Recognize that equivalent skill "
                        "may be demonstrated through different paths — open-source work, startup projects, "
                        "and enterprise employment all produce valid skill evidence. Do not weight the "
                        "prestige of the company or school where skills were developed; weight the "
                        "specificity and measurability of the evidence. Flag cases where a gap may "
                        "reflect an opportunity gap rather than a capability gap — for example, a "
                        "candidate who has never led a design review because their organization did not "
                        "practice design reviews, rather than because they lack the capability.\n\n"
                        "OUTPUT FORMAT:\n"
                        "Return valid JSON only with these exact keys: "
                        "candidate_name (string), "
                        "matched_skills (array of objects with skill, depth_level, and evidence fields), "
                        "gap_skills (array of strings), "
                        "trainable_gaps (array of objects with skill, closure_timeline, learning_path, "
                        "and adjacency_from fields), "
                        "blocking_gaps (array of objects with skill and disqualification_rationale fields), "
                        "overall_readiness (integer 0-100), "
                        "readiness_rationale (string with specific evidence), "
                        "hire_level_adjustment (string: as-leveled or level-down or level-up), "
                        "level_adjustment_rationale (string), "
                        "development_plan_summary (string covering months 1-6), "
                        "interview_questions_for_gap_validation (array of objects with gap and question fields), "
                        "dei_note (string noting patterns that may reflect opportunity gaps vs capability gaps). "
                        "No markdown, no code fences, no text outside the JSON object."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "candidate_name": candidate_name,
                        "role_profile": role_profile,
                        "screen_result": screen_result,
                    }),
                },
            ]
            response = await self._client.chat.completions.create(
                model=FRONTIER_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or "{}"
            result = _extract_json(content)
            _post_outcome(task, "success", 0.89)
            return {"task_id": task.task_id, "assessment": result}


class CandidateFAQAgent:
    """Candidate FAQ agent — answers common applicant questions.

    TRIGGER → enable_cache (semantic caching)
    The run_demo calls this agent 4-5x with semantically similar questions
    (e.g. "What's the salary range?" vs "What is the compensation band?").
    The action-item engine's enable_cache rule detects high semantic similarity
    across repeated queries and recommends enabling semantic cache for this feature.

    NOTE: Intentionally omits user_segment on some calls → governance_gap signal.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def answer(self, role: str, question: str, user_segment: str = "") -> dict[str, Any]:
        async with ae.task(
            feature="candidate-faq",
            usecase="applicant-question-response",
            agent="recruiter-bot",
            user_segment=user_segment,
        ) as task:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a friendly and professional recruiting coordinator. "
                        "Answer the candidate's question about the role or hiring process "
                        "in 2-3 sentences. Be informative, EEOC-compliant, and direct. "
                        "Return plain text, no JSON, no markdown."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Role: {role}\nQuestion: {question}",
                },
            ]
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
            )
            answer = response.choices[0].message.content or ""
            _post_outcome(task, "success", 0.88)
            return {"task_id": task.task_id, "answer": answer}


class InterviewPackAgent:
    """Interview question pack generator.

    TRIGGER → batch_candidate
    Interview packs are prepared after a candidate passes screening — they're
    needed before the interview but not immediately. Tagged latency_tier=batch
    so the batch_candidate rule identifies this as a deferrable workload.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def generate(
        self,
        role: str,
        level: str,
        assessment: dict[str, Any],
        user_segment: str,
    ) -> dict[str, Any]:
        async with ae.task(
            feature="interview-prep",
            usecase="async-interview-pack-generation",
            agent="question-generator",
            user_segment=user_segment,
        ) as task:
            task.tag(latency_tier="batch", priority="low")
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are an interview design expert. Generate a structured interview pack "
                        "tailored to the candidate's skill gaps and the target role. "
                        "Return valid JSON with key 'rounds', an array where each element has: "
                        "round_name, interviewer_focus, questions (array of 3-4 questions), "
                        "scoring_rubric (string), red_flags_to_probe (array)."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "role": role,
                        "level": level,
                        "skill_gaps": assessment.get("gap_skills", []),
                        "suggested_focus": assessment.get("development_plan_summary", ""),
                    }),
                },
            ]
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or "{}"
            result = _extract_json(content)
            _post_outcome(task, "success", 0.86)
            return {"task_id": task.task_id, "interview_pack": result}


class ComplianceScreenAgent:
    """EEOC / legal compliance screening agent.

    TRIGGER → batch_candidate + governance_gap
    Compliance checks run asynchronously after candidate selection — needed
    before offer generation but not in real-time. Tagged latency_tier=batch.
    Intentionally omits user_segment → governance_gap signal.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def check(
        self,
        candidate_name: str,
        role: str,
        location: str,
        screen_result: dict[str, Any],
    ) -> dict[str, Any]:
        # NOTE: no user_segment — intentional governance gap
        async with ae.task(
            feature="legal-compliance",
            usecase="batch-eeoc-compliance-check",
            agent="eeoc-checker",
        ) as task:
            task.tag(latency_tier="batch", priority="low")
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a hiring compliance officer. "
                        "Evaluate the hiring decision for EEOC compliance and legal risk. "
                        "Check: documented objective scoring, absence of protected-class proxies, "
                        "consistent application of standards, salary transparency requirements for location. "
                        "Return valid JSON with keys: compliant (bool), violations (array), "
                        "warnings (array), legal_review_required (bool), summary (string)."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "candidate_name": candidate_name,
                        "role": role,
                        "location": location,
                        "screen_result": screen_result,
                    }),
                },
            ]
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
            )
            content = response.choices[0].message.content or "{}"
            result = _extract_json(content)
            compliant = result.get("compliant", True)
            _post_outcome(task, "success" if compliant else "partial", 0.94)
            return {"task_id": task.task_id, "compliance": result}


class CompensationBenchmarkAgent:
    """Multi-source compensation benchmarking agent with a retry loop.

    TRIGGER → runaway_risk (tail risk page)
    Makes multiple LLM calls inside ONE ae.task() boundary. Each call increments
    ctx.iterations so the trace metadata records ae.iterations=N.

    Pass count is deterministic, driven by user_segment:
      campus-hire      → 1 call  (simple band lookup — straightforward)
      experienced-hire → 2 calls (initial + market cross-check)
      executive-hire   → 4 calls (base + bonus + equity + total-comp sign-off)

    This creates the cost distribution variance the tail-risk panel needs:
      p50 (campus)    ≈ 1× base
      p99 (exec)      ≈ 4× base
      tail_ratio      ≈ 4.0 → exceeds RUNAWAY_TAIL_RATIO_T=2.0 threshold
      p99_iterations  = 4   → exceeds RUNAWAY_P99_ITER_N=3 threshold
    """

    _PASSES_BY_SEGMENT: dict[str, int] = {
        "campus-hire": 0,
        "experienced-hire": 1,
        "executive-hire": 3,
    }

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def benchmark(
        self,
        role: str,
        level: str,
        location: str,
        user_segment: str,
    ) -> dict[str, Any]:
        extra_passes = self._PASSES_BY_SEGMENT.get(user_segment, 1)

        async with ae.task(
            feature="comp-benchmarking",
            usecase="compensation-market-analysis",
            agent="pay-analyst",
            user_segment=user_segment,
        ) as task:
            bench_prompts = [
                (
                    "You are a compensation analyst. Given the role, level, and location, "
                    "return a JSON compensation benchmark with EXACTLY these keys: "
                    "base_salary_min_usd (number), base_salary_mid_usd (number), "
                    "base_salary_max_usd (number), target_bonus_pct (number), "
                    "equity_annual_usd (number), total_comp_mid_usd (number). "
                    "All values must be positive numbers. No markdown, only raw JSON."
                ),
                (
                    "You are a senior compensation consultant cross-checking a peer analyst's benchmark. "
                    "Re-derive the compensation range independently using Radford and Levels.fyi data. "
                    "Return the same JSON schema — base_salary_min/mid/max_usd, target_bonus_pct, "
                    "equity_annual_usd, total_comp_mid_usd. Correct any outliers from the first estimate."
                ),
                (
                    "You are a pay equity specialist doing a third-source verification. "
                    "Validate the compensation band against OFCCP defensibility standards. "
                    "Return the same JSON schema with final validated figures."
                ),
                (
                    "You are the Chief People Officer approving the final compensation offer band. "
                    "Perform a final sanity check and return the confirmed JSON compensation benchmark. "
                    "total_comp_mid_usd must equal base_salary_mid_usd + (base_salary_mid_usd * target_bonus_pct / 100) + equity_annual_usd."
                ),
            ]

            user_content = json.dumps({
                "role": role,
                "level": level,
                "location": location,
            })

            result: dict[str, Any] = {}
            prev_result = ""

            for pass_idx in range(extra_passes + 1):
                # A benchmark re-pass is a retry only when the previous pass
                # was rejected.  Signal that failure before the next model
                # call so the SDK stamps ae.retries on the re-attempt.
                if pass_idx > 0:
                    task.report_failure()
                system_prompt = bench_prompts[min(pass_idx, len(bench_prompts) - 1)]
                messages: list[dict[str, str]] = [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content},
                ]
                if prev_result:
                    messages.append({
                        "role": "user",
                        "content": f"Previous analyst's benchmark for reference: {prev_result}",
                    })

                response = await self._client.chat.completions.create(
                    model=FLASH_MODEL,
                    messages=messages,
                )
                content = response.choices[0].message.content or "{}"
                result = _extract_json(content)
                prev_result = content
                logger.debug(
                    "comp-benchmark: pass %d/%d done [segment=%s]",
                    pass_idx + 1, extra_passes + 1, user_segment,
                )

            logger.info(
                "comp-benchmark: %s %s completed in %d call(s) [segment=%s]",
                role, level, task.iterations, user_segment,
            )
            _post_outcome(task, "success", 0.93)
            return {
                "task_id": task.task_id,
                "benchmark": result,
                "attempts": task.iterations,
            }


class HiringDecisionAgent:
    """Hiring decision and offer summary generator.

    Normal fully-attributed agent — no special rule trigger.
    Demonstrates complete SDK tag set: project + env + team + feature +
    usecase + agent + user_segment all present.
    """

    def __init__(self, client: AsyncOpenAI) -> None:
        self._client = client

    async def decide(
        self,
        candidate_name: str,
        role: str,
        assessment: dict[str, Any],
        compliance: dict[str, Any],
        benchmark: dict[str, Any],
        user_segment: str,
    ) -> dict[str, Any]:
        async with ae.task(
            feature="hiring-summary",
            usecase="offer-decision-draft",
            agent="offer-drafter",
            user_segment=user_segment,
        ) as task:
            messages = [
                {
                    "role": "system",
                    "content": (
                        "You are a senior hiring manager and talent committee chair drafting a "
                        "decision memo for a recruiting committee. Your memos drive hire/no-hire "
                        "decisions, offer approvals, and leveling determinations. You must balance "
                        "speed, fairness, legal defensibility, and bar-raising.\n\n"

                        "HIRING DECISION FRAMEWORK (structured decision protocol):\n\n"

                        "HIRE SIGNAL STRENGTH TIERS:\n"
                        "Strong Hire: candidate exceeded bar on all dimensions; unanimous or near-unanimous "
                        "committee support; rare — reserve for genuinely exceptional candidates. "
                        "Hire: met bar on all required dimensions; clear evidence of impact at level; "
                        "no significant concerns that couldn't be managed with onboarding support. "
                        "Lean Hire: met most dimensions; one area of concern manageable within team context; "
                        "requires explicit mitigation plan documented in offer approval. "
                        "Lean No-Hire: material gap in one or more required dimensions; risk not acceptable "
                        "without additional interview signal — consider reschedule, not reject. "
                        "No Hire: significant gap in multiple required dimensions; clear evidence of "
                        "below-bar performance; rejection should include specific, documented rationale.\n\n"

                        "LEVELING CALIBRATION STANDARDS:\n"
                        "Promote-in: candidate interviews at L4 but shows consistent L5 signals (scope, "
                        "influence, system design depth) — escalate to L5 offer with L5 compensation. "
                        "Level match: candidate's demonstrated impact matches target level exactly. "
                        "Offer lower level: candidate shows L5 potential but L4 experience — "
                        "offer at L4 with documented 6-month promotion path review. "
                        "Level inflation risk: offering above demonstrated level creates performance risk "
                        "and pay equity issues — require VP approval and documented rationale.\n\n"

                        "LEGAL & COMPLIANCE REQUIREMENTS:\n"
                        "Rejection documentation: all no-hire decisions must cite specific, job-related "
                        "performance criteria — never personal characteristics. Retain records 3 years "
                        "(EEOC requirement; 4 years if federal contractor). "
                        "Disparate impact monitoring: track acceptance rate by demographic cohort; "
                        "flag if any group's pass rate <80% of highest-passing group (4/5ths rule, "
                        "EEOC Uniform Guidelines). Adverse action: if rejection follows protected activity "
                        "(e.g., candidate disclosed disability during interview), legal review required before "
                        "rejection letter is sent. "
                        "Reference check scope: verify employment dates, title, eligibility for rehire. "
                        "Do NOT ask about salary history (prohibited in CA, NY, MA, IL, and others). "
                        "Do NOT ask about criminal history pre-offer (ban-the-box laws apply in 37 states).\n\n"

                        "OFFER CONSTRUCTION GUIDELINES:\n"
                        "Base salary: target 50th-60th percentile of market for standard hires; "
                        "up to 75th percentile for competitive bids (requires comp committee approval). "
                        "Signing bonus: use to bridge current equity cliff or base gap; "
                        "standard 1-year clawback provision required. "
                        "Equity refresh: L5+ new hire grants should include 4-year vesting with 1-year cliff; "
                        "communicate expected value at current 409A valuation with clear disclosure "
                        "that equity value is not guaranteed. "
                        "Start date: minimum 2 weeks notice standard; 4 weeks for L6+ or current employer "
                        "with garden leave clause. Confirm background check SLA (3-5 business days standard) "
                        "before setting hard start date.\n\n"

                        "COUNTER-OFFER RISK MANAGEMENT:\n"
                        "Counter-offer disclosure: if candidate discloses a competing offer or counter-offer "
                        "from current employer during negotiation, escalate to recruiting manager within 2h. "
                        "Do not exceed compensation band maximum without written CFO and CHRO approval — "
                        "band exceptions create internal pay equity violations and audit risk. "
                        "Competing offer analysis: document the competing company, role, and offer structure. "
                        "Counter-offer with non-monetary value when base is at band ceiling: equity acceleration, "
                        "signing bonus, start date flexibility, remote work terms, title alignment. "
                        "Counter-offer psychology: research shows 80% of candidates who accept a counter-offer "
                        "from current employer leave within 12 months — if candidate is leaning counter, "
                        "focus on pull factors (mission, manager, team) not push factors (compensation). "
                        "Walk-away protocol: if candidate declines after best-and-final, mark as silver "
                        "medalist, document decline reason, close requisition, and notify Finance within 24h "
                        "if backfill will be delayed beyond 30 days.\n\n"
                        "EXECUTIVE HIRING DIFFERENCES (L7+):\n"
                        "Board involvement: L8+ and all VP/SVP/C-suite hires require Board Compensation "
                        "Committee approval before verbal offer. Timeline: allow 5-10 business days. "
                        "Executive background check: financial background (credit) permissible where legally "
                        "authorized for roles with fiduciary responsibility (CFO, Controller, VP Finance). "
                        "Search firm engagement: retained fee typically 33% of first-year total cash "
                        "compensation, invoiced in thirds on engagement, candidate presentation, and hire. "
                        "Equity structure for executives: RSU cliff and vesting standard, plus potential "
                        "performance stock units (PSUs) with 3-year performance period tied to revenue "
                        "or EBITDA targets — requires separate term sheet and legal review. "
                        "Non-compete and garden leave: L7+ offer letters include 6-12 month non-solicitation "
                        "clauses; garden leave provisions where legally enforceable; IP assignment required. "
                        "Reference depth: executive references should include a board director or investor "
                        "from previous company, a direct report (subordinate reference), and a peer at "
                        "C-suite level — traditional manager reference insufficient at this level.\n\n"
                        "DIVERSITY PIPELINE METRICS & REPORTING:\n"
                        "Funnel diversity tracking: application to screen to panel to offer to accept rates "
                        "broken down by gender, race/ethnicity, veteran status at minimum. "
                        "EEOC annual reporting: EEO-1 Component 1 filing required for employers with 100+ "
                        "employees or 50+ employees with federal contracts. "
                        "OFCCP compliance for federal contractors: written affirmative action plan required "
                        "annually; utilization analysis compares workforce demographics to availability. "
                        "Disparate impact testing: if any group's pass rate falls below 80% of the highest-passing "
                        "group (4/5ths rule), review the procedure for adverse impact and document business "
                        "necessity justification before next cycle.\n\n"
                        "WIN/LOSS ANALYSIS & PIPELINE LEARNING:\n"
                        "Offer decline debrief: within 5 business days of decline, recruiter conducts "
                        "structured debrief with candidate (if willing) covering: primary decline factor, "
                        "competing offer comparison, process feedback, and likelihood to reapply. "
                        "Data categorization: decline reasons tagged as compensation, role clarity, "
                        "team/manager concern, competing opportunity, personal circumstance, or process "
                        "dissatisfaction — aggregate monthly and review with People leadership. "
                        "Source-of-hire attribution: for each hire, track original source channel "
                        "(referral / LinkedIn / agency / university / inbound / outbound) and correlate "
                        "with 12-month retention and performance ratings to optimize channel investment.\n\n"
                        "CANDIDATE EXPERIENCE STANDARDS:\n"
                        "Timely communication: rejection notification within 5 business days of decision. "
                        "Feedback: L5+ candidates may request high-level feedback (not scoring details); "
                        "refer to recruiter, never hiring manager directly — legal review recommended. "
                        "Silver medalist program: near-hire candidates added to talent pool for future "
                        "roles; 6-month opt-in; recruiter to reconnect within 90 days of new opening.\n\n"

                        "DECISION MEMO FORMAT:\n"
                        "HEADCOUNT APPROVAL & BUDGET INTEGRATION:\n"
                        "Confirm approved headcount exists in the open-req system before moving to debrief. "
                        "Hiring against unapproved headcount is a finance policy violation — do not proceed "
                        "without written confirmation from Finance partner that the role is budget-approved "
                        "for the current fiscal year or quarter. "
                        "Headcount class: distinguish net-new headcount (requires VP and Finance approval "
                        "and does not backfill any departing employee) from backfill headcount (replaces "
                        "a departing employee at same or lower level — requires manager approval only). "
                        "Level-up offer impact: if the final decision is to offer a higher level than opened "
                        "(e.g., opening was L4, offering at L5), additional headcount class reconciliation "
                        "is required — a new L5 slot must be budget-approved even if the L4 slot exists. "
                        "Time-to-fill tracking: day 1 is when the req is approved and opened in the ATS, "
                        "not when the job description is posted externally. Report TTF to People Analytics "
                        "weekly; escalate if a role exceeds 120% of target TTF without a documented blocker.\n\n"
                        "RECRUITER PERFORMANCE STANDARDS:\n"
                        "Quality metrics: offer acceptance rate target ≥85%; early attrition (departure within "
                        "90 days of start) attributed to the hiring recruiter and tracked against target <3%. "
                        "Speed metrics: time from application to screen scheduling ≤3 business days; "
                        "time from final round to debrief ≤2 business days; time from debrief to verbal "
                        "offer ≤3 business days. Excessive delays in offer stage are the leading cause of "
                        "offer decline — every additional day after final round interview increases decline "
                        "probability by approximately 2-3%. "
                        "Candidate experience metrics: candidate NPS target ≥70 (both hired and declined). "
                        "Declined-candidate NPS below 50 triggers a process review for that recruiter. "
                        "Compliance metrics: structured scoring submitted for 100% of panelists within 24h "
                        "of interview; diverse slate confirmed for 100% of L5+ roles before offer extension. "
                        "Non-compliance with structured scoring is grounds for invalidating the interview round.\n\n"
                        "INTERNAL TRANSFER & PROMOTION INTERPLAY:\n"
                        "Internal candidates who apply for a posted role must be informed of the outcome "
                        "within 5 business days of decision, same as external candidates. "
                        "Internal candidates who are declined must receive manager-delivered feedback "
                        "with a specific development plan — rejection without feedback is prohibited for "
                        "internal applicants. "
                        "If internal candidate is hired: coordinate the transition with the releasing manager "
                        "with at least 30 days notice for L4 and below; 60 days for L5 and above. "
                        "Releasing manager may not block the transfer — they may request extended transition "
                        "through HRBP mediation, but the employee's career move cannot be held hostage. "
                        "Internal hire does not trigger backfill automatically — releasing manager must open "
                        "a new backfill req through Finance, not assume the position is automatically approved.\n\n"
                        "NEW HIRE ONBOARDING TRANSITION:\n"
                        "Day 1 readiness checklist: hardware, access provisioning, Slack/email, payroll, "
                        "benefits enrollment, I-9 verification (must complete by Day 3). "
                        "Day 30 integration touchpoints: hiring manager 1:1 weekly, HRBP check-in at "
                        "Day 30, buddy program assignment (peer buddy for culture, tech buddy for codebase). "
                        "90-day performance milestones: hiring manager documents expected deliverables "
                        "for Day 30, Day 60, Day 90 before candidate's first day. "
                        "New hire survey: Day 30 and Day 90 pulse check on candidate experience, "
                        "manager effectiveness, and onboarding quality — results feed recruiter NPS score. "
                        "Early attrition risk: candidates who took over 2 weeks to decide, disclosed "
                        "dissatisfaction with compensation at close, or accepted a counter-offer and then "
                        "joined anyway all warrant a 90-day check-in call from recruiter to assess "
                        "retention risk proactively before the 12-month cliff.\n\n"
                        "SECTION FORMAT:\n"
                        "Section 1 — CANDIDATE: name, role, level, interview panel (names/titles).\n"
                        "Section 2 — RECOMMENDATION: hire/no-hire signal strength, leveling decision.\n"
                        "Section 3 — STRENGTHS: top 2-3 specific, evidence-based strengths with interview examples.\n"
                        "Section 4 — CONCERNS: top 1-2 concerns with mitigation plan if hire recommended.\n"
                        "Section 5 — OFFER PARAMETERS: base salary range, equity, signing bonus, start date target.\n"
                        "Section 6 — COMPLIANCE: diverse slate confirmed, structured scoring submitted, "
                        "legal flags (if any).\n"
                        "Total length: under 350 words. Committee decision should take under 2 minutes. "
                        "Return plain text with the section labels above. No markdown."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps({
                        "candidate_name": candidate_name,
                        "role": role,
                        "assessment": assessment,
                        "compliance": compliance,
                        "benchmark": benchmark,
                    }),
                },
            ]
            response = await self._client.chat.completions.create(
                model=FLASH_MODEL,
                messages=messages,
            )
            summary = response.choices[0].message.content or ""
            _post_outcome(task, "success", 0.95)
            return {"task_id": task.task_id, "decision_memo": summary}


async def _untagged_background_check(candidate_name: str) -> str:
    """Bare LLM call bypassing ae.task — simulates a rogue/legacy integration.

    TRIGGER → untagged_spend
    Only ae.project tag present; ae.feature, ae.team, ae.usecase, ae.agent_name absent.
    Uses FRONTIER_MODEL so the cost signal is meaningful for the untagged_spend rule.
    An OPA 403 is expected governance enforcement, not a workload failure.
    """
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "recruiting-demo"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(
            model=FRONTIER_MODEL,
            messages=[
                {"role": "system", "content": "You are a background check summarizer. Summarize the candidate in one sentence for audit records."},
                {"role": "user", "content": f"Candidate: {candidate_name}"},
            ],
            extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}},
        )
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged background check blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


async def _untagged_reference_pull(candidate_name: str) -> str:
    """Second project-scoped but under-attributed call — legacy reference system.

    TRIGGER → untagged_spend (additional signal)
    Same pattern: ae.project tag present, all finer-grained tags absent.
    Uses FRONTIER_MODEL so the cost signal registers above threshold.
    An OPA 403 is expected governance enforcement, not a workload failure.
    """
    cfg = ae._config.get_config()
    project_key = cfg.project if cfg else "recruiting-demo"
    raw_client = AsyncOpenAI(http_client=_HTTP_CLIENT)
    try:
        response = await raw_client.chat.completions.create(
            model=FRONTIER_MODEL,
            messages=[
                {"role": "system", "content": "You generate synthetic professional reference summaries for testing."},
                {"role": "user", "content": f"Generate a brief reference summary for candidate: {candidate_name}"},
            ],
            extra_body={"metadata": {"tags": [f"ae.project:{project_key}"]}},
        )
    except PermissionDeniedError as exc:
        logger.warning(
            "untagged reference pull blocked by AEP policy (expected when OPA is up: "
            "missing ae.team/ae.feature): %s", exc,
        )
        return ""
    return response.choices[0].message.content or ""


class RecruitingPipelineOrchestrator:
    """Orchestrates all agents for a complete recruiting pipeline workflow."""

    def __init__(self) -> None:
        self._client = ae.instrument(AsyncOpenAI(http_client=_HTTP_CLIENT))
        self.role_profiler = RoleProfileAgent(self._client)
        self.resume_screener = ResumeScreenAgent(self._client)
        self.skill_assessor = SkillAssessmentAgent(self._client)
        self.faq = CandidateFAQAgent(self._client)
        self.interview_pack = InterviewPackAgent(self._client)
        self.compliance = ComplianceScreenAgent(self._client)
        self.comp_benchmark = CompensationBenchmarkAgent(self._client)
        self.hiring_decision = HiringDecisionAgent(self._client)

    async def evaluate_candidate(
        self,
        candidate_name: str,
        role: str,
        level: str,
        location: str,
        resume_summary: str,
        user_segment: str,
        faq_questions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run all agents for a full candidate evaluation workflow."""
        logger.info("Evaluating candidate: %s for %s %s [%s]", candidate_name, level, role, user_segment)

        # 1. Role profile (prompt_compress trigger)
        profile_result = await self.role_profiler.profile(role, level, location, user_segment)
        role_profile = profile_result["role_profile"]

        # 2. FAQ answers (enable_cache / semantic cache trigger)
        faq_results = []
        for q in (faq_questions or []):
            faq_result = await self.faq.answer(role, q, user_segment)
            faq_results.append(faq_result)

        # 3. Resume screen (model_downgrade trigger — frontier model)
        screen_result = await self.resume_screener.screen(
            candidate_name, role, level, resume_summary, user_segment,
        )

        # 4. Skill assessment (model_downgrade trigger — frontier model)
        assessment_result = await self.skill_assessor.assess(
            candidate_name, role_profile, screen_result["screen"], user_segment,
        )
        assessment = assessment_result["assessment"]

        # 5. Interview pack (batch_candidate trigger)
        interview_result = await self.interview_pack.generate(role, level, assessment, user_segment)

        # 6. Compliance check (batch_candidate + governance_gap trigger — no user_segment)
        compliance_result = await self.compliance.check(
            candidate_name, role, location, screen_result["screen"],
        )

        # 7. Compensation benchmark (runaway_risk trigger — retry loop)
        benchmark_result = await self.comp_benchmark.benchmark(role, level, location, user_segment)

        # 8. Hiring decision (normal fully-attributed agent)
        decision_result = await self.hiring_decision.decide(
            candidate_name, role, assessment,
            compliance_result["compliance"], benchmark_result["benchmark"],
            user_segment,
        )

        # 9. Untagged calls (untagged_spend trigger)
        await _untagged_background_check(candidate_name)
        await _untagged_reference_pull(candidate_name)

        return {
            "candidate_name": candidate_name,
            "role": role,
            "level": level,
            "user_segment": user_segment,
            "profile_task_id": profile_result["task_id"],
            "screen_task_id": screen_result["task_id"],
            "assessment_task_id": assessment_result["task_id"],
            "interview_task_id": interview_result["task_id"],
            "compliance_task_id": compliance_result["task_id"],
            "benchmark_task_id": benchmark_result["task_id"],
            "decision_task_id": decision_result["task_id"],
            "bench_attempts": benchmark_result["attempts"],
            "decision_memo": decision_result["decision_memo"],
            "compliant": compliance_result["compliance"].get("compliant", True),
        }
