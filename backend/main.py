"""
FastAPI application — exposes the Backend Agent over HTTP so the
Frontend Agent can communicate with it via REST.
"""
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator
from typing import Dict, Optional

from agent import BackendAgent

app = FastAPI(title="Backend Agent API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory session store  {session_id: BackendAgent}
sessions: Dict[str, BackendAgent] = {}

# The store is never evicted, so a long-running server would grow without
# bound — one entry per started session. Cap it and drop the oldest
# (least-recently-started) session first; dicts preserve insertion order.
MAX_SESSIONS = 100


# ------------------------------------------------------------------
# Request / Response models
# ------------------------------------------------------------------


def _not_blank(value: str, field_name: str) -> str:
    """Strip surrounding whitespace and reject blank strings.

    Without this, an empty or whitespace-only task/message was accepted
    and the agent would run the whole clarification loop (and generate
    output) about nothing.
    """
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty")
    return cleaned


class StartRequest(BaseModel):
    task: str = Field(min_length=1, max_length=2000)

    @field_validator("task")
    @classmethod
    def _task_must_not_be_blank(cls, v: str) -> str:
        return _not_blank(v, "task")


class RespondRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)

    @field_validator("message")
    @classmethod
    def _message_must_not_be_blank(cls, v: str) -> str:
        return _not_blank(v, "message")


class AgentResponse(BaseModel):
    session_id: str
    message: str
    state: str
    final_output: Optional[str] = None


# ------------------------------------------------------------------
# Routes
# ------------------------------------------------------------------


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/api/session/start", response_model=AgentResponse)
def start_session(body: StartRequest):
    """
    Frontend Agent → Backend Agent: send the initial user task.
    Creates a new session and returns the first clarifying question.
    """
    agent = BackendAgent()
    result = agent.receive(body.task, sender="frontend")
    while len(sessions) >= MAX_SESSIONS:
        sessions.pop(next(iter(sessions)))
    sessions[agent.session_id] = agent
    return AgentResponse(**result)


@app.post("/api/session/{session_id}/respond", response_model=AgentResponse)
def respond(session_id: str, body: RespondRequest):
    """
    Frontend Agent → Backend Agent: send a clarification answer.
    """
    agent = sessions.get(session_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Session not found")
    result = agent.receive(body.message, sender="frontend")
    return AgentResponse(**result)


@app.get("/api/session/{session_id}")
def get_session(session_id: str):
    """Return the full session state (useful for debugging)."""
    agent = sessions.get(session_id)
    if not agent:
        raise HTTPException(status_code=404, detail="Session not found")
    return agent.to_dict()
