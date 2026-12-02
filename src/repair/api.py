import json
import os
import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .analysis import RepositoryAnalyser
from .analysis_models import (
    AnalysisRequest,
    ImportRequest,
    InferencePolicy,
    RuntimeSourceRequest,
    WatchRequest,
)
from .github import valid_signature
from .models import ApprovalDecision, Package, RepositoryProfile
from .queue_lifecycle import WorkCancelled
from .service import RepairService
from .team_models import RuntimeEvent


class IncidentRequest(BaseModel):
    repo: str
    summary: str = Field(min_length=3, max_length=20000)


class DeploymentRequest(BaseModel):
    repo: str


class ManagedDemoRequest(BaseModel):
    faulty: bool = True


class ArchiveRequest(BaseModel):
    archived: bool = True


class CIActionRequest(BaseModel):
    operation: str
    decision: ApprovalDecision | None = None
    provider: str = 'ollama'
    cloud_allowed: bool = False


def create_app(directory=None, service=None):
    service = service or RepairService(directory or os.getenv("REPAIR_DATA_DIR", "data/repair"))
    app = FastAPI(title="Repository Repair", version="0.1.0")
    app.state.service = service
    analyser = RepositoryAnalyser(service)
    app.state.analyser = analyser

    @app.exception_handler(WorkCancelled)
    async def cancelled_request(request, exc):
        return JSONResponse(status_code=409, content={'detail': str(exc)})

    async def authenticate(authorization: Annotated[str | None, Header()] = None):
        expected = os.getenv("REPAIR_API_TOKEN", "")
        if not expected or not secrets.compare_digest(authorization or "", "Bearer " + expected):
            raise HTTPException(401, "A configured local API token is required")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    from .ci_demo import CIDemo
    ci_demo = CIDemo(service)

    @app.get('/ci-demo', dependencies=[Depends(authenticate)])
    async def current_ci_demo():
        return ci_demo.current()

    @app.post('/ci-demo', dependencies=[Depends(authenticate)], status_code=202)
    async def start_ci_demo():
        return ci_demo.create()

    @app.post('/ci-demo/reset', dependencies=[Depends(authenticate)], status_code=202)
    async def reset_ci_demo():
        return ci_demo.create(reset=True)

    @app.post('/ci-demo/{identifier}/actions', dependencies=[Depends(authenticate)], status_code=202)
    async def ci_action(identifier: str, body: CIActionRequest):
        try:
            return ci_demo.action(identifier, body.operation,
                body.decision.model_dump() if body.decision else None, body.provider, body.cloud_allowed)
        except KeyError as exc:
            raise HTTPException(404, 'Demo session or contribution not found') from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    from .calculator_demo import CalculatorDemo
    calculator_demo = CalculatorDemo(service)

    @app.get('/calculator-demo', dependencies=[Depends(authenticate)])
    async def current_calculator_demo():
        return calculator_demo.current()

    @app.post('/calculator-demo', dependencies=[Depends(authenticate)], status_code=202)
    async def start_calculator_demo():
        return calculator_demo.create()

    @app.post('/calculator-demo/reset', dependencies=[Depends(authenticate)], status_code=202)
    async def reset_calculator_demo():
        return calculator_demo.create(reset=True)

    @app.post('/calculator-demo/{identifier}/actions', dependencies=[Depends(authenticate)], status_code=202)
    async def calculator_action(identifier: str, body: CIActionRequest):
        try:
            return calculator_demo.action(identifier, body.operation,
                body.decision.model_dump() if body.decision else None, body.provider, body.cloud_allowed)
        except KeyError as exc:
            raise HTTPException(404, 'Demo session or contribution not found') from exc
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get("/repositories", dependencies=[Depends(authenticate)])
    async def repositories(include_archived: bool = False):
        return [p.model_dump() for p in service.store.profiles() if include_archived or not service.store.repository_archived(p.full_name)]

    @app.get('/github/connection', dependencies=[Depends(authenticate)])
    async def github_connection():
        from .public_github import connection_status
        return connection_status()

    @app.get('/repository-connections', dependencies=[Depends(authenticate)])
    async def connections(include_archived: bool = False):
        return service.store.connections(include_archived=include_archived)

    @app.post('/repository-imports', dependencies=[Depends(authenticate)], status_code=202)
    async def import_repository(body: ImportRequest):
        try:
            return analyser.queue_import(body)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get('/repository-imports', dependencies=[Depends(authenticate)])
    async def imports(include_archived: bool = False):
        return service.store.jobs('import', include_archived=include_archived)

    @app.get('/repository-imports/{identifier}', dependencies=[Depends(authenticate)])
    async def import_status(identifier: str):
        try:
            result = service.store.job(identifier)
            if result['kind'] != 'import':
                raise KeyError(identifier)
            return result
        except KeyError as exc:
            raise HTTPException(404, 'Import not found') from exc

    @app.post('/analyses', dependencies=[Depends(authenticate)], status_code=202)
    async def analyse(body: AnalysisRequest):
        try:
            return analyser.queue_analysis(body)
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc

    @app.get('/analyses', dependencies=[Depends(authenticate)])
    async def analyses(include_archived: bool = False):
        return service.store.jobs('analysis', include_archived=include_archived)

    @app.post('/jobs/{identifier}/cancel', dependencies=[Depends(authenticate)])
    async def cancel_job(identifier: str):
        try:
            return service.store.cancel_job(identifier)
        except KeyError as exc:
            raise HTTPException(404, 'Job not found') from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.put('/jobs/{identifier}/archive', dependencies=[Depends(authenticate)])
    async def archive_job(identifier: str, body: ArchiveRequest):
        try:
            return service.store.archive_record('jobs', identifier, body.archived)
        except KeyError as exc:
            raise HTTPException(404, 'Job not found') from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.put('/incidents/{identifier}/archive', dependencies=[Depends(authenticate)])
    async def archive_incident(identifier: str, body: ArchiveRequest):
        try:
            return service.store.archive_record('incidents', identifier, body.archived)
        except KeyError as exc:
            raise HTTPException(404, 'Investigation not found') from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.put('/repository-connections/{identifier}/archive', dependencies=[Depends(authenticate)])
    async def archive_repository(identifier: str, body: ArchiveRequest):
        try:
            connection = service.store.connection(identifier)
            return service.store.archive_repository(connection['full_name'], body.archived)
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc

    @app.get('/analyses/{identifier}', dependencies=[Depends(authenticate)])
    async def analysis_status(identifier: str):
        try:
            result = service.store.job(identifier)
            if result['kind'] != 'analysis':
                raise KeyError(identifier)
            return result
        except KeyError as exc:
            raise HTTPException(404, 'Analysis not found') from exc

    @app.get('/analyses/{identifier}/events', dependencies=[Depends(authenticate)])
    async def analysis_events(identifier: str, after: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000)):
        await analysis_status(identifier)
        return service.store.events(identifier, after, limit)

    @app.post('/jobs/{identifier}/resume', dependencies=[Depends(authenticate)], status_code=202)
    async def resume_job(identifier: str):
        try:
            service.store.check_active(identifier)
            job = service.store.job(identifier)
            if job['status'] != 'BLOCKED':
                raise HTTPException(409, 'Only a blocked job may resume')
            return service.store.update_job(identifier, status='QUEUED', error=None)
        except KeyError as exc:
            raise HTTPException(404, 'Job not found') from exc

    @app.put('/repository-connections/{identifier}/watch', dependencies=[Depends(authenticate)])
    async def watch(identifier: str, body: WatchRequest):
        try:
            return analyser.watch(identifier, body.enabled)
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.get('/repository-connections/{identifier}/capabilities', dependencies=[Depends(authenticate)])
    async def capabilities(identifier: str):
        try:
            connection = service.store.connection(identifier)
            return {k: connection.get(k) for k in ('id', 'full_name', 'sha', 'languages', 'plans', 'coverage', 'history_coverage', 'watch', 'watch_error')}
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc

    @app.put('/repository-connections/{identifier}/inference', dependencies=[Depends(authenticate)])
    async def inference(identifier: str, body: InferencePolicy):
        try:
            connection = service.store.connection(identifier)
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc
        if body.provider != 'ollama':
            if not body.cloud_allowed:
                raise HTTPException(422, 'Explicit permission to send this repository to the selected provider is required')
            key = 'GROQ_API_KEY' if body.provider == 'groq' else 'GEMINI_API_KEY'
            model = 'GROQ_MODEL' if body.provider == 'groq' else 'GEMINI_MODEL'
            if not os.getenv(key) or not os.getenv(model) or os.getenv('REPAIR_FREE_TIER_CONFIRMED') != 'true':
                raise HTTPException(409, 'Configure the selected free-tier model and confirmation server-side first')
        connection.update(model_provider=body.provider, cloud_allowed=body.cloud_allowed)
        return service.store.save_connection(connection)

    @app.post('/runtime-sources', dependencies=[Depends(authenticate)], status_code=201)
    async def runtime_source(body: RuntimeSourceRequest):
        try:
            connection = service.store.connection(body.repository_id)
            profile = RepositoryProfile.model_validate(connection['execution_profile']) if connection.get('execution_profile') else service.store.profile(connection['full_name'])
            if not profile or profile.snapshot_sha != body.sha:
                raise HTTPException(409, 'Analyse and prepare the exact deployment commit first')
            identifier = secrets.token_hex(16)
            return service.store.save_deployment({'id': identifier, 'kind': 'external', 'label': body.label,
                'repo': connection['full_name'], 'commit': body.sha, 'active': True, 'events': 0,
                'profile_snapshot': profile.model_dump(),
                'instruction': 'A trusted server-side collector may POST bound runtime_event records to /runtime/events. Never embed the backend token in a frontend or repository.'})
        except KeyError as exc:
            raise HTTPException(404, 'Repository not found') from exc

    @app.put("/repositories", dependencies=[Depends(authenticate)])
    async def register(profile: RepositoryProfile):
        if profile.source == "local":
            try:
                service.source_for(profile).head(profile)
            except (ValueError, OSError) as exc:
                raise HTTPException(422, str(exc)) from exc
        service.store.save_profile(profile)
        return profile

    @app.get("/incidents", dependencies=[Depends(authenticate)])
    async def incidents(include_archived: bool = False):
        return service.store.incidents(include_archived=include_archived)

    @app.get("/deployments", dependencies=[Depends(authenticate)])
    async def deployments():
        return service.store.deployments()

    @app.post("/runtime/events", dependencies=[Depends(authenticate)], status_code=202)
    async def runtime_event(body: RuntimeEvent):
        try:
            return service.store.runtime_incident(body)
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/managed-demos/{language}", dependencies=[Depends(authenticate)])
    async def managed_demo(language: str, body: ManagedDemoRequest):
        from .managed_demo import prepare_demo
        try:
            return prepare_demo(service, language, body.faulty).model_dump()
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/deployments", dependencies=[Depends(authenticate)], status_code=202)
    async def deploy(body: DeploymentRequest):
        from .monitor import RuntimeMonitor
        try:
            return RuntimeMonitor(service).start(body.repo)
        except (ValueError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/deployments/{identifier}/stop", dependencies=[Depends(authenticate)])
    async def stop_deployment(identifier: str):
        from .monitor import RuntimeMonitor
        try:
            return RuntimeMonitor(service).stop(identifier)
        except (ValueError, KeyError) as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/demos/{language}", dependencies=[Depends(authenticate)], status_code=202)
    async def demo(language: str):
        if language not in ("python", "node"):
            raise HTTPException(400, "Choose python or node")
        profile = RepositoryProfile(source="demo", full_name=f"demo/{language}-service", installation_id=1,
            enabled=True, allowed_paths=["src", "tests"], packages=[Package(language=language,
                image=f"localhost/repair-{language}:approved", test_paths=["tests"],
                checks=[["python", "-m", "pytest", "tests", "-q"]] if language == "python" else [["npm", "test"]])])
        service.store.save_profile(profile)
        sha = service.source_for(profile).head(profile)
        objective = ("Guest checkout without tax_rate must return the original subtotal; explicit tax and negative-input validation must remain correct."
                     if language == "python" else "Missing product identifiers must report zero stock; existing and zero-stock products must preserve their inventory values.")
        return service.store.enqueue(profile.full_name, sha, "demo", secrets.token_hex(16), {"summary": objective})

    @app.post("/incidents", dependencies=[Depends(authenticate)], status_code=202)
    async def enqueue(body: IncidentRequest):
        profile = service.store.profile(body.repo)
        if not profile or not profile.enabled:
            raise HTTPException(404, "Enabled repository not found")
        sha = service.source_for(profile).head(profile)
        return service.store.enqueue(body.repo, sha, "manual", secrets.token_hex(16), {"summary": body.summary})

    @app.get("/incidents/{identifier}", dependencies=[Depends(authenticate)])
    async def incident(identifier: str):
        try:
            return service.store.incident(identifier)
        except KeyError:
            raise HTTPException(404, "Incident not found")

    @app.get("/incidents/{identifier}/events", dependencies=[Depends(authenticate)])
    async def events(identifier: str, after: int = Query(0, ge=0), limit: int = Query(500, ge=1, le=1000)):
        await incident(identifier)
        return service.store.events(identifier, after, limit)

    @app.get("/incidents/{identifier}/artifacts", dependencies=[Depends(authenticate)])
    async def artifacts(identifier: str):
        current = await incident(identifier)
        return {k: current.get(k) for k in ("candidate", "verification", "hypotheses", "evidence", "test_bundle", "candidates", "selection")}

    @app.get("/incidents/{identifier}/hypotheses", dependencies=[Depends(authenticate)])
    async def hypotheses(identifier: str):
        return (await incident(identifier)).get("hypotheses", {})

    @app.get("/incidents/{identifier}/candidates", dependencies=[Depends(authenticate)])
    async def candidates(identifier: str):
        current = await incident(identifier)
        return {"candidates": current.get("candidates", {}), "selection": current.get("selection")}

    @app.post("/incidents/{identifier}/decision", dependencies=[Depends(authenticate)], status_code=202)
    async def decide(identifier: str, body: ApprovalDecision):
        await incident(identifier)
        try:
            service.decide(identifier, body)
        except ValueError as exc:
            raise HTTPException(409, str(exc))
        return {"status": "DECISION_QUEUED"}

    @app.post("/incidents/{identifier}/retry", dependencies=[Depends(authenticate)], status_code=202)
    async def retry(identifier: str):
        current = await incident(identifier)
        service.store.check_active(identifier)
        if current["status"] not in ("BLOCKED", "PUBLICATION_BLOCKED", "STALE", "NEEDS_HUMAN", "BASELINE_FAILING"):
            raise HTTPException(409, "Incident is not retryable")
        if current["status"] == "PUBLICATION_BLOCKED":
            service.store.update(identifier, status="APPROVED")
            return {"id": identifier, "status": "APPROVED"}
        profile = service.store.profile(current["repo"])
        if not profile or not profile.enabled:
            raise HTTPException(409, "Repository disabled")
        sha = service.source_for(profile).head(profile)
        return service.store.enqueue(current["repo"], sha, "demo" if profile.source == "demo" else "manual", secrets.token_hex(16), current["details"])

    @app.post('/incidents/{identifier}/resume', dependencies=[Depends(authenticate)], status_code=202)
    async def resume(identifier: str):
        await incident(identifier)
        try:
            return service.resume_blocked(identifier)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc

    @app.post("/webhooks/github", status_code=202)
    async def webhook(request: Request):
        length = request.headers.get("content-length")
        if length and int(length) > 2_000_000:
            raise HTTPException(413, "Webhook too large")
        body = await request.body()
        if len(body) > 2_000_000:
            raise HTTPException(413, "Webhook too large")
        if not valid_signature(body, request.headers.get("x-hub-signature-256"), os.getenv("GITHUB_WEBHOOK_SECRET", "")):
            raise HTTPException(401, "Invalid webhook signature")
        try:
            payload = json.loads(body)
        except ValueError as exc:
            raise HTTPException(400, "Invalid JSON") from exc
        if not isinstance(payload, dict):
            raise HTTPException(400, "Expected event object")
        repo = payload.get("repository", {}).get("full_name")
        profile = service.store.profile(repo)
        if profile and profile.enabled and payload.get("installation", {}).get("id") == profile.installation_id:
            # Do not trust webhook fields as execution instructions. Queue authoritative API reconciliation.
            service.store.put("reconcile:" + repo, True)
        return {"accepted": True}

    return app
