"""Sales Deal Intelligence Agent — LangChain demo (AEP SDK-instrumented).

A four-step sequential LangChain pipeline that takes a raw sales opportunity
and prepares a rep for their next call or proposal.

Pipeline:
    DealQualifier           — MEDDIC scoring via get_account_profile tool
          ↓
    CompetitivePositioner   — competitor map via lookup_competitor_intel tool
          ↓
    ProposalDrafter         — value proposition via get_pricing_guidance tool
          ↓
    ActionPlanner           — next-best-action synthesis (no tools, pure LLM)

Each step is its own ae.task() boundary with a distinct feature/usecase/agent tag.
LangChain bind_tools() is used for single-turn tool dispatch per step.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any

import ae
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI

logger = logging.getLogger(__name__)

MODEL = os.environ.get("AEP_MODEL", "tier-low")

# Frontier tier for the proposal-drafting step — ensures that feature shows
# frontier_share=1.00 and triggers a model_downgrade action item.
FRONTIER_MODEL = os.environ.get("AEP_FRONTIER_MODEL", "tier-high")
# tier-auto: gateway quality router classifies each prompt and picks the tier
AUTO_MODEL = os.environ.get("AEP_AUTO_MODEL", "tier-auto")

# Deliberately verbose static sales playbook baked into the proposal-drafting
# system prompt (>1000 tokens) so the prompt_compress rule fires for this feature.
_PROPOSAL_PLAYBOOK_SECTIONS = (
    "VALUE MESSAGING FRAMEWORK: anchor every value proposition in a confirmed business pain "
    "from discovery, quantify impact using the prospect's own metrics where available, and map "
    "each capability to a measurable business outcome such as revenue lift, cost reduction, risk "
    "mitigation, or cycle-time compression. Avoid feature lists; lead with the outcome, follow "
    "with the mechanism, and close with the proof point. Reference customers must match the "
    "prospect's industry, size band, and growth stage. Never promise capabilities on the roadmap "
    "without an explicit forward-looking disclaimer approved by product marketing.\n"
    "PRICING GOVERNANCE: open with the list-price anchor for the applicable tier before any "
    "discount conversation. Discounts above 10 percent require regional manager approval, above "
    "20 percent require VP approval with a documented business case, and above 30 percent require "
    "deal-desk review with CFO sign-off. Multi-year commitments unlock one approval level of "
    "additional discount. Payment terms beyond net-45 require finance review. Never trade price "
    "without receiving value in return: expanded scope, reference rights, case study participation, "
    "earlier renewal, or executive sponsorship.\n"
    "COMPETITIVE POSITIONING RULES: never name a competitor first; if the prospect raises one, "
    "acknowledge respectfully and pivot to differentiated outcomes. Use only approved battle-card "
    "claims that are verifiable and current. Do not disparage; contrast on architecture, total cost "
    "of ownership, time-to-value, and customer evidence. When displacing an incumbent, quantify "
    "switching costs honestly and present a migration plan that de-risks the transition with "
    "phased milestones and rollback criteria.\n"
    "MEDDIC DISCIPLINE: metrics must be validated with the economic buyer, not just the champion. "
    "The decision process must include named steps, owners, and dates. Paper process items — "
    "security review, legal redlines, procurement portal, vendor onboarding — must be surfaced "
    "before the proposal stage. Champions must be tested with an ask that carries internal cost. "
    "If more than two MEDDIC pillars are unverified, flag the proposal as high-risk and recommend "
    "returning to discovery before sending pricing.\n"
    "PROPOSAL STRUCTURE STANDARDS: executive summary limited to one page written for the economic "
    "buyer, current-state costs quantified with the prospect's numbers, future-state outcomes tied "
    "to the metrics agreed in discovery, implementation plan with named phases and exit criteria, "
    "mutual action plan with dates through signature and go-live, pricing presented as investment "
    "with ROI payback period, and appendices for security, compliance, and technical architecture. "
    "All quantified claims must carry a source: discovery note, benchmark study, or customer case.\n"
    "TONE AND COMPLIANCE: write in the prospect's vocabulary as captured in call notes. No "
    "superlatives without evidence. No legal, tax, or accounting advice. All ROI models must state "
    "assumptions explicitly and include a conservative scenario. Respect confidentiality: never "
    "reference another customer's data without written approval. Follow regional privacy rules "
    "when citing usage statistics.\n"
)

PROPOSAL_PLAYBOOK = _PROPOSAL_PLAYBOOK_SECTIONS * 2


# ---------------------------------------------------------------------------
# Mock tool implementations
# ---------------------------------------------------------------------------

@tool
def get_account_profile(company_name: str) -> str:
    """Return firmographic data for a named account: industry, headcount, tech stack, revenue range."""
    profiles: dict[str, dict] = {
        "northpoint-fintech": {
            "industry": "Financial Services",
            "sub_vertical": "Payments & Lending",
            "headcount": 850,
            "revenue_range": "$80M–$150M",
            "tech_stack": ["AWS", "Snowflake", "Salesforce", "Kafka", "Python"],
            "growth_stage": "Series C",
            "pain_indicators": [
                "manual compliance reporting adds 40h/month",
                "high infra cost per transaction ($0.003)",
                "legacy data pipeline blocks real-time fraud detection",
            ],
        },
        "castlewood-manufacturing": {
            "industry": "Manufacturing",
            "sub_vertical": "Industrial Automation",
            "headcount": 4200,
            "revenue_range": "$500M–$900M",
            "tech_stack": ["SAP", "Azure", "Power BI", "SCADA"],
            "growth_stage": "Established",
            "pain_indicators": [
                "OEE 12% below industry average",
                "unplanned downtime costing $2M/yr",
                "sensor data siloed in OT systems",
            ],
        },
        "meridian-health": {
            "industry": "Healthcare",
            "sub_vertical": "Integrated Health Systems",
            "headcount": 12000,
            "revenue_range": "$1.2B–$2B",
            "tech_stack": ["Epic EHR", "Microsoft Azure", "Tableau"],
            "growth_stage": "Established",
            "pain_indicators": [
                "nurse documentation burden 4h/shift",
                "prior auth delays averaging 5+ days",
                "limited real-time clinical decision support",
            ],
        },
        "stonebridge-logistics": {
            "industry": "Logistics & Supply Chain",
            "sub_vertical": "Last-Mile Delivery",
            "headcount": 650,
            "revenue_range": "$40M–$80M",
            "tech_stack": ["AWS", "Postgres", "Node.js", "Stripe"],
            "growth_stage": "Series B",
            "pain_indicators": [
                "route optimisation done manually by dispatchers",
                "ETA accuracy at 68% vs 90% industry benchmark",
                "failed delivery rate 8% driving $1.2M in annual redelivery cost",
            ],
        },
        "verastone-gov": {
            "industry": "Public Sector",
            "sub_vertical": "State & Local Government",
            "headcount": 2800,
            "revenue_range": "N/A (government)",
            "tech_stack": ["Oracle", "on-prem SQL Server", "SharePoint"],
            "growth_stage": "N/A",
            "pain_indicators": [
                "permit processing backlog 120 days",
                "manual document review consuming 60% of staff time",
                "budget pressure to show digital transformation ROI by year-end",
            ],
        },
    }
    key = company_name.lower().replace(" ", "-")
    profile = profiles.get(key, {
        "industry": "Unknown",
        "headcount": 0,
        "tech_stack": [],
        "pain_indicators": ["No profile available — rely on discovery call notes"],
    })
    return json.dumps(profile)


@tool
def lookup_competitor_intel(competitor_name: str) -> str:
    """Return win/loss patterns and differentiation angles against a named competitor."""
    intel: dict[str, dict] = {
        "palantir": {
            "win_rate_vs_us": "42%",
            "typical_deal_size": "$500k–$5M",
            "strengths": [
                "strong government and defence relationships",
                "AIP platform narrative resonates with executives",
                "Foundry data model well-suited for complex ontologies",
            ],
            "weaknesses": [
                "onboarding takes 6–9 months before first value",
                "heavy professional services dependency — TCO is 2–3× stated",
                "poor fit for mid-market; oversized for most commercial accounts",
            ],
            "our_differentiation": [
                "time-to-value in weeks not months",
                "lower TCO with no mandatory PS engagement",
                "open model choice vs Palantir proprietary stack",
            ],
        },
        "c3ai": {
            "win_rate_vs_us": "58%",
            "typical_deal_size": "$200k–$2M",
            "strengths": [
                "strong brand in energy and manufacturing verticals",
                "pre-built industry AI applications reduce scoping effort",
            ],
            "weaknesses": [
                "limited customisation outside pre-built application catalog",
                "pricing is inflexible — bundles seat licenses with compute",
                "GenAI story is weak; mostly AutoML not agentic",
            ],
            "our_differentiation": [
                "native agentic workflows vs bolt-on automation",
                "LLM-first architecture with open model choice",
                "transparent, usage-based pricing with no seat minimums",
            ],
        },
        "datarobot": {
            "win_rate_vs_us": "65%",
            "typical_deal_size": "$80k–$400k",
            "strengths": [
                "AutoML pipeline is mature and easy to demo",
                "strong regulated-industry compliance and audit features",
            ],
            "weaknesses": [
                "predominantly AutoML — no native LLM or agentic capability",
                "high churn in SMB segment (product too complex for small teams)",
                "roadmap heavily dependent on Snowflake partnership",
            ],
            "our_differentiation": [
                "native LLM and agentic workflow support",
                "real-time inference cost controls with built-in FinOps",
                "no Snowflake dependency",
            ],
        },
        "servicenow": {
            "win_rate_vs_us": "35%",
            "typical_deal_size": "$300k–$3M",
            "strengths": [
                "deeply embedded in enterprise IT workflows",
                "strong executive relationships in ITSM buyers",
                "Now Assist AI features benefit from existing platform buy-in",
            ],
            "weaknesses": [
                "AI is bolted on top of workflow engine — not native",
                "platform tax is expensive; customers often pay for unused modules",
                "slow annual release cadence — AI capabilities lag by 18 months",
            ],
            "our_differentiation": [
                "purpose-built AI agent platform vs workflow-engine bolt-on",
                "no platform tax — pay only for what you use",
                "faster release cycle with weekly AI model updates",
            ],
        },
    }
    key = competitor_name.lower().replace(" ", "-").replace(".", "")
    data = intel.get(key, {
        "win_rate_vs_us": "Unknown",
        "strengths": ["Unknown — needs discovery call to confirm"],
        "weaknesses": ["Unknown — needs discovery call to confirm"],
        "our_differentiation": [
            "Focus on time-to-value and cost transparency as universal differentiators",
        ],
    })
    return json.dumps(data)


@tool
def get_pricing_guidance(deal_size_usd: float) -> str:
    """Return the applicable pricing tier, max discount, contract terms, and approval thresholds."""
    if deal_size_usd < 25_000:
        tier, discount, approval = "SMB", "10%", "AE self-approval"
        term = "12-month standard; monthly billing available"
        notes = "Standard order form only — no custom MSA"
    elif deal_size_usd < 100_000:
        tier, discount, approval = "Commercial", "20%", "Sales Manager"
        term = "12 or 24-month; annual billing required"
        notes = "Light redlines accepted; legal review 3–5 business days"
    elif deal_size_usd < 500_000:
        tier, discount, approval = "Mid-Market", "30%", "VP of Sales"
        term = "24 or 36-month; quarterly billing available"
        notes = "Custom MSA allowed; standard security review required"
    else:
        tier, discount, approval = "Enterprise", "40%", "CRO + Finance"
        term = "36-month preferred; custom billing cycles negotiable"
        notes = "Full security and legal review; dedicated CSM included at no cost"
    return json.dumps({
        "tier": tier,
        "deal_size_usd": deal_size_usd,
        "max_discount_pct": discount,
        "approval_required": approval,
        "contract_term": term,
        "notes": notes,
    })


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_json(content: str) -> dict[str, Any]:
    """Parse JSON from LLM output, handling markdown code fences."""
    body = content.strip()
    if body.startswith("```"):
        lines = body.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        return {"raw": body}


_PROPOSAL_REQUIRED_KEYS = ("value_proposition_bullets", "roi_headline", "pricing_anchor", "pricing_framing")


def _proposal_forced_failures(deal_size_usd: float) -> int:
    """Bigger deals get a stricter playbook gate → longer retry tails."""
    if deal_size_usd < 25_000:
        return 0
    if deal_size_usd < 100_000:
        return 1
    if deal_size_usd < 500_000:
        return 2
    return 3


@ae.tool(failure_when=lambda verdict: bool(verdict.get("issues")))
def review_proposal_draft(proposal: dict, attempt: int, forced_failures: int) -> dict:
    """Local playbook compliance gate — plain dict checks, no LLM judge.

    A non-empty ``issues`` list marks this tool call a soft failure
    (``failure_when``), so the next LLM call inside the same ae.task counts as
    a retry (ae.retries — Economics reads MAX per task for the tail-risk
    retry-sessions view). The first ``forced_failures`` attempts are
    deterministically rejected: larger deals demand more polish.
    """
    issues = [f"missing required key: {key}" for key in _PROPOSAL_REQUIRED_KEYS if key not in proposal]
    bullets = proposal.get("value_proposition_bullets")
    if isinstance(bullets, list) and len(bullets) != 3:
        issues.append("value_proposition_bullets must contain exactly 3 bullets")
    if attempt < forced_failures:
        issues.append("playbook compliance bar not met; tighten quantification and outcome focus")
    return {"issues": issues}


async def _dispatch_tools(
    tool_calls: list,
    tool_map: dict[str, Any],
) -> list[ToolMessage]:
    """Execute each tool call synchronously and return ToolMessages."""
    results: list[ToolMessage] = []
    for tc in tool_calls:
        fn = tool_map.get(tc["name"])
        if fn is None:
            content = json.dumps({"error": f"Unknown tool: {tc['name']}"})
        else:
            try:
                content = fn.invoke(tc["args"])
            except Exception as exc:
                content = json.dumps({"error": str(exc)})
        results.append(ToolMessage(content=str(content), tool_call_id=tc["id"]))
    return results


# ---------------------------------------------------------------------------
# Agent builder
# ---------------------------------------------------------------------------

def build_agent() -> Any:
    """Build the sales deal intelligence pipeline.

    Instruments both the standard LLM (tier-low) and the frontier LLM
    (tier-high) via ae.instrument so every ainvoke() inside an ae.task()
    block carries the six AEP tags and lands as a scoped Langfuse trace.

    Returns:
        Async callable run_deal_analysis(deal: dict) -> dict.
    """
    llm = ChatOpenAI(model=MODEL, temperature=0)
    ae.instrument(llm.root_async_client)

    # Frontier LLM used only in the proposal-drafting step.  Routing this
    # single step to a higher-cost model is intentional: it ensures the
    # 'proposal-drafting' feature shows frontier_share=1.00 in Langfuse and
    # triggers a model_downgrade action item from the AIE scheduler.
    frontier_llm = ChatOpenAI(model=FRONTIER_MODEL, temperature=0)
    ae.instrument(frontier_llm.root_async_client)

    # tier-auto LLM used in deal qualification: the gateway's quality router
    # classifies each prompt and picks tier-high/mid/low per call.
    auto_llm = ChatOpenAI(model=AUTO_MODEL, temperature=0)
    ae.instrument(auto_llm.root_async_client)

    _tool_map = {
        "get_account_profile": get_account_profile,
        "lookup_competitor_intel": lookup_competitor_intel,
        "get_pricing_guidance": get_pricing_guidance,
    }

    # ------------------------------------------------------------------
    # Step 1 — Deal Qualification (MEDDIC scoring)
    # Feature: deal-qualification | Usecase: meddic-score | Agent: meddic-qualifier
    # Calls get_account_profile to enrich context, then scores MEDDIC dimensions.
    # ------------------------------------------------------------------

    async def qualify_deal(deal: dict) -> dict:
        llm_with_tools = auto_llm.bind_tools([get_account_profile])
        messages = [
            SystemMessage(content=(
                "You are an expert sales qualification analyst using the MEDDIC framework.\n\n"
                "Your task:\n"
                "1. Call get_account_profile to retrieve firmographic context for the account.\n"
                "2. Using that data and the deal context, score each MEDDIC dimension:\n"
                "   Metrics         — do we know the quantified business impact?\n"
                "   Economic Buyer  — do we have access to the budget decision-maker?\n"
                "   Decision Criteria — do we know their evaluation criteria?\n"
                "   Decision Process — do we know their internal approval steps?\n"
                "   Identify Pain   — is there a confirmed, urgent, specific pain?\n"
                "   Champion        — do we have a credible internal advocate?\n\n"
                "Score each dimension: 'strong' / 'weak' / 'unknown'.\n\n"
                "Return valid JSON only with exactly these keys:\n"
                "  meddic_scores: object with one key per dimension, value 'strong'/'weak'/'unknown'\n"
                "  overall_qualification: 'qualified' / 'needs_work' / 'disqualify'\n"
                "  top_risks: array of exactly 2 strings describing the biggest qualification gaps\n"
                "  recommended_discovery_questions: array of exactly 2 questions to ask on the next call"
            )),
            HumanMessage(content=json.dumps({
                "company": deal["company_name"],
                "contact": f"{deal['contact_name']} ({deal['contact_role']})",
                "deal_context": deal["deal_context"],
                "deal_size_usd": deal["deal_size_usd"],
            })),
        ]

        async with ae.task(
            feature="deal-qualification",
            usecase="meddic-score",
            agent="meddic-qualifier",
        ):
            response = await llm_with_tools.ainvoke(messages)
            if response.tool_calls:
                tool_msgs = await _dispatch_tools(response.tool_calls, _tool_map)
                final = await auto_llm.ainvoke(messages + [response] + tool_msgs)
            else:
                final = response

        result = _extract_json(final.content)
        logger.info(
            "qualify_deal: company=%s qualification=%s",
            deal["company_name"],
            result.get("overall_qualification"),
        )
        return result

    # ------------------------------------------------------------------
    # Step 2 — Competitive Positioning
    # Feature: competitive-positioning | Usecase: competitor-map | Agent: positioning-advisor
    # Calls lookup_competitor_intel for the most likely competitor, then produces
    # differentiation angles tailored to this deal's specific context.
    # ------------------------------------------------------------------

    async def map_competition(deal: dict, qualification: dict) -> dict:
        llm_with_tools = llm.bind_tools([lookup_competitor_intel])
        messages = [
            SystemMessage(content=(
                "You are a competitive intelligence analyst.\n\n"
                "Given the deal context and suspected competitors, call lookup_competitor_intel "
                "for the single most likely competitor in this deal.\n\n"
                "Then produce:\n"
                "1. The primary competitor you looked up.\n"
                "2. Three differentiation angles — each tailored to this specific deal context "
                "and the account's confirmed pain points from the MEDDIC qualification. "
                "Do not use generic talking points; tie each angle to a specific risk or pain.\n"
                "3. One landmine question — a question to ask the prospect that subtly surfaces "
                "the competitor's key weakness without naming them directly.\n\n"
                "Return valid JSON only with exactly these keys:\n"
                "  primary_competitor: string (competitor name)\n"
                "  differentiation_angles: array of exactly 3 strings\n"
                "  landmine_question: string"
            )),
            HumanMessage(content=json.dumps({
                "company": deal["company_name"],
                "deal_context": deal["deal_context"],
                "suspected_competitors": deal.get("suspected_competitors", []),
                "meddic_top_risks": qualification.get("top_risks", []),
                "overall_qualification": qualification.get("overall_qualification"),
            })),
        ]

        async with ae.task(
            feature="competitive-positioning",
            usecase="competitor-map",
            agent="positioning-advisor",
        ):
            response = await llm_with_tools.ainvoke(messages)
            if response.tool_calls:
                tool_msgs = await _dispatch_tools(response.tool_calls, _tool_map)
                final = await llm.ainvoke(messages + [response] + tool_msgs)
            else:
                final = response

        result = _extract_json(final.content)
        logger.info(
            "map_competition: company=%s primary_competitor=%s",
            deal["company_name"],
            result.get("primary_competitor"),
        )
        return result

    # ------------------------------------------------------------------
    # Step 3 — Proposal Drafting (frontier LLM for higher output quality)
    # Feature: proposal-drafting | Usecase: value-prop-draft | Agent: proposal-writer
    # Calls get_pricing_guidance to anchor on the correct tier, then drafts a
    # tailored three-bullet value proposition with a quantified ROI headline.
    # Using the frontier model here means frontier_share=1.00 for this feature,
    # which triggers a model_downgrade action item.
    # A local playbook gate (review_proposal_draft, @ae.tool) rejects early
    # drafts — each rejection makes the next LLM call count as a retry
    # (ae.retries), feeding the tail-risk retry-sessions view.
    # ------------------------------------------------------------------

    async def draft_proposal(deal: dict, qualification: dict, positioning: dict) -> dict:
        llm_with_tools = frontier_llm.bind_tools([get_pricing_guidance])
        messages = [
            SystemMessage(content=(
                "You are a senior sales strategist drafting a tailored value proposition.\n\n"
                "Follow the company sales playbook below at all times.\n\n"
                + PROPOSAL_PLAYBOOK
                + "\n\n"
                "1. Call get_pricing_guidance with the deal size to retrieve the applicable tier.\n"
                "2. Using that, the MEDDIC qualification, and the competitive positioning:\n"
                "   a. Draft three executive-level value proposition bullets — one per key business "
                "      outcome. Each bullet must be one sentence, action-oriented, and outcome-focused.\n"
                "      Quantify where the qualification data supports it.\n"
                "   b. Write a single ROI headline (one sentence, ≤20 words, quantified).\n"
                "   c. State the recommended pricing anchor (the number to open with).\n"
                "   d. Write a one-sentence pricing framing — how to position the price relative to "
                "      the prospect's confirmed business pain or cost of inaction.\n\n"
                "Return valid JSON only with exactly these keys:\n"
                "  value_proposition_bullets: array of exactly 3 strings\n"
                "  roi_headline: string\n"
                "  pricing_anchor: string (e.g. '$95,000 / year')\n"
                "  pricing_framing: string"
            )),
            HumanMessage(content=json.dumps({
                "company": deal["company_name"],
                "deal_size_usd": deal["deal_size_usd"],
                "deal_context": deal["deal_context"],
                "overall_qualification": qualification.get("overall_qualification"),
                "top_risks": qualification.get("top_risks", []),
                "differentiation_angles": positioning.get("differentiation_angles", []),
                "primary_competitor": positioning.get("primary_competitor"),
            })),
        ]

        forced_failures = _proposal_forced_failures(deal["deal_size_usd"])
        async with ae.task(
            feature="proposal-drafting",
            usecase="value-prop-draft",
            agent="proposal-writer",
        ):
            response = await llm_with_tools.ainvoke(messages)
            if response.tool_calls:
                tool_msgs = await _dispatch_tools(response.tool_calls, _tool_map)
                convo = list(messages) + [response] + tool_msgs
                final = await frontier_llm.ainvoke(convo)
            else:
                convo = list(messages)
                final = response
            convo.append(final)
            result = _extract_json(final.content)

            # Real failure→re-attempt retry loop: review_proposal_draft (an
            # @ae.tool with failure_when) marks a soft failure and sets
            # pending_failure on the active task. THIS next frontier_llm.ainvoke()
            # call -- carrying the gap list back to the model -- consumes that
            # pending failure, so the SDK counts it as a genuine retry
            # (ae.retries), not just a logged-and-forgotten rejection.
            attempt = 0
            while True:
                verdict = review_proposal_draft(result, attempt, forced_failures)
                if not verdict["issues"]:
                    break
                logger.debug(
                    "draft_proposal draft rejected (%d issue(s), attempt %d) for %s",
                    len(verdict["issues"]), attempt + 1, deal["company_name"],
                )
                convo.append(HumanMessage(content=(
                    "Address these review gaps:\n" + "\n".join(f"- {i}" for i in verdict["issues"])
                )))
                final = await frontier_llm.ainvoke(convo)
                convo.append(final)
                result = _extract_json(final.content)
                attempt += 1

        logger.info(
            "draft_proposal: company=%s roi=%r",
            deal["company_name"],
            str(result.get("roi_headline", ""))[:100],
        )
        return result

    # ------------------------------------------------------------------
    # Step 4 — Next Action Planning (pure LLM synthesis, no tools)
    # Feature: next-action-planning | Usecase: next-best-action | Agent: action-planner
    # Synthesises all prior outputs into a concrete next-step plan with
    # a specific contact target, talking track, and asset to send.
    # ------------------------------------------------------------------

    async def plan_next_action(
        deal: dict,
        qualification: dict,
        positioning: dict,
        proposal: dict,
    ) -> dict:
        messages = [
            SystemMessage(content=(
                "You are a sales coach advising on deal strategy.\n\n"
                "Given the complete deal analysis, produce a concrete 5-business-day action plan.\n\n"
                "Be specific and personalised — use the prospect's actual name and company.\n"
                "Do not give generic advice. Every output must be directly actionable.\n\n"
                "Return valid JSON only with exactly these keys:\n"
                "  next_action: string — the single most important action in the next 5 days\n"
                "  contact_target: string — who to contact (name and role)\n"
                "  talking_track: string — one paragraph of what to say when you reach them\n"
                "  asset_to_send: string — one specific asset to send (case study / ROI calc / demo)\n"
                "  risk_to_mitigate: string — the qualification gap to address first and how"
            )),
            HumanMessage(content=json.dumps({
                "company": deal["company_name"],
                "contact": f"{deal['contact_name']} ({deal['contact_role']})",
                "deal_size_usd": deal["deal_size_usd"],
                "deal_context": deal["deal_context"],
                "overall_qualification": qualification.get("overall_qualification"),
                "top_risks": qualification.get("top_risks", []),
                "recommended_discovery_questions": qualification.get("recommended_discovery_questions", []),
                "primary_competitor": positioning.get("primary_competitor"),
                "landmine_question": positioning.get("landmine_question"),
                "differentiation_angles": positioning.get("differentiation_angles", []),
                "roi_headline": proposal.get("roi_headline"),
                "pricing_anchor": proposal.get("pricing_anchor"),
                "pricing_framing": proposal.get("pricing_framing"),
            })),
        ]

        async with ae.task(
            feature="next-action-planning",
            usecase="next-best-action",
            agent="deal-strategist",
        ):
            response = await llm.ainvoke(messages)

        result = _extract_json(response.content)
        logger.info(
            "plan_next_action: company=%s next_action=%r",
            deal["company_name"],
            str(result.get("next_action", ""))[:100],
        )
        return result

    # ------------------------------------------------------------------
    # Pipeline runner
    # ------------------------------------------------------------------

    async def run_deal_analysis(deal: dict) -> dict:
        """Run all 4 steps sequentially for one deal and return the full analysis."""
        qualification = await qualify_deal(deal)
        positioning = await map_competition(deal, qualification)
        proposal = await draft_proposal(deal, qualification, positioning)
        next_action = await plan_next_action(deal, qualification, positioning, proposal)
        return {
            "company": deal["company_name"],
            "qualification": qualification,
            "positioning": positioning,
            "proposal": proposal,
            "next_action": next_action,
        }

    return run_deal_analysis
