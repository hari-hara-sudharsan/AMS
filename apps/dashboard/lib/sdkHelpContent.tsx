import type { LucideIcon } from 'lucide-react'
import { Rocket, Link2, Bot, Boxes, Stethoscope } from 'lucide-react'

export interface SdkCodeBlock {
  language: string
  code: string
}

export interface SdkHelpTable {
  headers: string[]
  rows: string[][]
}

export interface SdkHelpStep {
  title: string
  body?: string
  /** Detailed, ordered sub-instructions rendered as a numbered list. */
  instructions?: string[]
  code?: SdkCodeBlock
  /** What the user should observe after completing the step. */
  result?: string
  gotcha?: string
  info?: string
  table?: SdkHelpTable
}

export interface SdkHelpTab {
  id: string
  label: string
  icon: LucideIcon
  intro: string
  /** One-line, jargon-free summary for non-engineers watching a demo. */
  plain?: string
  /** Docs-style prerequisites shown before the first step. */
  prerequisites?: string[]
  steps: SdkHelpStep[]
}

export const SDK_HELP_REASSURANCE =
  'Instrument once with the AE SDK and every LLM call is routed, costed, and attributed automatically.'

export const SDK_HELP_ENDPOINTS: SdkHelpTable = {
  headers: ['Resource', 'Value'],
  rows: [
    ['Gateway URL', 'https://gateway.your-company.com/v1 (must end in /v1)'],
    ['Gateway key', 'LITELLM_MASTER_KEY — from your platform admin'],
    ['Traces', 'Langfuse (pk-lf-\u2026 / sk-lf-\u2026), optional'],
  ],
}

