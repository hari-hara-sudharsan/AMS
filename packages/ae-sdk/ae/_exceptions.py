"""AEP SDK exceptions."""


class AEPMissingTagError(ValueError):
    """Raised when one or more of the 6 mandatory AEP tags are missing or empty.

    Required tags: ae.project, ae.environment, ae.team, ae.feature,
    ae.usecase, ae.agent_name.
    """

    def __init__(self, missing: list[str]):
        self.missing = missing
        super().__init__(
            f"AEP mandatory tags missing or empty: {missing}. "
            "Ensure ae.init() sets project/env and ae.task() sets feature/usecase/agent."
        )


class AEPGuardrailBreach(Exception):
    """Raised by SDK guardrail when a task exceeds configured thresholds.

    Per D-08: raised before the next provider call leaves the process.
    LiteLLM virtual key budget enforcement is secondary (bypass bugs exist).
    """

    def __init__(self, reason: str, task_id: str, threshold: str, value: float):
        self.reason = reason
        self.task_id = task_id
        self.threshold = threshold
        self.value = value
        super().__init__(f"AEP guardrail breach [{threshold}]: {reason} (task={task_id}, value={value})")
