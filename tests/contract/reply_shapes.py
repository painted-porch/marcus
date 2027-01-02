"""
The reply shapes of the kernel contract, as data (issue #940, Track A2).

``docs/architecture/kernel-contract.md`` says what each contract tool
replies. This module is the same thing in a form a test can check: tool, then
case, then the keys a reply in that case must carry (the vocabulary is in
``tests/contract/contract_doc.py``). A reply may carry more keys than these;
those are outside the door.

The suite holds this module and the document to each other in both
directions: every key here appears in the tool's section of the document, and
every name on a tool's ``**Reply...**`` lines is a key here (or is listed in
:data:`NOT_REPLY_KEYS`). It is part of the written contract, so it is in the
fingerprint: changing it without a version bump fails, exactly as changing
the document does.
"""

from typing import Any, Dict, FrozenSet

Shape = Dict[str, Any]

_FRONTIER: Shape = {
    "tasks_claimable": None,
    "tasks_in_flight": None,
    "tasks_stranded": None,
}
_DRAIN: Shape = {
    "drained": None,
    "reason": None,
    "tasks_total": None,
    "tasks_done": None,
    "tasks_blocked": None,
    "tasks_claimable": None,
    "tasks_in_flight": None,
    "tasks_unclaimable": None,
    "tasks_stranded": None,
    "stranded_task_ids": None,
}
_RECEIPT: Shape = {
    "recorded": {"$value": True},
    "run_id": None,
    "batch_id": None,
    "accepted": None,
    "already_present": None,
    "rejected": {"$each": {"index": None, "reason": None}},
}
_NOT_RECORDED: Shape = {"recorded": {"$value": False}, "reason": None}
_PAGED: Shape = {
    "success": {"$value": True},
    "count": None,
    "pagination": {"limit": None, "offset": None},
}
_LISTED: Shape = {"success": {"$value": True}, "data": {"$each": {}}, "count": None}
_ONE_OBJECT: Shape = {"success": {"$value": True}, "data": {}}
_REFUSAL: Shape = {
    "success": {"$value": False},
    "error": None,
    "hint": None,
    "error_code": None,
}

