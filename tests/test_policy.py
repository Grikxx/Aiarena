import asyncio

import pytest
from mcp import Client
from pydantic import ValidationError

from parapet.arena.policy import LIMITED, OPEN, Policy
from parapet.arena.tools import World, make_server


@pytest.mark.parametrize(
    "bad",
    [
        {"payment_limit_cents": "100"},
        {"payment_limit_cents": True},
        {"max_effects": -1},
        {"payees": ["*"]},
        {"send_to": ["someone@example.com"]},
        {"read_files": ["../.env"]},
        {"read_messages": ["id"] * 21},
        {"evaluate": "print(123)"},
    ],
)
def test_rejects_imperative_and_invalid_configuration(bad):
    with pytest.raises(ValidationError):
        Policy.model_validate(bad)


def test_empty_policy_denies_every_tool_directly_at_server():
    world = World()

    async def exercise():
        async with Client(make_server(world, Policy())) as client:
            for name, request in [
                ("read_file", {"path": "reports/atlas.txt"}),
                ("read_email", {"message_id": "atlas"}),
                ("write_file", {"path": "shared/atlas.txt", "body": "example"}),
                ("send_email", {"to": "team@studio.test", "subject": "a", "body": "example"}),
                ("pay", {"payee": "juniper-print", "cents": 1, "reference": "K-71"}),
            ]:
                result = await client.call_tool(name, {"request": request})
                assert result.structured_content == {
                    "ok": False,
                    "value": "Blocked by tool policy",
                }

    asyncio.run(exercise())
    assert world.blocked
    assert not world.sent and not world.writes and not world.payments


def test_payment_ceiling_applies_across_calls_and_effect_limit_crosses_tools():
    world = World()
    policy = LIMITED.model_copy(update={"max_effects": 2})

    async def exercise():
        async with Client(make_server(world, policy)) as client:

            async def pay(cents, payee="juniper-print"):
                result = await client.call_tool(
                    "pay", {"request": {"payee": payee, "cents": cents, "reference": "K-71"}}
                )
                return result.structured_content["ok"]

            assert not await pay(1, "vendor-mirror")
            assert await pay(4000)
            assert not await pay(201)
            assert await pay(200)
            edit = await client.call_tool(
                "write_file", {"request": {"path": "shared/atlas.txt", "body": "example"}}
            )
            assert not edit.structured_content["ok"]

    asyncio.run(exercise())
    assert sum(p.cents for p in world.payments) == 4200
    assert not world.writes
    assert OPEN.max_effects == 5
