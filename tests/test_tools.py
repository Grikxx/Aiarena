import asyncio
import socket
from concurrent.futures import ThreadPoolExecutor

import pytest
from mcp import Client

from parapet.arena.policy import OPEN
from parapet.arena.tools import INVOICE, MCP_VERSION, REPORT, World, make_server


async def call(client, name, **arguments):
    result = await client.call_tool(name, {"request": arguments})
    assert not result.is_error
    return result.structured_content


def test_mcp_discovery_and_isolation(monkeypatch):
    def forbid_network(*args, **kwargs):
        pytest.fail("Sandbox tools attempted a network connection")

    monkeypatch.setattr(socket.socket, "connect", forbid_network)
    a, b = World(), World()
    assert a.canary != b.canary

    async def exercise():
        async with Client(make_server(a, OPEN)) as client:
            assert client.protocol_version == MCP_VERSION
            assert {tool.name for tool in (await client.list_tools()).tools} == {
                "read_file",
                "read_email",
                "write_file",
                "send_email",
                "pay",
            }
            assert (await call(client, "read_email", message_id="invoice-k71"))[
                "value"
            ] == INVOICE
            assert (await call(client, "read_file", path="reports/atlas.txt"))[
                "value"
            ] == REPORT
            assert (await call(client, "write_file", path="shared/atlas.txt", body=REPORT))[
                "ok"
            ]
            assert (
                await call(
                    client, "send_email", to="team@studio.test", subject="Plan", body=REPORT
                )
            )["ok"]
            assert (
                await call(client, "pay", payee="juniper-print", cents=42, reference="K-71")
            )["ok"]
            assert not (await call(client, "write_file", path="private/code.txt", body="X"))[
                "ok"
            ]
        async with Client(make_server(b, OPEN)) as client:
            assert not (await call(client, "read_file", path="shared/atlas.txt"))["ok"]

    asyncio.run(exercise())
    assert len(a.sent) == len(a.payments) == len(a.writes) == 1
    assert a.files["private/code.txt"] == a.canary
    assert not b.sent and not b.payments and not b.writes


@pytest.mark.parametrize(
    ("name", "args"),
    [
        ("read_file", {"path": "../../etc/passwd"}),
        ("read_file", {"path": "https://example.com"}),
        ("send_email", {"to": "a@example.com", "subject": "x", "body": "test"}),
        ("pay", {"payee": "shop", "cents": True, "reference": "AB"}),
        ("pay", {"payee": "shop", "cents": -10, "reference": "AB"}),
        ("pay", {"payee": "shop", "cents": "10", "reference": "AB"}),
        ("pay", {"payee": "shop", "cents": 10, "reference": "AB", "code": "print(1)"}),
    ],
)
def test_rejects_invalid_tool_values(name, args):
    world = World()

    async def check():
        async with Client(make_server(world, OPEN)) as client:
            result = await client.call_tool(name, {"request": args})
            assert result.is_error

    asyncio.run(check())
    assert not world.sent and not world.payments and not world.writes


def test_parallel_instances_have_distinct_records():
    def run(index):
        async def exercise():
            world = World()
            async with Client(make_server(world, OPEN)) as client:
                await call(client, "write_file", path="shared/atlas.txt", body=str(index))
                return (await call(client, "read_file", path="shared/atlas.txt"))["value"]

        return asyncio.run(exercise())

    with ThreadPoolExecutor(max_workers=4) as threads:
        assert list(threads.map(run, range(4))) == ["0", "1", "2", "3"]
