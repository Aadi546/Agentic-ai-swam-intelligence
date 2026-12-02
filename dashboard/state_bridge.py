"""
Streamlit State Bridge for Autonomous AI SRE Swarm.
Bridges UI events with the LangGraph SRESwarmEngine.
"""
from typing import Any

from src.swarm_engine import SRESwarmEngine
from target_app.app import calculate_average_latency, get_user_role, process_payment


class DashboardStateBridge:
    """
    Manages active swarm sessions and simulates target app errors for demonstration.
    """
    def __init__(self):
        self.engine = SRESwarmEngine()

    def simulate_error(self, error_scenario: str) -> dict[str, Any]:
        """
        Triggers an intentional error in target_app and runs the Swarm up to HITL pause.
        """
        caught_exc = None
        try:
            if error_scenario == "Payment Service: TypeError (Nullable tax_rate)":
                process_payment("DEMO-ORD-901", subtotal=150.0, tax_rate=None)
            elif error_scenario == "Auth Service: KeyError (Missing user role)":
                get_user_role({"user_id": "GUEST-USER-88"})
            elif error_scenario == "Metrics Service: ZeroDivisionError (Empty sample)":
                calculate_average_latency([])
        except Exception as e:
            caught_exc = e

        if caught_exc is None:
            raise RuntimeError(f"Error scenario '{error_scenario}' did not raise an exception.")

        return self.engine.trigger_incident_from_exception(caught_exc)

    def submit_decision(self, state: dict[str, Any], decision: str) -> dict[str, Any]:
        """
        Submits human approval or rejection to the LangGraph state machine.
        """
        thread_id = state.get("thread_id", "default_thread")
        return self.engine.submit_human_decision(
            thread_id=thread_id,
            current_state=state,
            decision=decision
        )
