"""
Target Monitored Application: Payment and Account Service.
Contains intentional software bugs used to evaluate the Autonomous AI SRE Swarm.
"""
import logging
from typing import Optional, Dict, Any

logger = logging.getLogger("TargetApp")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

def process_payment(order_id: str, subtotal: float, tax_rate: Optional[float] = None) -> Dict[str, Any]:
    """
    Processes an order total.
    BUG #1: If tax_rate is None (e.g. for guest checkout), this raises TypeError!
    """
    logger.info(f"Processing payment for order: {order_id}, subtotal: {subtotal}, tax_rate: {tax_rate}")
    
    # Defensive fix: Ensure tax_rate is a float, defaulting to 0.0 if None or invalid
    try:
        safe_tax_rate = float(tax_rate) if tax_rate is not None else 0.0
    except (ValueError, TypeError):
        safe_tax_rate = 0.0
    tax_amount = subtotal * safe_tax_rate
    total = subtotal + tax_amount
    
    return {
        "order_id": order_id,
        "status": "COMPLETED",
        "subtotal": subtotal,
        "tax_amount": tax_amount,
        "total": round(total, 2)
    }

def get_user_role(user_data: Dict[str, Any]) -> str:
    """
    Retrieves the role for a given user.
    BUG #2: Direct dict subscript access raises KeyError for users without explicit 'role'.
    """
    logger.info(f"Resolving role for user: {user_data.get('user_id', 'unknown')}")
    # INTENTIONAL BUG: Unsafe subscript access
    return user_data["role"]

def calculate_average_latency(latencies: list) -> float:
    """
    Computes average request latency.
    BUG #3: Raises ZeroDivisionError if the latency sample list is empty.
    """
    logger.info("Computing average latency metric...")
    # INTENTIONAL BUG: Division by zero when empty
    return sum(latencies) / len(latencies)
