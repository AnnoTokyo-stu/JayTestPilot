"""Persist manual review in the same PostgreSQL transaction as its audit record."""

from typing import TypedDict

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session


class ApprovalState(TypedDict, total=False):
    digest: str
    decision: dict


def _await_review(state: ApprovalState):
    decision = interrupt({"digest": state["digest"]})
    return {"decision": decision}


def _review_graph(session: Session):
    saver = PostgresSaver(session.connection().connection.driver_connection)
    return (
        StateGraph(ApprovalState)
        .add_node("review", _await_review)
        .add_edge(START, "review")
        .add_edge("review", END)
        .compile(checkpointer=saver)
    )


def start_review(session: Session, preflight_id: str, digest: str) -> None:
    _review_graph(session).invoke({"digest": digest}, {"configurable": {"thread_id": preflight_id}})


def review_state(session: Session, preflight_id: str):
    return _review_graph(session).get_state({"configurable": {"thread_id": preflight_id}})


def resume_review(session: Session, preflight_id: str, decision: dict) -> None:
    _review_graph(session).invoke(
        Command(resume=decision), {"configurable": {"thread_id": preflight_id}}
    )
