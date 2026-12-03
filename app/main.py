"""HTTP API for health checks, a council run, and the handoff inbox."""

from __future__ import annotations

from fastapi import FastAPI, HTTPException

from agents.base import ProviderNotInstalledError
from app.settings import get_settings
from lib.contracts import AgentRole, HandoffStatus
from lib.handoff_inbox import HandoffInbox
from lib.handoffs import HandoffMessage
from orchestrators.daily_brief import DailyCouncilBrief, run_daily_brief


def create_app() -> FastAPI:
    app = FastAPI(
        title="Founder Council",
        version="0.1.0",
        summary="Daily executive council briefs, handoffs, and cost guardrails.",
    )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/brief/run", response_model=DailyCouncilBrief)
    def run_brief(dry_run: bool = False, publish: bool = False) -> DailyCouncilBrief:
        """Run the council. Pass dry_run=true to skip live model calls."""

        try:
            return run_daily_brief(dry_run=dry_run, publish=publish)
        except ProviderNotInstalledError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/handoffs", response_model=list[HandoffMessage])
    def list_handoffs(
        status: HandoffStatus | None = None,
        target_role: AgentRole | None = None,
    ) -> list[HandoffMessage]:
        settings = get_settings()
        return HandoffInbox(settings.handoff_path).list(status=status, target_role=target_role)

    return app


app = create_app()


def main() -> None:
    import uvicorn

    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=False)


if __name__ == "__main__":
    main()
