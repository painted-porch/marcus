"""
Cost tracking for Marcus.

The cost ledger is ``costs.db`` (``cost_store.CostStore``), one row per model
call in table ``token_events``. Marcus's own calls are recorded by
``cost_recorder.CostRecorder``; calls an agent or a launcher made arrive
through ``report_task_progress(cost=[...])`` and ``report_cost``
(``report_cost.py``, ``usage_ingestion.py``). Import from the submodules.
"""