export const SDK_HELP_TABS: SdkHelpTab[] = [
  {
    id: 'quickstart',
    label: 'Python + OpenAI',
    icon: Rocket,
    intro: 'Initialize once, wrap the client once, tag each unit of work.',
    steps: [
      {
        title: 'Install the SDK',
        body: 'Install the ae package into the same environment your app runs in.',
        code: {
          language: 'bash',
          code: `cd packages/ae-sdk
pip install -e .

aep --help   # confirm the CLI installed`,
        },
      },
      {
        title: 'Initialize before any LLM client',
        body: 'Call ae.init() once at start-up, before constructing any client.',
        code: {
          language: 'python',
          code: `import os, ae

ae.init(
    project="checkout-assistant",
    env="prod",
    api_key=os.environ["LITELLM_MASTER_KEY"],
    gateway_url="https://gateway.your-company.com/v1",
    default_tags={"team": "payments"},
)`,
        },
        gotcha:
          'Call ae.init() BEFORE constructing any client, and make sure the gateway URL ends in /v1.',
      },
      {
        title: 'Instrument the client once',
        body: 'Wrap the OpenAI client so every call is auto-tagged.',
        code: {
          language: 'python',
          code: `from openai import AsyncOpenAI

client = ae.instrument(AsyncOpenAI())`,
        },
      },
      {
        title: 'Tag each unit of work',
        body: 'Open ae.task() around each logical unit of work and record an outcome.',
        code: {
          language: 'python',
          code: `async with ae.task(
    feature="contract-intake",
    usecase="term-extraction",
    agent="contract-summarizer",
) as t:
    resp = await client.chat.completions.create(
        model="tier-auto",
        messages=[{"role": "user", "content": prompt}],
    )
    t.set_outcome("success", 0.94)`,
        },
        gotcha:
          'feature / usecase / agent are all mandatory — an empty value raises AEPMissingTagError.',
      },
      {
        title: 'Add guardrails (optional)',
        body: 'Cap cost and iterations per task with local, zero-latency checks.',
        code: {
          language: 'python',
          code: `ae.init(
    ...,
    guardrail=ae.GuardrailConfig(
        max_cost_usd=1.0,
        max_iterations=10,
        on_breach="abort",   # or "warn"
    ),
)`,
        },
      },
    ],
  },
  {
    id: 'langchain',
    label: 'LangChain / LangGraph',
    icon: Link2,
    intro: 'Instrument the client ChatOpenAI hides, then tag each node.',
    steps: [
      {
        title: 'Initialize before building the graph',
        body: 'Call ae.init() before constructing ChatOpenAI or the graph.',
        code: {
          language: 'python',
          code: `import os, ae

ae.init(
    project="student-tutor", env="prod",
    api_key=os.environ["LITELLM_MASTER_KEY"],
    gateway_url="https://gateway.your-company.com/v1",
    default_tags={"team": "education"},
)`,
        },
        gotcha:
          'ae.init() must run before ChatOpenAI is constructed, and the gateway URL must end in /v1.',
      },
      {
        title: 'Instrument the client ChatOpenAI hides',
        body: 'Wrap llm.root_async_client — that is what await llm.ainvoke(...) actually calls.',
        code: {
          language: 'python',
          code: `from langchain_openai import ChatOpenAI

llm = ChatOpenAI(model="tier-low")
ae.instrument(llm.root_async_client)   # async .ainvoke()
# ae.instrument(llm.root_client)       # only if you also use sync .invoke()`,
        },
        gotcha:
          'Instrument the inner client, not the ChatOpenAI wrapper — instrumenting the wrong object leaves calls untagged.',
      },
      {
        title: 'Tag each node with a task boundary',
        body: 'Wrap each node\u2019s ainvoke() in ae.task() with a distinct feature/usecase.',
        code: {
          language: 'python',
          code: `async def classify_question(state: TutorState) -> dict:
    messages = [SystemMessage(content=...), HumanMessage(content=...)]
    async with ae.task(
        feature="question-classification",
        usecase="intent-and-concepts",
        agent="tutor-classifier",
    ):
        response = await llm.ainvoke(messages)
    return _parse(response)`,
        },
      },
    ],
  },
  {
    id: 'google-adk',
    label: 'Google ADK',
    icon: Bot,
    intro: 'Wrap ADK\u2019s LiteLlm model once, then give each sub-agent its own identity.',
    steps: [
      {
        title: 'Initialize, then wrap the shared model once',
        body: 'ae.adk.instrument_model() wraps ADK\u2019s LiteLlm — call it exactly once and share the model.',
        code: {
          language: 'python',
          code: `import os, ae, ae.adk
from google.adk.agents import LlmAgent
from google.adk.models.lite_llm import LiteLlm

ae.init(project="loan-processing", env="prod",
        api_key=os.environ["LITELLM_MASTER_KEY"],
        gateway_url=os.environ["AEP_GATEWAY_URL"],
        default_tags={"team": "lending"})

shared_model = ae.adk.instrument_model(LiteLlm(
    model="openai/gpt-5.6-luna",
    api_base=os.environ["AEP_GATEWAY_URL"],
    api_key=os.environ["LITELLM_MASTER_KEY"],
))`,
        },
      },
      {
        title: 'Give each sub-agent its own identity',
        body: 'Spread **ae.adk.agent_task(...) into each LlmAgent constructor.',
        code: {
          language: 'python',
          code: `credit_agent = LlmAgent(
    name="credit_check",
    model=shared_model,
    instruction="You are a credit analyst...",
    **ae.adk.agent_task(
        feature="credit-assessment",
        usecase="score-lookup",
        agent="credit-checker",
    ),
)`,
        },
        gotcha:
          'Give each sub-agent a DISTINCT feature/usecase, and don\u2019t pass before_model_callback yourself — agent_task owns the callbacks.',
      },
      {
        title: 'Run it, then flush',
        body: 'The runner stays plain ADK. Call ae.flush() after all runs.',
        code: {
          language: 'python',
          code: `from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService

runner = Runner(agent=root_agent, app_name="demo",
                session_service=InMemorySessionService())

async for event in runner.run_async(user_id="u1", session_id="s1",
                                     new_message=user_msg):
    if event.is_final_response():
        print(event.content.parts[0].text)

ae.flush()`,
        },
      },
    ],
  },
  {
    id: 'any-client',
    label: 'Any client / curl',
    icon: Boxes,
    intro: 'Anything that can set an OpenAI base URL works.',
    steps: [
      {
        title: 'Call the gateway with curl',
        body: 'Send the gateway key as a bearer token and put "ae.key:value" tags in metadata.tags.',
        code: {
          language: 'bash',
          code: `curl https://gateway.your-company.com/v1/chat/completions \\
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "tier-auto",
    "messages": [{"role": "user", "content": "Hello"}],
    "metadata": {"tags": ["ae.project:my-agent", "ae.environment:prod"]}
  }'`,
        },
      },
      {
        title: 'Or use the Node.js openai package',
        body: 'Override baseURL and apiKey, then include tags in each request\u2019s metadata.',
        code: {
          language: 'javascript',
          code: `import OpenAI from 'openai'

const client = new OpenAI({
  baseURL: 'https://gateway.your-company.com/v1',
  apiKey: process.env.LITELLM_MASTER_KEY,
})

const resp = await client.chat.completions.create({
  model: 'tier-auto',
  messages: [{ role: 'user', content: 'Hello' }],
  metadata: { tags: ['ae.project:my-agent', 'ae.environment:prod'] },
})`,
        },
      },
    ],
  },
  {
    id: 'verify',
    label: 'Verify',
    icon: Stethoscope,
    intro: 'Two one-line commands confirm the setup end-to-end.',
    steps: [
      {
        title: 'Run the doctor',
        body: 'Checks gateway health, Langfuse reachability, and six-tag propagation.',
        code: {
          language: 'bash',
          code: `$ aep doctor
  Proxy:    [OK] Proxy https://gateway.your-company.com reachable (HTTP 200)
  Langfuse: [OK] Langfuse https://us.cloud.langfuse.com reachable (HTTP 200)
  Tags:     [OK] All six tags present in Langfuse trace

All checks passed.`,
        },
        result: 'All checks pass — connectivity and tag propagation are confirmed.',
      },
      {
        title: 'Emit an end-to-end synthetic task',
        body: 'Sends a real request through the gateway and polls until the trace appears with all six tags.',
        code: {
          language: 'bash',
          code: `$ aep verify --task
  Emitted synthetic task: 0197...
  [OK]  Trace 0197... found in Langfuse with all six tags.
Verification passed.`,
        },
        result: 'A synthetic trace appears in the dashboard within 30 seconds.',
      },
      {
        title: 'The six attribution tags',
        table: {
          headers: ['Tag', 'Source', 'Example'],
          rows: [
            ['ae.project', 'ae.init(project=…)', 'checkout-assistant'],
            ['ae.environment', 'ae.init(env=…)', 'prod'],
            ['ae.team', 'ae.init(default_tags={"team": …})', 'payments'],
            ['ae.feature', 'ae.task / agent_task(feature=…)', 'contract-intake'],
            ['ae.usecase', 'ae.task / agent_task(usecase=…)', 'term-extraction'],
            ['ae.agent_name', 'ae.task / agent_task(agent=…)', 'contract-summarizer'],
          ],
        },
      },
    ],
  },
]
