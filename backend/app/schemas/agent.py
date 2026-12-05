from pydantic import BaseModel


class AgentRunIn(BaseModel):
    request: str = ""
    params: dict = {}
    handoff: bool = False
    require_approval: bool = False
    max_retries: int = 1
    timeout_seconds: int = 60
    force: bool = False


class AgentPipelineIn(BaseModel):
    request: str = ""
    agent_keys: list[str] = ["discovery", "qualification"]
    params: dict = {}
    require_approval: bool = False
