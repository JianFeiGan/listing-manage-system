from uuid import uuid4

from lms_shared.events import make_event


def test_make_event_fills_envelope_fields() -> None:
    tenant_id, agg_id = uuid4(), uuid4()
    env = make_event(
        event_type="identity.tenant.registered",
        tenant_id=tenant_id,
        aggregate_type="Tenant",
        aggregate_id=agg_id,
        payload={"slug": "acme"},
    )
    assert env.event_type == "identity.tenant.registered"
    assert env.event_version == 1
    assert env.tenant_id == tenant_id
    assert env.aggregate_type == "Tenant"
    assert env.aggregate_id == agg_id
    assert env.payload == {"slug": "acme"}
    assert env.occurred_at.tzinfo is not None
    assert env.event_id is not None