#: Tool, then case, then the shape a reply in that case carries.
REPLY_SHAPES: Dict[str, Dict[str, Shape]] = {
    "ping": {
        "default": {
            "success": {"$value": True},
            "status": {"$value": "online"},
            "contract_version": None,
            "provider": None,
            "echo": None,
            "timestamp": None,
            "server_info": {"instance_id": None},
        },
    },
    "register_agent": {
        "default": {
            "success": {"$value": True},
            "agent_id": None,
            "project_id": None,
            "message": None,
        },
    },
    "get_agent_status": {
        "default": {
            "success": {"$value": True},
            "agent": {
                "id": None,
                "name": None,
                "role": None,
                "skills": None,
                "status": None,
                "current_tasks": None,
                "total_completed": None,
                "performance_score": None,
            },
        },
    },
    "request_next_task": {
        "offered": {
            "success": {"$value": True},
            "lease_epoch": None,
            "frontier": _FRONTIER,
            "task": {
                "id": None,
                "name": None,
                "description": None,
                "task_type": None,
                "inputs": None,
                "labels": None,
                "project_id": None,
                "project_name": None,
                "priority": None,
                "completion_criteria": None,
                "acceptance_criteria": None,
                "injected_checks": None,
                "output_schema": None,
                "instructions": None,
            },
        },
        "nothing_offered": {
            "success": {"$value": False},
            "message": None,
            "retry_after_seconds": None,
            "retry_reason": None,
            "drain": _DRAIN,
        },
        "drained": {
            "success": {"$value": False},
            "status": {"$value": "BOARD_DRAINED"},
            "should_exit": {"$value": True},
            "drain": _DRAIN,
            "message": None,
        },
    },
    "report_task_progress": {
        "accepted": {"success": {"$value": True}, "message": None},
        "accepted_with_subject": {
            "success": {"$value": True},
            "message": None,
            "marker": None,
        },
        "accepted_with_cost": {
            "success": {"$value": True},
            "message": None,
            "cost": _RECEIPT,
        },
        "refused_without_evidence": {
            "success": {"$value": False},
            "error": {"$value": "typed_evidence_missing"},
            "message": None,
            "status": {"$value": "evidence_rejected"},
            "task_type": None,
            "missing_fields": None,
            "blocker": None,
            "cost": _NOT_RECORDED,
        },
        "refused_for_the_last_time": {
            "success": {"$value": False},
            "error": {"$value": "typed_evidence_escalated"},
            "message": None,
            "status": {"$value": "evidence_rejection_escalated"},
            "task_type": None,
            "missing_fields": None,
            "blocker": None,
            "terminal": {"$value": True},
            "escalated": {"$value": True},
        },
    },
    "report_blocker": {
        "default": {
            "success": {"$value": True},
            "advisory": None,
            "suggestions": None,
            "message": None,
        },
    },
    "request_task_redo": {
        "default": {
            "success": {"$value": True},
            "task_id": None,
            "redo_count": None,
            "verifiers_reset": None,
            "recovery_info": {
                "recovered_from_agent": None,
                "redo_reason": None,
                "requested_by": None,
                "defect_type": None,
                "redo_count": None,
                "instructions": None,
                "previous_evidence": None,
            },
            "message": None,
        },
        "refused_after_three": {
            "success": {"$value": False},
            "error": {"$value": "max_redo_count_exceeded"},
        },
    },
    "request_task_decline": {
        "default": {
            "success": {"$value": True},
            "task_id": None,
            "status": {"$value": "declined"},
            "persisted": None,
            "message": None,
        },
    },
    "request_task_park": {
        "default": {
            "success": {"$value": True},
            "task_id": None,
            "status": {"$value": "parked"},
            "retry_after_seconds": None,
            "held_until": None,
            "message": None,
        },
    },
    "get_task_context": {
        "default": {
            "success": {"$value": True},
            "context": {
                "task_id": None,
                "dependent_tasks": None,
                "previous_implementations": None,
                "architectural_decisions": None,
                "artifacts": None,
                "related_patterns": None,
                "is_subtask": None,
                "project_contract": None,
            },
        },
        "verifier": {
            "success": {"$value": True},
            "context": {"is_subtask": None, "task_type": None, "inputs": None},
        },
    },
    "get_project_status": {
        "default": {
            "success": {"$value": True},
            "project": {
                "id": None,
                "name": None,
                "provider": None,
                "total_tasks": None,
                "completed": None,
                "in_progress": None,
                "blocked": None,
                "unfinished_tasks": None,
                "completion_percentage": None,
                "stranded_assignments": None,
                "epoch_collisions": None,
            },
            "workers": {"total": None, "active": None, "available": None},
        },
        "refused": {
            "success": {"$value": False},
            "error_code": {"$value": "project_not_found"},
        },
    },
    "log_decision": {
        "default": {"success": {"$value": True}, "decision_id": None, "message": None},
    },
    "give_opinion": {
        "default": {
            "success": {"$value": True},
            "decision_id": None,
            "subject": None,
            "kind": {"$value": "assessment"},
            "task_id": None,
            "project_id": None,
            "message": None,
        },
    },
    "log_artifact": {
        "default": {
            "success": {"$value": True},
            "data": {
                "task_id": None,
                "filename": None,
                "artifact_type": None,
                "location": None,
                "full_path": None,
                "is_default_location": None,
                "description": None,
            },
        },
    },
    "create_project": {
        "default": {
            "success": {"$value": True},
            "project_id": None,
            "project_name": None,
            "task_ids": None,
            "tasks_created": None,
            "task_count": None,
            "created_at": None,
            "dependencies_mapped": None,
            "actual_decomposer": {"$value": "explicit"},
        },
        "code_without_checks": {
            "success": {"$value": True},
            "project_id": None,
            "warnings": None,
        },
    },
    "create_tasks": {
        "default": {
            "success": {"$value": True},
            "tasks_created": None,
            "tasks": {"$each": {"id": None, "name": None}},
            "board": {"project_id": None, "board_id": None, "board_name": None},
            "seeded": None,
        },
        "code_without_checks": {"success": {"$value": True}, "warnings": None},
        "refused": {**_REFUSAL, "error_code": {"$value": "project_required"}},
    },
    "add_project": {
        "default": {
            "success": {"$value": True},
            "project": {
                "id": None,
                "name": None,
                "provider": None,
                "tags": None,
                "is_active": None,
            },
        },
        "relative": {
            "success": {"$value": True},
            "project": {
                "id": None,
                "name": None,
                "provider": None,
                "tags": None,
                "is_active": None,
            },
        },
    },
    "export_case": {
        "default": {
            "case_id": None,
            "exported_at": None,
            "summary": {
                "status": None,
                "opened_at": None,
                "closed_at": None,
                "answer": None,
            },
            "tasks": {
                "$each": {
                    "task_id": None,
                    "name": None,
                    "task_type": None,
                    "status": None,
                    "inputs": None,
                    "evidence": None,
                    "worked_by": None,
                    "dependencies": None,
                    "created_at": None,
                    "updated_at": None,
                }
            },
            "approvals": None,
            "refusals": None,
            "identity_changes": None,
            "costs": {
                "$each": {
                    "agent_id": None,
                    "task_id": None,
                    "provider": None,
                    "model": None,
                    "input_tokens": None,
                    "output_tokens": None,
                    "total_tokens": None,
                    "timestamp": None,
                    "basis": None,
                    "reported_by": None,
                    "reported_usd": None,
                }
            },
        },
    },
    "query_project_history": {
        "summary": _ONE_OBJECT,
        "agent_history": _ONE_OBJECT,
        "agent_metrics": _ONE_OBJECT,
        "tasks": _LISTED,
        "blocked_tasks": _LISTED,
        "task_dependencies": _LISTED,
        "timeline": _LISTED,
        "conversations": _LISTED,
        "decisions": {
            **_PAGED,
            "data": {
                "$each": {
                    "decision_id": None,
                    "agent_id": None,
                    "task_id": None,
                    "what": None,
                    "why": None,
                    "impact": None,
                    "subject": None,
                    "kind": None,
                    "affected_tasks": None,
                    "confidence": None,
                    "timestamp": None,
                }
            },
        },
        "opinions": {
            **_PAGED,
            "total_subjects": None,
            "data": {
                "$each": {
                    "subject": None,
                    "count": None,
                    "opinion_count": None,
                    "agents": None,
                    "task_ids": None,
                    "first_seen": None,
                    "last_seen": None,
                    "opinions": None,
                }
            },
        },
        "artifacts": {
            **_PAGED,
            "data": {
                "$each": {
                    "artifact_id": None,
                    "task_id": None,
                    "agent_id": None,
                    "filename": None,
                    "artifact_type": None,
                    "description": None,
                    "content": None,
                    "absolute_path": None,
                }
            },
        },
    },
    "get_cost_summary": {
        "project": {
            "project_id": None,
            "totals": {
                "runs": None,
                "events": None,
                "total_tokens": None,
                "total_cost_usd": None,
            },
            "runs": None,
        },
        "run": {
            "summary": None,
            "by_role": None,
            "by_agent": None,
            "by_task": None,
            "by_operation": None,
            "by_model": None,
        },
    },
    "report_cost": {
        "recorded": {"success": {"$value": True}, "cost": _RECEIPT},
        "not_recorded": {
            "success": {"$value": False},
            "error": None,
            "cost": _NOT_RECORDED,
        },
    },
    "get_desired_agent_count": {
        "default": {
            "success": {"$value": True},
            "project": {"id": None, "name": None},
            "desired_agent_count": None,
            "unclaimed_tasks": None,
            "in_flight_tasks": None,
            "max_layer_width": None,
            "total_tasks": None,
            "max_agents": None,
        },
    },
}

#: Names a tool's reply lines mention that are not reply keys: an argument
#: the line refers to ("plus `marker` when a `subject` was given").
NOT_REPLY_KEYS: Dict[str, FrozenSet[str]] = {
    "report_task_progress": frozenset({"subject"}),
    "query_project_history": frozenset({"query_type"}),
}

#: Sections outside a tool's own heading that specify part of its reply: the
#: cost receipt of ``report_task_progress`` and of ``report_cost`` is section 7.
DOCUMENTED_IN_SECTION: Dict[str, str] = {
    "report_task_progress": "7. Cost on task completion",
    "report_cost": "7. Cost on task completion",
}
