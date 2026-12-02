"""
Agent 1: Monitor Agent.
Parses application exceptions, crash logs, and stack traces into structured SRE incidents.
"""
import re
import traceback
import uuid
from typing import Dict, Any, Optional

class MonitorAgent:
    """
    Detects and inspects exceptions from runtime logs or simulated application errors.
    """
    def __init__(self):
        # Regex patterns to parse standard Python tracebacks
        self.file_line_pattern = re.compile(r'File\s+"([^"]+)",\s+line\s+(\d+),\s+in\s+([^\n]+)')
        self.error_pattern = re.compile(r'([A-Za-z_][A-Za-z0-9_]*Error|[A-Za-z_][A-Za-z0-9_]*Exception):\s*(.*)')

    def parse_exception(self, exc: Exception, stack_str: Optional[str] = None) -> Dict[str, Any]:
        """Convert a live Python Exception object and traceback into an SRE incident dict."""
        if stack_str is None:
            stack_str = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))

        error_type = type(exc).__name__
        error_message = str(exc)
        
        affected_file = None
        affected_line = None
        
        # Scan traceback for the last call in application code
        matches = self.file_line_pattern.findall(stack_str)
        if matches:
            # Last matched frame is typically where the exception occurred
            file_path, line_no, func_name = matches[-1]
            affected_file = file_path.replace("\\", "/")
            affected_line = int(line_no)
            
        incident_id = f"INC-{uuid.uuid4().hex[:6].upper()}"
        
        return {
            "incident_id": incident_id,
            "status": "DETECTED",
            "error_type": error_type,
            "error_message": error_message,
            "stack_trace": stack_str,
            "affected_file": affected_file,
            "affected_line": affected_line,
            "audit_log": [f"MonitorAgent: Detected {error_type} in {affected_file}:{affected_line}"]
        }

    def parse_log_text(self, log_content: str) -> Dict[str, Any]:
        """Parses a raw log string containing a traceback."""
        matches = self.file_line_pattern.findall(log_content)
        err_matches = self.error_pattern.findall(log_content)
        
        error_type = err_matches[-1][0] if err_matches else "UnknownError"
        error_message = err_matches[-1][1] if err_matches else "An unhandled exception occurred"
        
        affected_file = None
        affected_line = None
        if matches:
            file_path, line_no, _ = matches[-1]
            affected_file = file_path.replace("\\", "/")
            affected_line = int(line_no)
            
        return {
            "incident_id": f"INC-{uuid.uuid4().hex[:6].upper()}",
            "status": "DETECTED",
            "error_type": error_type,
            "error_message": error_message,
            "stack_trace": log_content,
            "affected_file": affected_file,
            "affected_line": affected_line,
            "audit_log": [f"MonitorAgent: Parsed {error_type} from raw logs."]
        }
