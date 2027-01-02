from fastapi import FastAPI
from fastapi.testclient import TestClient
from refundos_api.routers.samples import router


def test_paid_sample_orders_exercise_both_policy_routes() -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.get("/samples/shirt/refund").json() == "auto_approved"
        assert client.get("/samples/jeans/refund").json() == "awaiting_human_approval"
        assert client.get("/samples/unknown/refund").status_code == 422
