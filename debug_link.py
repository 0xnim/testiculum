"""Debug: check what initiate_link response looks like."""
import asyncio
import logging
from testiculum.harness import NodeHarness

logging.basicConfig(level=logging.INFO)

async def main():
    from conftest import fresh_pair, Topology, NetworkConfig, NodeConfig
    server_port, _ = fresh_pair()
    topo = Topology(
        name="debug",
        network=NetworkConfig(type="tcp_pair", ports=[server_port]),
        nodes=[
            NodeConfig(name="alpha", impl="rnsd", interface="tcp_server", bind=f"127.0.0.1:{server_port}"),
            NodeConfig(name="beta", impl="binary", interface="tcp_client", bind="127.0.0.1:0", forward=f"127.0.0.1:{server_port}"),
        ],
    )
    h = NodeHarness(topo)
    try:
        await h.start_all()
        await h.seed_all()
        dut = h["beta"]
        rnsd = h["alpha"]
        await dut.announce("debug")
        await rnsd.announce("debug")
        await asyncio.sleep(3)
        link_resp = await dut.initiate_link(rnsd.identity_hex)
        print(f"initiate_link response: {link_resp}")
        print(f"  status={link_resp.get('status')}")
        print(f"  link_active={link_resp.get('link_active')}")
        if link_resp.get("link_active"):
            await asyncio.sleep(1)
            resp = await dut.send_over_link("68656c6c6f")
            print(f"send_over_link response: {resp}")
    finally:
        await h.stop_all()

asyncio.run(main())
